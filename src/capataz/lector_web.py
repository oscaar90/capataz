"""Lectura de las páginas web que la persona pide en su mensaje.

La oficina, no el modelo, descarga cada dirección que la persona escribe (con `http://`, `https://` o `www.`) y las
páginas de ese mismo sitio enlazadas desde ella, les saca el texto y lo pasa al equipo como una fuente más, igual que un
adjunto. Ningún modelo decide qué se abre.

Solo se abren direcciones públicas: se rechaza cualquier nombre que apunte a la propia máquina o a la red local, también
después de cada redirección y al conectar, para que una web no pueda hacer que la oficina lea su propia API o un router.
Se lee el HTML tal como llega: lo que una página pinta con JavaScript no aparece, y eso se dice.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Awaitable, Callable
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx

MAX_DIRECCIONES = 5           # direcciones de un mismo mensaje que se leen
MAX_PAGINAS_SITIO = 8         # la página pedida y las de su sitio enlazadas desde ella
MAX_BYTES_PAGINA = 2_000_000  # lo que pase de aquí no se descarga
MAX_CARACTERES_PAGINA = 15_000
MAX_CARACTERES_SITIO = 40_000
MAX_REDIRECCIONES = 5
SEGUNDOS_PAGINA = 15
AGENTE = "Capataz/0.1 (lee paginas a peticion de su usuario)"   # solo ASCII: va en una cabecera

_DIRECCION = re.compile(r"(?:https?://|www\.)[^\s<>\"'«»()\[\]{}|\\^`]+", re.IGNORECASE)
_TIPOS_HTML = ("text/html", "application/xhtml+xml")
_NO_SON_PAGINAS = {
    ".7z", ".avi", ".css", ".csv", ".doc", ".docx", ".exe", ".gif", ".gz", ".ico", ".jpeg", ".jpg", ".js", ".json",
    ".mov", ".mp3", ".mp4", ".pdf", ".png", ".ppt", ".pptx", ".rar", ".rss", ".svg", ".tar", ".webm", ".webp",
    ".woff", ".woff2", ".xls", ".xlsx", ".xml", ".zip",
}

Resolver = Callable[[str, int], Awaitable[list[str]]]


class ErrorWeb(RuntimeError):
    """No se ha podido leer una dirección. El texto se le enseña a la persona."""


class FueraDelSitio(ErrorWeb):
    """Un enlace del sitio redirige a otro sitio, que no se lee."""

    def __init__(self, destino: str):
        super().__init__(f"redirige a otro sitio: {destino}")
        self.destino = destino


@dataclass
class Pagina:
    url: str
    titulo: str = ""
    descripcion: str = ""
    texto: str = ""
    enlaces: list[tuple[str, str]] = field(default_factory=list)   # (texto del enlace, dirección absoluta)


@dataclass
class Sitio:
    pedida: str
    paginas: list[Pagina] = field(default_factory=list)
    fallos: list[tuple[str, str]] = field(default_factory=list)    # (dirección, motivo)
    fuera: list[tuple[str, str]] = field(default_factory=list)     # enlaces del sitio que redirigen a otro: (enlace, destino)


def buscar_direcciones(texto: str) -> list[str]:
    """Las direcciones web de un mensaje, sin repetir y sin la puntuación que las cierra."""
    vistas: list[str] = []
    for bruta in _DIRECCION.findall(texto):
        url = bruta.rstrip(".,;:!?¡¿»”’")
        if url.lower().startswith("www."):
            url = "https://" + url
        if urlsplit(url).hostname and url not in vistas:
            vistas.append(url)
    return vistas[:MAX_DIRECCIONES]


async def resolver_sistema(host: str, puerto: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, puerto, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _es_publica(ip: str) -> bool:
    try:
        direccion = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(direccion, ipaddress.IPv6Address) and direccion.ipv4_mapped:
        direccion = direccion.ipv4_mapped
    return direccion.is_global and not direccion.is_multicast


def _mismo_sitio(a: str, b: str) -> bool:
    def host(url: str) -> str:
        return (urlsplit(url).hostname or "").removeprefix("www.")
    return host(a) == host(b)


def _clave(url: str) -> str:
    """Para no leer dos veces la misma página: sin fragmento y sin barra final."""
    return urldefrag(url)[0].rstrip("/")


class _Extractor(HTMLParser):
    SALTAR = {"script", "style", "noscript", "svg", "template", "iframe", "object", "canvas"}
    BLOQUES = {"address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt", "figcaption", "figure",
               "footer", "form", "header", "hr", "label", "main", "nav", "ol", "p", "pre", "section", "table", "td",
               "th", "tr", "ul"}
    TITULOS = {"h1", "h2", "h3", "h4", "h5", "h6"}
    SEPARAR = {"a", "button", "span", "small", "option"}   # en línea, pero suelen ir pegados sin espacio en el HTML

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.partes: list[str] = []
        self.saltando = 0
        self.en_titulo = False
        self.titulo = ""
        self.descripcion = ""
        self.enlaces: list[tuple[str, str]] = []
        self._enlace: tuple[str, int] | None = None

    def _absoluta(self, href: str) -> str:
        """La dirección completa de un enlace. Vacía si está mal escrito (`http://[foo`): uno roto no tira la página."""
        try:
            return urljoin(self.base, href) if href else ""
        except ValueError:
            return ""

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "title":
            self.en_titulo = True
            return
        if tag == "meta":
            nombre = (a.get("name") or a.get("property") or "").lower()
            if nombre in {"description", "og:description"} and not self.descripcion:
                self.descripcion = " ".join(a.get("content", "").split())
            return
        if tag == "base" and a.get("href"):
            self.base = self._absoluta(a["href"]) or self.base
            return
        if tag in self.SALTAR:
            self.saltando += 1
            return
        if self.saltando:
            return
        if tag in self.TITULOS:
            self.partes.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.partes.append("\n- ")
        elif tag in self.BLOQUES:
            self.partes.append("\n")
        elif tag == "img" and a.get("alt", "").strip():
            self.partes.append(f" [imagen: {' '.join(a['alt'].split())}] ")
        elif tag in {"input", "textarea", "select"} and a.get("type", "").lower() not in {"hidden", "submit"}:
            nombre = a.get("placeholder") or a.get("aria-label") or a.get("name") or a.get("type") or tag
            self.partes.append(f" [campo: {' '.join(nombre.split())}] ")
        elif tag in self.SEPARAR:
            self.partes.append(" ")
        if tag == "a" and (destino := self._absoluta(a.get("href", "").strip())):
            self._enlace = (destino, len(self.partes))

    def handle_endtag(self, tag):
        if tag == "title":
            self.en_titulo = False
            return
        if tag in self.SALTAR:
            self.saltando = max(0, self.saltando - 1)
            return
        if self.saltando:
            return
        if tag == "a" and self._enlace:
            url, desde = self._enlace
            self.enlaces.append((" ".join("".join(self.partes[desde:]).split()), url))
            self._enlace = None
        if tag in self.TITULOS or tag in self.BLOQUES or tag == "li":
            self.partes.append("\n")
        elif tag in self.SEPARAR:
            self.partes.append(" ")

    def handle_data(self, data):
        if self.en_titulo:
            self.titulo += data
        elif not self.saltando:
            self.partes.append(data)


def html_a_pagina(html: str, url: str) -> Pagina:
    """El texto legible de un HTML: títulos marcados con #, listas con guiones, enlaces aparte."""
    extractor = _Extractor(url)
    extractor.feed(html)
    extractor.close()
    lineas = [" ".join(linea.split()) for linea in "".join(extractor.partes).splitlines()]
    texto = re.sub(r"\n{3,}", "\n\n", "\n".join(lineas)).strip()
    texto = re.sub(r"^- *$\n?", "", texto, flags=re.MULTILINE)
    enlaces: list[tuple[str, str]] = []
    vistos: set[str] = set()
    for nombre, destino in extractor.enlaces:
        if urlsplit(destino).scheme in {"http", "https", "mailto", "tel"} and destino not in vistos:
            vistos.add(destino)
            enlaces.append((nombre, destino))
    return Pagina(url, " ".join(extractor.titulo.split()), extractor.descripcion, texto, enlaces)


