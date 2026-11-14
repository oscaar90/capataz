"""La web local: sirve la página de la oficina, la API del encargo y la del panel de modelos.

Solo escucha en la propia máquina. Aun así se comprueba el nombre de host y el origen de las peticiones, para que otra
página abierta en el mismo navegador no pueda mandar encargos.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .claves import SinLlavero
from .demo import ModeloDemo
from .modelos import ErrorModelo, listar_disponibles
from .oficina import Oficina
from .registro import PROVEEDORES, EntradaMala, Registro

ESTATICO = Path(__file__).resolve().parent / "estatico"
HOSTS = ("127.0.0.1", "localhost")


class Mensaje(BaseModel):
    texto: str = Field(min_length=1, max_length=20_000)


class Ficha(BaseModel):
    """Un modelo tal como lo manda el panel. `clave` solo viaja hacia aquí, para el llavero; nunca vuelve."""
    nombre: str = Field(max_length=200)
    tipo: str = Field(default="compatible", max_length=20)
    url: str = Field(default="", max_length=300)
    modelo: str = Field(max_length=200)
    clave_env: str = Field(default="", max_length=61)
    para: str = Field(default="", max_length=200)
    precio_entrada: float = 0
    precio_salida: float = 0
    capataz: bool = False
    max_tokens: int = 0
    esfuerzo: str = Field(default="", max_length=10)
    clave: str = Field(default="", max_length=500)


class Consulta(BaseModel):
    tipo: str = Field(default="compatible", max_length=20)
    url: str = Field(default="", max_length=300)
    clave_env: str = Field(default="", max_length=61)
    clave: str = Field(default="", max_length=500)


def crear_app(oficina: Oficina, modo: str, hosts: tuple[str, ...] = HOSTS,
              registro: Registro | None = None) -> FastAPI:
    app = FastAPI(title="Capataz", docs_url=None, redoc_url=None, openapi_url=None)
    ahora = {"modo": modo}
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(hosts))

    @app.middleware("http")
    async def mismo_origen(request: Request, call_next):
        origen = request.headers.get("origin")
        if request.method != "GET" and origen and urlsplit(origen).netloc != request.headers.get("host"):
            return JSONResponse({"error": "Petición desde otro origen."}, status_code=403)
        return await call_next(request)

    @app.get("/api/estado")
    async def estado():
        return {
            "modo": ahora["modo"],
            "fase": oficina.fase,
            "capataz": oficina.jefe,
            "modelos": [{"nombre": m.nombre, "para": m.para} for m in oficina.modelos.values()],
            "llamadas": oficina.llamadas,
            "tope_llamadas": oficina.topes.llamadas,
        }

    @app.get("/api/historial")
    async def historial(desde: int = 0):
        return oficina.bus.historial(desde)

    @app.get("/api/eventos")
    async def eventos(request: Request, desde: int = 0):
        try:
            desde = max(desde, int(request.headers.get("last-event-id") or 0))
        except ValueError:
            pass

        async def flujo():
            cola = oficina.bus.suscribir()   # antes de leer el historial, para no perder nada entre medias
            ultimo = desde
            try:
                for evento in oficina.bus.historial(desde):
                    ultimo = evento["n"]
                    yield _sse(evento)
                while True:
                    try:
                        evento = await asyncio.wait_for(cola.get(), 15)
                    except TimeoutError:
                        yield ": sigo aquí\n\n"
                        continue
                    if evento["n"] > ultimo:
                        ultimo = evento["n"]
                        yield _sse(evento)
            finally:
                oficina.bus.baja(cola)

        return StreamingResponse(flujo(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/api/mensaje")
    async def mensaje(m: Mensaje):
        hecho = oficina.recibir(m.texto.strip())
        if hecho == "ocupado":
            return JSONResponse({"error": "El equipo está trabajando. Espera al parte o para el encargo."},
                                status_code=409)
        return {"hecho": hecho}

    @app.post("/api/parar")
    async def parar():
        return {"parado": oficina.parar()}

    # --- panel de modelos ----------------------------------------------------------------------------------------

    def error(texto: str, codigo: int = 400) -> JSONResponse:
        return JSONResponse({"error": texto}, status_code=codigo)

    def panel() -> dict:
        variables = {p["clave_env"] for p in PROVEEDORES} | {e["clave_env"] for e in registro.entradas}
        return {"modelos": registro.lista(), "capataz": oficina.jefe if ahora["modo"] == "modelos" else "",
                "modo": ahora["modo"], "proveedores": PROVEEDORES, "fichero": str(registro.ruta),
                # qué variables tienen ya clave guardada. Solo sí o no: la clave no sale de aquí
                "claves": {v: bool(registro.claves.get(v, "")) for v in sorted(variables) if v}}

    def aplicar() -> None:
        """Pone en la oficina lo que dice el fichero. Sin ningún modelo que funcione, vuelve la demostración."""
        modelos, jefe = registro.modelos()
        if modelos:
            oficina.cambiar_modelos(modelos, jefe)
            ahora["modo"] = "modelos"
        else:
            oficina.cambiar_modelos({"demo": ModeloDemo()}, "demo")
            ahora["modo"] = "demo"

    def cambiar(accion) -> JSONResponse | dict:
        if registro is None:
            return error("Esta oficina no tiene fichero de modelos.", 404)
        if oficina.fase != "libre":
            return error("Hay un encargo en marcha. Los modelos se cambian cuando termine.", 409)
        try:
            if accion() is False:
                return error("No hay ningún modelo con ese nombre.", 404)
        except (EntradaMala, SinLlavero) as e:
            return error(str(e))
        aplicar()
        return panel()

    @app.get("/api/modelos")
    async def modelos():
        if registro is None:
            return error("Esta oficina no tiene fichero de modelos.", 404)
        return panel()

    @app.post("/api/modelos")
    async def guardar_modelo(f: Ficha):
        return cambiar(lambda: registro.guardar(f.model_dump(exclude={"clave"}), f.clave))

    @app.delete("/api/modelos/{nombre}")
    async def quitar_modelo(nombre: str):
        return cambiar(lambda: registro.quitar(nombre))

    @app.post("/api/modelos/{nombre}/capataz")
    async def modelo_capataz(nombre: str):
        return cambiar(lambda: registro.hacer_capataz(nombre))

    @app.post("/api/modelos/{nombre}/probar")
    async def probar_modelo(nombre: str):
        """Una llamada mínima a ese modelo. Con uno de pago cuesta una fracción de céntimo."""
        if registro is None or ahora["modo"] != "modelos" or nombre not in oficina.modelos:
            motivo = registro.problemas.get(nombre) if registro else None
            return {"ok": False, "motivo": motivo or "Ese modelo no está en la oficina."}
        modelo = oficina.modelos[nombre]
        try:
            r = await asyncio.wait_for(
                modelo.responder("Contesta con una sola palabra.", [{"role": "user", "content": "Di hola."}]), 60)
        except TimeoutError:
            return {"ok": False, "motivo": "Ha tardado más de 60 s."}
        except ErrorModelo as e:
            return {"ok": False, "motivo": str(e)}
        return {"ok": True, "texto": r.texto[:200], "tokens": r.tokens_entrada + r.tokens_salida,
                "coste": round(modelo.coste(r), 6)}

    @app.post("/api/modelos/disponibles")
    async def disponibles(c: Consulta):
        """Los modelos que ofrece un proveedor, para elegir de una lista. Usa la clave que venga o la guardada."""
        if registro is None:
            return error("Esta oficina no tiene fichero de modelos.", 404)
        clave = c.clave.strip() or (registro.claves.get(c.clave_env, "") if c.clave_env else "")
        if c.tipo == "claude" and not clave:
            return error("Hace falta la clave para pedir la lista.")
        if c.tipo != "claude" and not c.url.startswith(("http://", "https://")):
            return error("Falta la dirección del servidor.")
        try:
            return {"modelos": await asyncio.wait_for(listar_disponibles(c.tipo, c.url, clave), 30)}
        except TimeoutError:
            return error("El proveedor ha tardado más de 30 s.", 502)
        except ErrorModelo as e:
            return error(str(e), 502)

    app.mount("/", StaticFiles(directory=ESTATICO, html=True), name="estatico")
    return app


def _sse(evento: dict) -> str:
    return f"id: {evento['n']}\ndata: {json.dumps(evento, ensure_ascii=False)}\n\n"
