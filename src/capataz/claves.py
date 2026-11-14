"""Dónde viven las claves de los modelos: en el entorno o en el llavero del sistema, nunca en un fichero.

En el llavero cada clave se guarda con los atributos `servicio capataz` y `variable <NOMBRE>`.
"""

from __future__ import annotations

import os
import shutil
import subprocess


class SinLlavero(RuntimeError):
    """No hay llavero en el que guardar la clave, o no ha querido guardarla."""


class Claves:
    def get(self, variable: str, defecto: str = "") -> str:
        """La clave de esa variable: la del entorno si está, y si no la del llavero."""
        if valor := os.environ.get(variable):
            return valor
        if not shutil.which("secret-tool"):
            return defecto
        try:
            r = subprocess.run(["secret-tool", "lookup", "servicio", "capataz", "variable", variable],
                               capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return defecto
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else defecto

    def guardar(self, variable: str, clave: str) -> None:
        """Guarda la clave en el llavero. Va por la entrada estándar, para que no se vea en la lista de procesos."""
        if not shutil.which("secret-tool"):
            raise SinLlavero(f"No hay llavero en este equipo (falta secret-tool). Exporta la variable {variable} "
                             "antes de arrancar la oficina.")
        try:
            r = subprocess.run(["secret-tool", "store", f"--label=Capataz: {variable}", "servicio", "capataz",
                                "variable", variable], input=clave, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise SinLlavero("El llavero no ha contestado.") from e
        if r.returncode != 0:
            raise SinLlavero("El llavero no ha guardado la clave.")
