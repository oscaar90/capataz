"""El informe de un encargo en un solo fichero HTML, para descargarlo y guardarlo.

Va todo dentro (estilos, el poco JavaScript y las capturas), sin nada que cargar de fuera, para que se abra sin red y
no avise a nadie al abrirlo. El texto de los modelos se escapa siempre; el Markdown de las entregas se pasa a HTML sin
admitir HTML propio, enlaces peligrosos ni imágenes, que quedan como enlace. La política del navegador va dentro del
fichero para que valga también cuando se abre descargado.
"""

from __future__ import annotations

import base64
import html
from datetime import datetime

from markdown_it import MarkdownIt

from .oficina import CAPATAZ, Entrega, Expediente, Llamada

_MD = MarkdownIt("commonmark", {"html": False, "breaks": False}).enable(["table", "strikethrough"]).disable("image")
# el informe solo lleva su propio estilo, su propio script y las capturas: nada de fuera
POLITICA = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; "
            "base-uri 'none'; form-action 'none'")
_COLORES = ["#3b6ea8", "#b0603a", "#3f8f6b", "#8a5fb0", "#b08a2e", "#4c8c9c", "#a8456a", "#6b7d3a"]
_FASES = {"afinar": "Afinar", "planificar": "Repartir", "trabajar": "Trabajar", "revisar": "Revisar"}


def _e(texto) -> str:
    return html.escape(str(texto), quote=True)


def _md(texto: str) -> str:
    return _MD.render(texto or "")