class LectorWeb:
    def __init__(self, cliente: httpx.AsyncClient | None = None, resolver: Resolver = resolver_sistema):
        # Sin proxies del entorno: se quiere saber a qué máquina se conecta de verdad.
        self._cliente = cliente or httpx.AsyncClient(timeout=SEGUNDOS_PAGINA, trust_env=False,
                                                     headers={"User-Agent": AGENTE})
        self._resolver = resolver

    async def _comprobar(self, url: str) -> None:
        partes = urlsplit(url)
        if partes.scheme not in {"http", "https"}:
            raise ErrorWeb("solo se abren direcciones http o https")
        if not partes.hostname or partes.username or partes.password:
            raise ErrorWeb("la dirección no es válida")
        try:
            puerto = partes.port or (443 if partes.scheme == "https" else 80)
            ips = await self._resolver(partes.hostname, puerto)
        except (OSError, ValueError) as e:
            raise ErrorWeb(f"no existe el nombre {partes.hostname}") from e
        if not ips or not all(_es_publica(ip) for ip in ips):
            raise ErrorWeb(f"{partes.hostname} apunta a la propia máquina o a una red privada; no se abre")

    async def bajar(self, url: str, sitio: str = "") -> Pagina:
        """Una página, siguiendo redirecciones y comprobando cada salto. Con `sitio`, no sale de ese sitio."""
        for _ in range(MAX_REDIRECCIONES + 1):
            if sitio and not _mismo_sitio(url, sitio):
                raise FueraDelSitio(url)
            await self._comprobar(url)
            try:
                async with self._cliente.stream("GET", url, follow_redirects=False) as r:
                    flujo = r.extensions.get("network_stream")
                    conectado = flujo.get_extra_info("server_addr") if flujo else None
                    if conectado and not _es_publica(str(conectado[0])):   # el nombre cambió entre medias
                        raise ErrorWeb("la conexión ha acabado en una dirección privada; no se lee")
                    if r.is_redirect and r.headers.get("location"):
                        url = urljoin(url, r.headers["location"])
                        continue
                    if r.status_code != 200:
                        raise ErrorWeb(f"el servidor devolvió {r.status_code}")
                    tipo = r.headers.get("content-type", "").split(";")[0].strip().lower()
                    if tipo not in _TIPOS_HTML and tipo != "text/plain":
                        raise ErrorWeb(f"no es una página web ({tipo or 'sin tipo'})")
                    datos = bytearray()
                    async for trozo in r.aiter_bytes():
                        datos += trozo
                        if len(datos) >= MAX_BYTES_PAGINA:
                            break
                    texto = bytes(datos[:MAX_BYTES_PAGINA]).decode(r.encoding or "utf-8", errors="replace")
                    final = str(r.url)
            except httpx.TimeoutException as e:
                raise ErrorWeb(f"tarda más de {SEGUNDOS_PAGINA} s en contestar") from e
            except httpx.HTTPError as e:
                raise ErrorWeb(f"no responde ({type(e).__name__})") from e
            if tipo == "text/plain":
                return Pagina(final, texto=texto.strip())
            return html_a_pagina(texto, final)
        raise ErrorWeb(f"más de {MAX_REDIRECCIONES} redirecciones")

    async def leer_sitio(self, url: str, max_paginas: int = MAX_PAGINAS_SITIO) -> Sitio:
        """La página pedida y, si queda cupo, las de su mismo sitio enlazadas desde ella. Falla si la pedida falla."""
        sitio = Sitio(url)
        portada = await self.bajar(url)
        sitio.paginas.append(portada)
        vistas = {_clave(url), _clave(portada.url)}
        for _, destino in portada.enlaces:
            if len(sitio.paginas) >= max_paginas:
                break
            destino = urldefrag(destino)[0]
            ruta = urlsplit(destino).path.lower()
            if (urlsplit(destino).scheme not in {"http", "https"} or not _mismo_sitio(destino, portada.url)
                    or _clave(destino) in vistas or any(ruta.endswith(ext) for ext in _NO_SON_PAGINAS)):
                continue
            vistas.add(_clave(destino))
            try:
                pagina = await self.bajar(destino, sitio=portada.url)
            except FueraDelSitio as e:
                sitio.fuera.append((destino, e.destino))
                continue
            except ErrorWeb as e:
                sitio.fallos.append((destino, str(e)))
                continue
            if _clave(pagina.url) not in vistas or _clave(pagina.url) == _clave(destino):
                vistas.add(_clave(pagina.url))
                sitio.paginas.append(pagina)
        return sitio


