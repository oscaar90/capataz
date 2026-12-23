"""La web local: sirve la página de la oficina, la API del encargo y la del panel de modelos.

Solo escucha en la propia máquina. Aun así se comprueba el nombre de host y el origen de las peticiones, para que otra
página abierta en el mismo navegador no pueda mandar encargos.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
from datetime import datetime
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .claves import SinLlavero
from .demo import ModeloDemo
from .informe import generar as generar_informe
from .modelos import ErrorModelo, listar_disponibles
from .oficina import Oficina
from .registro import PROVEEDORES, EntradaMala, Registro

ESTATICO = Path(__file__).resolve().parent / "estatico"
HOSTS = ("127.0.0.1", "localhost")
MAX_ADJUNTOS = 20
MAX_CARACTERES_ADJUNTOS = 40_000
MAX_CARACTERES_FICHERO = 20_000
MAX_BYTES_ADJUNTO = 5_000_000
MAX_BYTES_ADJUNTOS = 10_000_000
MAX_PAGINAS_PDF = 100
EXTENSIONES_TEXTO = {
    ".adoc", ".bash", ".bat", ".c", ".cfg", ".conf", ".cpp", ".cs", ".css", ".csv", ".go", ".h",
    ".htm", ".html", ".ini", ".java", ".js", ".json", ".jsonl", ".jsx", ".log", ".md", ".mjs",
    ".php", ".pl", ".py", ".rb", ".rst", ".rs", ".sh", ".sql", ".svg", ".toml", ".ts", ".tsx",
    ".tsv", ".txt", ".xml", ".yaml", ".yml", ".zsh",
}
FICHEROS_TEXTO_SIN_EXTENSION = {"dockerfile", "license", "makefile", "procfile", "readme"}
DIRECTORIOS_EXCLUIDOS = {".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv"}
NOMBRES_SENSIBLES = {
    "credentials", "credentials.json", "id_rsa", "id_ed25519", "secrets", "secrets.json", "secret.json",
    "token", "tokens.json", "passwords.txt",
}
EXTENSIONES_SENSIBLES = {".env", ".key", ".pem", ".p12", ".pfx", ".kdbx"}
EXTENSIONES_DOCUMENTO = {".pdf", ".docx"}


class AdjuntoLocal(BaseModel):
    nombre: str = Field(min_length=1, max_length=500)
    contenido: str | None = Field(default=None, max_length=MAX_CARACTERES_FICHERO)
    archivo_base64: str | None = Field(default=None, max_length=(MAX_BYTES_ADJUNTO * 4 // 3) + 8)

    @field_validator("nombre")
    @classmethod
    def validar_nombre_y_tipo(cls, valor: str) -> str:
        nombre = valor.strip().replace("\\", "/")
        partes = nombre.split("/")
        if (not nombre or nombre.startswith("/") or re.match(r"^[a-zA-Z]:/", nombre)
                or any(p in {"", ".", ".."} for p in partes)):
            raise ValueError("El nombre del adjunto debe ser una ruta relativa segura.")
        if any(p.startswith(".") or p.casefold() in DIRECTORIOS_EXCLUIDOS for p in partes):
            raise ValueError("No se admiten ficheros ocultos ni carpetas de dependencias o caché.")
        base = partes[-1].casefold()
        sufijo = PurePosixPath(base).suffix.casefold()
        if base in NOMBRES_SENSIBLES or base.startswith(".env") or sufijo in EXTENSIONES_SENSIBLES:
            raise ValueError("No se admiten nombres o extensiones reservados para credenciales.")
        if sufijo not in EXTENSIONES_TEXTO and sufijo not in EXTENSIONES_DOCUMENTO \
                and base not in FICHEROS_TEXTO_SIN_EXTENSION:
            raise ValueError("Ese tipo de fichero no está admitido; adjunta texto, PDF o DOCX.")
        return nombre

    @model_validator(mode="after")
    def validar_contenido(self):
        sufijo = PurePosixPath(self.nombre.casefold()).suffix
        if sufijo in EXTENSIONES_DOCUMENTO:
            if self.contenido is not None or not self.archivo_base64:
                raise ValueError("PDF y DOCX deben enviarse como documento binario.")
            try:
                datos = base64.b64decode(self.archivo_base64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ValueError("El adjunto binario no está codificado correctamente.") from exc
            if len(datos) > MAX_BYTES_ADJUNTO:
                raise ValueError(f"Cada PDF o DOCX puede ocupar como máximo {MAX_BYTES_ADJUNTO:,} bytes.")
        elif self.archivo_base64 is not None or self.contenido is None:
            raise ValueError("Adjunta texto en UTF-8 o un PDF/DOCX compatible.")
        elif "\x00" in self.contenido:
            raise ValueError("El adjunto no parece ser texto.")
        return self


def extraer_texto_adjunto(adjunto: AdjuntoLocal) -> str:
    """Convierte texto, PDF o DOCX seleccionados en texto sin guardar el fichero en disco."""
    if adjunto.archivo_base64 is None:
        return adjunto.contenido or ""
    datos = base64.b64decode(adjunto.archivo_base64, validate=True)
    sufijo = PurePosixPath(adjunto.nombre.casefold()).suffix
    try:
        if sufijo == ".pdf":
            from pypdf import PdfReader

            lector = PdfReader(BytesIO(datos))
            if lector.is_encrypted:
                raise ValueError(f"{adjunto.nombre}: no se admiten PDF protegidos con contraseña.")
            if len(lector.pages) > MAX_PAGINAS_PDF:
                raise ValueError(f"{adjunto.nombre}: el PDF supera el límite de {MAX_PAGINAS_PDF} páginas.")
            texto = "\n\n".join(pagina.extract_text() or "" for pagina in lector.pages)
        else:
            from docx import Document

            documento = Document(BytesIO(datos))
            partes = [parrafo.text for parrafo in documento.paragraphs if parrafo.text.strip()]
            for tabla in documento.tables:
                partes.extend("\t".join(celda.text for celda in fila.cells) for fila in tabla.rows)
            texto = "\n".join(partes)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"{adjunto.nombre}: no se pudo extraer el texto ({type(exc).__name__}).") from exc
    if not texto.strip():
        raise ValueError(f"{adjunto.nombre}: no se encontró texto; si es un escaneo, hace falta OCR antes.")
    if len(texto) > MAX_CARACTERES_FICHERO:
        raise ValueError(f"{adjunto.nombre}: el texto extraído supera {MAX_CARACTERES_FICHERO:,} caracteres.")
    return texto
    @classmethod
    def validar_texto(cls, valor: str) -> str:
        if "\x00" in valor:
            raise ValueError("El adjunto no parece ser texto.")
        return valor


class Mensaje(BaseModel):
    texto: str = Field(min_length=1, max_length=20_000)
    adjuntos: list[AdjuntoLocal] = Field(default_factory=list, max_length=MAX_ADJUNTOS)
    nuevo: bool = False   # con la oficina libre, abre un encargo nuevo en vez de seguir el anterior

    @model_validator(mode="after")
    def limitar_contexto(self):
        total_texto = sum(len(a.contenido or "") for a in self.adjuntos)
        total_bytes = sum((len(a.archivo_base64 or "") * 3) // 4 for a in self.adjuntos)
        if total_texto > MAX_CARACTERES_ADJUNTOS:
            raise ValueError(f"Los adjuntos superan el límite de {MAX_CARACTERES_ADJUNTOS:,} caracteres.")
        if total_bytes > MAX_BYTES_ADJUNTOS:
            raise ValueError(f"Los documentos superan el límite de {MAX_BYTES_ADJUNTOS:,} bytes en total.")
        nombres = [a.nombre.casefold() for a in self.adjuntos]
        if len(nombres) != len(set(nombres)):
            raise ValueError("No se puede adjuntar dos veces el mismo fichero.")
        return self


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
    agente: bool = True
    clave: str = Field(default="", max_length=500)


class EnEquipo(BaseModel):
    agente: bool


class Reparto(BaseModel):
    reparto: Literal["manual", "automatico"]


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
            "tope_dinero": oficina.topes.dinero,
            "tope_dinero_activo": oficina.topes.dinero_activo,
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
        if m.adjuntos and oficina.fase not in {"libre", "preguntando"}:
            return error("Los ficheros solo se adjuntan al iniciar o aclarar un encargo.", 409)
        try:
            fuentes = [(a.nombre, extraer_texto_adjunto(a)) for a in m.adjuntos]
            if sum(len(texto) for _, texto in fuentes) > MAX_CARACTERES_ADJUNTOS:
                return error(f"El texto extraído supera {MAX_CARACTERES_ADJUNTOS:,} caracteres.")
        except ValueError as e:
            return error(str(e))
        hecho = oficina.recibir(m.texto.strip(), fuentes, nuevo=m.nuevo)
        if hecho == "ocupado":
            return JSONResponse({"error": "El equipo está trabajando. Espera al parte o para el encargo."},
                                status_code=409)
        return {"hecho": hecho}

    @app.get("/api/encargos")
    async def encargos():
        """Los encargos de esta sesión, del más reciente al más antiguo."""
        return [e.resumen() for e in reversed(oficina.expedientes)]

    @app.get("/api/encargos/{id_}/informe")
    async def informe(id_: int, ver: bool = False):
        """El informe del encargo en un HTML que se basta solo. Sin `ver`, se descarga."""
        exp = oficina.expediente(id_)
        if exp is None:
            return error("No hay ningún encargo con ese número en esta sesión.", 404)
        nombre = f"capataz-encargo-{exp.id}-{datetime.fromtimestamp(exp.inicio).strftime('%Y%m%d-%H%M')}.html"
        cabeceras = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                     # el informe solo lleva su propio estilo y su propio script: nada de fuera
                     "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                                                "script-src 'unsafe-inline'; img-src data:"}
        if not ver:
            cabeceras["Content-Disposition"] = f'attachment; filename="{nombre}"'
        return HTMLResponse(generar_informe(exp), headers=cabeceras)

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
                "reparto": registro.reparto,
                # qué variables tienen ya clave guardada. Solo sí o no: la clave no sale de aquí
                "claves": {v: bool(registro.claves.get(v, "")) for v in sorted(variables) if v}}

    def aplicar() -> None:
        """Pone en la oficina lo que dice el fichero. Sin ningún modelo que funcione, vuelve la demostración."""
        modelos, jefe = registro.modelos()
        if modelos:
            oficina.cambiar_modelos(modelos, jefe, registro.equipo(), registro.reparto)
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

    @app.post("/api/modelos/{nombre}/agente")
    async def modelo_en_equipo(nombre: str, e: EnEquipo):
        """Reparto manual: si el capataz puede dar tareas a este modelo."""
        return cambiar(lambda: registro.poner_agente(nombre, e.agente))

    @app.post("/api/reparto")
    async def cambiar_reparto(r: Reparto):
        return cambiar(lambda: registro.poner_reparto(r.reparto))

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
