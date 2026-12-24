"""Quién elige el modelo de cada tarea: la persona (manual) o el capataz (automático)."""

from __future__ import annotations

import asyncio
import json
import tomllib

import pytest
from fastapi.testclient import TestClient

from capataz.demo import ModeloDemo
from capataz.informe import generar
from capataz.oficina import Oficina
from capataz.registro import EntradaMala, Registro
from capataz.web import crear_app

from conftest import LISTO, LlaveroDeMentira, ModeloGuion, fabrica_de_mentira, tarea

CLAUDE = {"nombre": "opus", "tipo": "claude", "modelo": "claude-opus-5-6", "clave_env": "CLAVE_DE_PRUEBA"}
GEMINI = {"nombre": "gemini", "url": "https://proveedor.invalid/v1", "modelo": "gemini-inventado",
          "clave_env": "OTRA_CLAVE"}
LOCAL = {"nombre": "local", "url": "http://127.0.0.1:9/v1", "modelo": "uno"}


def registro(tmp_path) -> Registro:
    r = Registro(tmp_path / "modelos.toml", LlaveroDeMentira(CLAVE_DE_PRUEBA="x", OTRA_CLAVE="y"), fabrica_de_mentira)
    for ficha in ({**CLAUDE, "capataz": True}, GEMINI, LOCAL):
        r.guardar(ficha)
    return r


# --- el fichero ------------------------------------------------------------------------------------------------------

def test_por_defecto_es_manual_y_trabajan_todos(tmp_path):
    r = registro(tmp_path)
    assert r.reparto == "manual" and r.equipo() == ["opus", "gemini", "local"]
    assert "agente" not in tomllib.loads(r.ruta.read_text(encoding="utf-8"))["modelo"][0]


def test_el_reparto_y_el_equipo_se_guardan_y_se_vuelven_a_leer(tmp_path):
    r = registro(tmp_path)
    assert r.poner_agente("gemini", False) and r.poner_agente("no-existe", False) is False
    assert r.equipo() == ["opus", "local"]
    r.poner_reparto("automatico")
    assert r.equipo() == ["opus", "gemini", "local"]           # en automático la marca no cuenta
    otro = Registro(r.ruta, r.claves, fabrica_de_mentira)
    assert otro.reparto == "automatico" and otro.entradas == r.entradas
    otro.poner_reparto("manual")
    assert otro.equipo() == ["opus", "local"]                  # y al volver a manual sigue puesta
    with pytest.raises(EntradaMala):
        r.poner_reparto("a voleo")


