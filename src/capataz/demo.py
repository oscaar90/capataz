"""Modelo de demostración: contesta con un guion fijo, sin llamar a ninguna IA.

Sirve para ver la oficina funcionando cuando todavía no hay ningún modelo conectado, y para las pruebas. Todo lo que
escribe lleva dicho que es de demostración.
"""

from __future__ import annotations

import asyncio
import json
import random

from .modelos import Modelo, Respuesta, texto_de


class ModeloDemo(Modelo):
    nombre = "demo"
    para = "enseñar cómo se mueve la oficina, sin trabajo real"

    def __init__(self, pausa: tuple[float, float] = (1.5, 4.0)):
        self.pausa = pausa

    async def _esperar(self, factor: float = 1.0) -> None:
        minimo, maximo = self.pausa
        if maximo > 0:
            await asyncio.sleep(random.uniform(minimo, maximo) * factor)

    async def responder(self, sistema: str, mensajes: list[dict[str, str]]) -> Respuesta:
        fase = sistema.split("]", 1)[0].removeprefix("[fase:")
        if fase == "afinar":
            await self._esperar(0.4)
            de_la_persona = [_sin_fuentes(texto_de(m["content"])) for m in mensajes if m["role"] == "user"]
            if len(de_la_persona) == 1:
                return Respuesta(json.dumps({"preguntas": [
                    "¿Quién lo va a usar y en qué equipo va a correr?",
                    "¿Qué tiene que estar hecho para darlo por terminado?",
                ]}, ensure_ascii=False))
            resumen = f"{de_la_persona[0]} Con lo que has contestado: {' '.join(de_la_persona[1:])}"
            return Respuesta(json.dumps({"listo": True, "resumen": resumen}, ensure_ascii=False))
        if fase == "planificar":
            await self._esperar(0.4)
            return Respuesta(json.dumps({"tareas": [
                {"id": "t1", "titulo": "Requisitos y criterios de terminado", "rol": "Analista", "modelo": "demo",
                 "instrucciones": "Escribe los requisitos y cómo se comprueba cada uno.", "depende_de": []},
                {"id": "t2", "titulo": "Esqueleto de la aplicación", "rol": "Programadora", "modelo": "demo",
                 "instrucciones": "Propón la estructura de ficheros y el punto de entrada.", "depende_de": ["t1"]},
                {"id": "t3", "titulo": "Plan de pruebas", "rol": "Probador", "modelo": "demo",
                 "instrucciones": "Lista las pruebas que demuestran cada requisito.", "depende_de": ["t1"]},
                {"id": "t4", "titulo": "Cómo se instala y se usa", "rol": "Redactora", "modelo": "demo",
                 "instrucciones": "Escribe los pasos para arrancarlo.", "depende_de": ["t2"]},
            ]}, ensure_ascii=False))
        if fase == "trabajar":
            await self._esperar()
            return Respuesta("Entrega de demostración. No hay ningún modelo conectado, así que aquí no hay trabajo "
                             "real, solo el recorrido que haría.")
        await self._esperar(0.4)
        return Respuesta(json.dumps({"estado": "terminado", "pendientes": [
            {"quien": "persona", "que": "Conectar un modelo desde el botón Modelos y repetir el encargo."}],
            "parte": "Informe de demostración. Las cuatro tareas han hecho su recorrido, pero ninguna ha producido "
                     "trabajo real porque no hay ningún modelo conectado. Para seguir, conecta uno en el fichero de "
                     "modelos y repite el encargo."}, ensure_ascii=False))


def _sin_fuentes(texto: str) -> str:
    """El mensaje de la persona sin el bloque de fuentes que le añade la oficina."""
    texto = texto.split("\n\nFuentes del encargo:", 1)[0]
    texto = texto.removeprefix("Encargo o respuesta de la persona:\n")
    return texto.split("Nueva petición de la persona:\n")[-1].strip()
