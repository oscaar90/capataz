"""El lector de webs con un servidor de mentira: ninguna prueba sale a la red."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from capataz.lector_web import ErrorWeb, LectorWeb, Sitio, Pagina, buscar_direcciones, html_a_pagina, sitio_como_fuente
from capataz.oficina import Oficina

from conftest import LISTO, ModeloGuion, plan, tarea

PORTADA = """<!doctype html><html><head><title>Ana Inventada · Sistemas</title>
<meta name="description" content="Administración de sistemas para pymes.">
<style>body{color:red}</style><script>var secreto = 1;</script></head>
<body><nav><a href="#servicios">Servicios</a><a href="/sobre/">Sobre mí</a></nav>
<h1>Arreglo lo que falla</h1><p>Copias, redes y <b>servidores</b>.</p>
<ul><li>Uno</li><li>Dos</li></ul><img src="a.png" alt="Foto de Ana">
<a href="/precios">Precios</a><a href="/folleto.pdf">Folleto</a><a href="mailto:ana@ejemplo.invalid">Escríbeme</a>
<a href="https://otra.invalid/">Fuera</a><a href="/roto">Roto</a></body></html>"""


def servidor(paginas: dict[str, tuple[int, str, str] | tuple[int, dict]]):
    visitas: list[str] = []

    def responder(peticion: httpx.Request) -> httpx.Response:
        visitas.append(str(peticion.url))
        dato = paginas.get(str(peticion.url))
        if dato is None:
            return httpx.Response(404)
        if isinstance(dato[1], dict):
            return httpx.Response(dato[0], headers=dato[1])
        codigo, tipo, cuerpo = dato
        return httpx.Response(codigo, headers={"content-type": tipo}, content=cuerpo.encode())

    return httpx.MockTransport(responder), visitas


def lector(transporte, ips: dict[str, str] | None = None) -> LectorWeb:
    async def resolver(host: str, puerto: int) -> list[str]:
        return [(ips or {}).get(host, "93.184.215.14")]   # una dirección pública inventada
    return LectorWeb(httpx.AsyncClient(transport=transporte), resolver)


HTML = "text/html; charset=utf-8"


def test_busca_las_direcciones_del_mensaje_sin_la_puntuacion():
    texto = "Mira https://ana.invalid/. Y también www.otra.invalid/precios, o (http://tres.invalid). Repito https://ana.invalid/."
    assert buscar_direcciones(texto) == ["https://ana.invalid/", "https://www.otra.invalid/precios",
                                         "http://tres.invalid"]
    assert buscar_direcciones("sin direcciones, ana.invalid no cuenta") == []


def test_pasa_el_html_a_texto_con_titulos_listas_y_enlaces():
    p = html_a_pagina(PORTADA, "https://ana.invalid/")
    assert p.titulo == "Ana Inventada · Sistemas"
    assert p.descripcion == "Administración de sistemas para pymes."
    assert "# Arreglo lo que falla" in p.texto
    assert "Copias, redes y servidores." in p.texto
    assert "- Uno" in p.texto and "[imagen: Foto de Ana]" in p.texto
    assert "Servicios Sobre mí" in p.texto   # enlaces seguidos en el HTML, separados en el texto
    assert "secreto" not in p.texto and "color" not in p.texto
    destinos = dict((d, n) for n, d in p.enlaces)
    assert destinos["https://ana.invalid/sobre/"] == "Sobre mí"
    assert destinos["mailto:ana@ejemplo.invalid"] == "Escríbeme"


def test_lee_la_pagina_y_las_de_su_sitio():
    transporte, visitas = servidor({
        "https://ana.invalid/": (200, HTML, PORTADA),
        "https://ana.invalid/sobre/": (200, HTML, "<h1>Sobre mí</h1><p>Quince años.</p>"),
        "https://ana.invalid/precios": (301, {"location": "/tarifas"}),
        "https://ana.invalid/tarifas": (200, HTML, "<p>Desde 40 € la hora.</p>"),
        "https://ana.invalid/roto": (302, {"location": "https://agenda.invalid/reserva"}),
    })
    sitio = asyncio.run(lector(transporte).leer_sitio("https://ana.invalid/"))
    assert [p.url for p in sitio.paginas] == ["https://ana.invalid/", "https://ana.invalid/sobre/",
                                              "https://ana.invalid/tarifas"]
    assert sitio.fuera == [("https://ana.invalid/roto", "https://agenda.invalid/reserva")]
    # ni el PDF ni el sitio ajeno ni el ancla de la propia portada
    assert not any("folleto" in v or "otra.invalid" in v or "agenda" in v or "#" in v for v in visitas)
    fuente = sitio_como_fuente(sitio)
    assert "Desde 40 € la hora." in fuente and "Quince años." in fuente
    assert "JavaScript" in fuente   # avisa de lo que no se ve
    assert "https://ana.invalid/roto → https://agenda.invalid/reserva" in fuente


def test_respeta_el_tope_de_paginas():
    transporte, _ = servidor({
        "https://ana.invalid/": (200, HTML, PORTADA),
        "https://ana.invalid/sobre/": (200, HTML, "<p>Sobre mí</p>"),
    })
    sitio = asyncio.run(lector(transporte).leer_sitio("https://ana.invalid/", max_paginas=1))
    assert len(sitio.paginas) == 1


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1", "fd00::1",
                                "::ffff:127.0.0.1"])
def test_no_abre_la_propia_maquina_ni_la_red_local(ip):
    transporte, visitas = servidor({})
    with pytest.raises(ErrorWeb, match="red privada"):
        asyncio.run(lector(transporte, {"ana.invalid": ip}).bajar("https://ana.invalid/"))
    assert visitas == []


def test_no_sigue_una_redireccion_a_la_red_local():
    transporte, visitas = servidor({"https://ana.invalid/": (302, {"location": "http://router.invalid/admin"})})
    with pytest.raises(ErrorWeb, match="red privada"):
        asyncio.run(lector(transporte, {"router.invalid": "192.168.1.1"}).bajar("https://ana.invalid/"))
    assert visitas == ["https://ana.invalid/"]


def test_rechaza_lo_que_no_es_una_pagina_y_otros_esquemas():
    transporte, _ = servidor({"https://ana.invalid/f": (200, "application/zip", "PK")})
    with pytest.raises(ErrorWeb, match="no es una página"):
        asyncio.run(lector(transporte).bajar("https://ana.invalid/f"))
    with pytest.raises(ErrorWeb, match="http o https"):
        asyncio.run(lector(transporte).bajar("file:///etc/passwd"))


def test_la_oficina_lee_la_web_del_encargo_y_se_la_pasa_al_equipo():
    class LectorFalso:
        def __init__(self):
            self.pedidas = []

        async def leer_sitio(self, url, max_paginas):
            self.pedidas.append((url, max_paginas))
            if "rota" in url:
                raise ErrorWeb("no responde (ConnectError)")
            return Sitio(url, [Pagina(url, "Portada", texto="Texto de la portada inventada " * 10),
                               Pagina(url + "sobre/", texto="Quince años de sistemas")])

    async def prueba():
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a")))
        falso = LectorFalso()
        oficina = Oficina({"guion": modelo}, "guion", lector=falso)
        oficina.recibir("Analiza https://ana.invalid/ y https://rota.invalid/.")
        await oficina.esperar()

        assert [u for u, _ in falso.pedidas] == ["https://ana.invalid/", "https://rota.invalid/"]
        assert oficina.paginas_leidas == 2
        chat = [c["texto"] for c in oficina.bus.de_tipo("chat") if c["de"] == "capataz"]
        assert any("He leído https://ana.invalid/ y 1 página más" in t for t in chat)
        assert any("No he podido leer https://rota.invalid/" in t for t in chat)
        assert "leyendo" in [e["estado"] for e in oficina.bus.de_tipo("estado") if e["id"] == "capataz"]
        for fase in ("afinar", "trabajar", "revisar"):
            contenido = next(m[0]["content"] for f, _, m in modelo.llamadas if f == fase)
            assert "Quince años de sistemas" in contenido, fase
            assert "no responde (ConnectError)" in contenido, fase

    asyncio.run(prueba())


def test_sin_lector_no_se_abre_nada_y_el_tope_corta():
    class LectorFalso:
        async def leer_sitio(self, url, max_paginas):
            return Sitio(url, [Pagina(url, texto="x") for _ in range(max_paginas)])

    async def prueba():
        sin = Oficina({"guion": ModeloGuion(afinar=LISTO)}, "guion")
        sin.recibir("Mira https://ana.invalid/")
        await sin.esperar()
        assert "ana.invalid" not in json.dumps(sin.bus.de_tipo("chat")[1:])

        from capataz.oficina import Topes
        con = Oficina({"guion": ModeloGuion(afinar=LISTO)}, "guion", lector=LectorFalso(),
                      topes=Topes(paginas_web=8))
        con.recibir("Mira https://a.invalid/ y https://b.invalid/")
        await con.esperar()
        assert con.paginas_leidas == 8
        assert any("No abro https://b.invalid/" in c["texto"] for c in con.bus.de_tipo("chat"))

    asyncio.run(prueba())


def test_el_lector_de_verdad_se_construye():
    """El cliente por defecto, el que usa la oficina al arrancar (sin abrir ninguna conexión)."""
    async def prueba():
        lector_real = LectorWeb()
        await lector_real._cliente.aclose()
    asyncio.run(prueba())
