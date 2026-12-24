"""Lo que pasa cuando algo sale mal: se dice, no se pierde lo entregado y el gasto se apunta."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from capataz.claude import ModeloClaude
from capataz.informe import generar
from capataz.lector_web import LectorWeb, html_a_pagina
from capataz.modelos import ErrorModelo, ModeloCompatible, Respuesta
from capataz.oficina import Oficina, Topes

from conftest import LISTO, ModeloGuion, plan, tarea
from test_oficina import hasta


def revision(parte: str = "Hecho.", *pendientes: tuple[str, str], estado: str = "terminado") -> str:
    return json.dumps({"estado": estado, "parte": parte,
                       "pendientes": [{"quien": q, "que": que} for q, que in pendientes]})


def final_del_informe(oficina: Oficina) -> str:
    return generar(oficina.actual).split('<section id="final"')[1].split("</section>")[0]


# --- errores que nadie esperaba --------------------------------------------------------------------------------------

def test_un_fallo_raro_de_un_modelo_es_una_entrega_fallida_y_el_encargo_sigue():
    async def prueba():
        def trabajo(sistema, mensajes):
            if "Rol a" in sistema:
                raise OSError("conexión cortada a media respuesta")
            return "hecho"

        oficina = Oficina({"guion": ModeloGuion(afinar=LISTO, planificar=plan(tarea("a"), tarea("b")), trabajar=trabajo,
                                                revisar=revision("A medias.", estado="a medias"))}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        entregas = {e["id"]: e for e in oficina.bus.de_tipo("entrega")}
        assert entregas["a"]["ok"] is False and "OSError" in entregas["a"]["texto"]
        assert entregas["b"]["ok"] is True
        assert oficina.actual.estado == "a medias"

    asyncio.run(prueba())


def test_un_fallo_de_la_propia_oficina_se_dice_y_no_sale_como_terminado(monkeypatch):
    async def prueba():
        oficina = Oficina({"guion": ModeloGuion(afinar=LISTO)}, "guion")

        async def roto(*_):
            raise KeyError("algo que no se esperaba")

        monkeypatch.setattr(oficina, "_planificar", roto)
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert oficina.fase == "libre"
        assert "Fallo de la oficina (KeyError)" in oficina.bus.de_tipo("chat")[-1]["texto"]
        assert oficina.actual.estado == "cortado" and oficina.actual.cortes

    asyncio.run(prueba())


@pytest.mark.parametrize("respuesta", ['{"tareas": 3}', '{"tareas": "ninguna"}', '{"tareas": {"id": "t1"}}'])
def test_un_plan_con_tipos_raros_acaba_en_una_sola_tarea(respuesta):
    async def prueba():
        oficina = Oficina({"guion": ModeloGuion(afinar=LISTO, planificar=respuesta)}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert [a["nombre"] for a in oficina.bus.de_tipo("agente")] == ["Generalista"]
        assert len(oficina.bus.de_tipo("informe")) == 1

    asyncio.run(prueba())


def test_una_pregunta_suelta_no_se_parte_en_letras():
    async def prueba():
        respuestas = iter([json.dumps({"preguntas": "¿Para quién es?"}), LISTO])
        oficina = Oficina({"guion": ModeloGuion(afinar=lambda s, m: next(respuestas))}, "guion")
        oficina.recibir("Encargo.")
        await hasta(lambda: oficina.fase == "preguntando")
        assert oficina.bus.de_tipo("chat")[-1]["texto"] == "¿Para quién es?"
        oficina.parar()
        await oficina.esperar()

    asyncio.run(prueba())


def test_un_enlace_mal_escrito_no_impide_leer_la_web():
    html = '<base href="http://[roto"><p>Hola</p><a href="http://[foo">malo</a><a href="/precios">Precios</a>'
    pagina = html_a_pagina(html, "https://ana.invalid/")
    assert "Hola" in pagina.texto
    assert pagina.enlaces == [("Precios", "https://ana.invalid/precios")]


def test_un_fallo_raro_al_leer_una_web_se_dice_y_se_sigue():
    async def prueba():
        class LectorRoto(LectorWeb):
            async def leer_sitio(self, url, max_paginas=8):
                raise ValueError("algo raro")

        oficina = Oficina({"guion": ModeloGuion(afinar=LISTO)}, "guion", lector=LectorRoto(httpx.AsyncClient()))
        oficina.recibir("Mira https://ana.invalid/")
        await oficina.esperar()
        assert any("No he podido leer https://ana.invalid/" in c["texto"] for c in oficina.bus.de_tipo("chat"))
        assert len(oficina.bus.de_tipo("informe")) == 1

    asyncio.run(prueba())


# --- lo entregado no se pierde ---------------------------------------------------------------------------------------

def test_al_saltar_un_tope_se_conserva_lo_entregado_y_se_puede_seguir():
    async def prueba():
        planes = iter([plan(tarea("a"), tarea("b", ["a"]), tarea("c", ["b"])), plan(tarea("t1", ["a"]))])
        modelo = ModeloGuion(afinar=LISTO, planificar=lambda s, m: next(planes), trabajar="ENTREGA PAGADA",
                             revisar=revision())
        oficina = Oficina({"guion": modelo}, "guion", topes=Topes(llamadas=4))   # afinar, repartir, a y b
        oficina.recibir("Encargo.")
        await oficina.esperar()

        exp = oficina.actual
        assert list(exp.entregas_hechas()) == ["a", "b"] and exp.estado == "cortado"
        assert "Se conserva lo entregado: 2 de 3 tareas" in oficina.bus.de_tipo("chat")[-1]["texto"]
        assert 'id="entrega-a"' in final_del_informe(oficina) and "ENTREGA PAGADA" in final_del_informe(oficina)

        assert oficina.recibir("Sigue con lo que falta.") == "seguir"
        await oficina.esperar()
        contexto = [m for f, _, m in modelo.llamadas if f == "afinar"][1][0]["content"]
        assert "La ronda se cortó antes de revisar" in contexto and "tope de llamadas" in contexto
        assert "Sin hacer: Tarea c" in contexto and "- a: Tarea a" in contexto
        assert len(oficina.expedientes) == 1 and exp.estado == "terminado"

    asyncio.run(prueba())


def test_al_parar_se_conserva_lo_entregado():
    async def prueba():
        async def trabajo(sistema, mensajes):
            if "Rol b" in sistema:
                await asyncio.sleep(30)
            return "hecho"

        oficina = Oficina({"guion": ModeloGuion(afinar=LISTO, planificar=plan(tarea("b"), tarea("a")),
                                                trabajar=trabajo)}, "guion")
        oficina.recibir("Encargo.")
        await hasta(lambda: bool(oficina.bus.de_tipo("entrega")))
        oficina.parar()
        await oficina.esperar()
        assert list(oficina.actual.entregas_hechas()) == ["a"]
        assert [ll.error for ll in oficina.actual.llamadas if ll.agente == "b"] == ["cancelada"]

    asyncio.run(prueba())


def test_las_entregas_quedan_en_el_orden_del_plan_aunque_acaben_en_otro():
    async def prueba():
        async def trabajo(sistema, mensajes):
            await asyncio.sleep(0.03 if "Rol a" in sistema else 0)
            return "hecho"

        oficina = Oficina({"guion": ModeloGuion(afinar=LISTO, planificar=plan(tarea("a"), tarea("b")),
                                                trabajar=trabajo)}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert [e["id"] for e in oficina.bus.de_tipo("entrega")] == ["b", "a"]
        assert [e.tarea.id for e in oficina.actual.rondas[0].entregas] == ["a", "b"]

    asyncio.run(prueba())


def test_una_correccion_fallida_no_esconde_la_entrega_buena():
    async def prueba():
        planes = iter([plan(tarea("guia"), tarea("revision", ["guia"])), plan(tarea("t1", ["guia"]))])
        modelo = ModeloGuion(afinar=LISTO, planificar=lambda s, m: next(planes),
                             trabajar=lambda s, m: ErrorModelo("guion devolvió 529.") if "Rol t1" in s else "hecho",
                             revisar=revision("Sobra texto.", ("equipo", "Recortar"), estado="a medias"))
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert len(oficina.actual.rondas) == 2
        final = final_del_informe(oficina)
        assert 'id="entrega-guia"' in final and 'id="entrega-revision"' in final and "entrega-r2-t1" not in final

    asyncio.run(prueba())


def dos_rondas(*correccion: dict, trabajar="hecho") -> tuple[Oficina, str]:
    """Web, precios y WhatsApp con su revisión, y una corrección. Devuelve lo que recibió el capataz en el último parte."""
    async def prueba():
        planes = iter([plan(tarea("web"), tarea("precios"), tarea("wasap"), tarea("revision", ["web", "precios", "wasap"])),
                       plan(*correccion)])
        partes = iter([revision("Falta algo.", ("equipo", "Endurecer el aviso"), estado="a medias"), revision()])
        modelo = ModeloGuion(afinar=LISTO, planificar=lambda s, m: next(planes), revisar=lambda s, m: next(partes),
                             trabajar=trabajar)
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert len(oficina.actual.rondas) == 2
        return oficina, [m for f, _, m in modelo.llamadas if f == "revisar"][-1][0]["content"]

    return asyncio.run(prueba())


CORRIGE = tarea("c1", ["wasap"], sustituye=["wasap"])
REVISA = tarea("c2", ["web", "precios", "revision", "c1"], sustituye=["revision"])


def vigentes(oficina: Oficina) -> list[str]:
    return [e.tarea.id for e in oficina.actual.entregas_vigentes()]


def test_leer_una_entrega_no_la_sustituye():
    oficina, _ = dos_rondas(CORRIGE, REVISA)
    assert vigentes(oficina) == ["web", "precios", "r2-c1", "r2-c2"]
    final = final_del_informe(oficina)
    assert 'id="entrega-web"' in final and 'id="entrega-precios"' in final and 'id="entrega-wasap"' not in final


def test_tras_corregir_el_capataz_ve_tambien_lo_que_no_se_ha_tocado():
    _, visto = dos_rondas(CORRIGE, REVISA)
    nuevas, intactas = visto.split("Entregas de rondas anteriores que siguen valiendo")
    assert "Tarea «Tarea c1»" in nuevas and "Tarea «Tarea c2»" in nuevas
    assert "Entrega «Tarea web»" in intactas and "Entrega «Tarea precios»" in intactas
    assert "Tarea wasap" not in intactas and "Tarea revision" not in intactas


def test_si_la_correccion_falla_el_capataz_ve_la_entrega_que_sigue_valiendo():
    oficina, visto = dos_rondas(CORRIGE, trabajar=lambda s, m: ErrorModelo("guion devolvió 529.") if "Rol c1" in s else "hecho")
    assert "(Rol c1, fallida)" in visto and "Entrega «Tarea wasap»" in visto
    assert "wasap" in vigentes(oficina)


def test_si_el_plan_no_dice_que_sustituye_no_se_pierde_ninguna_entrega_leida_en_grupo():
    sin_decir = [{k: v for k, v in t.items() if k != "sustituye"} for t in (CORRIGE, REVISA)]
    oficina, _ = dos_rondas(*sin_decir)
    assert vigentes(oficina) == ["web", "precios", "revision", "r2-c1", "r2-c2"]     # c1 parte solo de wasap: la sustituye


def test_sustituir_da_la_entrega_a_quien_la_rehace_y_no_admite_ids_inventados():
    oficina, _ = dos_rondas(tarea("c1", sustituye=["wasap", "no-existe", "c1"]), tarea("c2", ["precios"], sustituye=7))
    c1, c2 = oficina.actual.rondas[1].tareas
    assert (c1.sustituye, c1.depende_de) == (["wasap"], ["wasap"])
    assert (c2.sustituye, c2.depende_de) == ([], ["precios"])
    assert vigentes(oficina) == ["web", "precios", "revision", "r2-c1", "r2-c2"]


def test_en_la_primera_ronda_no_hay_entregas_anteriores_que_ensenar():
    async def prueba():
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a", sustituye=["a"])), revisar=revision())
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert vigentes(oficina) == ["a"]
        assert "rondas anteriores" not in modelo.llamadas[-1][2][0]["content"]

    asyncio.run(prueba())


def test_el_estado_es_el_de_la_ultima_peticion():
    async def prueba():
        async def lento(sistema, mensajes):
            await asyncio.sleep(30)

        afinados = iter([LISTO, lento])

        def afinar(sistema, mensajes):
            guion = next(afinados)
            return guion(sistema, mensajes) if callable(guion) else guion

        oficina = Oficina({"guion": ModeloGuion(afinar=afinar, planificar=plan(tarea("a")), revisar=revision())}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert oficina.actual.estado == "terminado"
        oficina.recibir("Recórtalo.")
        await asyncio.sleep(0.01)
        assert oficina.actual.estado == "en marcha" and oficina.actual.resumen()["terminado"] is False
        oficina.parar()
        await oficina.esperar()
        assert oficina.actual.estado == "cortado"

    asyncio.run(prueba())


# --- el gasto --------------------------------------------------------------------------------------------------------

class ClaudeDeMentira:
    """Un `AsyncAnthropic` que gasta tokens pensando y no escribe nada."""

    def __init__(self, motivo: str):
        self.motivo, self.messages = motivo, self

    def stream(self, **_):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def get_final_message(self):
        return SimpleNamespace(content=[], stop_reason=self.motivo, usage=SimpleNamespace(
            input_tokens=10_000, output_tokens=32_000, cache_creation_input_tokens=0, cache_read_input_tokens=0))


@pytest.mark.parametrize("motivo", ["max_tokens", "refusal"])
def test_lo_que_gasta_una_respuesta_que_no_sirve_se_apunta(motivo):
    async def prueba():
        opus = ModeloClaude("opus", "inventado", "inventada", precio_entrada=4, precio_salida=20,
                            cliente=ClaudeDeMentira(motivo))
        jefe = ModeloGuion("jefe", afinar=LISTO, planificar=plan(tarea("a", modelo="opus")))
        oficina = Oficina({"jefe": jefe, "opus": opus}, "jefe")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert oficina.bus.de_tipo("entrega")[0]["ok"] is False
        assert oficina.coste == pytest.approx(0.68)            # 10.000 x 4 $ + 32.000 x 20 $, por millón
        assert oficina.actual.coste == pytest.approx(0.68)

    asyncio.run(prueba())


def test_la_api_compatible_tambien_dice_lo_gastado_sin_texto():
    respuesta = httpx.Response(200, json={"choices": [{"message": {"content": ""}}],
                                          "usage": {"prompt_tokens": 7, "completion_tokens": 9}})
    modelo = ModeloCompatible("nube", "http://modelo.invalid/v1", "m",
                              cliente=httpx.AsyncClient(transport=httpx.MockTransport(lambda _: respuesta)))
    with pytest.raises(ErrorModelo) as e:
        asyncio.run(modelo.responder("s", []))
    assert e.value.uso == Respuesta("", 7, 9)


def test_el_tope_de_dinero_viene_apagado_y_la_pagina_lo_sabe():
    async def prueba():
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a")), revisar=revision())
        modelo.precio_entrada = 100_000                        # 1 $ por llamada
        oficina = Oficina({"guion": modelo}, "guion", topes=Topes(dinero=2))
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert oficina.coste == 4 and not oficina.actual.cortes
        gasto = oficina.bus.de_tipo("gasto")[-1]
        assert (gasto["tope_dinero"], gasto["tope_dinero_activo"], gasto["sin_precio"]) == (2, False, 0)

    asyncio.run(prueba())


def test_lo_que_no_se_puede_sumar_se_avisa():
    async def prueba():
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a")), trabajar=ErrorModelo("guion devolvió 500."))
        oficina = Oficina({"guion": modelo}, "guion")          # sin precio
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert oficina.bus.de_tipo("gasto")[-1]["sin_precio"] == 3
        pagina = generar(oficina.actual)
        assert "Llamadas a modelos sin precio puesto: 3." in pagina
        assert "sin decir cuántos tokens gastaron: 1." in pagina

    asyncio.run(prueba())
