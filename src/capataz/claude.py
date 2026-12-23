"""Adaptador de Claude con el SDK oficial de Anthropic.

Pide la respuesta en streaming y se queda con el mensaje final, para que una entrega larga no choque con el tiempo de
espera de una petición normal. No manda `thinking`: los modelos actuales de Claude piensan solos cuando hace falta.
"""

from __future__ import annotations

import anthropic

from .modelos import ErrorModelo, Modelo, Respuesta

# El pensamiento del modelo también cuenta para este máximo. Con 16.000, en el segundo encargo real una tarea larga de
# Opus se quedó sin sitio a media entrega: gastó dos tercios pensando.
MAX_TOKENS = 32000


class ModeloClaude(Modelo):
    ve_imagenes = True   # todos los Claude actuales leen imágenes

    def __init__(self, nombre: str, modelo: str, clave: str, para: str = "", precio_entrada: float = 0,
                 precio_salida: float = 0, max_tokens: int = MAX_TOKENS, esfuerzo: str = "",
                 cliente: anthropic.AsyncAnthropic | None = None):
        self.nombre = nombre
        self.modelo = modelo
        self.para = para
        self.precio_entrada = precio_entrada
        self.precio_salida = precio_salida
        self.max_tokens = max_tokens
        self.esfuerzo = esfuerzo
        self._cliente = cliente or anthropic.AsyncAnthropic(api_key=clave)

    def __repr__(self) -> str:   # sin la clave
        return f"ModeloClaude({self.nombre!r}, {self.modelo!r})"

    async def responder(self, sistema: str, mensajes: list[dict[str, str]]) -> Respuesta:
        extra = {"output_config": {"effort": self.esfuerzo}} if self.esfuerzo else {}
        try:
            async with self._cliente.messages.stream(model=self.modelo, max_tokens=self.max_tokens, system=sistema,
                                                     messages=mensajes, **extra) as flujo:
                mensaje = await flujo.get_final_message()
        except anthropic.AuthenticationError as e:
            raise ErrorModelo(f"{self.nombre} rechaza la clave.") from e
        except anthropic.PermissionDeniedError as e:
            raise ErrorModelo(f"La clave de {self.nombre} no tiene permiso para {self.modelo}.") from e
        except anthropic.NotFoundError as e:
            raise ErrorModelo(f"{self.nombre} no conoce el modelo {self.modelo}.") from e
        except anthropic.RateLimitError as e:
            raise ErrorModelo(f"{self.nombre} ha llegado a su límite de peticiones.") from e
        except anthropic.APIStatusError as e:
            raise ErrorModelo(f"{self.nombre} devolvió {e.status_code}.") from e
        except anthropic.APIConnectionError as e:   # incluye el tiempo de espera agotado
            raise ErrorModelo(f"{self.nombre} no responde ({type(e).__name__}).") from e

        uso = mensaje.usage
        entrada = (uso.input_tokens or 0) + (uso.cache_creation_input_tokens or 0) + (uso.cache_read_input_tokens or 0)
        respuesta = {"tokens_entrada": entrada, "tokens_salida": uso.output_tokens or 0}
        texto = "".join(b.text for b in mensaje.content if b.type == "text").strip()
        if mensaje.stop_reason == "refusal":
            raise ErrorModelo(f"{self.nombre} se ha negado a contestar.", uso=Respuesta("", **respuesta))
        if not texto:
            raise ErrorModelo(f"{self.nombre} contestó sin texto ({mensaje.stop_reason}).",
                              uso=Respuesta("", **respuesta))
        if mensaje.stop_reason == "max_tokens":
            texto += f"\n[cortado: la respuesta ha llegado al máximo de {self.max_tokens} tokens]"
        return Respuesta(texto, **respuesta)


async def listar_claude(clave: str) -> list[str]:
    """Los modelos de Claude que ve esa clave."""
    try:
        async with anthropic.AsyncAnthropic(api_key=clave) as cliente:
            return sorted([m.id async for m in cliente.models.list()])
    except anthropic.AuthenticationError as e:
        raise ErrorModelo("Anthropic rechaza la clave.") from e
    except anthropic.APIStatusError as e:
        raise ErrorModelo(f"Anthropic devolvió {e.status_code} al pedir la lista de modelos.") from e
    except anthropic.APIConnectionError as e:
        raise ErrorModelo(f"Anthropic no responde ({type(e).__name__}).") from e
