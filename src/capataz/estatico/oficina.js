// La oficina. Escucha los eventos del servidor y con ellos mueve los muñecos y escribe el chat.
// No decide nada: todo lo que se ve sale de un evento.
"use strict";

const ANCHO = 960, ALTO = 600;
const PUERTA = { x: 70, y: 565 };
const MESA_CAPATAZ = { x: 480, y: 150 };
const MESAS = [
  { x: 200, y: 350 }, { x: 480, y: 350 }, { x: 760, y: 350 },
  { x: 200, y: 500 }, { x: 480, y: 500 }, { x: 760, y: 500 },
];
const VELOCIDAD = 190;            // píxeles por segundo
const PAUSA_EN_PARADA = 0.7;      // segundos que se queda delante del capataz al entregar
const TEXTO_ESTADO = {
  pensando: "pensando", preguntando: "te pregunta", esperando: "esperando", trabajando: "trabajando",
  entregando: "entrega", terminado: "hecho", error: "error",
};
const NOMBRE_FASE = {
  libre: "libre", afinando: "afinando el encargo", preguntando: "esperando tu respuesta",
  planificando: "repartiendo", trabajando: "equipo trabajando", revisando: "revisando entregas",
};

const lienzo = document.getElementById("oficina");
const ctx = lienzo.getContext("2d");
const $ = (id) => document.getElementById(id);

const capataz = nuevoMuneco("capataz", "Capataz", "", 0, true);
capataz.x = MESA_CAPATAZ.x; capataz.y = MESA_CAPATAZ.y - 14;
let trabajadores = new Map();   // id -> muñeco
let salientes = [];             // muñecos del encargo anterior, camino de la puerta
let entregas = new Map();       // id -> {titulo, texto, ok}
let capatazModelo = "";
let ultimoEvento = 0;
let fase = "libre";
let reloj = 0;

function nuevoMuneco(id, nombre, modelo, mesa, jefe = false) {
  return {
    id, nombre, modelo, mesa, jefe,
    x: PUERTA.x, y: PUERTA.y, ruta: [], pausa: 0, andando: false, mira: 1,
    estado: "esperando", texto: "", titulo: "", color: colorDe(modelo || id),
  };
}

function colorDe(texto) {
  let h = 0;
  for (const c of texto) h = (h * 31 + c.codePointAt(0)) % 360;
  return `hsl(${h} 55% 52%)`;
}

function sitio(mesa) {            // dónde se pone el trabajador: detrás de su mesa, de cara a la sala
  const m = MESAS[mesa % MESAS.length];
  return { x: m.x, y: m.y - 14 };
}

function delanteDelCapataz(mesa) {
  return { x: MESA_CAPATAZ.x - 90 + (mesa % MESAS.length) * 36, y: MESA_CAPATAZ.y + 74 };
}

// --- eventos -----------------------------------------------------------------------------------------------------

