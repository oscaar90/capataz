from __future__ import annotations

import time

from fastapi.testclient import TestClient

from capataz.demo import ModeloDemo
from capataz.oficina import Oficina
from capataz.web import crear_app

HOSTS = ("testserver",)


def oficina_demo() -> Oficina:
    return Oficina({"demo": ModeloDemo(pausa=(0, 0))}, "demo")


def esperar_fase(cliente: TestClient, fase: str, segundos: float = 3.0) -> None:
    limite = time.monotonic() + segundos
    while cliente.get("/api/estado").json()["fase"] != fase:
        assert time.monotonic() < limite, f"no se ha llegado a la fase {fase}"
        time.sleep(0.01)


def test_estado_y_pagina():
    with TestClient(crear_app(oficina_demo(), "demo", HOSTS)) as cliente:
        estado = cliente.get("/api/estado").json()
        assert estado["modo"] == "demo" and estado["fase"] == "libre" and estado["capataz"] == "demo"
        pagina = cliente.get("/")
        assert pagina.status_code == 200 and 'id="oficina"' in pagina.text
        assert cliente.get("/oficina.js").status_code == 200


def test_un_encargo_entero_por_la_api():
    with TestClient(crear_app(oficina_demo(), "demo", HOSTS)) as cliente:
        assert cliente.post("/api/mensaje", json={"texto": "Una aplicación de gastos."}).json() == {"hecho": "encargo"}
        esperar_fase(cliente, "preguntando")
        assert cliente.post("/api/mensaje", json={"texto": "Para mí."}).json() == {"hecho": "respuesta"}
        esperar_fase(cliente, "libre")
        historial = cliente.get("/api/historial").json()
        assert [e["n"] for e in historial] == list(range(1, len(historial) + 1))
        assert sum(e["tipo"] == "entrega" for e in historial) == 4
        assert historial[-1] == {**historial[-1], "tipo": "fase", "fase": "libre"}
        mitad = historial[len(historial) // 2]["n"]
        assert cliente.get("/api/historial", params={"desde": mitad}).json() == historial[len(historial) // 2 + 1:]


def test_mensaje_vacio_se_rechaza():
    with TestClient(crear_app(oficina_demo(), "demo", HOSTS)) as cliente:
        assert cliente.post("/api/mensaje", json={"texto": ""}).status_code == 422


def test_parar_sin_encargo():
    with TestClient(crear_app(oficina_demo(), "demo", HOSTS)) as cliente:
        assert cliente.post("/api/parar").json() == {"parado": False}


def test_otra_pagina_no_puede_mandar_encargos():
    with TestClient(crear_app(oficina_demo(), "demo", HOSTS)) as cliente:
        r = cliente.post("/api/mensaje", json={"texto": "Encargo."}, headers={"Origin": "https://otra.invalid"})
        assert r.status_code == 403
        assert cliente.get("/api/estado").json()["fase"] == "libre"
        mismo = cliente.post("/api/mensaje", json={"texto": "Encargo."}, headers={"Origin": "http://testserver"})
        assert mismo.status_code == 200


def test_nombre_de_host_ajeno_se_rechaza():
    with TestClient(crear_app(oficina_demo(), "demo")) as cliente:   # solo 127.0.0.1 y localhost
        assert cliente.get("/api/estado").status_code == 400
        assert cliente.get("/api/estado", headers={"Host": "127.0.0.1:8600"}).status_code == 200
