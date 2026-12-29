import os
import re

import httpx
import numexpr
from langchain.tools import tool


class ProviderError(Exception):
    pass


class ConfigurationError(Exception):
    pass


def clasificar_con_jev(texto: str) -> str:
    """Clasifica la intención de la consulta con Jev Choice."""
    key = os.getenv("JEV_API_KEY", "").strip()
    if not key:
        raise ConfigurationError("Falta JEV_API_KEY. Revisá la configuración de Doppler.")

    criterios = {
        "clima": "Consulta meteorológica, incluso si pide convertir la temperatura.",
        "matematica": "Pedido de realizar una operación matemática o evaluar una expresión.",
        "otro": "Cualquier otra intención, incluso si menciona el clima o números de paso.",
    }
    try:
        respuesta = httpx.post(
            "https://api.typesafe.ai/v1/systemone",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "jev-latest",
                "state": texto,
                "questions": {
                    "tema": {
                        "type": "choice",
                        "instructions": "¿Cuál es la intención principal del usuario?",
                        "criteria": criterios,
                    }
                },
            },
            timeout=10,
        )
        respuesta.raise_for_status()
        tema = respuesta.json()["answers"]["tema"]["choice"]
        if tema not in criterios:
            raise ValueError("Categoría desconocida")
        return tema
    except httpx.HTTPStatusError as error:
        raise ProviderError(f"Jev rechazó la consulta (HTTP {error.response.status_code}).") from error
    except (httpx.RequestError, ValueError, KeyError, TypeError) as error:
        raise ProviderError("No pude clasificar la consulta con Jev. Probá de nuevo.") from error


@tool
def get_weather(location: str) -> str:
    """Devuelve el clima actual de la ciudad indicada.

    Args:
        location: nombre de la ciudad (ej: "Córdoba, Argentina", "Buenos Aires")
    """
    key = os.getenv("WEATHER_API_KEY", "").strip()
    if not key:
        raise ConfigurationError("Falta WEATHER_API_KEY en Doppler.")
    if not location.strip():
        return "Indicá la ciudad para consultar el clima."

    try:
        response = httpx.get(
            "https://api.weatherapi.com/v1/current.json",
            params={"key": key, "q": location.strip(), "lang": "es"},
            timeout=10,
        )
        data = response.json()
        if not response.is_success:
            code = data.get("error", {}).get("code")
            if code == 1006:
                return "No encontré la ciudad. Probá indicando también el país."
            if response.status_code in (401, 403):
                raise ProviderError("WeatherAPI rechazó la consulta. Revisá la clave y la cuota.") from None
            raise ProviderError("WeatherAPI no pudo procesar la consulta.") from None

        place = data["location"]
        current = data["current"]
        return (
            f"En {place['name']}, {place['country']}, hay {current['temp_c']} °C. "
            f"{current['condition']['text']}. Humedad: {current['humidity']} %. "
            f"Viento: {current['wind_kph']} km/h."
        )
    except httpx.RequestError:
        # La URL de la solicitud contiene la clave. No mostrar la excepción.
        raise ProviderError("No pude conectarme a WeatherAPI. Probá de nuevo más tarde.") from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ProviderError("WeatherAPI devolvió una respuesta inesperada.") from None


@tool
def calc(expression: str) -> str:
    """Calcula expresiones aritméticas con números, paréntesis y operadores."""
    if not re.fullmatch(r"[0-9.+*/%() -]{1,200}", expression):
        return "Usá solo números y operadores aritméticos."
    try:
        return str(numexpr.evaluate(expression, local_dict={}, global_dict={}).item())
    except (ArithmeticError, SyntaxError, ValueError, TypeError, NotImplementedError):
        return "Expresión aritmética inválida."
