from __future__ import annotations

import asyncio
import json

from capataz.demo import ModeloDemo
from capataz.modelos import ErrorModelo
from capataz.oficina import Oficina, Topes, extraer_json

from conftest import LISTO, ModeloGuion, plan, tarea


async def hasta(condicion, segundos: float = 2.0) -> None:
    limite = asyncio.get_running_loop().time() + segundos
    while not condicion():
        if asyncio.get_running_loop().time() > limite:
            raise AssertionError("no se ha cumplido la condición a tiempo")
        await asyncio.sleep(0.005)


def estados(oficina: Oficina, agente: str) -> list[str]:
    return [e["estado"] for e in oficina.bus.de_tipo("estado") if e["id"] == agente]


def numero(oficina: Oficina, tipo: str, **campos) -> int:
    """Número de orden del primer evento de ese tipo con esos campos."""
    for e in oficina.bus.de_tipo(tipo):
        if all(e.get(k) == v for k, v in campos.items()):
            return e["n"]
    raise AssertionError(f"no hay evento {tipo} con {campos}")


def test_recorrido_completo_en_demostracion():
    async def prueba():
        oficina = Oficina({"demo": ModeloDemo(pausa=(0, 0))}, "demo")
        assert oficina.recibir("Una aplicación local que apunte gastos.") == "encargo"
        await hasta(lambda: oficina.fase == "preguntando")
        assert oficina.recibir("La uso yo, en mi portátil.") == "respuesta"
        await oficina.esperar()

        assert oficina.fase == "libre"
        chat = oficina.bus.de_tipo("chat")
        assert [c["de"] for c in chat] == ["persona", "capataz", "persona", "capataz", "capataz", "capataz"]
        assert "?" in chat[1]["texto"]                          # el capataz pregunta antes de repartir
        assert "portátil" in chat[3]["texto"]                   # y el resumen recoge la respuesta
        assert [a["id"] for a in oficina.bus.de_tipo("agente")] == ["t1", "t2", "t3", "t4"]
        assert len(oficina.bus.de_tipo("entrega")) == 4
        for id_ in ("t1", "t2", "t3", "t4"):
            assert estados(oficina, id_) == ["trabajando", "entregando", "terminado"]
        assert len(oficina.bus.de_tipo("informe")) == 1
        assert estados(oficina, "capataz")[-1] == "terminado"
        # 2 de afinar, 1 de planificar, 4 trabajadores y 1 de revisar
        assert oficina.llamadas == 8

    asyncio.run(prueba())


def test_una_tarea_espera_a_la_entrega_de_la_que_depende():
    async def prueba():
        async def trabajo(sistema, mensajes):
            quien = sistema.split("Rol ")[1][0]
            if quien == "a":
                await asyncio.sleep(0.03)   # a tarda, para que c tenga tiempo de empezar en paralelo
            return f"resultado de {quien}"

        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a"), tarea("b", ["a"]), tarea("c")),
                             trabajar=trabajo)
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()

        assert numero(oficina, "estado", id="b", estado="trabajando") > numero(oficina, "entrega", id="a")
        assert numero(oficina, "estado", id="c", estado="trabajando") < numero(oficina, "entrega", id="a")
        # b recibe la entrega de a; c no
        recibido = {s.split("Rol ")[1][0]: m[0]["content"] for f, s, m in modelo.llamadas if f == "trabajar"}
        assert "resultado de a" in recibido["b"]
        assert "resultado de a" not in recibido["c"]

    asyncio.run(prueba())


def test_una_entrega_larga_llega_entera_al_que_depende_de_ella_y_al_parte():
    async def prueba():
        larga = "x" * 20000 + " FIN"
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a"), tarea("b", ["a"])),
                             trabajar=lambda s, m: larga if "Rol a" in s else "revisado")
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        para_b = [m[0]["content"] for f, s, m in modelo.llamadas if f == "trabajar" and "Rol b" in s][0]
        assert larga in para_b
        assert larga in modelo.llamadas[-1][2][0]["content"]

    asyncio.run(prueba())


