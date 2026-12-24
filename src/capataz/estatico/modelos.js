// El panel «Modelos»: añadir, probar, quitar y elegir capataz. Escribe el mismo fichero de modelos que se puede
// editar a mano. La clave solo viaja de aquí a la oficina, que la guarda en el llavero; nunca vuelve a la página.
"use strict";

let panel = { modelos: [], proveedores: [], capataz: "", modo: "demo", claves: {}, fichero: "" };
let editando = null;                 // la entrada que se está cambiando, o null si se añade una nueva
const resultados = new Map();        // nombre -> { ok, texto } de la última prueba

async function pedir(ruta, cuerpo, metodo = "POST") {
  const opciones = { method: metodo };
  if (cuerpo) { opciones.headers = { "Content-Type": "application/json" }; opciones.body = JSON.stringify(cuerpo); }
  let r;
  try { r = await fetch(ruta, opciones); } catch { throw new Error("No se ha podido hablar con la oficina."); }
  const datos = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(datos.error || (r.status === 422 ? "Hay un campo que no vale." : `La oficina contestó ${r.status}.`));
  return datos;
}

function errorDelPanel(texto) {
  $("m-error").textContent = texto || "";
  $("m-error").hidden = !texto;
}

function ponerPanel(datos) {
  panel = datos;
  $("demo").hidden = datos.modo !== "demo";      // lo de arriba de la página también cambia
  capatazModelo = datos.capataz || "demo";
  $("reparto").hidden = !datos.reparto || !datos.modelos.length;
  for (const r of document.getElementsByName("reparto")) r.checked = r.value === datos.reparto;
  pintarProveedores();
  pintarLista();
  pintarClave();
}

function proveedor() {
  return panel.proveedores.find((p) => p.id === $("m-proveedor").value) || panel.proveedores[0];
}

function proveedorDe(entrada) {
  if (entrada.tipo === "claude") return "claude";
  const igual = panel.proveedores.find((p) => p.url && p.url === entrada.url);
  return igual ? igual.id : "otro";
}

// Los proveedores, para que se vea que caben varios a la vez: si tienen clave, qué modelos hay de cada uno y añadir otro.
function pintarProveedores() {
  $("lista-proveedores").replaceChildren(...panel.proveedores.map((p) => {
    const suyos = panel.modelos.filter((m) => proveedorDe(m) === p.id);
    const conClave = Boolean(p.clave_env && panel.claves[variableDelProveedor(p)]);
    const li = document.createElement("li");
    const datos = document.createElement("div");
    const quien = document.createElement("span");
    quien.className = "quien";
    quien.textContent = p.nombre;
    if (p.clave_env) quien.append(marca(conClave ? "clave puesta" : "sin clave", conClave ? "jefe" : ""));
    datos.append(quien, linea(suyos.length ? `En la oficina: ${suyos.map((m) => m.nombre).join(", ")}` : "Ningún modelo todavía"));
    li.append(datos, boton(p.clave_env && !conClave ? "Poner clave y modelo" : "Añadir modelo", () => {
      vaciar(p.id);
      $("form-modelo").scrollIntoView({ block: "start" });
      $(p.clave_env && !conClave ? "m-clave" : p.url || p.tipo === "claude" ? "m-modelo" : "m-url").focus();
    }));
    return li;
  }));
}

// La variable de la clave de un proveedor: la suya o, si está vacía, la que ya usa alguno de sus modelos.
function variableDelProveedor(p) {
  if (panel.claves[p.clave_env]) return p.clave_env;
  const otro = panel.modelos.find((m) => proveedorDe(m) === p.id && panel.claves[m.clave_env]);
  return otro ? otro.clave_env : p.clave_env;
}

// En qué variable va la clave: la de la entrada que se edita, la del proveedor o una con el nombre del modelo.
function variableDeClave() {
  if (editando && editando.clave_env) return editando.clave_env;
  const p = proveedor();
  if (p.clave_env) return variableDelProveedor(p);
  const nombre = $("m-nombre").value.trim().toUpperCase().replace(/[^A-Z0-9]/g, "_");
  return $("m-clave").value && nombre ? `CAPATAZ_CLAVE_${nombre}` : "";
}

function pintarClave() {
  const p = proveedor();
  if (!p) return;
  const variable = variableDeClave();
  const guardada = variable && panel.claves[variable];
  $("m-clave").placeholder = guardada ? "Ya hay una guardada. Déjalo vacío para usarla" :
    (p.id === "local" ? "No hace falta" : "Pégala aquí. Va al llavero del sistema");
  $("m-clave-estado").textContent = guardada ? `Clave guardada en el llavero (${variable}).` :
    (variable ? `Se guardará en el llavero como ${variable}.` : "");
}

function pintarProveedor() {
  const p = proveedor();
  $("m-nota").textContent = p.nota || "";
  $("fila-url").hidden = p.tipo === "claude";
  $("m-url").required = p.tipo !== "claude";
  if (p.url || p.tipo === "claude") $("m-url").value = p.url;
  $("m-modelos-lista").replaceChildren();
  $("m-modelo").placeholder = "Identificador del modelo en ese proveedor";
  pintarClave();
}