def test_un_reparto_que_no_existe_en_el_fichero_da_un_error_claro(tmp_path):
    ruta = tmp_path / "modelos.toml"
    ruta.write_text('reparto = "raro"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="reparto"):
        Registro(ruta, LlaveroDeMentira())


def test_un_claude_sin_precio_coge_el_conocido_y_si_no_se_conoce_se_pide(tmp_path):
    r = registro(tmp_path)
    assert (r.entradas[0]["precio_entrada"], r.entradas[0]["precio_salida"]) == (4, 20)
    with pytest.raises(EntradaMala, match="precios"):
        r.guardar({**CLAUDE, "nombre": "nuevo", "modelo": "claude-inventado"}, "clave-inventada")
    assert r.claves.claves["CLAVE_DE_PRUEBA"] == "x"           # si no se guarda el modelo, tampoco su clave
    # un fichero que ya estaba sin precio arranca igual, con el precio conocido
    r.ruta.write_text('[[modelo]]\nnombre = "s"\ntipo = "claude"\nmodelo = "claude-sonnet-5-6"\nclave_env = "C"\n',
                      encoding="utf-8")
    assert Registro(r.ruta, r.claves).entradas[0]["precio_salida"] == 10


# --- lo que hace el capataz ------------------------------------------------------------------------------------------

def encargo(reparto: str, equipo: list[str] | None, *tareas: dict, **mas) -> tuple[Oficina, str]:
    """Hace un encargo y devuelve la oficina y las instrucciones que recibió el capataz al repartir."""
    async def prueba():
        jefe = ModeloGuion("jefe", afinar=LISTO, planificar=json.dumps({"tareas": list(tareas), **mas}))
        gemini, local = ModeloGuion("gemini"), ModeloGuion("local")
        gemini.modelo, gemini.precio_entrada, gemini.precio_salida = "gemini-inventado", 1.5, 6
        oficina = Oficina({"jefe": jefe, "gemini": gemini, "local": local}, "jefe", equipo=equipo, reparto=reparto)
        oficina.recibir("Encargo.")
        await oficina.esperar()
        return oficina, next(s for f, s, _ in jefe.llamadas if f == "planificar")

    return asyncio.run(prueba())


def modelos_usados(oficina: Oficina) -> list[str]:
    return [a["modelo"] for a in oficina.bus.de_tipo("agente")]


def test_en_manual_el_capataz_solo_ve_y_usa_a_los_marcados():
    oficina, sistema = encargo("manual", ["local"], tarea("a", modelo="gemini"), tarea("b", modelo="local"))
    assert "- local: pruebas" in sistema and "- gemini" not in sistema and "- jefe" not in sistema
    assert "elegir con libertad" not in sistema and "cuántos agentes pones" not in sistema
    assert modelos_usados(oficina) == ["local", "local"]       # pedir uno de fuera del equipo no lo mete


def test_en_manual_sin_nadie_marcado_lo_hace_el_capataz():
    oficina, _ = encargo("manual", [], tarea("a", modelo="gemini"))
    assert modelos_usados(oficina) == ["jefe"]


def test_en_automatico_elige_entre_todos_y_sabe_version_y_precio():
    oficina, sistema = encargo("automatico", None, tarea("a", modelo="gemini"), tarea("b", modelo="local"),
                               tarea("c", modelo="jefe"))
    assert "elegir con libertad" in sistema and "cuántos agentes pones" in sistema
    assert "- gemini: pruebas. Versión: gemini-inventado. Precio por millón de tokens: 1.5 $ de entrada y 6 $" in sistema
    assert "- local: pruebas. Precio sin poner" in sistema
    assert modelos_usados(oficina) == ["gemini", "local", "jefe"]
    assert "1. Rol a (gemini): Tarea a" in oficina.bus.de_tipo("chat")[-2]["texto"]   # y dice a quién ha elegido


def test_el_capataz_explica_a_quien_elige_y_a_quien_deja_fuera():
    oficina, sistema = encargo("automatico", None, tarea("a", modelo="local", por_que="es corta <b>y</b> barata"),
                               sin_usar="gemini: no se sabe para qué sirve.")
    assert "«por_que»" in sistema and '"sin_usar": "..."}' in sistema and "tu propio\nproveedor" in sistema
    reparto = oficina.bus.de_tipo("chat")[-2]["texto"]
    assert "1. Rol a (local): Tarea a\n    Por qué: es corta <b>y</b> barata" in reparto
    assert reparto.endswith("Sin usar: gemini: no se sabe para qué sirve.")
    pagina = generar(oficina.actual)
    assert "Por qué local: es corta &lt;b&gt;y&lt;/b&gt; barata" in pagina
    assert "Modelos sin usar: gemini: no se sabe para qué sirve." in pagina


def test_en_manual_explica_la_eleccion_pero_no_habla_de_los_demas():
    oficina, sistema = encargo("manual", ["local"], tarea("a", modelo="local", por_que="es corta"), sin_usar="gemini, no.")
    assert "«por_que»" in sistema and "sin_usar" not in sistema
    assert "Por qué: es corta" in oficina.bus.de_tipo("chat")[-2]["texto"]
    assert "Sin usar" not in oficina.bus.de_tipo("chat")[-2]["texto"]


def test_si_el_modelo_pedido_no_esta_no_se_le_cuelga_el_motivo_a_otro():
    oficina, _ = encargo("manual", ["local"], tarea("a", modelo="gemini", por_que="es de otro proveedor"))
    reparto = oficina.bus.de_tipo("chat")[-2]["texto"]
    assert "Rol a (local)" in reparto and "«gemini», que no está en el equipo" in reparto
    assert "es de otro proveedor" not in reparto


@pytest.mark.parametrize(("dado", "dicho"), [
    ({"gemini": "sin precio", "jefe": ""}, "Sin usar: gemini: sin precio"), (["gemini:", "sin precio"], "Sin usar: gemini: sin precio"),
    (7, None), (None, None)])
def test_los_motivos_con_tipos_raros_no_rompen_el_reparto(dado, dicho):
    oficina, _ = encargo("automatico", None, tarea("a", modelo="local", por_que=dado), sin_usar=dado)
    reparto = oficina.bus.de_tipo("chat")[-2]["texto"]
    assert modelos_usados(oficina) == ["local"]
    assert reparto.endswith(dicho) if dicho else ("Sin usar" not in reparto and "Por qué" not in reparto)


def test_caben_varios_proveedores_cada_uno_con_su_clave(tmp_path):
    r = Registro(tmp_path / "modelos.toml", LlaveroDeMentira(), fabrica_de_mentira)
    grok = {**GEMINI, "nombre": "grok", "url": "https://otro.invalid/v1", "clave_env": "CLAVE_GROK"}
    r.guardar({**CLAUDE, "capataz": True}, "clave-a")
    r.guardar(GEMINI, "clave-b")
    r.guardar(grok, "clave-c")
    r.guardar({**CLAUDE, "nombre": "sonnet", "modelo": "claude-sonnet-5-6"})   # el segundo del proveedor, sin repetirla
    r.poner_reparto("automatico")
    modelos, jefe = Registro(r.ruta, r.claves, fabrica_de_mentira).modelos()
    assert jefe == "opus" and r.equipo() == ["opus", "gemini", "grok", "sonnet"]
    assert {n: m.clave for n, m in modelos.items()} == {
        "opus": "clave-a", "gemini": "clave-b", "grok": "clave-c", "sonnet": "clave-a"}


# --- el panel --------------------------------------------------------------------------------------------------------

def test_el_panel_cambia_el_reparto_y_el_equipo(tmp_path):
    r = registro(tmp_path)
    oficina = Oficina({"demo": ModeloDemo(pausa=(0, 0))}, "demo")
    with TestClient(crear_app(oficina, "demo", ("testserver",), r)) as c:
        panel = c.post("/api/modelos/gemini/agente", json={"agente": False}).json()
        assert panel["reparto"] == "manual"
        assert {m["nombre"]: m["agente"] for m in panel["modelos"]} == {"opus": True, "gemini": False, "local": True}
        assert oficina.equipo == ["opus", "local"] and oficina.jefe == "opus"

        assert c.post("/api/reparto", json={"reparto": "automatico"}).json()["reparto"] == "automatico"
        assert oficina.equipo == ["opus", "gemini", "local"] and oficina.reparto == "automatico"
        assert c.post("/api/reparto", json={"reparto": "otro"}).status_code == 422
        assert c.post("/api/modelos/nadie/agente", json={"agente": True}).status_code == 404
        assert c.post("/api/reparto", json={"reparto": "manual"}, headers={"Origin": "https://otra.invalid"}).status_code == 403

        c.post("/api/modelos/opus/capataz")                    # los demás cambios del panel no tocan el reparto
        assert c.get("/api/modelos").json()["reparto"] == "automatico"
        estado = c.get("/api/estado").json()
        assert estado["tope_dinero"] == 2 and estado["tope_dinero_activo"] is False


def test_con_un_encargo_en_marcha_no_se_cambia_el_reparto(tmp_path):
    r = registro(tmp_path)
    oficina = Oficina({"demo": ModeloDemo(pausa=(0, 0))}, "demo")
    with TestClient(crear_app(oficina, "demo", ("testserver",), r)) as c:
        oficina.fase = "trabajando"
        assert c.post("/api/reparto", json={"reparto": "automatico"}).status_code == 409
        assert c.post("/api/modelos/gemini/agente", json={"agente": False}).status_code == 409
        assert r.reparto == "manual" and r.equipo() == ["opus", "gemini", "local"]
