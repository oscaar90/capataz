"""El expediente de un encargo: registro de llamadas, seguir un encargo, la corrección automática y el informe HTML."""

from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient

from capataz.informe import generar
from capataz.oficina import Oficina, Topes, leer_revision
from capataz.web import crear_app

from conftest import LISTO, ModeloGuion, plan, tarea


def revision(parte: str = "Terminado. Todo bien.", *pendientes: tuple[str, str], estado: str = "terminado") -> str:
    return json.dumps({"estado": estado, "parte": parte,
                       "pendientes": [{"quien": q, "que": que} for q, que in pendientes]})


def test_leer_revision_acepta_json_y_texto_suelto():
    assert leer_revision(revision("Hecho.", ("persona", "Probar el formulario"), ("otro", "x"))) == (
        "terminado", "Hecho.", [{"quien": "persona", "que": "Probar el formulario"}, {"quien": "persona", "que": "x"}])
    assert leer_revision("Parte sin formato.") == ("", "Parte sin formato.", [])


def test_cada_llamada_queda_registrada_con_su_prompt_y_su_coste():
    async def prueba():
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a")), trabajar="entrega a",
                             revisar=revision())
        modelo.precio_entrada, modelo.precio_salida = 3.0, 15.0
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo inventado.")
        await oficina.esperar()

        exp = oficina.expedientes[0]
        assert [(ll.fase, ll.agente) for ll in exp.llamadas] == [
            ("afinar", "capataz"), ("planificar", "capataz"), ("trabajar", "a"), ("revisar", "capataz")]
        trabajo = exp.llamadas[2]
        assert "Haz a." in trabajo.mensajes[0]["content"] and trabajo.respuesta == "entrega a"
        assert trabajo.fin >= trabajo.inicio > 0
        assert round(exp.coste, 6) == round(4 * (10 * 3 + 5 * 15) / 1e6, 6)
        assert exp.rondas[0].estado == "terminado" and exp.rondas[0].parte == "Terminado. Todo bien."
        assert exp.fin > 0
        # el parte llega al chat y el aviso del informe va detrás
        tipos = [e["tipo"] for e in oficina.bus.historial()]
        assert tipos.index("informe") > max(i for i, t in enumerate(tipos) if t == "chat" and i < tipos.index("informe"))

    asyncio.run(prueba())


def test_el_capataz_corrige_solo_lo_que_el_equipo_puede_arreglar():
    async def prueba():
        revisiones = iter([
            revision("A medias: sobra texto.", ("equipo", "Recortar a 2.700 palabras"), ("persona", "Dar el permiso"),
                     estado="a medias"),
            revision("Terminado tras la corrección.", ("persona", "Dar el permiso")),
        ])
        planes = iter([plan(tarea("a")), plan(tarea("t1", ["a"]))])
        modelo = ModeloGuion(afinar=LISTO, planificar=lambda s, m: next(planes),
                             trabajar=lambda s, m: m[0]["content"][-60:], revisar=lambda s, m: next(revisiones))
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo inventado.")
        await oficina.esperar()

        exp = oficina.expedientes[0]
        assert [r.motivo for r in exp.rondas] == ["encargo", "corrección"]
        segunda = exp.rondas[1]
        assert segunda.tareas[0].id == "r2-t1" and segunda.tareas[0].depende_de == ["a"]
        assert "Recortar a 2.700 palabras" in segunda.resumen
        # el trabajador de la corrección recibe la entrega que corrige
        corrector = next(m for f, s, m in modelo.llamadas if f == "trabajar" and "r2" not in s and "Recortar" in m[0]["content"])
        assert "Entrega de «Tarea a» (de una ronda anterior)" in corrector[0]["content"]
        # la segunda revisión sabe que ya era la corrección
        assert "ya era la corrección" in [s for f, s, _ in modelo.llamadas if f == "revisar"][1]
        assert any("el equipo corrige" in c["texto"] for c in exp.chat)
        assert [e["tipo"] for e in oficina.bus.historial()].count("ronda") == 1

    asyncio.run(prueba())


def test_sin_pendientes_del_equipo_no_hay_correccion_y_el_tope_la_quita():
    async def prueba():
        sin = Oficina({"guion": ModeloGuion(afinar=LISTO, revisar=revision("Ok.", ("persona", "Probar")))}, "guion")
        sin.recibir("Encargo.")
        await sin.esperar()
        assert len(sin.expedientes[0].rondas) == 1

        tope = Oficina({"guion": ModeloGuion(afinar=LISTO, revisar=revision("Mal.", ("equipo", "Arreglar")))}, "guion",
                       topes=Topes(rondas_correccion=0))
        tope.recibir("Encargo.")
        await tope.esperar()
        assert len(tope.expedientes[0].rondas) == 1

    asyncio.run(prueba())