function pintarLista() {
  const lista = $("lista-modelos");
  lista.replaceChildren();
  $("modelos-aviso").textContent = panel.modelos.length
    ? `Fichero: ${panel.fichero}`
    : "Todavía no hay ningún modelo. La oficina funciona en modo demostración hasta que añadas uno.";
  for (const m of panel.modelos) {
    const li = document.createElement("li");
    const datos = document.createElement("div");
    const quien = document.createElement("div");
    quien.className = "quien";
    quien.textContent = m.nombre;
    if (m.nombre === panel.capataz) quien.append(marca("capataz", "jefe"));
    if (m.problema) quien.append(marca("fuera de la oficina", ""));
    const precio = m.precio_entrada || m.precio_salida
      ? `${m.precio_entrada} $ entrada y ${m.precio_salida} $ salida por millón` : "sin precio, su gasto no se suma";
    const suyo = panel.proveedores.find((p) => p.id === proveedorDe(m));
    datos.append(quien, linea(`${m.modelo} · ${suyo && suyo.id !== "otro" ? suyo.nombre : m.url}`),
                 linea(`${m.para || "uso general"} · ${precio}`));
    if (panel.reparto === "manual" && !m.problema) datos.append(casillaEquipo(m));
    const acciones = document.createElement("div");
    acciones.className = "acciones";
    acciones.append(boton("Probar", () => probar(m.nombre)));
    if (m.nombre !== panel.capataz && !m.problema) acciones.append(boton("Hacer capataz", () => hacerCapataz(m.nombre)));
    acciones.append(boton("Cambiar", () => editar(m)), botonQuitar(m.nombre));
    li.append(datos, acciones);
    const r = resultados.get(m.nombre) || (m.problema ? { ok: false, texto: m.problema } : null);
    if (r) {
      const p = document.createElement("p");
      p.className = `resultado ${r.ok === true ? "bien" : r.ok === false ? "mal" : "dato"}`;
      p.textContent = r.texto;
      li.append(p);
    }
    lista.append(li);
  }
}

function casillaEquipo(m) {          // reparto manual: si el capataz puede darle tareas
  const rotulo = document.createElement("label");
  rotulo.className = "en-equipo";
  const casilla = document.createElement("input");
  casilla.type = "checkbox"; casilla.checked = m.agente;
  casilla.addEventListener("change", async () => {
    const hecho = await accion(() => pedir(`api/modelos/${encodeURIComponent(m.nombre)}/agente`, { agente: casilla.checked }));
    if (!hecho) casilla.checked = m.agente;
  });
  rotulo.append(casilla, "Trabaja en el equipo");
  return rotulo;
}

function marca(texto, clase) {
  const s = document.createElement("span");
  s.className = `marca ${clase}`;
  s.textContent = texto;
  return s;
}

function linea(texto) {
  const d = document.createElement("div");
  d.className = "dato";
  d.textContent = texto;
  return d;
}

function boton(texto, alPulsar) {
  const b = document.createElement("button");
  b.type = "button"; b.className = "secundario"; b.textContent = texto;
  b.addEventListener("click", alPulsar);
  return b;
}

function botonQuitar(nombre) {      // pide confirmación en el propio botón, sin ventanas del navegador
  const b = boton("Quitar", async () => {
    if (b.dataset.seguro !== "si") {
      b.dataset.seguro = "si"; b.textContent = "¿Quitar? Pulsa otra vez";
      setTimeout(() => { b.dataset.seguro = ""; b.textContent = "Quitar"; }, 4000);
      return;
    }
    await accion(() => pedir(`api/modelos/${encodeURIComponent(nombre)}`, null, "DELETE"));
    resultados.delete(nombre);
    pintarLista();
  });
  return b;
}

async function accion(hacer) {
  errorDelPanel("");
  try { ponerPanel(await hacer()); return true; } catch (e) { errorDelPanel(e.message); return false; }
}

async function probar(nombre) {
  resultados.set(nombre, { ok: null, texto: "Probando…" });
  pintarLista();
  try {
    const r = await pedir(`api/modelos/${encodeURIComponent(nombre)}/probar`);
    resultados.set(nombre, r.ok
      ? { ok: true, texto: `Funciona. Contestó «${r.texto}» (${r.tokens} tokens${dinero(r.coste)}).` }
      : { ok: false, texto: `No funciona. ${r.motivo}` });
  } catch (e) {
    resultados.set(nombre, { ok: false, texto: e.message });
  }
  pintarLista();
}

function dinero(coste) {
  if (!coste) return "";
  return coste < 0.01 ? ", menos de un céntimo" : `, ${coste.toFixed(2).replace(".", ",")} $`;
}

function hacerCapataz(nombre) {
  return accion(() => pedir(`api/modelos/${encodeURIComponent(nombre)}/capataz`));
}

function vaciar(id) {                // deja el formulario limpio para añadir, con ese proveedor si se dice
  editando = null;
  $("form-modelo").reset();
  if (id) $("m-proveedor").value = id;
  $("form-titulo").textContent = "Añadir un modelo";
  errorDelPanel("");
  pintarProveedor();
}

