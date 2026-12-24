"""Capturas de pantalla de una web, en escritorio y en móvil, para que el equipo vea cómo es.

Abre la página pedida con un Chromium sin ventana (Playwright), en un perfil nuevo y vacío: sin las cookies ni las
sesiones de nadie. Todas sus conexiones salen por un túnel de la oficina que solo llega a direcciones públicas
(`tunel.py`), así que la página no puede tocar la propia máquina ni la red local, tampoco con una redirección. Sin
service workers, sin descargas y sin websockets.

El navegador ejecuta el JavaScript de la web solo si arranca aislado (el sandbox de Chromium). Si el sistema no deja
aislarlo, como pasa en Ubuntu con AppArmor restringiendo los espacios de nombres sin privilegios, abre la página sin
JavaScript y lo dice: lo que la web pinte con JS no sale en la captura.
"""

from __future__ import annotations

import asyncio
import base64
import re
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlsplit

from .lector_web import ErrorWeb, LectorWeb
from .tunel import Tunel

VISTAS = (
    # nombre, ancho, alto, escala, móvil, pantallas que se capturan
    ("escritorio", 1440, 900, 1, False, 3),
    ("móvil", 390, 844, 2, True, 2),
)
CALIDAD_JPEG = 70
SEGUNDOS_CARGA = 30
PAUSA_TRAS_CARGAR = 1.5   # animaciones de entrada
SIN_UDP = "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"   # WebRTC no iría por el túnel


@dataclass
class Captura:
    url: str
    vista: str          # escritorio o móvil
    pantalla: int       # 1 es lo primero que se ve; 2, al bajar una pantalla…
    ancho: int
    alto: int
    datos: bytes        # JPEG
    con_js: bool = True

    @property
    def media_type(self) -> str:
        return "image/jpeg"

    def bloque(self) -> dict:
        """El bloque de imagen de un mensaje (formato de la API de Anthropic, que es el interno de la oficina)."""
        return {"type": "image", "source": {"type": "base64", "media_type": self.media_type,
                                            "data": base64.b64encode(self.datos).decode()}}

    @property
    def nombre(self) -> str:
        return f"{self.vista}, pantalla {self.pantalla}"


class ErrorCaptura(RuntimeError):
    """No se ha podido capturar la página."""


class Capturador:
    def __init__(self, lector: LectorWeb | None = None, tunel: Callable[..., Tunel] = Tunel):
        self._lector = lector or LectorWeb()   # solo para comprobar que cada dirección es pública
        self._tunel = tunel
        self._publicos: dict[str, bool] = {}
        self.sandbox: bool | None = None       # se sabe al primer arranque

    async def _publica(self, url: str) -> bool:
        partes = urlsplit(url)
        if partes.scheme in {"data", "blob", "about"}:
            return True
        clave = f"{partes.scheme}://{partes.hostname}:{partes.port}"
        if clave not in self._publicos:
            try:
                await self._lector._comprobar(url)
                self._publicos[clave] = True
            except ErrorWeb:
                self._publicos[clave] = False
        return self._publicos[clave]

    async def capturar(self, url: str) -> list[Captura]:
        try:
            from playwright.async_api import Error as ErrorPlaywright
            from playwright.async_api import async_playwright
        except ImportError as e:   # pragma: no cover - va en las dependencias
            raise ErrorCaptura("falta Playwright en el entorno") from e
        if not await self._publica(url):
            raise ErrorCaptura("la dirección no es pública")
        try:
            async with self._tunel(self._lector._resolver) as tunel, async_playwright() as p:
                navegador = await self._arrancar(p, tunel.servidor)
                try:
                    capturas: list[Captura] = []
                    for vista in VISTAS:
                        capturas.extend(await self._vista(navegador, url, *vista))
                    return capturas
                finally:
                    await navegador.close()
        except ErrorPlaywright as e:
            primera = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
            raise ErrorCaptura(f"el navegador ha fallado ({primera[:160]})") from e

    async def _arrancar(self, p, servidor: str):
        opciones = {"proxy": {"server": servidor}, "args": [SIN_UDP]}
        if self.sandbox is not False:
            try:
                navegador = await p.chromium.launch(chromium_sandbox=True, **opciones)
                self.sandbox = True
                return navegador
            except Exception:
                self.sandbox = False
        return await p.chromium.launch(chromium_sandbox=False, **opciones)

    async def _vista(self, navegador, url: str, vista: str, ancho: int, alto: int, escala: int, movil: bool,
                     pantallas: int) -> list[Captura]:
        con_js = bool(self.sandbox)
        contexto = await navegador.new_context(
            viewport={"width": ancho, "height": alto}, device_scale_factor=escala, is_mobile=movil, has_touch=movil,
            java_script_enabled=con_js, accept_downloads=False, service_workers="block", locale="es-ES")
        try:
            async def filtrar(ruta):   # primera barrera; no ve las redirecciones, que las para el túnel
                if await self._publica(ruta.request.url):
                    await ruta.continue_()
                else:
                    await ruta.abort("blockedbyclient")

            await contexto.route("**/*", filtrar)
            await contexto.route_web_socket(re.compile(".*"), lambda ws: ws.close())
            pagina = await contexto.new_page()
            await pagina.goto(url, wait_until="load", timeout=SEGUNDOS_CARGA * 1000)
            if not await self._publica(pagina.url):
                raise ErrorCaptura("la página ha acabado en una dirección no pública")
            await asyncio.sleep(PAUSA_TRAS_CARGAR)
            alto_total = await pagina.evaluate("document.documentElement.scrollHeight") if con_js else None
            capturas = []
            for n in range(pantallas):
                y = n * alto
                if alto_total is not None and n and y >= alto_total:
                    break
                if con_js:
                    await pagina.evaluate(f"window.scrollTo(0, {y})")
                    await asyncio.sleep(0.4)
                    datos = await pagina.screenshot(type="jpeg", quality=CALIDAD_JPEG)
                else:   # sin JS no se puede desplazar: se recorta la página entera
                    datos = await pagina.screenshot(type="jpeg", quality=CALIDAD_JPEG, full_page=True,
                                                    clip={"x": 0, "y": y, "width": ancho, "height": alto})
                capturas.append(Captura(pagina.url, vista, n + 1, ancho * escala, alto * escala, datos, con_js))
            return capturas
        finally:
            await contexto.close()


def describir(capturas: list[Captura]) -> str:
    """El texto que acompaña a las capturas en una fuente."""
    if not capturas:
        return ""
    vistas = {}
    for c in capturas:
        vistas.setdefault(c.vista, []).append(c)
    partes = [f"{len(v)} de {nombre} ({v[0].ancho // (2 if nombre == 'móvil' else 1)} px de ancho)"
              for nombre, v in vistas.items()]
    texto = (f"Capturas de pantalla de {capturas[0].url}: " + ", ".join(partes) +
             ". Cada una es una pantalla, empezando por lo primero que se ve al entrar. Muestran el diseño, los colores, "
             "las imágenes y la tipografía, pero no las animaciones, la velocidad ni lo que pasa al pulsar.")
    if not capturas[0].con_js:
        texto += (" Se hicieron sin JavaScript, porque el navegador no pudo arrancar aislado: lo que la web pinte con "
                  "JavaScript (animaciones de entrada, menús, contenido cargado después) puede faltar o verse distinto.")
    return texto
