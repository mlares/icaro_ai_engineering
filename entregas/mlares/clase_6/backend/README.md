# Agente local de clima y matemática

Ejecutá los comandos desde `clase_6`. El backend funciona sin Jupyter. Usa el grafo manual de `6b_plus.ipynb` y mantiene su propia implementación en Python.

## Instalación y arranque

Usá Python 3.14, uv y Doppler. Configurá `JEV_API_KEY`, `OPENAI_API_KEY` y `WEATHER_API_KEY` en Doppler. El modelo se puede cambiar con `OPENAI_MODEL` y por defecto es `gpt-6-luna`, como en el notebook.

```bash
uv venv backend/.venv --python 3.14
uv pip install --python backend/.venv/bin/python -r backend/requirements.txt
```

Para iniciar el servicio después de instalar las dependencias, ejecutá

```bash
doppler run -- backend/.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Abrí [la página](http://127.0.0.1:8000/) para hacer consultas: una columna muestra el recorrido del grafo en vivo y la otra, la respuesta. FastAPI sirve los archivos de `frontend/`, así que no hace falta otro servidor. No abras `index.html` como archivo: sin el backend no puede consultar al agente. Si cambiás el código de Python, reiniciá el servidor. Las claves quedan en el proceso del backend y el navegador nunca las recibe.

Para probar la API, abrí [Swagger UI](http://127.0.0.1:8000/docs). Detené el servidor con Ctrl+C. El servicio es local, sin autenticación ni CORS habilitado. No lo expongas a Internet.

## Consultas

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/chat -H 'Content-Type: application/json' \
  -d '{"pregunta":"¿Cuánto es 7 por 8?"}'
```

`GET /health` indica con `configurado` si están presentes las tres claves. No comprueba saldo ni conectividad.

`POST /chat` acepta una pregunta de 1 a 1500 caracteres. Ejemplo de respuesta

```json
{"respuesta":"7 × 8 = 56.","tema":"matematica","permitido":true,"llamadas_llm":2}
```

Cada petición tiene su propio historial temporal. Jev recibe la pregunta y clasifica el tema. Las consultas de `clima` o `matematica` pasan a OpenAI, que puede ejecutar la calculadora local o enviar la ubicación a WeatherAPI. El contador incluye solo las llamadas a OpenAI. Las consultas de tipo `otro` devuelven HTTP 200 con `permitido` en falso. Las llamadas externas pueden generar costos.

`POST /chat/stream` recibe lo mismo y devuelve un JSON por línea (NDJSON) a medida que avanza el grafo. Los eventos son `inicio` y `paso` por cada nodo, y al final `fin` o `error`. Como la respuesta ya empezó, los errores de proveedores llegan como evento `error` con HTTP 200.

En los demás casos, la API devuelve 422 para entradas inválidas, 503 si falta una clave necesaria y 502 si falla un proveedor o se supera el límite del grafo. Si falla Jev, la pregunta no pasa a OpenAI.

## Pruebas sin consumo de API

```bash
backend/.venv/bin/python -m unittest backend.test_api -v
```