def _hora(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%H:%M:%S") if t else "—"


def _duracion(segundos: float) -> str:
    segundos = max(0, round(segundos))
    if segundos < 60:
        return f"{segundos} s"
    minutos, s = divmod(segundos, 60)
    if minutos < 60:
        return f"{minutos} min {s:02d} s"
    horas, m = divmod(minutos, 60)
    return f"{horas} h {m:02d} min"


def _miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _dinero(d: float) -> str:
    return (f"{d:.2f}" if d >= 1 else f"{d:.3f}").replace(".", ",") + " $"


def _color_modelos(exp: Expediente) -> dict[str, str]:
    nombres: list[str] = []
    for ll in exp.llamadas:
        if ll.modelo not in nombres:
            nombres.append(ll.modelo)
    return {m: _COLORES[i % len(_COLORES)] for i, m in enumerate(nombres)}


def _barras(filas: list[tuple[str, float, str]], formato) -> str:
    """Barras horizontales sencillas: (etiqueta, valor, color)."""
    maximo = max((v for _, v, _ in filas), default=0) or 1
    partes = []
    for etiqueta, valor, color in filas:
        ancho = 100 * valor / maximo
        partes.append(f'<div class="barra"><span class="etq">{_e(etiqueta)}</span>'
                      f'<span class="pista"><span class="relleno" style="width:{ancho:.1f}%;background:{color}"></span>'
                      f'</span><span class="val">{_e(formato(valor))}</span></div>')
    return "\n".join(partes)


def _cronograma(exp: Expediente, colores: dict[str, str]) -> str:
    llamadas = [ll for ll in exp.llamadas if ll.inicio]
    if not llamadas:
        return '<p class="nota">No hay llamadas registradas.</p>'
    t0 = min(ll.inicio for ll in llamadas)
    t1 = max((ll.fin or ll.inicio) for ll in llamadas)
    total = max(t1 - t0, 1)
    nombres = {t.id: f"{t.rol} · {t.id}" for r in exp.rondas for t in r.tareas}
    filas: dict[str, list[Llamada]] = {}
    for ll in llamadas:
        filas.setdefault(ll.agente, []).append(ll)
    orden = [CAPATAZ] + [a for a in filas if a != CAPATAZ]
    html_filas = []
    for agente in orden:
        if agente not in filas:
            continue
        barras = []
        for ll in filas[agente]:
            izq = 100 * (ll.inicio - t0) / total
            ancho = max(100 * ((ll.fin or ll.inicio) - ll.inicio) / total, 0.6)
            titulo = (f"#{ll.n} {_FASES.get(ll.fase, ll.fase)} · {ll.modelo} · "
                      f"{_duracion((ll.fin or ll.inicio) - ll.inicio)} · {_dinero(ll.coste)}")
            clase = "trozo error" if ll.error else "trozo"
            barras.append(f'<a class="{clase}" href="#llamada-{ll.n}" title="{_e(titulo)}" '
                          f'style="left:{izq:.2f}%;width:{ancho:.2f}%;background:{colores.get(ll.modelo, "#888")}">'
                          f'<span>{_e(_FASES.get(ll.fase, ll.fase))}</span></a>')
        etiqueta = "Capataz" if agente == CAPATAZ else nombres.get(agente, agente)
        html_filas.append(f'<div class="fila"><span class="quien">{_e(etiqueta)}</span>'
                          f'<span class="carril">{"".join(barras)}</span></div>')
    marcas = "".join(f'<span style="left:{100 * i / 4:.0f}%">{_e(_hora(t0 + total * i / 4))}</span>' for i in range(5))
    leyenda = " ".join(f'<span class="chip" style="--c:{c}">{_e(m)}</span>' for m, c in colores.items())
    return (f'<div class="crono">{"".join(html_filas)}<div class="fila eje"><span class="quien"></span>'
            f'<span class="carril marcas">{marcas}</span></div></div><p class="leyenda">Color por modelo: {leyenda}. '
            'Cada barra es una llamada; pulsa en ella para ver su prompt.</p>')


def _chat(exp: Expediente) -> str:
    partes, ronda = [], 0
    motivos = {r.n: r.motivo for r in exp.rondas}
    for c in exp.chat:
        if c.get("ronda", 1) != ronda:
            ronda = c.get("ronda", 1)
            partes.append(f'<li class="separador">Ronda {ronda} · {_e(motivos.get(ronda, ""))}</li>')
        quien = "Tú" if c["de"] == "persona" else "Capataz"
        adj = f'<small class="adj">Adjuntos: {_e(", ".join(c["adjuntos"]))}</small>' if c.get("adjuntos") else ""
        partes.append(f'<li class="{"persona" if c["de"] == "persona" else "capataz"}"><small>{quien} · '
                      f'{_e(c["hora"])}</small><div class="burbuja">{_e(c["texto"])}</div>{adj}</li>')
    return f'<ol class="chat">{"".join(partes)}</ol>'


def _organizacion(exp: Expediente, colores: dict[str, str]) -> str:
    bloques = []
    for r in exp.rondas:
        tarjetas = []
        for t in r.tareas:
            entrega = next((e for e in r.entregas if e.tarea.id == t.id), None)
            estado = "sin entregar" if entrega is None else ("entregada" if entrega.ok else "fallida")
            tiempo = f" · {_duracion(entrega.fin - entrega.inicio)}" if entrega and entrega.fin else ""
            deps = "".join(f'<span class="dep">{_e(d)}</span>' for d in t.depende_de) or '<span class="nota">empieza ya</span>'
            tarjetas.append(
                f'<article class="tarea {"mal" if estado == "fallida" else ""}">'
                f'<header><span class="id">{_e(t.id)}</span><b>{_e(t.rol)}</b>'
                f'<span class="chip" style="--c:{colores.get(t.modelo, "#888")}">{_e(t.modelo)}</span></header>'
                f'<h4>{_e(t.titulo)}</h4><p class="deps">Depende de: {deps}</p>'
                f'{f"<p class=nota>Sustituye a: {_e(", ".join(t.sustituye))}</p>" if t.sustituye else ""}'
                f'{f"<p class=nota>Por qué {_e(t.modelo)}: {_e(t.por_que)}</p>" if t.por_que else ""}'
                f'{"<p class=nota>Ve las capturas de la web</p>" if t.capturas else ""}'
                f'<p class="nota">{_e(estado)}{_e(tiempo)} · <a href="#entrega-{_e(t.id)}">ver entrega</a></p>'
                f'<details><summary>Instrucciones del capataz</summary><pre>{_e(t.instrucciones)}</pre></details>'
                f'</article>')
        estado = f' · <span class="estado e-{_e(r.estado or "x")}">{_e(r.estado or "sin parte")}</span>'
        bloques.append(
            f'<section class="ronda"><h3>Ronda {r.n} · {_e(r.motivo)}{estado}</h3>'
            f'<p class="nota">{_hora(r.inicio)} – {_hora(r.fin)} · {_duracion((r.fin or r.inicio) - r.inicio)} · '
            f'{len(r.tareas)} tarea{"s" if len(r.tareas) != 1 else ""}</p>'
            f'{f"<p class=nota>Modelos sin usar: {_e(r.sin_usar)}</p>" if r.sin_usar else ""}'
            f'<details><summary>Encargo afinado por el capataz</summary><pre>{_e(r.resumen)}</pre></details>'
            f'<div class="tareas">{"".join(tarjetas) or "<p class=nota>Sin tareas.</p>"}</div></section>')
    return "".join(bloques)


def _tabla_llamadas(exp: Expediente, colores: dict[str, str]) -> str:
    filas = []
    maximo = max((ll.coste for ll in exp.llamadas), default=0) or 1
    for ll in exp.llamadas:
        duracion = _duracion((ll.fin or ll.inicio) - ll.inicio)
        filas.append(
            f'<tr><td><a href="#llamada-{ll.n}">{ll.n}</a></td><td>{ll.ronda}</td><td>{_hora(ll.inicio)}</td>'
            f'<td>{_e(_FASES.get(ll.fase, ll.fase))}</td><td>{_e("Capataz" if ll.agente == CAPATAZ else ll.agente)}</td>'
            f'<td><span class="chip" style="--c:{colores.get(ll.modelo, "#888")}">{_e(ll.modelo)}</span></td>'
            f'<td class="num">{duracion}</td><td class="num">{_miles(ll.tokens_entrada)}</td>'
            f'<td class="num">{_miles(ll.tokens_salida)}</td>'
            f'<td class="num"><span class="mini" style="width:{60 * ll.coste / maximo:.0f}px"></span>{_dinero(ll.coste)}'
            f'{" ⚠" if ll.error else ""}</td></tr>')
    return ('<div class="tabla"><table><thead><tr><th>#</th><th>Ronda</th><th>Hora</th><th>Fase</th><th>Quién</th>'
            '<th>Modelo</th><th>Tiempo</th><th>Tokens entrada</th><th>Tokens salida</th><th>Coste</th></tr></thead>'
            f'<tbody>{"".join(filas)}</tbody></table></div>')


def _costes(exp: Expediente, colores: dict[str, str]) -> str:
    por_modelo: dict[str, float] = {}
    por_fase: dict[str, float] = {}
    por_ronda: dict[int, float] = {}
    for ll in exp.llamadas:
        por_modelo[ll.modelo] = por_modelo.get(ll.modelo, 0) + ll.coste
        por_fase[ll.fase] = por_fase.get(ll.fase, 0) + ll.coste
        por_ronda[ll.ronda] = por_ronda.get(ll.ronda, 0) + ll.coste
    entrada = sum(ll.tokens_entrada for ll in exp.llamadas)
    salida = sum(ll.tokens_salida for ll in exp.llamadas)
    motivos = {r.n: r.motivo for r in exp.rondas}
    sin_precio = sum(ll.sin_precio for ll in exp.llamadas)
    sin_dato = sum(bool(ll.error) and not ll.tokens_entrada and not ll.tokens_salida for ll in exp.llamadas)
    huecos = ""
    if sin_precio:
        huecos += (f'<p class="aviso">Llamadas a modelos sin precio puesto: {sin_precio}. Su coste no está sumado.</p>')
    if sin_dato:
        huecos += (f'<p class="aviso">Llamadas que fallaron o se cortaron sin decir cuántos tokens gastaron: {sin_dato}. '
                   'Si el proveedor las cobra, no están sumadas.</p>')
    return (
        f'{huecos}<div class="rejilla3">'
        f'<div class="caja"><h4>Por modelo</h4>{_barras([(m, v, colores.get(m, "#888")) for m, v in por_modelo.items()], _dinero)}</div>'
        f'<div class="caja"><h4>Por fase</h4>{_barras([(_FASES.get(f, f), v, "var(--acento)") for f, v in por_fase.items()], _dinero)}</div>'
        f'<div class="caja"><h4>Por ronda</h4>{_barras([(f"{n} · {motivos.get(n, "")}", v, "var(--acento2)") for n, v in por_ronda.items()], _dinero)}</div>'
        '</div>'
        f'<p class="nota">Tokens: {_miles(entrada)} de entrada y {_miles(salida)} de salida. El coste sale de los precios '
        'que declara cada modelo en el fichero de modelos, no de la factura del proveedor.</p>')


def _contenido(contenido) -> str:
    """Un mensaje tal como se mandó. Las imágenes no se repiten: se marcan y están en la galería."""
    if isinstance(contenido, str):
        return f"<pre>{_e(contenido)}</pre>"
    trozos, texto = [], []
    for b in contenido or []:
        if b.get("type") == "image":
            texto.append("[imagen adjunta]")
        else:
            texto.append(b.get("text", ""))
    trozos.append(f"<pre>{_e(chr(10).join(texto))}</pre>")
    return "".join(trozos)


def _galeria(exp: Expediente) -> str:
    if not exp.capturas:
        return ""
    fotos = "".join(
        f'<figure class="{"movil" if c.vista == "móvil" else "escritorio"}"><img loading="lazy" alt="{_e(c.nombre)}" '
        f'src="data:{c.media_type};base64,{base64.b64encode(c.datos).decode()}"><figcaption>{_e(c.nombre)}'
        f'{"" if c.con_js else " · sin JavaScript"}</figcaption></figure>' for c in exp.capturas)
    return (f'<h3>Capturas que vio el equipo</h3><p class="nota">{_e(exp.capturas[0].url)}. Solo las ven el capataz y las '
            f'tareas que él marcó, y solo con modelos que leen imágenes.</p><div class="galeria">{fotos}</div>')


def _prompts(exp: Expediente, colores: dict[str, str]) -> str:
    partes = []
    for ll in exp.llamadas:
        mensajes = "".join(
            f'<h5>{"Petición" if m.get("role") == "user" else "Respuesta anterior del modelo"}</h5>'
            f'{_contenido(m.get("content"))}'
            for m in ll.mensajes)
        respuesta = (f'<h5>Error</h5><pre class="mal">{_e(ll.error)}</pre>' if ll.error
                     else f'<h5>Respuesta</h5><pre>{_e(ll.respuesta)}</pre>')
        partes.append(
            f'<details id="llamada-{ll.n}" class="llamada"><summary><span class="id">#{ll.n}</span> '
            f'{_hora(ll.inicio)} · ronda {ll.ronda} · {_e(_FASES.get(ll.fase, ll.fase))} · '
            f'{_e("Capataz" if ll.agente == CAPATAZ else ll.agente)} · '
            f'<span class="chip" style="--c:{colores.get(ll.modelo, "#888")}">{_e(ll.modelo)}</span> · '
            f'{_miles(ll.tokens_entrada + ll.tokens_salida)} tokens · {_dinero(ll.coste)}</summary>'
            f'<h5>Instrucciones de sistema</h5><pre>{_e(ll.sistema)}</pre>{mensajes}{respuesta}</details>')
    return "".join(partes) or '<p class="nota">No hay llamadas registradas.</p>'


def _pendientes(exp: Expediente) -> str:
    if not exp.rondas:
        return '<p class="nota">Sin rondas.</p>'
    ultima = next((r for r in reversed(exp.rondas) if r.parte), exp.rondas[-1])
    persona = [p["que"] for p in ultima.pendientes if p["quien"] == "persona"]
    equipo = [p["que"] for p in ultima.pendientes if p["quien"] == "equipo"]
    corregidos = [(r.n, p["que"]) for r in exp.rondas if r is not ultima for p in r.pendientes if p["quien"] == "equipo"]

    def lista(cosas: list[str], vacio: str) -> str:
        if not cosas:
            return f'<p class="nota">{vacio}</p>'
        return '<ul class="todo">' + "".join(f"<li><span class=caja-check></span>{_e(c)}</li>" for c in cosas) + "</ul>"

    pasados = ""
    if corregidos:
        pasados = ('<details><summary>Lo que el capataz mandó corregir en rondas anteriores</summary><ul>'
                   + "".join(f"<li>Ronda {n}: {_e(q)}</li>" for n, q in corregidos) + "</ul></details>")
    return (f'<div class="rejilla2"><div class="caja"><h4>Para ti</h4>{lista(persona, "Nada pendiente para ti.")}</div>'
            f'<div class="caja"><h4>Para el equipo</h4>{lista(equipo, "El capataz no ve nada más que corregir.")}</div></div>'
            f'<p class="nota">Según el parte de la ronda {ultima.n}.</p>{pasados}')


def _fuentes(exp: Expediente) -> str:
    if not exp.fuentes:
        return '<p class="nota">Este encargo no tenía adjuntos ni páginas web.</p>'
    return "".join(f'<details><summary>{_e(n)} · {_miles(len(c))} caracteres</summary><pre>{_e(c)}</pre></details>'
                   for n, c in exp.fuentes)


def _entrega(e: Entrega, abierta: bool = False) -> str:
    estado = "" if e.ok else ' <span class="estado e-fallido">fallida</span>'
    return (f'<details id="entrega-{_e(e.tarea.id)}" class="entrega"{" open" if abierta else ""}><summary>'
            f'<span class="id">{_e(e.tarea.id)}</span> {_e(e.tarea.titulo)} · {_e(e.tarea.rol)} · {_e(e.tarea.modelo)}'
            f' · {_miles(len(e.texto.split()))} palabras{estado}</summary><div class="md">{_md(e.texto)}</div></details>')


def generar(exp: Expediente) -> str:
    colores = _color_modelos(exp)
    tareas = sum(len(r.tareas) for r in exp.rondas)
    entrada = sum(ll.tokens_entrada for ll in exp.llamadas)
    salida = sum(ll.tokens_salida for ll in exp.llamadas)
    fin = exp.fin or max([exp.inicio, *(ll.fin for ll in exp.llamadas)])
    ultima = next((r for r in reversed(exp.rondas) if r.parte), None)
    estado = exp.estado
    finales = exp.entregas_vigentes()
    todas = [e for r in exp.rondas for e in r.entregas]
    n_pend = len(ultima.pendientes) if ultima else 0
    kpis = [("Estado", estado), ("Duración", _duracion(fin - exp.inicio)), ("Rondas", str(len(exp.rondas))),
            ("Tareas", str(tareas)), ("Llamadas", str(len(exp.llamadas))),
            ("Tokens", f"{_miles(entrada)} / {_miles(salida)}"), ("Coste", _dinero(exp.coste))]
    cortes = "".join(f'<p class="aviso">{_e(c)}</p>' for c in exp.cortes)
    fecha = datetime.fromtimestamp(exp.inicio).strftime("%d/%m/%Y %H:%M")
    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{POLITICA}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="Capataz">
<title>Encargo {exp.id} · Capataz</title>
<style>{_CSS}</style>
</head>
<body>
<header class="portada">
  <p class="marca">Capataz · informe del encargo {exp.id} · {fecha}</p>
  <h1>{_e(exp.titulo)}</h1>
  <div class="kpis">{"".join(f'<div class="kpi"><span>{_e(k)}</span><b>{_e(v)}</b></div>' for k, v in kpis)}</div>
  {cortes}
</header>
<nav class="indice">
  <a href="#resumen">Resumen</a><a href="#pedido">Qué se pidió</a><a href="#organizacion">Cómo se organizó</a>
  <a href="#trabajo">Cómo trabajaron</a><a href="#costes">Costes</a><a href="#prompts">Prompts</a>
  <a href="#pendientes">Pendientes</a><a href="#final">Informe final</a><a href="#anexo">Anexo</a>
  <span class="botones"><button type="button" data-todo="1">Abrir todo</button><button type="button" data-todo="0">Cerrar todo</button></span>
</nav>
<main>
<section id="resumen" class="destacada">
  <h2>Resumen</h2>
  <div class="parte">{_e(ultima.parte) if ultima else "El encargo no llegó al parte del capataz."}</div>
  <p class="nota">{n_pend} pendiente{"s" if n_pend != 1 else ""} · {len(finales)} entrega{"s" if len(finales) != 1 else ""} final{"es" if len(finales) != 1 else ""} · <a href="#final">ir al informe final</a></p>
</section>
<section id="pedido"><h2>1. Qué se pidió</h2><p class="nota">La conversación entera con el capataz, por rondas.</p>{_chat(exp)}{_galeria(exp)}</section>
<section id="organizacion"><h2>2. Cómo se organizó</h2><p class="nota">Lo que entendió el capataz, en qué tareas lo partió, a qué modelo fue cada una y de qué dependía.</p>{_organizacion(exp, colores)}</section>
<section id="trabajo"><h2>3. Cómo trabajaron</h2>{_cronograma(exp, colores)}{_tabla_llamadas(exp, colores)}</section>
<section id="costes"><h2>4. Costes</h2>{_costes(exp, colores)}</section>
<section id="prompts"><h2>5. Prompts</h2><p class="nota">Cada llamada tal como salió: instrucciones de sistema, lo que se le pasó y lo que contestó. Las fuentes van dentro de cada petición.</p>{_prompts(exp, colores)}</section>
<section id="pendientes"><h2>6. Pendientes</h2>{_pendientes(exp)}</section>
<section id="final" class="destacada"><h2>7. Informe final</h2>
  <p class="nota">Las entregas que ninguna ronda posterior ha sustituido, es decir, lo que queda al final del encargo.</p>
  {"".join(_entrega(e, abierta=True) for e in finales) or '<p class="nota">No hay ninguna entrega final.</p>'}
</section>
<section id="anexo"><h2>Anexo</h2>
  <h3>Fuentes</h3>{_fuentes(exp)}
  <h3>Todas las entregas</h3>{"".join(_entrega(e) for e in todas) or '<p class="nota">Sin entregas.</p>'}
</section>
</main>
<footer>Generado por Capataz el {datetime.now().strftime("%d/%m/%Y a las %H:%M")}. Los costes son los declarados en el fichero de modelos.</footer>
<script>{_JS}</script>
</body>
</html>"""


_JS = """
document.querySelectorAll('[data-todo]').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('details').forEach(d => d.open = b.dataset.todo === '1');
}));
window.addEventListener('beforeprint', () => document.querySelectorAll('details').forEach(d => d.open = true));
document.querySelectorAll('a[href^="#"]').forEach(a => a.addEventListener('click', () => {
  const destino = document.getElementById(a.getAttribute('href').slice(1));
  if (destino && destino.tagName === 'DETAILS') destino.open = true;
}));
"""

_CSS = """
:root{--fondo:#f6f4ef;--papel:#ffffff;--tinta:#1f2328;--suave:#5b6470;--linea:#e2ddd3;--acento:#3b6ea8;--acento2:#3f8f6b;
--persona:#e8f0fa;--capataz:#f1eee6;--mal:#b3443c;--bien:#2f6f4f;--medio:#a46a12;color-scheme:light}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--fondo:#16181c;--papel:#1f2227;--tinta:#e7e9ec;
--suave:#a0a8b3;--linea:#30343b;--acento:#7aa7dc;--acento2:#6cc39b;--persona:#22324a;--capataz:#2a2b2f;color-scheme:dark}}
:root[data-theme="dark"]{--fondo:#16181c;--papel:#1f2227;--tinta:#e7e9ec;--suave:#a0a8b3;--linea:#30343b;--acento:#7aa7dc;
--acento2:#6cc39b;--persona:#22324a;--capataz:#2a2b2f;color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--tinta);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
a{color:var(--acento)}
.portada{padding:32px max(16px,calc(50% - 560px)) 20px;background:var(--papel);border-bottom:1px solid var(--linea)}
.marca{margin:0;color:var(--suave);font-size:13px;letter-spacing:.02em;text-transform:uppercase}
h1{margin:6px 0 18px;font-size:clamp(22px,3vw,30px);line-height:1.2}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px}
.kpi{background:var(--fondo);border:1px solid var(--linea);border-radius:10px;padding:10px 12px}
.kpi span{display:block;font-size:12px;color:var(--suave)}.kpi b{font-size:18px}
.indice{position:sticky;top:0;z-index:5;display:flex;flex-wrap:wrap;gap:4px 14px;align-items:center;
padding:10px max(16px,calc(50% - 560px));background:color-mix(in srgb,var(--papel) 92%,transparent);
backdrop-filter:blur(6px);border-bottom:1px solid var(--linea);font-size:14px}
.indice a{text-decoration:none}.indice .botones{margin-left:auto;display:flex;gap:6px}
button{font:inherit;font-size:13px;border:1px solid var(--linea);background:var(--papel);color:var(--tinta);border-radius:6px;padding:3px 9px;cursor:pointer}
main{max-width:1120px;margin:0 auto;padding:8px 16px 40px}
section{margin:28px 0}
section.destacada{background:var(--papel);border:1px solid var(--linea);border-radius:14px;padding:4px 22px 18px}
h2{font-size:21px;margin:18px 0 8px}h3{font-size:17px;margin:18px 0 6px}h4{margin:4px 0 8px;font-size:15px}
h5{margin:14px 0 4px;font-size:13px;color:var(--suave);text-transform:uppercase;letter-spacing:.03em}
.nota{color:var(--suave);font-size:13.5px;margin:4px 0}
.aviso{background:color-mix(in srgb,var(--mal) 14%,var(--papel));border-left:4px solid var(--mal);padding:8px 12px;border-radius:6px}
.parte{white-space:pre-wrap;font-size:15.5px}
pre{white-space:pre-wrap;word-break:break-word;background:var(--fondo);border:1px solid var(--linea);border-radius:8px;
padding:10px 12px;font:12.5px/1.5 ui-monospace,"SFMono-Regular",Menlo,monospace;max-height:520px;overflow:auto;margin:4px 0}
pre.mal{border-color:var(--mal)}
details{background:var(--papel);border:1px solid var(--linea);border-radius:10px;padding:8px 12px;margin:8px 0}
details>summary{cursor:pointer;font-weight:600}details details{background:var(--fondo)}
.chat{list-style:none;padding:0;margin:0;display:flex;flex-direction:column;gap:10px}
.chat li{max-width:min(760px,92%)}.chat li small{display:block;color:var(--suave);font-size:12px;margin-bottom:2px}
.chat .persona{align-self:flex-end}.chat .persona .burbuja{background:var(--persona)}
.burbuja{white-space:pre-wrap;background:var(--capataz);border:1px solid var(--linea);border-radius:12px;padding:10px 13px}
.chat .separador{align-self:center;max-width:none;font-size:12px;color:var(--suave);text-transform:uppercase;letter-spacing:.05em;
border-top:1px solid var(--linea);padding-top:6px;width:100%;text-align:center}
.adj{margin-top:2px}
.ronda{border-left:3px solid var(--acento);padding-left:14px}
.tareas{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;margin-top:10px}
.tarea{background:var(--papel);border:1px solid var(--linea);border-radius:12px;padding:12px}
.tarea.mal{border-color:var(--mal)}.tarea header{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.tarea h4{margin:8px 0 4px}.tarea details{padding:4px 8px}.deps{margin:4px 0;font-size:13px}
.id{font:12px ui-monospace,monospace;background:var(--fondo);border:1px solid var(--linea);border-radius:5px;padding:0 5px}
.dep{font:12px ui-monospace,monospace;border:1px dashed var(--suave);border-radius:5px;padding:0 5px;margin-right:4px}
.chip{display:inline-block;font-size:12px;font-weight:600;border-radius:999px;padding:1px 9px;
background:color-mix(in srgb,var(--c) 18%,transparent);color:var(--c);border:1px solid color-mix(in srgb,var(--c) 45%,transparent)}
.estado{font-size:13px;border-radius:6px;padding:1px 7px;background:var(--fondo);border:1px solid var(--linea)}
.e-terminado{color:var(--bien);border-color:var(--bien)}.e-fallido,.e-cortada{color:var(--mal);border-color:var(--mal)}
.e-a{color:var(--medio)}
.crono{background:var(--papel);border:1px solid var(--linea);border-radius:12px;padding:12px}
.fila{display:grid;grid-template-columns:190px 1fr;gap:10px;align-items:center;min-height:30px}
.quien{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.carril{position:relative;height:24px;background:var(--fondo);border-radius:6px}
.trozo{position:absolute;top:2px;bottom:2px;border-radius:5px;color:#fff;font-size:11px;text-decoration:none;overflow:hidden;
display:flex;align-items:center;padding:0 5px;white-space:nowrap;opacity:.92}.trozo:hover{opacity:1;outline:2px solid var(--tinta)}
.trozo.error{background:repeating-linear-gradient(45deg,var(--mal),var(--mal) 5px,#d77 5px,#d77 10px)!important}
.eje .carril{background:none;height:18px}.marcas span{position:absolute;transform:translateX(-50%);font-size:11px;color:var(--suave)}
.marcas span:first-child{transform:none}.marcas span:last-child{transform:translateX(-100%)}
.leyenda{font-size:13px;color:var(--suave)}
.tabla{overflow-x:auto;margin-top:14px}
table{border-collapse:collapse;width:100%;background:var(--papel);font-size:13.5px;border:1px solid var(--linea);border-radius:10px}
th,td{padding:6px 9px;border-bottom:1px solid var(--linea);text-align:left;white-space:nowrap}
th{font-size:12px;color:var(--suave);font-weight:600}td.num{text-align:right;font-variant-numeric:tabular-nums}
.mini{display:inline-block;height:8px;background:var(--acento);border-radius:3px;margin-right:6px;vertical-align:middle}
.rejilla3{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.rejilla2{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}
.caja{background:var(--papel);border:1px solid var(--linea);border-radius:12px;padding:12px 14px}
.barra{display:grid;grid-template-columns:110px 1fr 70px;gap:8px;align-items:center;font-size:13px;margin:5px 0}
.barra .etq{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.barra .val{text-align:right;font-variant-numeric:tabular-nums}
.pista{height:12px;background:var(--fondo);border-radius:6px;overflow:hidden}.relleno{display:block;height:100%;border-radius:6px}
.todo{list-style:none;padding:0;margin:0}.todo li{display:flex;gap:10px;padding:6px 0;border-bottom:1px solid var(--linea)}
.caja-check{flex:none;width:16px;height:16px;border:2px solid var(--suave);border-radius:4px;margin-top:3px}
.galeria{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-start}
.galeria figure{margin:0;background:var(--papel);border:1px solid var(--linea);border-radius:10px;padding:6px}
.galeria .escritorio{flex:1 1 420px;max-width:560px}.galeria .movil{flex:0 1 180px}
.galeria img{display:block;width:100%;height:auto;border-radius:6px}
.galeria figcaption{font-size:12px;color:var(--suave);margin-top:4px}
.entrega>summary{font-weight:600}.md{padding:4px 6px 8px;max-width:820px}
.md table{white-space:normal}.md td,.md th{white-space:normal}
.md h1{font-size:24px}.md h2{font-size:20px}.md h3{font-size:17px}
.md blockquote{margin:8px 0;padding:4px 14px;border-left:3px solid var(--linea);color:var(--suave)}
.md code{font:13px ui-monospace,monospace;background:var(--fondo);padding:1px 4px;border-radius:4px}
.md pre code{background:none;padding:0}
footer{max-width:1120px;margin:0 auto;padding:20px 16px 40px;color:var(--suave);font-size:13px}
@media (max-width:640px){.fila{grid-template-columns:96px 1fr}.indice{flex-wrap:nowrap;overflow-x:auto;white-space:nowrap}
.indice .botones{display:none}.barra{grid-template-columns:80px 1fr 64px}}
@media print{.indice{position:static}.indice .botones{display:none}pre{max-height:none}body{background:#fff}}
"""
