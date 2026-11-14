from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from capataz.modelos import ErrorModelo, ModeloCompatible, cargar_modelos


def modelo_con(manejador, clave: str = "") -> ModeloCompatible:
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(manejador))
    return ModeloCompatible("local", "http://modelo.invalid/v1/", "modelo-inventado", clave, cliente=cliente)


def test_manda_sistema_mensajes_y_clave_y_lee_texto_y_uso():
    visto = {}

    def manejador(peticion: httpx.Request) -> httpx.Response:
        visto["url"] = str(peticion.url)
        visto["autorizacion"] = peticion.headers.get("authorization")
        visto["cuerpo"] = json.loads(peticion.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hola"}}],
                                         "usage": {"prompt_tokens": 12, "completion_tokens": 3}})

    r = asyncio.run(modelo_con(manejador, "clave-inventada").responder("Eres X.", [{"role": "user", "content": "a"}]))
    assert (r.texto, r.tokens_entrada, r.tokens_salida) == ("hola", 12, 3)
    assert visto["url"] == "http://modelo.invalid/v1/chat/completions"
    assert visto["autorizacion"] == "Bearer clave-inventada"
    assert visto["cuerpo"] == {"model": "modelo-inventado", "messages": [
        {"role": "system", "content": "Eres X."}, {"role": "user", "content": "a"}]}


def test_sin_clave_no_manda_cabecera_y_sin_uso_cuenta_cero():
    def manejador(peticion: httpx.Request) -> httpx.Response:
        assert "authorization" not in peticion.headers
        return httpx.Response(200, json={"choices": [{"message": {"content": "hola"}}]})

    r = asyncio.run(modelo_con(manejador).responder("s", []))
    assert (r.tokens_entrada, r.tokens_salida) == (0, 0)


@pytest.mark.parametrize("respuesta", [
    httpx.Response(500, text="roto"),
    httpx.Response(200, text="no es json"),
    httpx.Response(200, json={"choices": []}),
    httpx.Response(200, json={"choices": [{"message": {"content": "  "}}]}),
])
def test_respuestas_malas_son_error_del_modelo(respuesta):
    with pytest.raises(ErrorModelo):
        asyncio.run(modelo_con(lambda p: respuesta).responder("s", []))


def test_sin_red_es_error_del_modelo():
    def manejador(peticion):
        raise httpx.ConnectError("sin red")

    with pytest.raises(ErrorModelo, match="no responde"):
        asyncio.run(modelo_con(manejador).responder("s", []))


def test_la_clave_no_sale_al_imprimir_el_modelo():
    assert "clave-inventada" not in repr(modelo_con(lambda p: None, "clave-inventada"))


FICHERO = """
[[modelo]]
nombre = "local"
url = "http://127.0.0.1:9/v1"
modelo = "uno"
para = "tareas cortas"

[[modelo]]
nombre = "nube"
url = "https://proveedor.invalid/v1"
modelo = "dos"
clave_env = "CLAVE_DE_PRUEBA"
capataz = true
"""


def test_cargar_modelos(tmp_path):
    ruta = tmp_path / "modelos.toml"
    ruta.write_text(FICHERO, encoding="utf-8")
    modelos, jefe = cargar_modelos(ruta, {"CLAVE_DE_PRUEBA": "clave-inventada"})
    assert list(modelos) == ["local", "nube"]
    assert jefe == "nube"
    assert modelos["local"].para == "tareas cortas"


def test_sin_marca_de_capataz_lo_es_el_primero(tmp_path):
    ruta = tmp_path / "modelos.toml"
    ruta.write_text(FICHERO.replace("capataz = true", ""), encoding="utf-8")
    assert cargar_modelos(ruta, {"CLAVE_DE_PRUEBA": "x"})[1] == "local"


def test_clave_que_falta_en_el_entorno_es_un_error_claro(tmp_path):
    ruta = tmp_path / "modelos.toml"
    ruta.write_text(FICHERO, encoding="utf-8")
    with pytest.raises(ValueError, match="CLAVE_DE_PRUEBA"):
        cargar_modelos(ruta, {})


def test_sin_fichero_no_hay_modelos(tmp_path):
    assert cargar_modelos(tmp_path / "no-existe.toml", {}) == ({}, "")
