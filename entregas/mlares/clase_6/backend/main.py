import json
import logging
import os
import time
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain.messages import AIMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agent import graph
from .providers import ConfigurationError, ProviderError

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
LIMITE_PASOS = "Se alcanzó el límite de pasos del agente."
ERROR_INESPERADO = "Ocurrió un error inesperado en el servidor."
logger = logging.getLogger("uvicorn.error")
# httpx registra la URL completa en INFO, y la de WeatherAPI incluye la clave.
logging.getLogger("httpx").setLevel(logging.WARNING)

app = FastAPI(title="Agente de clima y matemática")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


class Consulta(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    pregunta: str = Field(min_length=1, max_length=1500)


class Resultado(BaseModel):
    respuesta: str
    tema: Literal["clima", "matematica", "otro"]
    permitido: bool
    llamadas_llm: int


def entrada(consulta: Consulta) -> dict:
    return {"messages": [("user", consulta.pregunta)], "llamadas_llm": 0}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND / "index.html", headers={
        "Content-Security-Policy": "default-src 'self'; img-src data:; frame-ancestors 'none'",
    })


@app.get("/health")
def health():
    """Verifica configuración local sin consultar proveedores."""
    keys = ["JEV_API_KEY", "OPENAI_API_KEY", "WEATHER_API_KEY"]
    return {"configurado": all(os.getenv(k, "").strip() for k in keys)}


@app.post("/chat")
def chat(consulta: Consulta) -> Resultado:
    """Procesa una pregunta independiente con el agente LangGraph."""
    try:
        state = graph.invoke(entrada(consulta), config={"recursion_limit": 10})
    except ConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    except GraphRecursionError as exc:
        raise HTTPException(502, LIMITE_PASOS) from exc
    except Exception as exc:
        # El detalle podría incluir datos sensibles: solo se registra el tipo.
        logger.error("Error inesperado en /chat: %s", type(exc).__name__)
        raise HTTPException(500, ERROR_INESPERADO) from None
    return Resultado(
        respuesta=state["messages"][-1].text,
        tema=state["tema"],
        permitido=state["tema"] != "otro",
        llamadas_llm=state["llamadas_llm"],
    )


def describir(update: dict) -> list[dict]:
    """Resume lo que hizo un nodo. Solo pasan estos campos al navegador, nunca el estado crudo."""
    detalles = []
    if "tema" in update:
        detalles.append({"texto": f"Clasifica la consulta como: {update['tema']}"})
    for msg in update.get("messages", []):
        if isinstance(msg, ToolMessage):
            detalles.append({"texto": f"{msg.name} devuelve:", "codigo": msg.text})
        elif isinstance(msg, AIMessage) and msg.tool_calls:
            for call in msg.tool_calls:
                args = ", ".join(
                    f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in call["args"].items()
                )
                detalles.append({"texto": "Pide ejecutar:", "codigo": f"{call['name']}({args})"})
        elif isinstance(msg, AIMessage):
            detalles.append({"texto": "Redacta la respuesta final" if "llamadas_llm" in update
                             else "Rechaza la consulta sin llamar al modelo"})
    return detalles


def recorrer(consulta: Consulta):
    """Ejecuta el grafo y genera un evento por cada nodo que empieza o termina."""
    comienzo = inicio_nodo = time.perf_counter()
    ms = lambda desde: round((time.perf_counter() - desde) * 1000)
    state = {}
    try:
        for modo, dato in graph.stream(
            entrada(consulta), config={"recursion_limit": 10}, stream_mode=["tasks", "values"]
        ):
            if modo == "values":
                state = dato
            elif "input" in dato:
                inicio_nodo = time.perf_counter()
                yield {"tipo": "inicio", "nodo": dato["name"]}
            elif not dato["error"]:  # los errores llegan como excepción, con mensaje seguro
                yield {"tipo": "paso", "nodo": dato["name"], "ms": ms(inicio_nodo),
                       "detalles": describir(dato["result"])}
        yield {"tipo": "fin", "respuesta": state["messages"][-1].text, "tema": state["tema"],
               "llamadas_llm": state["llamadas_llm"], "ms": ms(comienzo)}
    except (ConfigurationError, ProviderError) as exc:
        yield {"tipo": "error", "mensaje": str(exc)}
    except GraphRecursionError:
        yield {"tipo": "error", "mensaje": LIMITE_PASOS}
    except Exception as exc:
        # El detalle podría incluir datos sensibles: solo se registra el tipo.
        logger.error("Error inesperado en /chat/stream: %s", type(exc).__name__)
        yield {"tipo": "error", "mensaje": ERROR_INESPERADO}


@app.post("/chat/stream")
def chat_stream(consulta: Consulta) -> StreamingResponse:
    """Como /chat, pero informa el recorrido del grafo en vivo (un JSON por línea)."""
    return StreamingResponse(
        (json.dumps(e, ensure_ascii=False) + "\n" for e in recorrer(consulta)),
        media_type="application/x-ndjson",
    )


# Va al final: solo atiende lo que no coincide con las rutas anteriores.
app.mount("/", StaticFiles(directory=FRONTEND), name="frontend")