function aplicar(ev, alInstante) {
  ultimoEvento = Math.max(ultimoEvento, ev.n);
  switch (ev.tipo) {
    case "inicio":
      for (const m of trabajadores.values()) { m.ruta = [{ ...PUERTA }]; m.sale = true; salientes.push(m); }
      if (alInstante) salientes = [];
      trabajadores = new Map();
      entregas = new Map();
      capataz.estado = "pensando"; capataz.texto = "";
      $("mensajes").replaceChildren();
      cerrarDetalle();
      break;
    case "fase":
      fase = ev.fase;
      $("fase").textContent = NOMBRE_FASE[ev.fase] || ev.fase;
      actualizarBotones();
      break;
    case "chat":
      escribir(ev.de, ev.texto, ev.hora);
      break;
    case "agente": {
      const m = nuevoMuneco(ev.id, ev.nombre, ev.modelo, trabajadores.size);
      m.titulo = ev.titulo;
      const destino = sitio(m.mesa);
      if (alInstante) { m.x = destino.x; m.y = destino.y; } else { m.ruta = [destino]; }
      trabajadores.set(ev.id, m);
      break;
    }
    case "estado": {
      const m = ev.id === "capataz" ? capataz : trabajadores.get(ev.id);
      if (!m) break;
      m.estado = ev.estado; m.texto = ev.texto || "";
      if (m.jefe || alInstante) break;
      if (ev.estado === "entregando") m.ruta.push({ ...delanteDelCapataz(m.mesa), parada: true });
      if (ev.estado === "terminado" || ev.estado === "error") m.ruta.push(sitio(m.mesa));
      break;
    }
    case "entrega":
      entregas.set(ev.id, { titulo: ev.titulo, texto: ev.texto, ok: ev.ok });
      break;
    case "gasto": {
      const tokens = ev.tokens_entrada + ev.tokens_salida;
      $("gasto").textContent = `${ev.llamadas} de ${ev.tope_llamadas} llamadas` +
        (tokens ? ` · ${tokens.toLocaleString("es-ES")} tokens` : "") +
        (ev.coste ? ` · ${ev.coste.toFixed(2).replace(".", ",")} de ${String(ev.tope_dinero).replace(".", ",")} $` : "");
      break;
    }
  }
}

function escribir(de, texto, hora) {
  const li = document.createElement("li");
  li.className = de === "persona" ? "persona" : "capataz";
  const quien = document.createElement("small");
  quien.textContent = `${de === "persona" ? "Tú" : "Capataz"} · ${hora}`;
  li.append(quien, document.createTextNode(texto));
  const lista = $("mensajes");
  lista.append(li);
  lista.scrollTop = lista.scrollHeight;
}

function actualizarBotones() {
  const puedeEscribir = fase === "libre" || fase === "preguntando";
  $("enviar").disabled = !puedeEscribir;
  $("parar").disabled = fase === "libre";
  $("texto").placeholder = fase === "preguntando" ? "Contesta al capataz" : "Escribe el encargo para el capataz";
}

// --- movimiento y dibujo -----------------------------------------------------------------------------------------

function mover(m, dt) {
  if (m.pausa > 0) { m.pausa -= dt; m.andando = false; return; }
  const destino = m.ruta[0];
  if (!destino) { m.andando = false; return; }
  const dx = destino.x - m.x, dy = destino.y - m.y;
  const distancia = Math.hypot(dx, dy);
  const paso = VELOCIDAD * dt;
  if (distancia <= paso) {
    m.x = destino.x; m.y = destino.y;
    m.ruta.shift();
    if (destino.parada) m.pausa = PAUSA_EN_PARADA;
    m.andando = false;
  } else {
    m.x += (dx / distancia) * paso; m.y += (dy / distancia) * paso;
    if (Math.abs(dx) > 1) m.mira = Math.sign(dx);
    m.andando = true;
  }
}

function tinta(nombre) {
  return getComputedStyle(document.documentElement).getPropertyValue(nombre).trim();
}

function dibujarSala() {
  const oscuro = matchMedia("(prefers-color-scheme: dark)").matches;
  ctx.fillStyle = oscuro ? "#262a2f" : "#ece7dc";
  ctx.fillRect(0, 0, ANCHO, ALTO);
  ctx.fillStyle = oscuro ? "#1b1e22" : "#d9d2c3";      // pared del fondo
  ctx.fillRect(0, 0, ANCHO, 64);
  ctx.strokeStyle = oscuro ? "#30353b" : "#dfd9cc";    // baldosas
  ctx.lineWidth = 1;
  for (let x = 0; x <= ANCHO; x += 60) { ctx.beginPath(); ctx.moveTo(x, 64); ctx.lineTo(x, ALTO); ctx.stroke(); }
  for (let y = 64; y <= ALTO; y += 60) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(ANCHO, y); ctx.stroke(); }
  ctx.fillStyle = oscuro ? "#3b3026" : "#8a6a4a";      // puerta
  ctx.fillRect(PUERTA.x - 26, ALTO - 12, 52, 12);
  ctx.fillStyle = tinta("--tenue");
  ctx.font = "11px system-ui, sans-serif"; ctx.textAlign = "center";
  ctx.fillText("entrada", PUERTA.x, ALTO - 18);
}

