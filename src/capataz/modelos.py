"""Modelos a los que el capataz puede mandar trabajo.

`Modelo` es la interfaz. `ModeloCompatible` habla con cualquier servidor que exponga la API de chat compatible con la
de OpenAI (`POST <url>/chat/completions`), que es lo que ofrecen los servidores de modelos locales y varios proveedores.
Claude va aparte, en `claude.py`, con el SDK oficial de Anthropic.

Las claves nunca se escriben en el fichero de modelos: en él solo va el nombre de la variable de entorno que la guarda.
"""

from __future__ import annotations

import tomllib
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import httpx


@dataclass(frozen=True)
class Respuesta:
    texto: str
    tokens_entrada: int = 0
    tokens_salida: int = 0


class ErrorModelo(RuntimeError):
    """El modelo no ha podido contestar (red, caída, clave mal puesta o respuesta sin texto).

    `uso` lleva los tokens gastados cuando el modelo ha llegado a contestar algo que no sirve: también se pagan.
    """

    def __init__(self, texto: str, uso: Respuesta | None = None):
        super().__init__(texto)
        self.uso = uso


class Modelo(ABC):
    nombre: str = ""
    para: str = ""   # para qué sirve; el capataz lo lee al repartir
    precio_entrada: float = 0   # dólares por millón de tokens. Con 0 en los dos, el gasto no se puede saber
    precio_salida: float = 0
    ve_imagenes: bool = False   # si admite bloques de imagen en los mensajes

    @property
    def con_precio(self) -> bool:
        return bool(self.precio_entrada or self.precio_salida)

    def coste(self, r: Respuesta) -> float:
        return (r.tokens_entrada * self.precio_entrada + r.tokens_salida * self.precio_salida) / 1_000_000

    @abstractmethod
    async def responder(self, sistema: str, mensajes: list[dict[str, str]]) -> Respuesta:
        """`mensajes` es la conversación, con `role` (`user` o `assistant`) y `content`.

        `content` es texto o, si el modelo ve imágenes, una lista de bloques con el formato de la API de Anthropic:
        `{"type": "text", "text": ...}` e `{"type": "image", "source": {"type": "base64", ...}}`.
        """


