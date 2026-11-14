from __future__ import annotations

import tomllib

import pytest

from capataz.registro import PROVEEDORES, EntradaMala, Registro, validar

from conftest import LlaveroDeMentira, fabrica_de_mentira

CLAUDE = {"nombre": "opus", "tipo": "claude", "modelo": "modelo-inventado", "clave_env": "CLAVE_DE_PRUEBA",
          "para": 'difíciles y con "comillas"', "precio_entrada": 4, "precio_salida": 20.5, "capataz": True}
LOCAL = {"nombre": "local", "url": "http://127.0.0.1:9/v1/", "modelo": "uno"}


def registro(tmp_path, **claves) -> Registro:
    return Registro(tmp_path / "config" / "modelos.toml", LlaveroDeMentira(**claves), fabrica_de_mentira)


def test_guardar_escribe_un_fichero_que_se_vuelve_a_leer_igual(tmp_path):
    r = registro(tmp_path)
    r.guardar(CLAUDE, "clave-inventada")
    r.guardar(LOCAL)
    texto = r.ruta.read_text(encoding="utf-8")
    assert "clave-inventada" not in texto                       # la clave va al llavero, no al fichero
    assert r.claves.claves == {"CLAVE_DE_PRUEBA": "clave-inventada"}
    leido = tomllib.loads(texto)["modelo"]
    assert leido[0] == {"nombre": "opus", "tipo": "claude", "modelo": "modelo-inventado",
                        "clave_env": "CLAVE_DE_PRUEBA", "para": 'difíciles y con "comillas"', "precio_entrada": 4,
                        "precio_salida": 20.5, "capataz": True}
    assert leido[1] == {"nombre": "local", "tipo": "compatible", "url": "http://127.0.0.1:9/v1", "modelo": "uno"}
    otro = Registro(r.ruta, r.claves, fabrica_de_mentira)
    assert otro.entradas == r.entradas
    modelos, jefe = otro.modelos()
    assert list(modelos) == ["opus", "local"] and jefe == "opus"
    assert modelos["opus"].clave == "clave-inventada" and modelos["local"].clave == ""


def test_guardar_con_el_mismo_nombre_sustituye_y_solo_hay_un_capataz(tmp_path):
    r = registro(tmp_path, CLAVE_DE_PRUEBA="x")
    r.guardar(CLAUDE)
    r.guardar({**LOCAL, "capataz": True})
    r.guardar({**CLAUDE, "para": "otra cosa", "capataz": False})
    assert [(e["nombre"], e["capataz"]) for e in r.entradas] == [("opus", False), ("local", True)]
    assert r.entradas[0]["para"] == "otra cosa"
    assert r.hacer_capataz("opus") and r.modelos()[1] == "opus"
    assert r.hacer_capataz("no-existe") is False


def test_quitar(tmp_path):
    r = registro(tmp_path, CLAVE_DE_PRUEBA="x")
    r.guardar(CLAUDE)
    assert r.quitar("opus") is True and r.quitar("opus") is False
    assert r.modelos() == ({}, "")
    assert r.claves.claves == {"CLAVE_DE_PRUEBA": "x"}           # la clave se queda en el llavero
    assert "[[modelo]]" not in r.ruta.read_text(encoding="utf-8")


def test_un_modelo_sin_clave_se_queda_fuera_sin_tirar_la_oficina(tmp_path):
    r = registro(tmp_path)
    r.guardar(CLAUDE)
    r.guardar(LOCAL)
    modelos, jefe = r.modelos()
    assert list(modelos) == ["local"] and jefe == "local"
    assert "CLAVE_DE_PRUEBA" in r.problemas["opus"]
    assert [e["problema"] for e in r.lista()] == [r.problemas["opus"], ""]


def test_un_modelo_que_no_se_puede_preparar_se_queda_fuera(tmp_path):
    def fabrica(entrada, clave):
        if entrada["nombre"] == "local":
            raise RuntimeError("roto")
        return fabrica_de_mentira(entrada, clave)

    r = Registro(tmp_path / "modelos.toml", LlaveroDeMentira(CLAVE_DE_PRUEBA="x"), fabrica)
    r.guardar(LOCAL)
    r.guardar(CLAUDE)
    assert list(r.modelos()[0]) == ["opus"] and "local" in r.problemas


@pytest.mark.parametrize("cambio, texto", [
    ({"nombre": "con espacios"}, "nombre"),
    ({"nombre": ""}, "nombre"),
    ({"modelo": ""}, "identificador"),
    ({"tipo": "raro"}, "tipo"),
    ({"url": "ftp://x"}, "dirección"),
    ({"url": ""}, "dirección"),
    ({"clave_env": "minusculas"}, "variable"),
    ({"precio_entrada": -1}, "negativo"),
    ({"precio_salida": "caro"}, "número"),
    ({"para": "dos\nlíneas"}, "caracteres raros"),
    ({"esfuerzo": "mucho"}, "esfuerzo"),
    ({"tipo": "claude", "clave_env": ""}, "Claude"),
])
def test_entradas_que_no_valen(cambio, texto):
    with pytest.raises(EntradaMala, match=texto):
        validar({**LOCAL, **cambio})


def test_clave_sin_variable_o_con_caracteres_raros_no_se_guarda(tmp_path):
    r = registro(tmp_path)
    with pytest.raises(EntradaMala, match="variable"):
        r.guardar(LOCAL, "clave-inventada")
    with pytest.raises(EntradaMala, match="clave"):
        r.guardar(CLAUDE, "clave\ninventada")
    assert r.claves.claves == {} and r.entradas == [] and not r.ruta.exists()


def test_fichero_escrito_a_mano_con_un_modelo_malo_da_un_error_claro(tmp_path):
    ruta = tmp_path / "modelos.toml"
    ruta.write_text('[[modelo]]\nnombre = "a"\nurl = "http://x/v1"\nmodelo = "m"\n\n'
                    '[[modelo]]\nnombre = "a"\nurl = "http://x/v1"\nmodelo = "m"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="dos modelos"):
        Registro(ruta, LlaveroDeMentira())
    ruta.write_text('[[modelo]]\nnombre = "a"\nmodelo = "m"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="dirección"):
        Registro(ruta, LlaveroDeMentira())


def test_los_proveedores_del_panel_son_entradas_validas():
    for p in PROVEEDORES:
        if p["id"] == "otro":
            continue
        entrada = validar({"nombre": "x", "modelo": "m", "tipo": p["tipo"], "url": p["url"],
                           "clave_env": p["clave_env"]})
        assert entrada["url"] == p["url"]                        # tal cual, sin barra final que se pierda