function dibujarMesa(mesa, grande, encendida, rotulo, subrotulo) {
  const ancho = grande ? 150 : 110, alto = grande ? 34 : 26;
  const oscuro = matchMedia("(prefers-color-scheme: dark)").matches;
  ctx.fillStyle = "rgb(0 0 0 / 0.12)";
  ctx.fillRect(mesa.x - ancho / 2 + 4, mesa.y + alto - 2, ancho, 8);
  ctx.fillStyle = oscuro ? "#6b5540" : "#b98d5e";
  redondeado(mesa.x - ancho / 2, mesa.y, ancho, alto, 5); ctx.fill();
  ctx.fillStyle = oscuro ? "#111417" : "#2b2f36";      // pantalla
  redondeado(mesa.x - 17, mesa.y - 20, 34, 22, 3); ctx.fill();
  ctx.fillStyle = encendida ? `hsl(150 60% ${55 + 10 * Math.sin(reloj * 6)}%)` : (oscuro ? "#2a2f36" : "#59606b");
  ctx.fillRect(mesa.x - 14, mesa.y - 17, 28, 16);
  ctx.textAlign = "center";
  if (rotulo) {                                        // el nombre, en el frente de la mesa
    ctx.fillStyle = oscuro ? "#f2e6d6" : "#3a2a18";
    ctx.font = `${grande ? "600 13px" : "12px"} system-ui, sans-serif`;
    ctx.fillText(recortar(rotulo, ancho - 12), mesa.x, mesa.y + alto / 2 + 5);
  }
  if (subrotulo) {
    ctx.fillStyle = tinta("--tenue");
    ctx.font = "10px system-ui, sans-serif";
    ctx.fillText(recortar(subrotulo, ancho), mesa.x, mesa.y + alto + 20);
  }
}

function recortar(texto, ancho) {
  if (ctx.measureText(texto).width <= ancho) return texto;
  while (texto.length > 1 && ctx.measureText(texto + "…").width > ancho) texto = texto.slice(0, -1);
  return texto + "…";
}

function redondeado(x, y, ancho, alto, radio) {
  ctx.beginPath(); ctx.roundRect(x, y, ancho, alto, radio);
}