class ModeloCompatible(Modelo):
    def __init__(self, nombre: str, url: str, modelo: str, clave: str = "", para: str = "",
                 cliente: httpx.AsyncClient | None = None, segundos: float = 300, precio_entrada: float = 0,
                 precio_salida: float = 0, imagenes: bool = False):
        self.nombre = nombre
        self.url = url.rstrip("/")
        self.modelo = modelo
        self.para = para
        self.precio_entrada = precio_entrada
        self.precio_salida = precio_salida
        self.ve_imagenes = imagenes
        self._clave = clave
        self._cliente = cliente or httpx.AsyncClient(timeout=segundos)

    def __repr__(self) -> str:   # sin la clave
        return f"ModeloCompatible({self.nombre!r}, {self.url!r}, {self.modelo!r})"

    async def responder(self, sistema: str, mensajes: list[dict[str, str]]) -> Respuesta:
        cuerpo = {"model": self.modelo,
                  "messages": [{"role": "system", "content": sistema}, *map(_a_compatible, mensajes)]}
        cabeceras = {"Authorization": f"Bearer {self._clave}"} if self._clave else {}
        try:
            r = await self._cliente.post(f"{self.url}/chat/completions", json=cuerpo, headers=cabeceras)
        except httpx.HTTPError as e:
            raise ErrorModelo(f"{self.nombre} no responde ({type(e).__name__}).") from e
        if r.status_code != 200:
            raise ErrorModelo(f"{self.nombre} devolvió {r.status_code}.")
        try:
            datos = r.json()
            texto = datos["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise ErrorModelo(f"{self.nombre} contestó con un formato que no se entiende.") from e
        uso = datos.get("usage") or {}
        tokens = {"tokens_entrada": int(uso.get("prompt_tokens") or 0),
                  "tokens_salida": int(uso.get("completion_tokens") or 0)}
        if not isinstance(texto, str) or not texto.strip():
            raise ErrorModelo(f"{self.nombre} contestó sin texto.", uso=Respuesta("", **tokens))
        return Respuesta(texto, **tokens)


def _a_compatible(mensaje: dict) -> dict:
    """Los bloques de imagen pasan al formato de la API compatible con la de OpenAI."""
    contenido = mensaje.get("content")
    if not isinstance(contenido, list):
        return mensaje
    bloques = []
    for b in contenido:
        if b.get("type") == "image":
            fuente = b["source"]
            bloques.append({"type": "image_url",
                            "image_url": {"url": f"data:{fuente['media_type']};base64,{fuente['data']}"}})
        else:
            bloques.append({"type": "text", "text": b.get("text", "")})
    return {**mensaje, "content": bloques}


def texto_de(contenido) -> str:
    """El texto de un mensaje, venga como cadena o como lista de bloques."""
    if isinstance(contenido, str):
        return contenido
    return "\n".join(b.get("text", "") for b in contenido or [] if b.get("type") == "text")


def construir(entrada: Mapping, clave: str = "") -> Modelo:
    """El modelo que describe una entrada del fichero de modelos."""
    nombre = str(entrada["nombre"])
    para = str(entrada.get("para", ""))
    precios = {"precio_entrada": float(entrada.get("precio_entrada", 0)),
               "precio_salida": float(entrada.get("precio_salida", 0))}
    tipo = str(entrada.get("tipo", "compatible"))
    if tipo == "claude":
        if not clave:
            raise ValueError(f"El modelo {nombre!r} es de tipo claude y necesita clave_env.")
        from .claude import ModeloClaude   # aquí, para no cargar el SDK si no hay ningún Claude
        return ModeloClaude(nombre, str(entrada["modelo"]), clave, para, **precios,
                            **({"max_tokens": int(entrada["max_tokens"])} if entrada.get("max_tokens") else {}),
                            esfuerzo=str(entrada.get("esfuerzo", "")))
    if tipo == "compatible":
        return ModeloCompatible(nombre, str(entrada["url"]), str(entrada["modelo"]), clave, para, **precios,
                                imagenes=bool(entrada.get("imagenes", False)))
    raise ValueError(f"El modelo {nombre!r} tiene un tipo que no existe: {tipo!r}.")


async def listar_disponibles(tipo: str, url: str, clave: str) -> list[str]:
    """Los identificadores de modelo que ofrece ese proveedor a esa clave."""
    if tipo == "claude":
        from .claude import listar_claude
        return await listar_claude(clave)
    cabeceras = {"Authorization": f"Bearer {clave}"} if clave else {}
    try:
        async with httpx.AsyncClient(timeout=20) as cliente:
            r = await cliente.get(f"{url.rstrip('/')}/models", headers=cabeceras)
    except httpx.HTTPError as e:
        raise ErrorModelo(f"El servidor no responde ({type(e).__name__}).") from e
    if r.status_code != 200:
        raise ErrorModelo(f"El servidor devolvió {r.status_code} al pedir la lista de modelos.")
    try:
        return sorted(str(m["id"]) for m in r.json()["data"])
    except (ValueError, KeyError, TypeError) as e:
        raise ErrorModelo("El servidor contestó la lista de modelos con un formato que no se entiende.") from e


def cargar_modelos(ruta: Path, entorno: Mapping[str, str]) -> tuple[dict[str, Modelo], str]:
    """Lee el fichero de modelos. Devuelve los modelos por nombre y el nombre del que hace de capataz.

    Si el fichero no existe devuelve `({}, "")` y la oficina arranca en modo demostración.
    """
    if not ruta.is_file():
        return {}, ""
    with ruta.open("rb") as f:
        datos = tomllib.load(f)
    modelos: dict[str, Modelo] = {}
    jefe = ""
    for entrada in datos.get("modelo", []):
        nombre = str(entrada["nombre"])
        if nombre in modelos:
            raise ValueError(f"Hay dos modelos con el nombre {nombre!r} en {ruta}.")
        variable = str(entrada.get("clave_env", ""))
        clave = entorno.get(variable, "") if variable else ""
        if variable and not clave:
            raise ValueError(f"El modelo {nombre!r} pide la variable {variable}, que está vacía.")
        modelos[nombre] = construir(entrada, clave)
        if entrada.get("capataz") and not jefe:
            jefe = nombre
    if modelos and not jefe:
        jefe = next(iter(modelos))
    return modelos, jefe
