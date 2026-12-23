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
  pensando: "pensando", leyendo: "leyendo la web", preguntando: "te pregunta", esperando: "esperando", trabajando: "trabajando",
  entregando: "entrega", terminado: "hecho", error: "error",
};
const NOMBRE_FASE = {
  libre: "libre", afinando: "afinando el encargo", preguntando: "esperando tu respuesta",
  planificando: "repartiendo", trabajando: "equipo trabajando", revisando: "revisando entregas",
};
const EXTENSIONES_TEXTO = new Set([
  ".adoc", ".bash", ".bat", ".c", ".cfg", ".conf", ".cpp", ".cs", ".css", ".csv", ".go", ".h",
  ".htm", ".html", ".ini", ".java", ".js", ".json", ".jsonl", ".jsx", ".log", ".md", ".mjs",
  ".php", ".pl", ".py", ".rb", ".rst", ".rs", ".sh", ".sql", ".svg", ".toml", ".ts", ".tsx",
  ".tsv", ".txt", ".xml", ".yaml", ".yml", ".zsh",
]);
const FICHEROS_TEXTO_SIN_EXTENSION = new Set(["dockerfile", "license", "makefile", "procfile", "readme"]);
const EXTENSIONES_DOCUMENTO = new Set([".docx", ".pdf"]);
const DIRECTORIOS_EXCLUIDOS = new Set([".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv"]);
const NOMBRES_SENSIBLES = new Set([
  "credentials", "credentials.json", "id_rsa", "id_ed25519", "secrets", "secrets.json", "secret.json",
  "token", "tokens.json", "passwords.txt",
]);
const EXTENSIONES_SENSIBLES = new Set([".env", ".key", ".pem", ".p12", ".pfx", ".kdbx"]);
const MAX_ADJUNTOS = 20, MAX_CARACTERES_ADJUNTOS = 40000, MAX_CARACTERES_FICHERO = 20000;
const MAX_BYTES_ADJUNTO = 5000000, MAX_BYTES_ADJUNTOS = 10000000;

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
let candidatos = new Map();             // ruta relativa -> File elegido en el navegador
let marcados = new Set();
let adjuntos = new Map();                // ruta relativa -> contenido de texto, solo memoria del navegador
let enviando = false;
let encargo = 0;                         // número del encargo en pantalla
let encargoConEntregas = false;          // si el siguiente mensaje puede seguirlo
let pedirNuevo = false;                  // la persona ha pulsado «empezar uno nuevo»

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
    case "ronda":
      for (const m of trabajadores.values()) { m.ruta = [{ ...PUERTA }]; m.sale = true; salientes.push(m); }
      if (alInstante) salientes = [];
      trabajadores = new Map();
      entregas = new Map();
      capataz.estado = "pensando"; capataz.texto = "";
      if (ev.tipo === "inicio") {
        $("mensajes").replaceChildren();
        encargo = ev.encargo || encargo + 1;
        encargoConEntregas = false;
      }
      pedirNuevo = false;
      cerrarDetalle();
      break;
    case "informe":
      if (ev.encargo) enlaceInforme(ev.encargo, ev.ronda);
      break;
    case "fase":
      fase = ev.fase;
      $("fase").textContent = NOMBRE_FASE[ev.fase] || ev.fase;
      actualizarBotones();
      break;
    case "chat":
      escribir(ev.de, ev.texto, ev.hora, ev.adjuntos);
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
      if (ev.ok) encargoConEntregas = true;
      break;
    case "gasto": {
      const tokens = ev.tokens_entrada + ev.tokens_salida;
      $("gasto").textContent = `${ev.llamadas} de ${ev.tope_llamadas} llamadas` +
        (tokens ? ` · ${tokens.toLocaleString("es-ES")} tokens` : "") +
        (ev.coste ? ` · ${ev.coste.toFixed(2).replace(".", ",")}` +
          (ev.tope_dinero_activo === false ? " $" : ` de ${String(ev.tope_dinero).replace(".", ",")} $`) : "") +
        (ev.sin_precio ? ` · ${ev.sin_precio} llamada${ev.sin_precio === 1 ? "" : "s"} sin precio` : "");
      $("gasto").title = ev.sin_precio ? "Llamadas a modelos sin precio puesto: su coste no está sumado" : "";
      break;
    }
  }
}