function dibujarMuneco(m) {
  const escala = m.jefe ? 1.25 : 1;
  const tecleando = m.estado === "trabajando" && !m.andando;
  const bote = m.andando ? Math.abs(Math.sin(reloj * 11)) * 3 : (tecleando ? Math.sin(reloj * 14) * 1.2 : 0);
  ctx.save();
  ctx.translate(m.x, m.y);
  ctx.scale(escala, escala);

  ctx.fillStyle = "rgb(0 0 0 / 0.18)";                 // sombra
  ctx.beginPath(); ctx.ellipse(0, 0, 15, 5, 0, 0, Math.PI * 2); ctx.fill();

  const zancada = m.andando ? Math.sin(reloj * 11) * 5 : 0;
  ctx.fillStyle = "#3a3f47";                           // piernas
  ctx.fillRect(-8 + zancada * 0.6, -14, 6, 14);
  ctx.fillRect(2 - zancada * 0.6, -14, 6, 14);

  ctx.translate(0, -bote);
  ctx.fillStyle = m.estado === "error" ? "#b3443c" : m.color;   // cuerpo
  redondeado(-12, -40, 24, 28, 7); ctx.fill();
  if (m.jefe) {                                        // corbata del capataz
    ctx.fillStyle = "#f2efe8"; ctx.fillRect(-4, -40, 8, 9);
    ctx.fillStyle = "#b3443c";
    ctx.beginPath(); ctx.moveTo(0, -38); ctx.lineTo(4, -26); ctx.lineTo(0, -20); ctx.lineTo(-4, -26); ctx.fill();
  }
  const brazo = tecleando ? Math.sin(reloj * 18) * 3 : (m.andando ? zancada * 0.5 : 0);   // brazos
  ctx.fillStyle = m.estado === "error" ? "#b3443c" : m.color;
  ctx.fillRect(-17, -37 + brazo, 6, 15);
  ctx.fillRect(11, -37 - brazo, 6, 15);

  ctx.fillStyle = "#f0c9a0";                           // cabeza
  ctx.beginPath(); ctx.arc(0, -51, 11, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = "#2b2f36";                           // ojos, mirando hacia donde anda
  ctx.fillRect(-5 + m.mira * 2, -53, 3, 3);
  ctx.fillRect(3 + m.mira * 2, -53, 3, 3);
  if (m.jefe) {                                        // casco
    ctx.fillStyle = "#e0a93b";
    ctx.beginPath(); ctx.arc(0, -55, 12, Math.PI, 0); ctx.fill();
    ctx.fillRect(-14, -56, 28, 3);
  }
  ctx.restore();
}

function dibujarGlobo(m) {
  const escala = m.jefe ? 1.25 : 1;
  if (m.sale || (m.jefe && fase === "libre" && m.estado !== "error")) return;
  let texto = TEXTO_ESTADO[m.estado] || m.estado;
  if (m.estado === "pensando" || m.estado === "trabajando") texto += ".".repeat(1 + Math.floor(reloj * 2) % 3);
  ctx.font = "11px system-ui, sans-serif";
  const ancho = ctx.measureText(texto).width + 14;
  const x = m.x - ancho / 2, y = m.y - 66 * escala - 22;
  ctx.fillStyle = m.estado === "error" ? "#b3443c" : m.estado === "terminado" ? "#2f6f4f" : tinta("--panel");
  ctx.strokeStyle = tinta("--linea"); ctx.lineWidth = 1;
  redondeado(x, y, ancho, 18, 9); ctx.fill(); ctx.stroke();
  ctx.fillStyle = m.estado === "error" || m.estado === "terminado" ? "#ffffff" : tinta("--tinta");
  ctx.textAlign = "center";
  ctx.fillText(texto, m.x, y + 13);
}

function ajustarLienzo() {
  const caja = lienzo.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const ancho = Math.max(1, Math.round(caja.width * dpr)), alto = Math.max(1, Math.round(caja.height * dpr));
  if (lienzo.width !== ancho || lienzo.height !== alto) { lienzo.width = ancho; lienzo.height = alto; }
  const escala = Math.min(ancho / ANCHO, alto / ALTO);
  return { escala, dx: (ancho - ANCHO * escala) / 2, dy: (alto - ALTO * escala) / 2, dpr };
}

let encuadre = { escala: 1, dx: 0, dy: 0, dpr: 1 };
let anterior = performance.now();

function fotograma(ahora) {
  const dt = Math.min(0.05, (ahora - anterior) / 1000);
  anterior = ahora; reloj += dt;
  for (const m of trabajadores.values()) mover(m, dt);
  for (const m of salientes) mover(m, dt);
  salientes = salientes.filter((m) => m.ruta.length > 0);

  encuadre = ajustarLienzo();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, lienzo.width, lienzo.height);
  ctx.setTransform(encuadre.escala, 0, 0, encuadre.escala, encuadre.dx, encuadre.dy);
  dibujarSala();

  // Se pinta de arriba abajo para que lo de delante tape a lo de detrás.
  const cosas = [{
    y: MESA_CAPATAZ.y,
    pinta: () => dibujarMesa(MESA_CAPATAZ, true, capataz.estado === "pensando", "Capataz", capatazModelo),
  }];
  MESAS.forEach((mesa, i) => {
    const suyo = [...trabajadores.values()].find((m) => m.mesa === i);
    const encendida = Boolean(suyo) && suyo.estado === "trabajando" && !suyo.andando;
    cosas.push({ y: mesa.y, pinta: () => dibujarMesa(mesa, false, encendida, suyo?.nombre, suyo?.modelo) });
  });
  const munecos = [capataz, ...trabajadores.values(), ...salientes];
  for (const m of munecos) cosas.push({ y: m.y, pinta: () => dibujarMuneco(m) });
  cosas.sort((a, b) => a.y - b.y).forEach((c) => c.pinta());
  munecos.forEach(dibujarGlobo);                       // los globos, encima de todo
  requestAnimationFrame(fotograma);
}

