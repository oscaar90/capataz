"""El fichero de modelos, visto desde el panel de la página: leerlo, cambiarlo y volver a escribirlo.

El fichero sigue siendo la única fuente. El panel lo reescribe entero al guardar, así que los comentarios que alguien
haya puesto a mano se pierden. Las claves nunca pasan por él: van al llavero (`claves.py`).
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path
from typing import Callable, Mapping

from .modelos import Modelo, construir

NOMBRE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,30}")
VARIABLE = re.compile(r"[A-Z][A-Z0-9_]{0,60}")
RARO = re.compile(r"[\x00-\x1f\x7f]")
ESFUERZOS = ("", "low", "medium", "high", "xhigh", "max")
CAMPOS = ("nombre", "tipo", "url", "modelo", "clave_env", "para", "precio_entrada", "precio_salida", "max_tokens",
          "esfuerzo", "capataz", "agente")
REPARTOS = ("manual", "automatico")
CABECERA = """# Fichero de modelos de Capataz. Lo escribe el panel «Modelos» de la página; también se puede editar a mano
# con la oficina parada. Las claves no van aquí: «clave_env» es el nombre de la variable que guarda cada una, y se
# lee del entorno o del llavero. Precios en dólares por millón de tokens.
# reparto: «manual» (trabajan los modelos que no lleven agente = false) o «automatico» (el capataz elige entre todos).
"""

# Proveedores que ofrece el panel. La dirección es la base a la que se añade /chat/completions.
PROVEEDORES = [
    {"id": "claude", "nombre": "Claude (Anthropic)", "tipo": "claude", "url": "", "clave_env": "CAPATAZ_CLAVE_CLAUDE",
     "nota": "Con el SDK oficial de Anthropic. Probado el 14/11/2026.",
     # Precios de la documentación de Anthropic, mirados el 23/12/2026. Se pueden cambiar al añadir el modelo.
     # El de Haiku 5.5 es para peticiones de hasta 100.000 tokens; por encima cobra cinco veces más.
     "precios": {"claude-fable-5-2": [8, 40], "claude-opus-5-6": [4, 20], "claude-opus-5-5": [4, 20],
                 "claude-sonnet-5-6": [2, 10], "claude-sonnet-5-5": [2, 10], "claude-haiku-5-5": [0.1, 0.5]}},
    {"id": "gemini", "nombre": "Gemini (Google)", "tipo": "compatible",
     "url": "https://generativelanguage.googleapis.com/v1beta/openai", "clave_env": "CAPATAZ_CLAVE_GEMINI",
     "nota": "Dirección de la documentación de Google. Probado el 23/12/2026 con una clave gratuita."},
    {"id": "grok", "nombre": "Grok (xAI)", "tipo": "compatible", "url": "https://api.x.ai/v1",
     "clave_env": "CAPATAZ_CLAVE_GROK",
     "nota": "Dirección de la documentación de xAI (14/11/2026). Sin probar con una clave."},
    {"id": "openai", "nombre": "OpenAI", "tipo": "compatible", "url": "https://api.openai.com/v1",
     "clave_env": "CAPATAZ_CLAVE_OPENAI",
     "nota": "Dirección sin contrastar con su documentación y sin probar con una clave."},
    {"id": "local", "nombre": "Servidor local", "tipo": "compatible", "url": "http://127.0.0.1:11434/v1",
     "clave_env": "", "nota": "Un servidor de modelos en este equipo, sin clave. Hace falta tenerlo instalado."},
    {"id": "otro", "nombre": "Otro (API compatible con la de OpenAI)", "tipo": "compatible", "url": "",
     "clave_env": "", "nota": "Cualquier servidor que atienda POST <dirección>/chat/completions."},
]


class EntradaMala(ValueError):
    """Lo que se quiere guardar no vale. El mensaje se enseña tal cual en el panel."""


def validar(datos: Mapping) -> dict:
    """Devuelve la entrada limpia, solo con los campos conocidos, o lanza `EntradaMala`."""
    def texto(campo: str, maximo: int = 200) -> str:
        valor = str(datos.get(campo) or "").strip()
        if len(valor) > maximo or RARO.search(valor):
            raise EntradaMala(f"El campo «{campo}» es demasiado largo o tiene caracteres raros.")
        return valor

    def numero(campo: str) -> float:
        try:
            valor = float(datos.get(campo) or 0)
        except (TypeError, ValueError):
            raise EntradaMala(f"El campo «{campo}» tiene que ser un número.") from None
        if not 0 <= valor < 1_000_000:
            raise EntradaMala(f"El campo «{campo}» no puede ser negativo.")
        return valor

    e = {"nombre": texto("nombre"), "tipo": texto("tipo") or "compatible", "url": texto("url", 300).rstrip("/"),
         "modelo": texto("modelo"), "clave_env": texto("clave_env"), "para": texto("para"),
         "precio_entrada": numero("precio_entrada"), "precio_salida": numero("precio_salida"),
         "max_tokens": int(numero("max_tokens")), "esfuerzo": texto("esfuerzo"), "capataz": bool(datos.get("capataz")),
         "agente": bool(datos.get("agente", True))}
    if not NOMBRE.fullmatch(e["nombre"]):
        raise EntradaMala("El nombre va con letras sin acento, números, guion, punto o guion bajo, sin espacios.")
    if e["tipo"] not in ("claude", "compatible"):
        raise EntradaMala(f"El tipo {e['tipo']!r} no existe.")
    if not e["modelo"]:
        raise EntradaMala("Falta el identificador del modelo.")
    if e["clave_env"] and not VARIABLE.fullmatch(e["clave_env"]):
        raise EntradaMala("La variable de la clave va en mayúsculas, con números y guion bajo.")
    if e["esfuerzo"] not in ESFUERZOS:
        raise EntradaMala("El esfuerzo es low, medium, high, xhigh o max.")
    if e["tipo"] == "claude":
        e["url"] = ""
        if not e["clave_env"]:
            raise EntradaMala("Un modelo de Claude necesita la variable de su clave.")
    elif not re.match(r"https?://[^\s/]+", e["url"]):
        raise EntradaMala("La dirección tiene que empezar por http:// o https://.")
    return e


def poner_precio_conocido(entrada: dict) -> None:
    """Un Claude sin precio gastaría sin que se viera: si su precio se conoce, se le pone."""
    if entrada["tipo"] == "claude" and not (entrada["precio_entrada"] or entrada["precio_salida"]):
        conocidos = PROVEEDORES[0]["precios"]
        entrada["precio_entrada"], entrada["precio_salida"] = map(float, conocidos.get(entrada["modelo"], (0, 0)))


def _valor(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(int(v) if float(v).is_integer() else v)
    return json.dumps(str(v), ensure_ascii=False)   # una cadena de JSON es también una cadena básica de TOML


def a_toml(entradas: list[dict], reparto: str = "manual") -> str:
    bloques = [CABECERA + f"reparto = {_valor(reparto)}\n"]
    for e in entradas:
        lineas = ["[[modelo]]"]
        # lo vacío no se escribe; «agente» es al revés, porque lo normal es que un modelo trabaje
        lineas += [f"{campo} = {_valor(e[campo])}" for campo in CAMPOS if campo != "agente" and e.get(campo)]
        if not e.get("agente", True):
            lineas.append("agente = false")
        bloques.append("\n".join(lineas) + "\n")
    return "\n".join(bloques)


class Registro:
    def __init__(self, ruta: Path, claves, fabrica: Callable[[Mapping, str], Modelo] = construir):
        self.ruta = ruta
        self.claves = claves          # con `get(variable, defecto)` y `guardar(variable, clave)`
        self.fabrica = fabrica
        self.problemas: dict[str, str] = {}   # nombre -> por qué ese modelo no está en la oficina
        self.entradas: list[dict] = []
        self.reparto = "manual"
        if ruta.is_file():
            with ruta.open("rb") as f:
                datos = tomllib.load(f)
            self.reparto = str(datos.get("reparto", "manual"))
            if self.reparto not in REPARTOS:
                raise ValueError(f"{ruta}: el reparto {self.reparto!r} no existe. Es manual o automatico.")
            for bruta in datos.get("modelo", []):
                try:
                    entrada = validar(bruta)
                except EntradaMala as e:
                    raise ValueError(f"{ruta}: el modelo {bruta.get('nombre')!r} no vale. {e}") from e
                if self._indice(entrada["nombre"]) is not None:
                    raise ValueError(f"Hay dos modelos con el nombre {entrada['nombre']!r} en {ruta}.")
                poner_precio_conocido(entrada)
                self.entradas.append(entrada)

    def _indice(self, nombre: str) -> int | None:
        return next((i for i, e in enumerate(self.entradas) if e["nombre"] == nombre), None)

    def modelos(self) -> tuple[dict[str, Modelo], str]:
        """Construye los modelos que se pueden construir. Los que no, quedan en `problemas` y fuera de la oficina."""
        modelos: dict[str, Modelo] = {}
        self.problemas = {}
        jefe = ""
        for e in self.entradas:
            clave = self.claves.get(e["clave_env"], "") if e["clave_env"] else ""
            if e["clave_env"] and not clave:
                self.problemas[e["nombre"]] = f"Falta la clave ({e['clave_env']})."
                continue
            try:
                modelos[e["nombre"]] = self.fabrica(e, clave)
            except Exception as error:   # un modelo mal puesto no tira la oficina
                self.problemas[e["nombre"]] = f"No se ha podido preparar ({type(error).__name__})."
                continue
            if e["capataz"] and not jefe:
                jefe = e["nombre"]
        return modelos, jefe or next(iter(modelos), "")

    def equipo(self) -> list[str]:
        """Los modelos entre los que puede repartir el capataz: en automático, todos; en manual, los marcados."""
        return [e["nombre"] for e in self.entradas if self.reparto == "automatico" or e["agente"]]

    def lista(self) -> list[dict]:
        """Lo que enseña el panel. Dice si hay clave, nunca la clave."""
        return [{**e, "problema": self.problemas.get(e["nombre"], "")} for e in self.entradas]

    def guardar(self, datos: Mapping, clave: str = "") -> dict:
        """Añade un modelo o sustituye al que tenga ese nombre. Si viene clave, va al llavero."""
        entrada = validar(datos)
        poner_precio_conocido(entrada)
        if entrada["tipo"] == "claude" and not (entrada["precio_entrada"] and entrada["precio_salida"]):
            raise EntradaMala("Pon los dos precios de este modelo: sin ellos, lo que gaste no se ve en ningún sitio.")
        clave = clave.strip()
        if clave:
            if not entrada["clave_env"]:
                raise EntradaMala("Para guardar una clave hay que decir el nombre de su variable.")
            if RARO.search(clave) or len(clave) > 500:
                raise EntradaMala("La clave tiene caracteres raros o es demasiado larga.")
            self.claves.guardar(entrada["clave_env"], clave)
        if entrada["capataz"]:
            for otra in self.entradas:
                otra["capataz"] = False
        i = self._indice(entrada["nombre"])
        if i is None:
            self.entradas.append(entrada)
        else:
            self.entradas[i] = entrada
        self._escribir()
        return entrada

    def quitar(self, nombre: str) -> bool:
        """Quita el modelo del fichero. Su clave se queda en el llavero, porque otro modelo puede usarla."""
        i = self._indice(nombre)
        if i is None:
            return False
        del self.entradas[i]
        self._escribir()
        return True

    def hacer_capataz(self, nombre: str) -> bool:
        if self._indice(nombre) is None:
            return False
        for e in self.entradas:
            e["capataz"] = e["nombre"] == nombre
        self._escribir()
        return True

    def poner_agente(self, nombre: str, agente: bool) -> bool:
        """Mete o saca un modelo del equipo del reparto manual. Al capataz no le quita el puesto."""
        i = self._indice(nombre)
        if i is None:
            return False
        self.entradas[i]["agente"] = agente
        self._escribir()
        return True

    def poner_reparto(self, reparto: str) -> None:
        if reparto not in REPARTOS:
            raise EntradaMala("El reparto es manual o automatico.")
        self.reparto = reparto
        self._escribir()

    def _escribir(self) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = self.ruta.with_name(self.ruta.name + ".tmp")
        temporal.write_text(a_toml(self.entradas, self.reparto), encoding="utf-8")
        os.replace(temporal, self.ruta)
