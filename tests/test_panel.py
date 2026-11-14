from __future__ import annotations

import asyncio
import time

from fastapi.testclient import TestClient

from capataz.demo import ModeloDemo
from capataz.modelos import ErrorModelo
from capataz.oficina import Oficina
from capataz.registro import Registro
from capataz.web import crear_app

from conftest import LlaveroDeMentira, ModeloGuion, fabrica_de_mentira

HOSTS = ("testserver",)
FICHA = {"nombre": "uno", "tipo": "claude", "modelo": "modelo-inventado", "clave_env": "CLAVE_DE_PRUEBA",
         "para": "pruebas", "precio_entrada": 4, "precio_salida": 20, "clave": "clave-inventada"}
LOCAL = {"nombre": "dos", "url": "http://127.0.0.1:9/v1", "modelo": "m"}


def app(tmp_path, fabrica=fabrica_de_mentira, **claves):
    registro = Registro(tmp_path / "modelos.toml", LlaveroDeMentira(**claves), fabrica)
    oficina = Oficina({"demo": ModeloDemo(pausa=(0, 0))}, "demo")
    return crear_app(oficina, "demo", HOSTS, registro), registro, oficina


def test_anadir_un_modelo_saca_a_la_oficina_de_la_demostracion(tmp_path):
    aplicacion, registro, oficina = app(tmp_path)
    with TestClient(aplicacion) as c:
        vacio = c.get("/api/modelos").json()
        assert vacio["modelos"] == [] and vacio["modo"] == "demo" and vacio["claves"]["CAPATAZ_CLAVE_CLAUDE"] is False
        assert [p["id"] for p in vacio["proveedores"]][:2] == ["claude", "gemini"]

        r = c.post("/api/modelos", json=FICHA)
        assert r.status_code == 200
        panel = r.json()
        assert panel["modo"] == "modelos" and panel["capataz"] == "uno"
        assert panel["claves"]["CLAVE_DE_PRUEBA"] is True
        assert "clave-inventada" not in r.text                  # la clave no vuelve a la página
        assert "clave-inventada" not in registro.ruta.read_text(encoding="utf-8")
        assert registro.claves.claves == {"CLAVE_DE_PRUEBA": "clave-inventada"}
        estado = c.get("/api/estado").json()
        assert estado["modo"] == "modelos" and estado["capataz"] == "uno"
        assert oficina.modelos["uno"].clave == "clave-inventada"

        assert c.post("/api/modelos", json=LOCAL).json()["capataz"] == "uno"
        assert c.post("/api/modelos/dos/capataz").json()["capataz"] == "dos"
        assert c.post("/api/modelos/no-existe/capataz").status_code == 404

        assert c.delete("/api/modelos/dos").json()["capataz"] == "uno"
        assert c.delete("/api/modelos/dos").status_code == 404
        fuera = c.delete("/api/modelos/uno").json()
        assert fuera["modo"] == "demo" and fuera["modelos"] == []
        assert c.get("/api/estado").json()["capataz"] == "demo"


def test_un_encargo_con_el_modelo_anadido_desde_el_panel(tmp_path):
    aplicacion, _, oficina = app(tmp_path)
    with TestClient(aplicacion) as c:
        c.post("/api/modelos", json=FICHA)
        assert c.post("/api/mensaje", json={"texto": "Encargo."}).json() == {"hecho": "encargo"}
        limite = time.monotonic() + 3
        while c.get("/api/estado").json()["fase"] != "libre":
            assert time.monotonic() < limite
            time.sleep(0.01)
        assert [a["modelo"] for a in oficina.bus.de_tipo("agente")] == ["uno"]
        assert len(oficina.bus.de_tipo("informe")) == 1


def test_lo_que_no_vale_no_se_guarda_y_dice_por_que(tmp_path):
    aplicacion, registro, _ = app(tmp_path)
    with TestClient(aplicacion) as c:
        r = c.post("/api/modelos", json={**LOCAL, "nombre": "con espacios"})
        assert r.status_code == 400 and "nombre" in r.json()["error"]
        assert c.post("/api/modelos", json={**LOCAL, "url": "ftp://x"}).status_code == 400
        assert c.post("/api/modelos", json={"nombre": "sin-modelo"}).status_code == 422
        assert registro.entradas == [] and not registro.ruta.exists()