function escribir(de, texto, hora, adjuntos = []) {
  const li = document.createElement("li");
  li.className = de === "persona" ? "persona" : "capataz";
  const quien = document.createElement("small");
  quien.textContent = `${de === "persona" ? "Tú" : "Capataz"} · ${hora}`;
  li.append(quien, document.createTextNode(texto));
  if (de === "persona" && Array.isArray(adjuntos) && adjuntos.length) {
    const lista = document.createElement("small");
    lista.textContent = `Adjuntos: ${adjuntos.join(", ")}`;
    li.append(lista);
  }
  const lista = $("mensajes");
  lista.append(li);
  lista.scrollTop = lista.scrollHeight;
}

function enlaceInforme(numero, ronda) {
  const li = document.createElement("li");
  li.className = "capataz informe";
  const quien = document.createElement("small");
  quien.textContent = `Informe del encargo ${numero}` + (ronda > 1 ? `, hasta la ronda ${ronda}` : "");
  const descargar = document.createElement("a");
  descargar.href = `api/encargos/${numero}/informe`;
  descargar.textContent = "Descargar en HTML";
  const ver = document.createElement("a");
  ver.href = `api/encargos/${numero}/informe?ver=1`;
  ver.target = "_blank"; ver.rel = "noopener";
  ver.textContent = "Verlo en otra pestaña";
  li.append(quien, descargar, document.createTextNode(" · "), ver);
  const lista = $("mensajes");
  lista.append(li);
  lista.scrollTop = lista.scrollHeight;
}

function actualizarSeguimiento() {
  const seguir = fase === "libre" && encargoConEntregas;
  $("seguimiento").hidden = !seguir;
  if (!seguir) return;
  $("seguimiento-texto").textContent = pedirNuevo
    ? "Tu próximo mensaje abre un encargo nuevo."
    : `Tu próximo mensaje sigue el encargo ${encargo}: el equipo parte de lo que ya ha entregado.`;
  $("alternar-nuevo").textContent = pedirNuevo ? `Seguir con el encargo ${encargo}` : "Empezar uno nuevo";
}

function actualizarBotones() {
  const puedeEscribir = fase === "libre" || fase === "preguntando";
  const puedeAdjuntar = fase === "libre" || fase === "preguntando";
  $("enviar").disabled = !puedeEscribir || enviando;
  $("parar").disabled = fase === "libre";
  const sigue = fase === "libre" && encargoConEntregas && !pedirNuevo;
  $("texto").placeholder = fase === "preguntando" ? "Contesta al capataz"
    : sigue ? "Pide un cambio sobre lo entregado: recortar, corregir, ampliar…" : "Escribe el encargo para el capataz";
  actualizarSeguimiento();
  const bloqueoAdjuntos = !puedeAdjuntar || enviando;
  for (const id of ["entrada-ficheros", "entrada-carpeta"]) {
    $(id).disabled = bloqueoAdjuntos;
    $(id).closest("label").setAttribute("aria-disabled", String(bloqueoAdjuntos));
  }
  $("confirmar-adjuntos").disabled = bloqueoAdjuntos;
  for (const control of document.querySelectorAll("#lista-adjuntos button, #candidatos-ficheros input")) {
    control.disabled = !puedeAdjuntar || enviando ||
      (control.type === "checkbox" && adjuntos.size >= MAX_ADJUNTOS && !control.checked);
  }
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
  if (["pensando", "leyendo", "trabajando"].includes(m.estado)) texto += ".".repeat(1 + Math.floor(reloj * 2) % 3);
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

function avisarAdjuntos(texto) {
  $("error-adjuntos").textContent = texto || "";
  $("error-adjuntos").hidden = !texto;
}

function rutaRelativa(file) {
  return (file.webkitRelativePath || file.name).replaceAll("\\", "/");
}

function esTextoAdmitido(nombre) {
  const partes = nombre.split("/");
  if (partes.some((parte) => !parte || parte === "." || parte === ".." || parte.startsWith("."))) return false;
  if (partes.some((parte) => DIRECTORIOS_EXCLUIDOS.has(parte.toLowerCase()))) return false;
  const base = partes.at(-1).toLowerCase();
  const punto = base.lastIndexOf(".");
  const extension = punto > 0 ? base.slice(punto) : "";
  if (NOMBRES_SENSIBLES.has(base) || base.startsWith(".env") || EXTENSIONES_SENSIBLES.has(extension)) return false;
  return EXTENSIONES_TEXTO.has(extension) || EXTENSIONES_DOCUMENTO.has(extension) ||
    FICHEROS_TEXTO_SIN_EXTENSION.has(base);
}

function aBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binario = "";
  for (let inicio = 0; inicio < bytes.length; inicio += 32768) {
    binario += String.fromCharCode(...bytes.subarray(inicio, inicio + 32768));
  }
  return btoa(binario);
}

