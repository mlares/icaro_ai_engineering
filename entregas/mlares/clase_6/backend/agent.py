import os
from functools import lru_cache
from typing import Literal

from langchain.messages import AIMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph
from openai import OpenAIError
from pydantic import ValidationError

from .providers import ConfigurationError, ProviderError, calc, clasificar_con_jev, get_weather

TOOLS = {t.name: t for t in (get_weather, calc)}
PROMPT = SystemMessage(
    "Respondé en español. Usá get_weather para el clima actual y calc para "
    "operaciones matemáticas. Explicá los cálculos paso a paso. Presentá el "
    "clima como un informe de radio. No inventes datos si falla una herramienta."
)


class State(MessagesState):
    tema: Literal["clima", "matematica", "otro"]
    llamadas_llm: int


@lru_cache
def model():
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise ConfigurationError("Falta OPENAI_API_KEY en Doppler.")
    return ChatOpenAI(
        model=os.getenv("OPENAI_MODEL", "gpt-6-luna"), timeout=30, max_retries=0
    ).bind_tools(list(TOOLS.values()))


def guardrail(state: State):
    tema = clasificar_con_jev(state["messages"][-1].text)
    if tema == "otro":
        return {"tema": tema, "messages": [AIMessage(
            content="Solo puedo responder consultas sobre el clima o hacer cuentas."
        )]}
    return {"tema": tema}


def llm_call(state: State):
    try:
        answer = model().invoke([PROMPT, *state["messages"]])
    except OpenAIError as exc:
        raise ProviderError("No se pudo obtener una respuesta de OpenAI.") from exc
    if answer.invalid_tool_calls or not (answer.text or answer.tool_calls):
        raise ProviderError("OpenAI devolvió una respuesta incompleta.")
    return {"messages": [answer], "llamadas_llm": state["llamadas_llm"] + 1}


def tool_node(state: State):
    calls = state["messages"][-1].tool_calls
    if len(calls) > 4:
        raise ProviderError("Demasiadas operaciones en un paso.")
    results = []
    for call in calls:
        try:
            output = TOOLS[call["name"]].invoke(call["args"])
        except (KeyError, ValidationError) as exc:
            raise ProviderError("El modelo solicitó una operación inválida.") from exc
        results.append(ToolMessage(content=output, tool_call_id=call["id"], name=call["name"]))
    return {"messages": results}


builder = StateGraph(State)
builder.add_node(guardrail)
builder.add_node(llm_call)
builder.add_node(tool_node)
builder.add_edge(START, "guardrail")
builder.add_conditional_edges("guardrail", lambda s: END if s["tema"] == "otro" else "llm_call")
builder.add_conditional_edges("llm_call", lambda s: "tool_node" if s["messages"][-1].tool_calls else END)
builder.add_edge("tool_node", "llm_call")
graph = builder.compile()
