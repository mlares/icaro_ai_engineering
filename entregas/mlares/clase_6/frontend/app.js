"use strict";

const $ = (id) => document.getElementById(id);
const form = $("form"), pregunta = $("pregunta"), enviar = $("enviar");
const recorrido = $("recorrido"), respuesta = $("respuesta"), resumen = $("resumen");

// Todo el texto entra por textContent: nada de lo que devuelve el modelo se interpreta como HTML.
function el(tag, texto = "", clase = "") {
  const nodo = document.createElement(tag);
  nodo.textContent = texto;
  if (clase) nodo.className = clase;
  return nodo;
}

const segundos = (ms) => `${(ms / 1000).toLocaleString("es-AR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} s`;

// ---------- Columna izquierda: recorrido ----------
let anterior = null;

function limpiarRecorrido() {
  anterior = null;
  recorrido.replaceChildren();
  for (const n of $("mapa").querySelectorAll(".visitado, .activo, .recorrida")) {
    n.classList.remove("visitado", "activo", "recorrida");
  }
}

// Marca en el mapa el nodo y la arista por la que se llegó.
function marcarEnMapa(nombre, activo) {
  const mapa = $("mapa");
  mapa.querySelector(".activo")?.classList.remove("activo");
  mapa.querySelector(`[data-arista="${anterior}-${nombre}"]`)?.classList.add("recorrida");
  mapa.querySelector(`[data-nodo="${nombre}"]`)?.classList.add("visitado", ...(activo ? ["activo"] : []));
  anterior = nombre;
}

function agregarPaso(nombre) {
  marcarEnMapa(nombre, true);
  const li = el("li", "", `en-curso n-${nombre}`);
  li.append(el("span", recorrido.children.length + 1, "numero"));
  const cabecera = el("div", "", "cabecera");
  cabecera.append(el("span", nombre, "nodo"), el("span", "", "tiempo"));
  li.append(cabecera);
  recorrido.append(li);
  return li;
}

function completarPaso(li, evento) {
  li.classList.remove("en-curso");
  li.querySelector(".tiempo").textContent = segundos(evento.ms);
  for (const { texto, codigo } of evento.detalles) {
    const detalle = el("div", texto, "detalle");
    if (codigo) detalle.append(el("code", codigo));
    li.append(detalle);
  }
}

// ---------- Columna derecha: respuesta ----------
// Markdown mínimo: títulos, listas, **negrita** y `código`.
function enLinea(destino, texto) {
  for (const parte of texto.split(/(\*\*[^*]+\*\*|`[^`]+`)/)) {
    if (/^\*\*[^*]+\*\*$/.test(parte)) destino.append(el("strong", parte.slice(2, -2)));
    else if (/^`[^`]+`$/.test(parte)) destino.append(el("code", parte.slice(1, -1)));
    else destino.append(parte);
  }
  return destino;
}

// El modelo a veces escribe las cuentas en LaTeX: las pasamos a texto común.
const SIMBOLOS = { times: "×", cdot: "·", div: "÷", approx: "≈", leq: "≤", geq: "≥", neq: "≠", pm: "±", circ: "°", quad: " " };

function sinLatex(texto) {
  return texto.replace(/\\\(([\s\S]+?)\\\)|\\\[([\s\S]+?)\\\]|\$\$([\s\S]+?)\$\$/g, (_, a, b, c) =>
    (a ?? b ?? c)
      .replace(/\{,\}/g, ",")
      .replace(/\\(?:text|mathrm|mathbf|boxed)\{([^{}]*)\}/g, "$1")
      .replace(/\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}/g, (_, n, d) => [n, d].map((x) => (/[\s+\-×]/.test(x.trim()) ? `(${x})` : x)).join(" / "))
      .replace(/\^\{?\\circ\}?/g, "°")
      .replace(/\\([a-z]+)/g, (todo, nombre) => SIMBOLOS[nombre] ?? todo)
      .replace(/\\(?:left|right)/g, "")
      .replace(/\\([,;! %])/g, (_, x) => (x === "%" ? "%" : " "))
      .trim());
}

