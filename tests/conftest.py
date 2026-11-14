"""Piezas comunes de las pruebas. Todo es inventado: ni modelos reales ni encargos reales."""

from __future__ import annotations

import asyncio
import json

from capataz.modelos import ErrorModelo, Modelo, Respuesta


class ModeloGuion(Modelo):
    """Contesta por fase lo que se le diga. Cada fase recibe un texto, una excepción o una función."""

    def __init__(self, nombre: str = "guion", **por_fase):
        self.nombre = nombre
        self.para = "pruebas"
        self.por_fase = por_fase
        self.llamadas: list[tuple[str, str, list[dict]]] = []   # (fase, sistema, mensajes)

    async def responder(self, sistema, mensajes):
        fase = sistema.split("]", 1)[0].removeprefix("[fase:")
        self.llamadas.append((fase, sistema, mensajes))
        guion = self.por_fase.get(fase, "hecho")
        if callable(guion):
            guion = guion(sistema, mensajes)
            if asyncio.iscoroutine(guion):
                guion = await guion
        if isinstance(guion, Exception):
            raise guion
        return Respuesta(guion, tokens_entrada=10, tokens_salida=5)


def plan(*tareas: dict) -> str:
    return json.dumps({"tareas": list(tareas)})


def tarea(id_: str, depende_de: list[str] | None = None, modelo: str = "guion", **mas) -> dict:
    return {"id": id_, "titulo": f"Tarea {id_}", "rol": f"Rol {id_}", "modelo": modelo,
            "instrucciones": f"Haz {id_}.", "depende_de": depende_de or [], **mas}


LISTO = json.dumps({"listo": True, "resumen": "Encargo afinado."})

__all__ = ["ModeloGuion", "plan", "tarea", "LISTO", "ErrorModelo"]


class LlaveroDeMentira:
    """Un llavero en memoria, con la misma forma que `capataz.claves.Claves`."""

    def __init__(self, **claves: str):
        self.claves = dict(claves)

    def get(self, variable: str, defecto: str = "") -> str:
        return self.claves.get(variable, defecto)

    def guardar(self, variable: str, clave: str) -> None:
        self.claves[variable] = clave


def fabrica_de_mentira(entrada, clave):
    """Lo que el registro usa en las pruebas en vez de construir modelos de verdad."""
    modelo = ModeloGuion(entrada["nombre"], afinar=LISTO, planificar=plan(tarea("a", modelo=entrada["nombre"])))
    modelo.para = entrada["para"]
    modelo.clave = clave
    return modelo