// --- detalle de un muñeco ----------------------------------------------------------------------------------------

function bajoElRaton(e) {            // el trabajador que hay en ese punto: su muñeco o su mesa
  const caja = lienzo.getBoundingClientRect();
  const x = ((e.clientX - caja.left) * encuadre.dpr - encuadre.dx) / encuadre.escala;
  const y = ((e.clientY - caja.top) * encuadre.dpr - encuadre.dy) / encuadre.escala;
  return [...trabajadores.values()].find((m) => {
    const mesa = MESAS[m.mesa % MESAS.length];
    const enMuneco = Math.abs(x - m.x) < 22 && y > m.y - 75 && y < m.y + 5;
    const enMesa = Math.abs(x - mesa.x) < 55 && y > mesa.y - 20 && y < mesa.y + 26;
    return enMuneco || enMesa;
  });
}

lienzo.addEventListener("click", (e) => {
  const tocado = bajoElRaton(e);
  if (tocado) abrirDetalle(tocado); else cerrarDetalle();
});

lienzo.addEventListener("mousemove", (e) => {
  lienzo.style.cursor = bajoElRaton(e) ? "pointer" : "default";
});

function abrirDetalle(m) {
  const entrega = entregas.get(m.id);
  $("detalle-titulo").textContent = `${m.nombre} · ${m.titulo}`;
  $("detalle-dato").textContent = `Modelo ${m.modelo} · ${TEXTO_ESTADO[m.estado] || m.estado}`;
  $("detalle-texto").textContent = entrega ? entrega.texto : (m.texto || "Todavía no ha entregado nada.");
  $("detalle").hidden = false;
}

function cerrarDetalle() { $("detalle").hidden = true; }
$("cerrar-detalle").addEventListener("click", cerrarDetalle);

// --- chat --------------------------------------------------------------------------------------------------------

function avisar(texto) {
  $("error").textContent = texto || "";
  $("error").hidden = !texto;
}

$("formulario").addEventListener("submit", async (e) => {
  e.preventDefault();
  const texto = $("texto").value.trim();
  if (!texto) return;
  avisar("");
  try {
    const r = await fetch("api/mensaje", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ texto }),
    });
    if (r.ok) $("texto").value = "";
    else avisar((await r.json()).error || `El servidor contestó ${r.status}.`);
  } catch {
    avisar("No se ha podido hablar con la oficina. ¿Sigue arrancada?");
  }
});

$("texto").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("formulario").requestSubmit(); }
});

$("parar").addEventListener("click", async () => {
  try { await fetch("api/parar", { method: "POST" }); } catch { avisar("No se ha podido parar el encargo."); }
});

// --- arranque ----------------------------------------------------------------------------------------------------

async function arrancar() {
  try {
    const estado = await (await fetch("api/estado")).json();
    $("demo").hidden = estado.modo !== "demo";
    capatazModelo = estado.capataz;
    const historial = await (await fetch("api/historial")).json();
    for (const ev of historial) aplicar(ev, true);   // lo ya pasado se coloca sin animar
  } catch {
    avisar("No se ha podido cargar la oficina.");
  }
  actualizarBotones();
  const fuente = new EventSource(`api/eventos?desde=${ultimoEvento}`);
  fuente.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.n > ultimoEvento) aplicar(ev, false);
  };
  fuente.onerror = () => avisar("Se ha cortado la conexión con la oficina. Reintentando.");
  fuente.onopen = () => avisar("");
  requestAnimationFrame(fotograma);
}

arrancar();