function mostrarCandidatos() {
  const caja = $("caja-candidatos"), lista = $("candidatos-ficheros");
  caja.hidden = false;
  lista.replaceChildren();
  const filtro = $("filtro-ficheros").value.trim().toLocaleLowerCase("es");
  const visibles = [...candidatos.entries()].filter(([nombre]) => nombre.toLocaleLowerCase("es").includes(filtro));
  const maximoVisible = 100;
  $("candidatos-aviso").textContent = `${visibles.length} ficheros compatibles en esta selección. Marca los que quieras añadir ` +
    `(hasta ${MAX_ADJUNTOS} en total y ${MAX_CARACTERES_ADJUNTOS.toLocaleString("es-ES")} caracteres).` +
    (visibles.length > maximoVisible ? ` Se muestran los primeros ${maximoVisible}; afina la búsqueda para encontrar otros.` : "");
  for (const [nombre, file] of visibles.slice(0, maximoVisible)) {
    const item = document.createElement("li");
    const label = document.createElement("label");
    const casilla = document.createElement("input");
    casilla.type = "checkbox";
    casilla.checked = marcados.has(nombre);
    casilla.disabled = adjuntos.size >= MAX_ADJUNTOS && !casilla.checked;
    casilla.addEventListener("change", () => {
      if (casilla.checked) marcados.add(nombre); else marcados.delete(nombre);
      avisarAdjuntos("");
      actualizarBotones();
    });
    const rotulo = document.createElement("span");
    rotulo.textContent = `${nombre} · ${file.size.toLocaleString("es-ES")} bytes`;
    label.append(casilla, rotulo);
    item.append(label);
    lista.append(item);
  }
}

function mostrarAdjuntos() {
  const lista = $("lista-adjuntos");
  lista.replaceChildren();
  for (const [nombre, datos] of adjuntos) {
    const item = document.createElement("li");
    const rotulo = document.createElement("span");
    const detalle = datos.archivo_base64
      ? `${datos.bytes.toLocaleString("es-ES")} bytes · se extraerá el texto al enviar`
      : `${datos.contenido.length.toLocaleString("es-ES")} caracteres`;
    rotulo.textContent = `${nombre} · ${detalle}`;
    const quitar = document.createElement("button");
    quitar.type = "button";
    quitar.className = "secundario";
    quitar.textContent = "Quitar";
    quitar.disabled = (fase !== "libre" && fase !== "preguntando") || enviando;
    quitar.addEventListener("click", () => {
      adjuntos.delete(nombre);
      mostrarAdjuntos();
      if (!$("caja-candidatos").hidden) mostrarCandidatos();
    });
    item.append(rotulo, quitar);
    lista.append(item);
  }
  if (!$("caja-candidatos").hidden) mostrarCandidatos();
}