function mostrarRespuesta(texto) {
  texto = sinLatex(texto);
  respuesta.replaceChildren();
  let bloque = null;
  for (const linea of texto.split("\n")) {
    const titulo = linea.match(/^#{1,6}\s+(.*)/);
    const item = linea.match(/^\s*(?:[-*]|(\d+)[.)])\s+(.*)/);
    if (!linea.trim()) {
      if (bloque?.tagName === "P") bloque = null;
    } else if (titulo) {
      respuesta.append(enLinea(el("h3"), titulo[1]));
      bloque = null;
    } else if (item) {
      const tag = item[1] ? "OL" : "UL";
      if (bloque?.tagName !== tag) {
        bloque = el(tag);
        if (item[1]) bloque.start = Number(item[1]);
        respuesta.append(bloque);
      }
      bloque.append(enLinea(el("li"), item[2]));
    } else if (bloque?.tagName === "P") {
      enLinea(bloque, "\n" + linea);
    } else {
      bloque = enLinea(el("p"), linea);
      respuesta.append(bloque);
    }
  }
}

function mostrarResumen(datos) {
  resumen.replaceChildren();
  for (const [nombre, valor] of datos) {
    const grupo = el("div");
    grupo.append(el("dt", nombre), el("dd", valor));
    resumen.append(grupo);
  }
  resumen.hidden = false;
}

function mostrarError(mensaje) {
  $("mapa").querySelector(".activo")?.classList.remove("activo");
  recorrido.querySelector(".en-curso")?.classList.replace("en-curso", "fallo");
  respuesta.replaceChildren(el("p", mensaje, "error"));
}

// ---------- Comunicación con el backend ----------
async function* leerEventos(cuerpo) {
  const lector = cuerpo.pipeThrough(new TextDecoderStream()).getReader();
  let pendiente = "";
  for (;;) {
    const { value, done } = await lector.read();
    if (done) return;
    const lineas = (pendiente + value).split("\n");
    pendiente = lineas.pop();
    for (const linea of lineas) if (linea) yield JSON.parse(linea);
  }
}

async function consultar(texto) {
  const r = await fetch("chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pregunta: texto }),
  });
  if (!r.ok) {
    mostrarError(r.status === 422
      ? "La consulta debe tener entre 1 y 1500 caracteres."
      : `El servidor respondió con un error (HTTP ${r.status}).`);
    return;
  }

  marcarEnMapa("START");
  let actual = null, terminado = false;
  for await (const evento of leerEventos(r.body)) {
    if (evento.tipo === "inicio") {
      actual = agregarPaso(evento.nodo);
    } else if (evento.tipo === "paso") {
      completarPaso(actual, evento);
    } else if (evento.tipo === "fin") {
      terminado = true;
      marcarEnMapa("END");
      mostrarRespuesta(evento.respuesta);
      mostrarResumen([
        ["Tema", { clima: "Clima", matematica: "Matemática", otro: "Otro" }[evento.tema]],
        ["Llamadas a OpenAI", evento.llamadas_llm],
        ["Tiempo total", segundos(evento.ms)],
      ]);
    } else if (evento.tipo === "error") {
      terminado = true;
      mostrarError(evento.mensaje);
    }
  }
  if (!terminado) mostrarError("La conexión se cortó antes de terminar.");
}

const ejemplos = [...$("ejemplos").children];

function ocupado(si) {
  for (const boton of [enviar, ...ejemplos]) boton.disabled = si;
  enviar.textContent = si ? "Consultando…" : "Enviar";
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const texto = pregunta.value.trim();
  if (!texto || enviar.disabled) return;

  ocupado(true);
  $("recorrido-vacio").hidden = true;
  limpiarRecorrido();
  resumen.hidden = true;
  $("consulta").textContent = `“${texto}”`;
  respuesta.replaceChildren(el("p", "Esperando la respuesta…", "vacio"));
  try {
    await consultar(texto);
  } catch {
    mostrarError("No pude comunicarme con el backend. Revisá que esté corriendo.");
  } finally {
    ocupado(false);
  }
});

pregunta.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    form.requestSubmit();
  }
});

for (const boton of ejemplos) {
  boton.addEventListener("click", () => {
    pregunta.value = boton.textContent;
    form.requestSubmit();
  });
}

// Abierta como archivo, la página no tiene backend al que consultar: mejor avisar que fallar en silencio.
if (location.protocol === "file:") {
  const enlace = el("a", "http://127.0.0.1:8000/");
  enlace.href = enlace.textContent;
  $("aviso").append("Abriste el archivo directamente y así no puede consultar al agente. Iniciá el backend y entrá a ", enlace);
  $("aviso").hidden = false;
  pregunta.disabled = true;
  for (const boton of [enviar, ...ejemplos]) boton.disabled = true;
}