def _recortar(texto: str, maximo: int) -> str:
    if len(texto) <= maximo:
        return texto
    return texto[:maximo] + f"\n[recortado: tiene {len(texto)} caracteres]"


def sitio_como_fuente(sitio: Sitio) -> str:
    """El texto que recibe el equipo: cada página con su título, descripción, texto y enlaces."""
    bloques = [
        f"Páginas leídas por la oficina a partir de {sitio.pedida} ({len(sitio.paginas)}). Es el HTML tal como lo "
        "sirve el servidor, pasado a texto: no se ven el diseño, los colores ni las imágenes (solo su texto "
        "alternativo), ni lo que la página carga después con JavaScript."
    ]
    for p in sitio.paginas:
        partes = [f"=== Página: {p.url}"]
        if p.titulo:
            partes.append(f"Título: {p.titulo}")
        if p.descripcion:
            partes.append(f"Descripción para buscadores: {p.descripcion}")
        if len(p.texto) < 200:
            partes.append("[Esta página trae muy poco texto en su HTML; puede que lo cargue con JavaScript.]")
        partes.append(_recortar(p.texto, MAX_CARACTERES_PAGINA))
        if p.enlaces:
            partes.append("Enlaces:\n" + "\n".join(f"- {nombre or '(sin texto)'} → {destino}"
                                                    for nombre, destino in p.enlaces))
        bloques.append("\n".join(partes))
    if sitio.fuera:
        bloques.append("Enlaces del sitio que redirigen a otro sitio (no se han leído):\n"
                       + "\n".join(f"- {u} → {destino}" for u, destino in sitio.fuera))
    if sitio.fallos:
        bloques.append("No se pudieron leer:\n" + "\n".join(f"- {u}: {motivo}" for u, motivo in sitio.fallos))
    return _recortar("\n\n".join(bloques), MAX_CARACTERES_SITIO)