function editar(m) {
  vaciar();
  editando = m;
  $("form-titulo").textContent = `Cambiar «${m.nombre}»`;
  $("m-proveedor").value = proveedorDe(m);
  pintarProveedor();
  $("m-url").value = m.url;
  $("m-modelo").value = m.modelo;
  $("m-nombre").value = m.nombre;
  $("m-para").value = m.para;
  $("m-precio-entrada").value = m.precio_entrada || "";
  $("m-precio-salida").value = m.precio_salida || "";
  $("m-capataz").checked = m.nombre === panel.capataz;
  pintarClave();
  $("m-modelo").focus();
}

// Otro proveedor es otro modelo: se limpia todo, también la clave, que es de quien es. Si se quedara el nombre del
// anterior, al guardar se sustituiría ese modelo en vez de añadir uno.
$("m-proveedor").addEventListener("change", () => vaciar($("m-proveedor").value));
for (const r of document.getElementsByName("reparto")) {
  r.addEventListener("change", async () => {
    if (!await accion(() => pedir("api/reparto", { reparto: r.value }))) {
      for (const otro of document.getElementsByName("reparto")) otro.checked = otro.value === panel.reparto;
    }
  });
}
$("m-clave").addEventListener("input", pintarClave);
$("m-nombre").addEventListener("input", pintarClave);
$("m-vaciar").addEventListener("click", () => vaciar());

// Al elegir un modelo: precio conocido y un nombre para la oficina, si no los ha puesto ya la persona.
$("m-modelo").addEventListener("change", () => {
  const id = $("m-modelo").value.trim();
  const precio = (proveedor().precios || {})[id];
  if (precio) { $("m-precio-entrada").value = precio[0]; $("m-precio-salida").value = precio[1]; }
  if (id && !$("m-nombre").value && !editando) {
    $("m-nombre").value = id.split("/").pop().replace(/^claude-/, "").replace(/[^A-Za-z0-9_.-]/g, "-").slice(0, 31);
    pintarClave();
  }
});

$("m-listar").addEventListener("click", async () => {
  const p = proveedor();
  errorDelPanel("");
  $("m-listar").disabled = true;
  try {
    const r = await pedir("api/modelos/disponibles", {
      tipo: p.tipo, url: $("m-url").value.trim(), clave_env: variableDeClave(), clave: $("m-clave").value,
    });
    $("m-modelos-lista").replaceChildren(...r.modelos.map((id) => Object.assign(document.createElement("option"), { value: id })));
    $("m-modelo").placeholder = r.modelos.length ? `${r.modelos.length} modelos. Escribe o elige` : "Ese proveedor no ha dado ninguno";
    $("m-modelo").focus();
  } catch (e) {
    errorDelPanel(`${e.message} Puedes escribir el identificador a mano.`);
  }
  $("m-listar").disabled = false;
});

$("form-modelo").addEventListener("submit", async (e) => {
  e.preventDefault();
  const p = proveedor();
  const nombre = $("m-nombre").value.trim();
  if (nombre !== (editando && editando.nombre) && panel.modelos.some((m) => m.nombre === nombre)) {
    errorDelPanel(`Ya hay un modelo que se llama «${nombre}». Pon otro nombre a este o, para cambiar aquel, pulsa su botón «Cambiar».`);
    $("m-nombre").focus();
    return;
  }
  const ficha = {
    nombre, tipo: p.tipo, url: p.tipo === "claude" ? "" : $("m-url").value.trim(), modelo: $("m-modelo").value.trim(),
    clave_env: variableDeClave(), para: $("m-para").value.trim(),
    precio_entrada: Number($("m-precio-entrada").value) || 0, precio_salida: Number($("m-precio-salida").value) || 0,
    capataz: $("m-capataz").checked, clave: $("m-clave").value,
    agente: editando ? editando.agente !== false : true,
    max_tokens: editando ? editando.max_tokens || 0 : 0, esfuerzo: editando ? editando.esfuerzo || "" : "",
  };
  const anterior = editando && editando.nombre !== nombre ? editando.nombre : null;
  $("m-guardar").disabled = true;
  const guardado = await accion(() => pedir("api/modelos", ficha));
  if (guardado && anterior) await accion(() => pedir(`api/modelos/${encodeURIComponent(anterior)}`, null, "DELETE"));
  $("m-guardar").disabled = false;
  if (!guardado) return;
  vaciar(p.id);                      // el siguiente suele ser del mismo proveedor, y su clave ya está
  probar(nombre);
});

$("abrir-modelos").addEventListener("click", async () => {
  $("panel-modelos").showModal();
  try {
    const datos = await pedir("api/modelos", null, "GET");
    const selector = $("m-proveedor");
    if (!selector.options.length) {
      for (const p of datos.proveedores) selector.append(Object.assign(document.createElement("option"), { value: p.id, textContent: p.nombre }));
    }
    ponerPanel(datos);
    if (!editando) pintarProveedor();
  } catch (e) {
    errorDelPanel(e.message);
  }
});
$("cerrar-modelos").addEventListener("click", () => $("panel-modelos").close());
