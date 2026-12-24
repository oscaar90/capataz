"""Arranque: `capataz` levanta la oficina en http://127.0.0.1:8600."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import uvicorn

from .demo import ModeloDemo
from .claves import Claves
from .capturas import Capturador
from .lector_web import LectorWeb
from .oficina import Oficina
from .registro import Registro
from .web import crear_app


def ruta_modelos() -> Path:
    if ruta := os.environ.get("CAPATAZ_MODELOS"):
        return Path(ruta).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "capataz" / "modelos.toml"


def principal() -> None:
    parser = argparse.ArgumentParser(description="Oficina local de agentes de IA.")
    parser.add_argument("--puerto", type=int, default=8600)
    parser.add_argument("--modelos", type=Path, default=None,
                        help="fichero de modelos (por defecto, $CAPATAZ_MODELOS o ~/.config/capataz/modelos.toml)")
    args = parser.parse_args()

    ruta = args.modelos or ruta_modelos()
    registro = Registro(ruta, Claves())
    modelos, jefe = registro.modelos()
    for nombre, motivo in registro.problemas.items():
        print(f"El modelo {nombre} se queda fuera. {motivo}")
    if modelos:
        modo = "modelos"
        print(f"Modelos de {ruta}: {', '.join(modelos)}. Capataz: {jefe}. Reparto {registro.reparto}.")
    else:
        modo, jefe = "demo", "demo"
        modelos = {"demo": ModeloDemo()}
        print(f"No hay modelos en {ruta}. Arranco en modo demostración, sin IA. Se añaden desde la página.")
    print(f"Oficina en http://127.0.0.1:{args.puerto}")
    oficina = Oficina(modelos, jefe, lector=LectorWeb(), capturador=Capturador(),
                      equipo=registro.equipo() if modo == "modelos" else None, reparto=registro.reparto)
    # Una página abierta mantiene un flujo de eventos que no acaba nunca: sin este límite, Ctrl+C lo esperaría siempre.
    uvicorn.run(crear_app(oficina, modo, registro=registro), host="127.0.0.1", port=args.puerto, log_level="warning",
                timeout_graceful_shutdown=1)


if __name__ == "__main__":
    principal()
