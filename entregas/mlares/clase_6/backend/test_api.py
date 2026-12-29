import json
import logging
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from langchain.messages import AIMessage

from .main import app


class TestAPI(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, base_url="http://localhost")
        self.enterContext(patch.dict(os.environ, JEV_API_KEY="test", WEATHER_API_KEY="secret"))
        self.jev = self.enterContext(patch("backend.providers.httpx.post"))
        self.model = self.enterContext(patch("backend.agent.model"))

    def ask(self, tema, pregunta):
        self.jev.return_value.json.return_value = {"answers": {"tema": {"choice": tema}}}
        return self.client.post("/chat", json={"pregunta": pregunta})

    def test_validation(self):
        for value in ("  ", "x" * 1501):
            self.assertEqual(self.ask("otro", value).status_code, 422)
        self.jev.assert_not_called()

    def test_rejection(self):
        result = self.ask("otro", "Contame un cuento").json()
        self.assertFalse(result["permitido"])
        self.assertEqual(result["llamadas_llm"], 0)
        self.model.assert_not_called()

    def test_fail_closed(self):
        self.assertEqual(self.ask("desconocido", "hola").status_code, 502)
        self.jev.side_effect = httpx.ReadTimeout("secret")
        response = self.ask("clima", "¿Llueve?")
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("secret", response.text)
        os.environ["JEV_API_KEY"] = ""
        self.assertEqual(self.ask("otro", "hola").status_code, 503)
        self.model.assert_not_called()

    def stream(self, tema):
        self.jev.return_value.json.return_value = {"answers": {"tema": {"choice": tema}}}
        response = self.client.post("/chat/stream", json={"pregunta": "consulta"})
        return [json.loads(line) for line in response.text.splitlines()]

    def test_frontend(self):
        self.assertIn("default-src 'self'", self.client.get("/").headers["content-security-policy"])
        for path in ("/app.js", "/style.css"):
            self.assertEqual(self.client.get(path).status_code, 200)

    def test_stream(self):
        self.model.return_value.invoke.side_effect = [
            AIMessage(content="", tool_calls=[dict(name="calc", args={"expression": "7*8"}, id="t")]),
            AIMessage(content="Resultado"),
        ]
        eventos = self.stream("matematica")
        self.assertEqual([e["nodo"] for e in eventos if e["tipo"] == "paso"],
                         ["guardrail", "llm_call", "tool_node", "llm_call"])
        self.assertEqual(eventos[3]["detalles"][0]["codigo"], 'calc(expression="7*8")')
        self.assertEqual(eventos[5]["detalles"][0]["codigo"], "56")
        self.assertEqual((eventos[-1]["tipo"], eventos[-1]["respuesta"]), ("fin", "Resultado"))

    def test_stream_rejection(self):
        eventos = self.stream("otro")
        self.assertEqual([e["tipo"] for e in eventos], ["inicio", "paso", "fin"])
        self.model.assert_not_called()

    def test_stream_errors_hide_secrets(self):
        for error in (httpx.ReadTimeout("secret"), RuntimeError("secret")):
            self.jev.side_effect = error
            eventos = self.stream("clima")
            self.assertEqual([e["tipo"] for e in eventos], ["inicio", "error"])
            self.assertNotIn("secret", json.dumps(eventos))

    def test_unexpected_error_hides_secrets(self):
        self.jev.side_effect = RuntimeError("secret")
        with self.assertLogs("uvicorn.error", "ERROR") as logs:
            response = self.ask("clima", "¿Llueve?")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("secret", response.text + "".join(logs.output))
        self.assertIsNone(logs.records[0].exc_info)

    def test_httpx_does_not_log_urls(self):
        self.assertFalse(logging.getLogger("httpx").isEnabledFor(logging.INFO))

    def check_tool(self, tema, name, args, expected):
        invoke = self.model.return_value.invoke
        invoke.side_effect = [
            AIMessage(content="", tool_calls=[dict(name=name, args=args, id="t")]),
            AIMessage(content="Resultado"),
        ]
        result = self.ask(tema, "consulta").json()
        self.assertEqual(result["llamadas_llm"], 2)
        self.assertIn(expected, invoke.call_args.args[0][-1].content)
        self.assertTrue(result["permitido"])

    def test_math(self):
        self.check_tool("matematica", "calc", {"expression": "7*8"}, "56")

    @patch("backend.providers.httpx.get")
    def test_weather(self, get):
        get.return_value = httpx.Response(200, json={
            "location": {"name": "Córdoba", "country": "Argentina"},
            "current": {"temp_c": 23, "humidity": 50, "wind_kph": 10,
                        "condition": {"text": "Soleado"}},
        })
        self.check_tool("clima", "get_weather", {"location": "Córdoba"}, "23 °C")
