"""Las capturas de pantalla, con un capturador de mentira: ni navegador ni red."""

from __future__ import annotations

import asyncio
import json

import httpx

from capataz.capturas import Captura, Capturador, ErrorCaptura, describir
from capataz.informe import generar
from capataz.lector_web import LectorWeb, Pagina, Sitio
from capataz.modelos import ModeloCompatible
from capataz.oficina import Oficina

from conftest import LISTO, ModeloGuion, plan, tarea

JPEG = b"\xff\xd8\xff\xe0falso"


def capturas(con_js: bool = True) -> list[Captura]:
    return [Captura("https://ana.invalid/", "escritorio", 1, 1440, 900, JPEG, con_js),
            Captura("https://ana.invalid/", "móvil", 1, 780, 1688, JPEG, con_js)]


class LectorFalso:
    async def leer_sitio(self, url, max_paginas):
        return Sitio(url, [Pagina(url, "Portada", texto="Texto de la portada inventada " * 10)])


class CapturadorFalso:
    def __init__(self, fallo: str = "", con_js: bool = True):
        self.fallo, self.con_js, self.pedidas = fallo, con_js, []

    async def capturar(self, url):
        self.pedidas.append(url)
        if self.fallo:
            raise ErrorCaptura(self.fallo)
        return capturas(self.con_js)


def imagenes(contenido) -> int:
    return sum(1 for b in contenido if b.get("type") == "image") if isinstance(contenido, list) else 0


def test_las_capturas_llegan_al_capataz_y_solo_a_las_tareas_marcadas():
    async def prueba():
        ve = ModeloGuion("ve", afinar=LISTO, revisar=json.dumps({"parte": "Hecho.", "pendientes": []}),
                         planificar=plan(tarea("diseno", modelo="ve", capturas=True), tarea("textos", modelo="ve"),
                                         tarea("ciego", modelo="ciego", capturas=True)))
        ve.ve_imagenes = True
        ciego = ModeloGuion("ciego")
        capturador = CapturadorFalso()
        oficina = Oficina({"ve": ve, "ciego": ciego}, "ve", lector=LectorFalso(), capturador=capturador)
        oficina.recibir("Mira el diseño de https://ana.invalid/")
        await oficina.esperar()

        assert capturador.pedidas == ["https://ana.invalid/"]
        exp = oficina.expedientes[0]
        assert len(exp.capturas) == 2
        assert any("He sacado 2 capturas" in c["texto"] for c in exp.chat)
        por_fase = {}
        for f, s, m in ve.llamadas:
            por_fase.setdefault(f, []).append((s, m[0]["content"]))
        assert imagenes(por_fase["afinar"][0][1]) == 2
        assert imagenes(por_fase["planificar"][0][1]) == 2
        assert "Tienes 2 capturas de pantalla" in por_fase["planificar"][0][0]
        assert "ve: pruebas (ve imágenes)" in por_fase["planificar"][0][0]
        trabajos = {s.split("Eres ")[1].split(" en un")[0]: c for s, c in por_fase["trabajar"]}
        assert imagenes(trabajos["Rol diseno"]) == 2 and isinstance(trabajos["Rol textos"], str)
        assert imagenes(por_fase["revisar"][0][1]) == 2   # alguna tarea las vio, el revisor también
        # el modelo que no ve imágenes recibe el aviso en texto
        ciego_recibe = ciego.llamadas[0][2][0]["content"]
        assert isinstance(ciego_recibe, str) and "tu modelo no ve imágenes" in ciego_recibe
        # la fuente describe las capturas para todos
        assert "Capturas de pantalla de https://ana.invalid/" in json.dumps(exp.fuentes, ensure_ascii=False)
        return exp

    exp = asyncio.run(prueba())
    pagina = generar(exp)
    assert pagina.count('src="data:image/jpeg;base64,') == 2       # la galería
    assert "[imagen adjunta]" in pagina                             # en los prompts, solo la marca
    assert "Ve las capturas de la web" in pagina


def test_si_las_capturas_fallan_se_sigue_con_el_texto():
    async def prueba():
        oficina = Oficina({"guion": ModeloGuion(afinar=LISTO)}, "guion", lector=LectorFalso(),
                          capturador=CapturadorFalso("el navegador ha fallado"))
        oficina.recibir("Mira https://ana.invalid/")
        await oficina.esperar()
        exp = oficina.expedientes[0]
        assert exp.capturas == [] and exp.rondas[0].entregas
        assert any("No he podido sacar capturas" in c["texto"] for c in exp.chat)

    asyncio.run(prueba())


def test_sin_javascript_se_dice():
    assert "Se hicieron sin JavaScript" in describir(capturas(con_js=False))
    assert "JavaScript, porque" not in describir(capturas())


def test_la_api_compatible_recibe_las_imagenes_en_su_formato():
    visto = {}

    def responder(peticion: httpx.Request) -> httpx.Response:
        visto.update(json.loads(peticion.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    modelo = ModeloCompatible("local", "http://modelo.invalid/v1", "m", imagenes=True,
                              cliente=httpx.AsyncClient(transport=httpx.MockTransport(responder)))
    contenido = [{"type": "text", "text": "Captura:"}, capturas()[0].bloque(), {"type": "text", "text": "Opina."}]
    asyncio.run(modelo.responder("sistema", [{"role": "user", "content": contenido}]))
    bloques = visto["messages"][1]["content"]
    assert bloques[1]["type"] == "image_url"
    assert bloques[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert bloques[2] == {"type": "text", "text": "Opina."}


def test_el_capturador_no_abre_direcciones_locales():
    async def resolver(host, puerto):
        return ["127.0.0.1"]

    capturador = Capturador(LectorWeb(httpx.AsyncClient(), resolver))

    async def prueba():
        try:
            await capturador.capturar("https://ana.invalid/")
        except ErrorCaptura as e:
            return str(e)
        return "sin error"

    assert asyncio.run(prueba()) == "la dirección no es pública"