def test_plan_que_no_se_entiende_acaba_en_una_sola_tarea():
    async def prueba():
        oficina = Oficina({"guion": ModeloGuion(afinar=LISTO, planificar="No sé hacer planes.")}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        agentes = oficina.bus.de_tipo("agente")
        assert len(agentes) == 1 and agentes[0]["nombre"] == "Generalista"
        assert len(oficina.bus.de_tipo("informe")) == 1

    asyncio.run(prueba())


def test_el_plan_se_sanea():
    async def prueba():
        bruto = plan(
            tarea("a", modelo="no-existe"),               # modelo desconocido: va al del capataz
            tarea("a"),                                   # id repetido: se renombra
            tarea("c", ["z", "a"]),                       # depender de algo que no existe se ignora
            {"id": "d", "titulo": "Sin instrucciones"},   # sin instrucciones: fuera
            tarea("e"), tarea("f"),                       # pasan del tope de tareas
        )
        oficina = Oficina({"guion": ModeloGuion(afinar=LISTO, planificar=bruto)}, "guion", topes=Topes(tareas=3))
        oficina.recibir("Encargo.")
        await oficina.esperar()
        agentes = oficina.bus.de_tipo("agente")
        assert len(agentes) == 3
        assert len({a["id"] for a in agentes}) == 3
        assert agentes[0]["modelo"] == "guion"
        assert agentes[2]["depende_de"] == ["a"]

    asyncio.run(prueba())


def test_cada_tarea_va_al_modelo_elegido():
    async def prueba():
        jefe = ModeloGuion("jefe", afinar=LISTO, planificar=plan(tarea("a", modelo="otro"), tarea("b", modelo="jefe")))
        otro = ModeloGuion("otro")
        oficina = Oficina({"jefe": jefe, "otro": otro}, "jefe")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert [f for f, _, _ in otro.llamadas] == ["trabajar"]
        assert [f for f, _, _ in jefe.llamadas] == ["afinar", "planificar", "trabajar", "revisar"]
        assert "otro: pruebas" in jefe.llamadas[1][1]           # el capataz ve el catálogo de modelos

    asyncio.run(prueba())


def test_el_capataz_y_los_trabajadores_saben_lo_que_el_equipo_no_puede_hacer():
    async def prueba():
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a")))
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        sistemas = {f: s for f, s, _ in modelo.llamadas}
        for fase in ("afinar", "planificar", "trabajar"):
            assert "abrir por tu cuenta otras direcciones" in sistemas[fase], fase
            assert "{limites}" not in sistemas[fase]

    asyncio.run(prueba())


def test_tope_de_llamadas_corta_el_encargo():
    async def prueba():
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a"), tarea("b"), tarea("c")))
        oficina = Oficina({"guion": modelo}, "guion", topes=Topes(llamadas=3))
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert oficina.llamadas == 3
        assert oficina.fase == "libre"
        assert "tope de llamadas" in oficina.bus.de_tipo("corte")[0]["motivo"]
        assert not oficina.bus.de_tipo("informe")
        assert list(oficina.actual.entregas_hechas()) == ["a"]    # lo que dio tiempo a hacer no se pierde
        assert oficina.recibir("Sigue.") == "seguir"            # y la oficina queda lista para seguir desde ahí
        await oficina.esperar()

    asyncio.run(prueba())


def test_tope_de_dinero_corta_el_encargo():
    async def prueba():
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a"), tarea("b"), tarea("c")))
        modelo.precio_entrada, modelo.precio_salida = 100_000, 0      # 10 tokens de entrada por llamada: 1 $ cada una
        oficina = Oficina({"guion": modelo}, "guion", topes=Topes(dinero=2, dinero_activo=True, en_paralelo=1))
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert oficina.llamadas == 2 and oficina.coste == 2
        assert "tope de dinero (2 $)" in oficina.bus.de_tipo("corte")[0]["motivo"]
        gasto = oficina.bus.de_tipo("gasto")[-1]
        assert (gasto["coste"], gasto["tope_dinero"]) == (2, 2)
        oficina.recibir("Otro encargo.")                              # el gasto se cuenta por encargo
        await oficina.esperar()
        assert oficina.llamadas == 2 and oficina.coste == 2

    asyncio.run(prueba())


def test_un_modelo_sin_precio_no_gasta():
    async def prueba():
        oficina = Oficina({"guion": ModeloGuion(afinar=LISTO, planificar=plan(tarea("a")))}, "guion",
                          topes=Topes(dinero=0.01, dinero_activo=True))
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert oficina.coste == 0 and len(oficina.bus.de_tipo("informe")) == 1

    asyncio.run(prueba())


def test_un_trabajador_que_falla_no_para_a_los_demas():
    async def prueba():
        def trabajo(sistema, mensajes):
            return ErrorModelo("guion devolvió 500.") if "Rol a" in sistema else "hecho"

        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a"), tarea("b")), trabajar=trabajo)
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        entregas = {e["id"]: e for e in oficina.bus.de_tipo("entrega")}
        assert entregas["a"]["ok"] is False and entregas["b"]["ok"] is True
        assert estados(oficina, "a")[-1] == "error"
        assert "fallida" in modelo.llamadas[-1][2][0]["content"]   # el capataz sabe qué ha fallado al revisar
        assert len(oficina.bus.de_tipo("informe")) == 1

    asyncio.run(prueba())


def test_si_falla_el_capataz_el_encargo_se_corta_y_se_dice():
    async def prueba():
        oficina = Oficina({"guion": ModeloGuion(afinar=ErrorModelo("guion no responde (ConnectError)."))}, "guion")
        oficina.recibir("Encargo.")
        await oficina.esperar()
        assert oficina.fase == "libre"
        assert "no responde" in oficina.bus.de_tipo("chat")[-1]["texto"]

    asyncio.run(prueba())


def test_parar_corta_a_los_trabajadores():
    async def prueba():
        async def lento(sistema, mensajes):
            await asyncio.sleep(30)
            return "nunca"

        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a"), tarea("b")), trabajar=lento)
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo.")
        await hasta(lambda: oficina.fase == "trabajando")
        assert oficina.recibir("Otra cosa.") == "ocupado"
        assert oficina.parar() is True
        await oficina.esperar()
        assert oficina.fase == "libre"
        assert "parado" in oficina.bus.de_tipo("corte")[0]["motivo"]
        assert not oficina.bus.de_tipo("entrega")
        assert oficina.parar() is False

    asyncio.run(prueba())


def test_tope_de_rondas_de_preguntas():
    async def prueba():
        def afinar(sistema, mensajes):
            if "Ya no puedes hacer más preguntas" in sistema:
                return LISTO
            return json.dumps({"preguntas": ["¿Y esto otro?"]})

        modelo = ModeloGuion(afinar=afinar, planificar=plan(tarea("a")))
        oficina = Oficina({"guion": modelo}, "guion", topes=Topes(rondas_preguntas=2))
        oficina.recibir("Encargo.")
        for respuesta in ("Uno.", "Dos."):
            await hasta(lambda: oficina.fase == "preguntando")
            assert oficina.recibir(respuesta) == "respuesta"
        await oficina.esperar()
        assert [f for f, _, _ in modelo.llamadas].count("afinar") == 3
        assert len(oficina.bus.de_tipo("informe")) == 1

    asyncio.run(prueba())


def test_pregunta_sin_formato_se_trata_como_pregunta():
    async def prueba():
        respuestas = iter(["¿Para qué sistema es?", LISTO])
        modelo = ModeloGuion(afinar=lambda s, m: next(respuestas), planificar=plan(tarea("a")))
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo.")
        await hasta(lambda: oficina.fase == "preguntando")
        assert oficina.bus.de_tipo("chat")[-1]["texto"] == "¿Para qué sistema es?"
        oficina.recibir("Linux.")
        await oficina.esperar()
        assert len(oficina.bus.de_tipo("informe")) == 1

    asyncio.run(prueba())


def test_tarda_demasiado():
    async def prueba():
        async def lento(sistema, mensajes):
            await asyncio.sleep(5)
            return "tarde"

        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a")), trabajar=lento)
        oficina = Oficina({"guion": modelo}, "guion", topes=Topes(segundos_por_llamada=0.05))
        oficina.recibir("Encargo.")
        await oficina.esperar()
        entrega = oficina.bus.de_tipo("entrega")[0]
        assert entrega["ok"] is False and "ha tardado más" in entrega["texto"]

    asyncio.run(prueba())


def test_extraer_json():
    assert extraer_json('```json\n{"listo": true}\n```') == {"listo": True}
    assert extraer_json('Claro. {"preguntas": ["¿a?"]} Espero.') == {"preguntas": ["¿a?"]}
    assert extraer_json("sin llaves") is None
    assert extraer_json("{rota") is None
    assert extraer_json("[1, 2]") is None
