"""Bus de eventos de la oficina.

Todo lo que pasa (un mensaje del chat, un muñeco que cambia de estado, una entrega) es un evento numerado. La página
los recibe en orden por SSE y con ellos mueve los muñecos; al recargar pide el historial y se pone al día.
"""

from __future__ import annotations

import asyncio
from datetime import datetime


class Bus:
    def __init__(self, maximo: int = 5000):
        self._historial: list[dict] = []
        self._colas: set[asyncio.Queue] = set()
        self._n = 0
        self._maximo = maximo

    def publicar(self, tipo: str, **datos) -> dict:
        self._n += 1
        evento = {"n": self._n, "tipo": tipo, "hora": datetime.now().strftime("%H:%M:%S"), **datos}
        self._historial.append(evento)
        if len(self._historial) > self._maximo:
            del self._historial[: len(self._historial) - self._maximo]
        for cola in list(self._colas):
            cola.put_nowait(evento)
        return evento

    def historial(self, desde: int = 0) -> list[dict]:
        return [e for e in self._historial if e["n"] > desde]

    def de_tipo(self, tipo: str) -> list[dict]:
        return [e for e in self._historial if e["tipo"] == tipo]

    def suscribir(self) -> asyncio.Queue:
        cola: asyncio.Queue = asyncio.Queue()
        self._colas.add(cola)
        return cola

    def baja(self, cola: asyncio.Queue) -> None:
        self._colas.discard(cola)