function recibirCandidatos(input) {
  let noAdmitidos = 0;
  for (const file of input.files) {
    const nombre = rutaRelativa(file);
    if (!esTextoAdmitido(nombre)) { noAdmitidos++; continue; }
    candidatos.set(nombre, file);
  }
  input.value = "";
  $("filtro-ficheros").value = "";
  if (candidatos.size) {
    mostrarCandidatos();
    $("candidatos-aviso").textContent += noAdmitidos
      ? ` Se han omitido ${noAdmitidos} ficheros ocultos, no compatibles o reservados para credenciales.` : "";
  } else {
    $("caja-candidatos").hidden = true;
    avisarAdjuntos("No se encontraron ficheros de texto, PDF o DOCX admitidos en la selección.");
  }
}

async function adjuntarMarcados() {
  avisarAdjuntos("");
  const seleccionados = [...marcados].filter((nombre) => candidatos.has(nombre));
  if (!seleccionados.length) { avisarAdjuntos("Marca al menos un fichero."); return; }
  if (adjuntos.size + seleccionados.filter((nombre) => !adjuntos.has(nombre)).length > MAX_ADJUNTOS) {
    avisarAdjuntos(`Puedes adjuntar como máximo ${MAX_ADJUNTOS} ficheros.`); return;
  }
  let total = [...adjuntos.values()].reduce((suma, datos) => suma + (datos.contenido?.length || 0), 0);
  let totalBytes = [...adjuntos.values()].reduce((suma, datos) => suma + (datos.bytes || 0), 0);
  const preparados = [];
  try {
    for (const nombre of seleccionados) {
      if (adjuntos.has(nombre)) continue;
      const file = candidatos.get(nombre);
      const base = nombre.split("/").at(-1).toLowerCase();
      const punto = base.lastIndexOf(".");
      const extension = punto > 0 ? base.slice(punto) : "";
      if (EXTENSIONES_DOCUMENTO.has(extension)) {
        if (file.size > MAX_BYTES_ADJUNTO) {
          throw new Error(`${nombre} supera el límite de ${MAX_BYTES_ADJUNTO.toLocaleString("es-ES")} bytes por fichero.`);
        }
        totalBytes += file.size;
        if (totalBytes > MAX_BYTES_ADJUNTOS) throw new Error("Los ficheros seleccionados superan el límite total de tamaño.");
        preparados.push([nombre, { archivo_base64: aBase64(await file.arrayBuffer()), bytes: file.size }]);
        continue;
      }
      if (file.size > 80_000) throw new Error(`${nombre} supera el tamaño permitido por fichero.`);
      const texto = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      if (texto.includes("\u0000")) throw new Error(`${nombre} no parece ser un fichero de texto.`);
      if (texto.length > MAX_CARACTERES_FICHERO) throw new Error(`${nombre} supera el límite de caracteres por fichero.`);
      total += texto.length;
      totalBytes += file.size;
      if (total > MAX_CARACTERES_ADJUNTOS) throw new Error("La selección supera el límite total de caracteres.");
      if (totalBytes > MAX_BYTES_ADJUNTOS) throw new Error("Los ficheros seleccionados superan el límite total de tamaño.");
      preparados.push([nombre, { contenido: texto, bytes: file.size }]);
    }
  } catch (error) {
    avisarAdjuntos(error.message || "No se han podido leer los ficheros seleccionados como texto UTF-8.");
    return;
  }
  for (const [nombre, datos] of preparados) {
    adjuntos.set(nombre, datos);
    candidatos.delete(nombre);
    marcados.delete(nombre);
  }
  mostrarAdjuntos();
  if (!candidatos.size) $("caja-candidatos").hidden = true;
}

$("elegir-carpeta").addEventListener("click", (e) => {
  if (!("webkitdirectory" in $("entrada-carpeta"))) {
    e.preventDefault();
    avisarAdjuntos("Tu navegador no permite seleccionar carpetas. Añade los ficheros individualmente.");
  }
});
$("entrada-ficheros").addEventListener("change", (e) => recibirCandidatos(e.currentTarget));
$("entrada-carpeta").addEventListener("change", (e) => recibirCandidatos(e.currentTarget));
$("filtro-ficheros").addEventListener("input", mostrarCandidatos);
$("confirmar-adjuntos").addEventListener("click", adjuntarMarcados);
$("cancelar-adjuntos").addEventListener("click", () => {
  candidatos.clear(); marcados.clear(); $("caja-candidatos").hidden = true; avisarAdjuntos("");
});

