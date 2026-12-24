"""El túnel de las capturas. Sin navegador ni red: los nombres y las conexiones son de mentira y todo pasa en local."""

from __future__ import annotations

import asyncio

from capataz.tunel import BIEN, NO_PERMITIDO, ORDEN_DESCONOCIDA, SIN_RESPUESTA, Tunel

PUBLICA = "93.184.216.34"
NOMBRES = {"web.invalid": [PUBLICA], "casa.invalid": ["127.0.0.1"], "router.invalid": ["192.168.1.1"],
           "mixta.invalid": [PUBLICA, "10.0.0.5"]}


async def resolver(host: str, puerto: int) -> list[str]:
    if host in NOMBRES:
        return NOMBRES[host]
    if host.replace(".", "").isdigit() or ":" in host:
        return [host]
    raise OSError("no existe")


def pedir(host: str | bytes, orden: int = 1, resolver=resolver) -> tuple[int, bytes, list]:
    """Pide una conexión como haría el navegador. Devuelve la respuesta, lo que llega de la web y a qué se conectó."""
    async def prueba():
        async def web(lee, escribe):
            escribe.write(b"eco:" + await lee.read(100))
            await escribe.drain()
            escribe.close()

        abiertas = []
        servidor = await asyncio.start_server(web, "127.0.0.1", 0)

        async def abrir(ip, puerto):
            abiertas.append((ip, puerto))
            return await asyncio.open_connection("127.0.0.1", servidor.sockets[0].getsockname()[1])

        async with servidor, Tunel(resolver, abrir) as tunel:
            lee, escribe = await asyncio.open_connection("127.0.0.1", int(tunel.servidor.rsplit(":", 1)[1]))
            escribe.write(b"\x05\x01\x00")
            assert await lee.readexactly(2) == b"\x05\x00"
            destino = (b"\x03" + bytes([len(host)]) + host.encode()) if isinstance(host, str) else host
            escribe.write(bytes([5, orden, 0]) + destino + (443).to_bytes(2, "big"))
            codigo = (await lee.readexactly(10))[1]
            llega = b""
            if codigo == BIEN:
                escribe.write(b"hola")
                llega = await lee.read(100)
            escribe.close()
        return codigo, llega, abiertas

    return asyncio.run(asyncio.wait_for(prueba(), 5))


def test_conecta_con_una_direccion_publica_y_pasa_los_datos():
    assert pedir("web.invalid") == (BIEN, b"eco:hola", [(PUBLICA, 443)])


def test_no_llega_a_la_propia_maquina_ni_a_la_red_local():
    for destino in ("casa.invalid", "router.invalid", "mixta.invalid", "127.0.0.1",
                    b"\x01\x7f\x00\x00\x01", b"\x01\xa9\xfe\xa9\xfe", b"\x04" + bytes(15) + b"\x01"):
        assert pedir(destino) == (NO_PERMITIDO, b"", []), destino


def test_un_nombre_que_cambia_de_direccion_no_cuela():
    respuestas = iter([[PUBLICA], ["127.0.0.1"]])

    async def cambia(host, puerto):
        return next(respuestas)

    assert pedir("trampa.invalid", resolver=cambia)[2] == [(PUBLICA, 443)]   # conecta con la que ha comprobado
    assert pedir("trampa.invalid", resolver=cambia) == (NO_PERMITIDO, b"", [])


def test_lo_que_no_existe_o_no_es_una_conexion_se_rechaza():
    assert pedir("nada.invalid") == (SIN_RESPUESTA, b"", [])
    assert pedir("web.invalid", orden=2) == (ORDEN_DESCONOCIDA, b"", [])
