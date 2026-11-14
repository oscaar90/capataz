from __future__ import annotations

import asyncio
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from capataz.claude import ModeloClaude
from capataz.modelos import ErrorModelo, Respuesta, cargar_modelos


def mensaje(texto: str = "hola", motivo: str = "end_turn", entrada: int = 12, salida: int = 3, cache: int = 0):
    bloques = [SimpleNamespace(type="thinking", thinking="")]
    if texto:
        bloques.append(SimpleNamespace(type="text", text=texto))
    uso = SimpleNamespace(input_tokens=entrada, output_tokens=salida, cache_creation_input_tokens=None,
                          cache_read_input_tokens=cache)
    return SimpleNamespace(content=bloques, stop_reason=motivo, usage=uso)


class ClienteDeMentira:
    """Imita `AsyncAnthropic().messages.stream(...)`: devuelve un mensaje o lanza una excepción."""

    def __init__(self, resultado):
        self.resultado = resultado
        self.pedido: dict = {}
        self.messages = self

    def stream(self, **pedido):
        self.pedido = pedido
        return self

    async def __aenter__(self):
        if isinstance(self.resultado, Exception):
            raise self.resultado
        return self

    async def __aexit__(self, *_):
        return False

    async def get_final_message(self):
        return self.resultado


def claude(resultado, **mas) -> tuple[ModeloClaude, ClienteDeMentira]:
    cliente = ClienteDeMentira(resultado)
    return ModeloClaude("claude", "modelo-inventado", "clave-inventada", cliente=cliente, **mas), cliente


def error_de_estado(clase, codigo: int):
    peticion = httpx2.Request("POST", "https://api.invalid/v1/messages")
    return clase("mal", response=httpx2.Response(codigo, request=peticion), body=None)


def test_manda_sistema_y_mensajes_y_lee_texto_y_uso():
    modelo, cliente = claude(mensaje(cache=100))
    r = asyncio.run(modelo.responder("Eres X.", [{"role": "user", "content": "a"}]))
    assert (r.texto, r.tokens_entrada, r.tokens_salida) == ("hola", 112, 3)   # la caché cuenta como entrada
    assert cliente.pedido == {"model": "modelo-inventado", "max_tokens": 32000, "system": "Eres X.",
                              "messages": [{"role": "user", "content": "a"}]}


def test_el_esfuerzo_solo_se_manda_si_se_pide():
    modelo, cliente = claude(mensaje(), esfuerzo="low")
    asyncio.run(modelo.responder("s", []))
    assert cliente.pedido["output_config"] == {"effort": "low"}


def test_respuesta_cortada_por_longitud_lo_dice():
    modelo, _ = claude(mensaje("a medias", motivo="max_tokens"), max_tokens=50)
    assert "máximo de 50 tokens" in asyncio.run(modelo.responder("s", [])).texto


@pytest.mark.parametrize("resultado, texto", [
    (mensaje("", motivo="refusal"), "negado"),
    (mensaje("no puedo", motivo="refusal"), "negado"),
    (mensaje(""), "sin texto"),
    (error_de_estado(anthropic.AuthenticationError, 401), "rechaza la clave"),
    (error_de_estado(anthropic.NotFoundError, 404), "no conoce el modelo"),
    (error_de_estado(anthropic.RateLimitError, 429), "límite"),
    (error_de_estado(anthropic.InternalServerError, 500), "devolvió 500"),
    (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.invalid")), "no responde"),
])
def test_lo_que_sale_mal_es_error_del_modelo(resultado, texto):
    with pytest.raises(ErrorModelo, match=texto):
        asyncio.run(claude(resultado)[0].responder("s", []))


def test_la_clave_no_sale_al_imprimir_ni_en_el_error():
    modelo, _ = claude(error_de_estado(anthropic.AuthenticationError, 401))
    assert "clave-inventada" not in repr(modelo)
    with pytest.raises(ErrorModelo) as e:
        asyncio.run(modelo.responder("s", []))
    assert "clave-inventada" not in str(e.value)


def test_coste_segun_el_precio_declarado():
    modelo, _ = claude(mensaje(), precio_entrada=4, precio_salida=20)
    assert modelo.coste(Respuesta("x", 1_000_000, 500_000)) == pytest.approx(14)


FICHERO = """
[[modelo]]
nombre = "jefe"
tipo = "claude"
modelo = "modelo-inventado"
clave_env = "CLAVE_DE_PRUEBA"
precio_entrada = 4
precio_salida = 20
esfuerzo = "medium"
capataz = true
"""


def test_cargar_un_modelo_de_tipo_claude(tmp_path):
    ruta = tmp_path / "modelos.toml"
    ruta.write_text(FICHERO, encoding="utf-8")
    modelos, jefe = cargar_modelos(ruta, {"CLAVE_DE_PRUEBA": "clave-inventada"})
    m = modelos[jefe]
    assert isinstance(m, ModeloClaude)
    assert (m.modelo, m.precio_entrada, m.precio_salida, m.esfuerzo) == ("modelo-inventado", 4, 20, "medium")


def test_claude_sin_clave_y_tipo_desconocido_son_errores_claros(tmp_path):
    ruta = tmp_path / "modelos.toml"
    ruta.write_text(FICHERO.replace('clave_env = "CLAVE_DE_PRUEBA"\n', ""), encoding="utf-8")
    with pytest.raises(ValueError, match="clave_env"):
        cargar_modelos(ruta, {})
    ruta.write_text(FICHERO.replace('"claude"', '"otro"'), encoding="utf-8")
    with pytest.raises(ValueError, match="tipo"):
        cargar_modelos(ruta, {"CLAVE_DE_PRUEBA": "x"})