def test_con_un_encargo_en_marcha_no_se_cambian_los_modelos(tmp_path):
    def fabrica(entrada, clave):
        async def lento(sistema, mensajes):
            await asyncio.sleep(30)

        return ModeloGuion(entrada["nombre"], afinar=lento)

    aplicacion, registro, _ = app(tmp_path, fabrica)
    with TestClient(aplicacion) as c:
        assert c.post("/api/modelos", json=LOCAL).status_code == 200
        c.post("/api/mensaje", json={"texto": "Encargo."})
        for respuesta in (c.post("/api/modelos", json={**LOCAL, "nombre": "tres"}), c.delete("/api/modelos/dos"),
                          c.post("/api/modelos/dos/capataz")):
            assert respuesta.status_code == 409
        assert [e["nombre"] for e in registro.entradas] == ["dos"]
        assert c.post("/api/parar").json() == {"parado": True}


def test_probar_un_modelo(tmp_path):
    prueba = "Contesta con una sola palabra."     # sin marca de fase, el modelo de mentira usa el sistema como fase

    def fabrica(entrada, clave):
        if entrada["nombre"] == "roto":
            return ModeloGuion("roto", **{prueba: ErrorModelo("roto rechaza la clave.")})
        modelo = ModeloGuion(entrada["nombre"], **{prueba: "hola"})
        modelo.precio_entrada = 1_000_000
        return modelo

    aplicacion, _, oficina = app(tmp_path, fabrica)
    with TestClient(aplicacion) as c:
        assert c.post("/api/modelos/dos/probar").json()["ok"] is False            # todavía no existe
        c.post("/api/modelos", json=LOCAL)
        c.post("/api/modelos", json={**LOCAL, "nombre": "roto"})
        c.post("/api/modelos", json={**FICHA, "clave": ""})                        # sin clave: fuera de la oficina
        assert c.post("/api/modelos/dos/probar").json() == {"ok": True, "texto": "hola", "tokens": 15, "coste": 10}
        assert c.post("/api/modelos/roto/probar").json() == {"ok": False, "motivo": "roto rechaza la clave."}
        sin_clave = c.post("/api/modelos/uno/probar").json()
        assert sin_clave["ok"] is False and "CLAVE_DE_PRUEBA" in sin_clave["motivo"]
        assert oficina.llamadas == 0 and oficina.coste == 0                         # probar no cuenta como encargo


def test_el_panel_tambien_rechaza_otro_origen(tmp_path):
    aplicacion, registro, _ = app(tmp_path)
    with TestClient(aplicacion) as c:
        ajeno = {"Origin": "https://otra.invalid"}
        assert c.post("/api/modelos", json=LOCAL, headers=ajeno).status_code == 403
        c.post("/api/modelos", json=LOCAL)
        assert c.delete("/api/modelos/dos", headers=ajeno).status_code == 403
        assert c.post("/api/modelos/dos/probar", headers=ajeno).status_code == 403
        assert [e["nombre"] for e in registro.entradas] == ["dos"]


def test_lista_de_modelos_del_proveedor_pide_clave_o_direccion(tmp_path):
    aplicacion, _, _ = app(tmp_path)
    with TestClient(aplicacion) as c:
        assert "clave" in c.post("/api/modelos/disponibles", json={"tipo": "claude"}).json()["error"]
        assert "dirección" in c.post("/api/modelos/disponibles", json={"tipo": "compatible"}).json()["error"]


def test_sin_registro_el_panel_no_existe():
    with TestClient(crear_app(Oficina({"demo": ModeloDemo(pausa=(0, 0))}, "demo"), "demo", HOSTS)) as c:
        assert c.get("/api/modelos").status_code == 404
        assert c.post("/api/modelos", json=LOCAL).status_code == 404
