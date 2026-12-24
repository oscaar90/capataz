"""El único camino a la red del navegador de las capturas: un túnel local que solo conecta con direcciones públicas.

Es un servidor SOCKS5 mínimo que vive lo que dura una captura. El navegador le pide cada conexión por su nombre, también
las de los marcos, las redirecciones y los websockets. El túnel resuelve el nombre, comprueba que todas sus direcciones
son públicas y conecta con la que ha comprobado. Así da igual a qué redirija una web y que su nombre cambie de dirección
entre la comprobación y la conexión: a la propia máquina y a la red local no se llega.
"""

from __future__ import annotations

import asyncio
import ipaddress

from .lector_web import Resolver, _es_publica, resolver_sistema

SEGUNDOS_CONEXION = 15
VERSION, SIN_CLAVE, NINGUN_METODO, CONECTAR = 5, 0, 0xFF, 1
IPV4, NOMBRE, IPV6 = 1, 3, 4
BIEN, NO_PERMITIDO, SIN_RESPUESTA, ORDEN_DESCONOCIDA, TIPO_DESCONOCIDO = 0, 2, 4, 7, 8


class _Rechazo(Exception):
    def __init__(self, codigo: int):
        self.codigo = codigo


class Tunel:
    """Se usa con `async with`. `servidor` es lo que se le da al navegador como proxy."""

    def __init__(self, resolver: Resolver = resolver_sistema, abrir=asyncio.open_connection):
        self._resolver = resolver
        self._abrir = abrir
        self._conexiones: set[asyncio.Task] = set()
        self.servidor = ""

    async def __aenter__(self) -> Tunel:
        self._escucha = await asyncio.start_server(self._atender, "127.0.0.1", 0)
        self.servidor = f"socks5://127.0.0.1:{self._escucha.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *_) -> None:
        self._escucha.close()
        for tarea in list(self._conexiones):
            tarea.cancel()
        await asyncio.gather(*self._conexiones, return_exceptions=True)

    async def _atender(self, lee: asyncio.StreamReader, escribe: asyncio.StreamWriter) -> None:
        tarea = asyncio.current_task()
        self._conexiones.add(tarea)
        fuera = None
        try:
            try:
                async with asyncio.timeout(SEGUNDOS_CONEXION):
                    host, puerto = await self._peticion(lee, escribe)
                    fuera_lee, fuera = await self._conectar(host, puerto)
            except _Rechazo as r:
                await _contestar(escribe, r.codigo)
                return
            except TimeoutError:
                await _contestar(escribe, SIN_RESPUESTA)
                return
            await _contestar(escribe, BIEN)
            await asyncio.gather(_pasar(lee, fuera), _pasar(fuera_lee, escribe))
        except (OSError, asyncio.IncompleteReadError, asyncio.CancelledError):
            pass   # el navegador o la web han colgado, o la captura ha terminado
        finally:
            for extremo in (escribe, fuera):
                if extremo is not None:
                    extremo.close()
            self._conexiones.discard(tarea)

    async def _peticion(self, lee: asyncio.StreamReader, escribe: asyncio.StreamWriter) -> tuple[str, int]:
        version, cuantos = await lee.readexactly(2)
        metodos = await lee.readexactly(cuantos)
        if version != VERSION or SIN_CLAVE not in metodos:
            escribe.write(bytes([VERSION, NINGUN_METODO]))
            raise asyncio.IncompleteReadError(b"", None)
        escribe.write(bytes([VERSION, SIN_CLAVE]))
        await escribe.drain()
        _, orden, _, tipo = await lee.readexactly(4)
        if tipo == NOMBRE:
            host = (await lee.readexactly((await lee.readexactly(1))[0])).decode("ascii", "replace")
        elif tipo in (IPV4, IPV6):
            host = str(ipaddress.ip_address(await lee.readexactly(4 if tipo == IPV4 else 16)))
        else:
            raise _Rechazo(TIPO_DESCONOCIDO)
        puerto = int.from_bytes(await lee.readexactly(2), "big")
        if orden != CONECTAR:
            raise _Rechazo(ORDEN_DESCONOCIDA)
        return host, puerto

    async def _conectar(self, host: str, puerto: int):
        try:
            ips = await self._resolver(host, puerto)
        except (OSError, ValueError) as e:
            raise _Rechazo(SIN_RESPUESTA) from e
        if not ips or not all(_es_publica(ip) for ip in ips):
            raise _Rechazo(NO_PERMITIDO)
        for ip in dict.fromkeys(ips):   # a la dirección comprobada, no al nombre: podría apuntar ya a otro sitio
            try:
                return await self._abrir(ip, puerto)
            except OSError:
                continue
        raise _Rechazo(SIN_RESPUESTA)


async def _contestar(escribe: asyncio.StreamWriter, codigo: int) -> None:
    escribe.write(bytes([VERSION, codigo, 0, IPV4]) + bytes(6))
    await escribe.drain()


async def _pasar(lee: asyncio.StreamReader, escribe: asyncio.StreamWriter) -> None:
    while datos := await lee.read(65536):
        escribe.write(datos)
        await escribe.drain()
    if escribe.can_write_eof():
        escribe.write_eof()