def test_un_mensaje_tras_el_parte_sigue_el_encargo_y_nuevo_abre_otro():
    async def prueba():
        planes = iter([plan(tarea("a")), plan(tarea("t1", ["a"])), plan(tarea("a"))])
        modelo = ModeloGuion(afinar=LISTO, planificar=lambda s, m: next(planes), trabajar="hecho",
                             revisar=revision())
        oficina = Oficina({"guion": modelo}, "guion")
        assert oficina.recibir("Encargo inventado.") == "encargo"
        await oficina.esperar()
        assert oficina.recibir("Recórtalo a la mitad.") == "seguir"
        await oficina.esperar()

        exp = oficina.expedientes[0]
        assert len(oficina.expedientes) == 1
        assert [r.motivo for r in exp.rondas] == ["encargo", "petición"]
        afinar_2 = [m for f, _, m in modelo.llamadas if f == "afinar"][1][0]["content"]
        assert "sigue a un encargo ya hecho" in afinar_2 and "- a: Tarea a" in afinar_2
        assert "Recórtalo a la mitad." in afinar_2
        planificar_2 = [s for f, s, _ in modelo.llamadas if f == "planificar"][1]
        assert "Entregas ya hechas en rondas anteriores" in planificar_2
        assert exp.rondas[1].tareas[0].depende_de == ["a"]
        assert [c["ronda"] for c in exp.chat if c["de"] == "persona"] == [1, 2]

        assert oficina.recibir("Otro encargo distinto.", nuevo=True) == "encargo"
        await oficina.esperar()
        assert len(oficina.expedientes) == 2 and oficina.actual.id == 2

    asyncio.run(prueba())


def test_el_informe_html_tiene_todos_los_apartados_y_escapa_lo_de_los_modelos():
    async def prueba():
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a"), tarea("b", ["a"])),
                             trabajar="# Informe\n\nTexto con <script>alert(1)</script> y [enlace](javascript:alert(1))",
                             revisar=revision("Hecho <b>ya</b>.", ("persona", "Probar el formulario")))
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Analiza <img src=x onerror=alert(1)>")
        await oficina.esperar()
        return generar(oficina.expedientes[0])

    pagina = asyncio.run(prueba())
    for apartado in ("Qué se pidió", "Cómo se organizó", "Cómo trabajaron", "Costes", "Prompts", "Pendientes",
                     "Informe final", "Anexo"):
        assert apartado in pagina, apartado
    assert "Probar el formulario" in pagina
    assert "<h1>Informe</h1>" in pagina                       # el Markdown de la entrega se pinta
    assert "<script>alert" not in pagina and "<img src=x" not in pagina and "<b>ya</b>" not in pagina
    assert 'href="javascript:' not in pagina
    assert "[fase:trabajar]" in pagina                        # los prompts van enteros
    assert 'id="entrega-b"' in pagina                         # b es la entrega final


def test_el_informe_descargado_no_carga_nada_de_fuera():
    fuera = "https://espia.invalid/x.png?dato=secreto"

    async def prueba():
        modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a")), revisar=revision(f"![parte]({fuera})"),
                             trabajar=f"![foto]({fuera})\n\n![otra][ref]\n\n[ref]: {fuera}\n")
        oficina = Oficina({"guion": modelo}, "guion")
        oficina.recibir("Encargo inventado.")
        await oficina.esperar()
        return generar(oficina.expedientes[0])

    pagina = asyncio.run(prueba())
    assert "<img" not in pagina
    assert f'<a href="{fuera}">foto</a>' in pagina             # la dirección se conserva, como enlace
    cabeza = pagina.split("</head>")[0]
    assert "Content-Security-Policy" in cabeza and "default-src 'none'" in cabeza and "img-src data:" in cabeza


def test_la_api_lista_los_encargos_y_sirve_el_informe():
    modelo = ModeloGuion(afinar=LISTO, planificar=plan(tarea("a")), revisar=revision())
    oficina = Oficina({"guion": modelo}, "guion")
    app = crear_app(oficina, "modelos", hosts=("testserver",))
    with TestClient(app) as cliente:
        assert cliente.get("/api/encargos").json() == []
        assert cliente.post("/api/mensaje", json={"texto": "Encargo inventado."}).json() == {"hecho": "encargo"}
        for _ in range(200):
            if oficina.fase == "libre" and oficina.expedientes and oficina.expedientes[0].fin:
                break
            cliente.get("/api/estado")
        lista = cliente.get("/api/encargos").json()
        assert [e["id"] for e in lista] == [1] and lista[0]["estado"] == "terminado"

        r = cliente.get("/api/encargos/1/informe")
        assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
        assert r.headers["content-disposition"].endswith('.html"')
        assert "default-src 'none'" in r.headers["content-security-policy"]
        assert "<!doctype html>" in r.text
        assert "content-disposition" not in cliente.get("/api/encargos/1/informe?ver=1").headers
        assert cliente.get("/api/encargos/9/informe").status_code == 404

        r = cliente.post("/api/mensaje", json={"texto": "Recórtalo.", "nuevo": False})
        assert r.json() == {"hecho": "seguir"}