$("formulario").addEventListener("submit", async (e) => {
  e.preventDefault();
  const texto = $("texto").value.trim();
  if (!texto) return;
  avisar("");
  avisarAdjuntos("");
  enviando = true;
  actualizarBotones();
  try {
    const r = await fetch("api/mensaje", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ texto, nuevo: pedirNuevo, adjuntos: [...adjuntos].map(([nombre, datos]) => ({
        nombre, ...(datos.archivo_base64 ? { archivo_base64: datos.archivo_base64 } : { contenido: datos.contenido }),
      })) }),
    });
    const respuesta = await r.json();
    if (r.ok) {
      $("texto").value = "";
      if (["encargo", "seguir", "respuesta"].includes(respuesta.hecho)) {
        adjuntos.clear(); candidatos.clear(); marcados.clear();
        mostrarAdjuntos(); $("caja-candidatos").hidden = true;
      }
    } else {
      const detalle = Array.isArray(respuesta.detail) ? respuesta.detail.map((e) => e.msg).join("; ") : respuesta.detail;
      avisar(respuesta.error || detalle || `El servidor contestó ${r.status}.`);
    }
  } catch {
    avisar("No se ha podido hablar con la oficina. ¿Sigue arrancada?");
  } finally {
    enviando = false;
    actualizarBotones();
  }
});

$("texto").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("formulario").requestSubmit(); }
});

$("alternar-nuevo").addEventListener("click", () => {
  pedirNuevo = !pedirNuevo;
  actualizarBotones();
  $("texto").focus();
});

$("abrir-informes").addEventListener("click", async () => {
  const lista = $("lista-informes");
  lista.replaceChildren();
  $("panel-informes").showModal();
  try {
    const encargos = await (await fetch("api/encargos")).json();
    if (!encargos.length) {
      const li = document.createElement("li");
      li.className = "dato";
      li.textContent = "Todavía no hay ningún encargo en esta sesión.";
      lista.append(li);
    }
    for (const e of encargos) {
      const li = document.createElement("li");
      const titulo = document.createElement("b");
      titulo.textContent = `${e.id}. ${e.titulo}`;
      const dato = document.createElement("small");
      dato.className = "dato";
      dato.textContent = `${e.inicio} · ${e.rondas} ronda${e.rondas === 1 ? "" : "s"} · ${e.llamadas} llamadas · ` +
        `${e.coste.toFixed(2).replace(".", ",")} $ · ${e.terminado ? e.estado : "en marcha"}`;
      const descargar = document.createElement("a");
      descargar.href = `api/encargos/${e.id}/informe`;
      descargar.textContent = "Descargar";
      const ver = document.createElement("a");
      ver.href = `api/encargos/${e.id}/informe?ver=1`;
      ver.target = "_blank"; ver.rel = "noopener";
      ver.textContent = "Ver";
      const enlaces = document.createElement("span");
      enlaces.className = "enlaces";
      enlaces.append(descargar, document.createTextNode(" · "), ver);
      li.append(titulo, dato, enlaces);
      lista.append(li);
    }
  } catch {
    lista.textContent = "No se ha podido pedir la lista a la oficina.";
  }
});
$("cerrar-informes").addEventListener("click", () => $("panel-informes").close());

$("parar").addEventListener("click", async () => {
  try { await fetch("api/parar", { method: "POST" }); } catch { avisar("No se ha podido parar el encargo."); }
});

// --- arranque ----------------------------------------------------------------------------------------------------

async function arrancar() {
  try {
    const estado = await (await fetch("api/estado")).json();
    $("demo").hidden = estado.modo !== "demo";
    capatazModelo = estado.capataz;
    if (estado.tope_dinero_activo === false) {           // apagado, pero a la vista para no olvidarlo
      $("tope-dinero").textContent = `Tope de ${String(estado.tope_dinero).replace(".", ",")} $: desactivado`;
      $("tope-dinero").title = "Vale por mensaje. Se enciende con dinero_activo en Topes (oficina.py)";
      $("tope-dinero").hidden = false;
    }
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
