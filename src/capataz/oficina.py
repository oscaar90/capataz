"""La oficina: el capataz recibe un encargo, lo afina con preguntas, lo reparte y da el parte final.

Fases de un encargo:
1. afinar. El capataz pregunta lo que le falta, hasta un tope de rondas.
2. planificar. Parte el encargo en tareas y elige a qué modelo va cada una.
3. trabajar. Cada tarea la hace un trabajador; las que dependen de otra esperan a su entrega.
4. revisar. El capataz lee las entregas y cuenta en qué estado queda todo y cómo seguir.

Cada paso publica eventos en el bus; la página no pregunta nada a la oficina, solo escucha.
En esta versión los trabajadores entregan texto. Todavía no escriben ficheros ni ejecutan órdenes.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field

from .eventos import Bus
from .modelos import ErrorModelo, Modelo, Respuesta

CAPATAZ = "capataz"
# Caracteres de cada entrega que se pasan a otra tarea o al parte final. Es alto a propósito: con 6.000, en el primer
# encargo real el revisor y el capataz recibieron la guía cortada. El freno del gasto es el tope de dinero.
MAX_TEXTO_ENTREGA = 60000

# Lo que el equipo puede hacer hoy. Se le dice al capataz y a cada trabajador para que nadie prometa una comprobación
# que no se puede hacer: en el segundo encargo real el capataz puso como criterio «las URL están probadas».
LIMITES = """El equipo solo escribe texto con lo que ya sabe. No navega por internet, no abre enlaces, no ejecuta código,
no lee ni escribe ficheros y no puede probar nada en el mundo real."""

SISTEMA_AFINAR = """[fase:afinar]
Eres el capataz de un equipo de agentes de IA. Una persona te da un encargo y tu equipo lo va a hacer sin ella delante.
Antes de repartirlo, comprueba que sabes lo imprescindible: qué hay que entregar, para quién, con qué límites y cómo se
sabrá que está terminado.

La persona está delante ahora y luego no lo estará: lo que no le preguntes ahora lo tendrás que suponer, y una
suposición equivocada echa a perder el trabajo. Si el encargo deja abierto algo que cambia el resultado (con qué medios
cuenta, qué tiene ya hecho, qué formato y extensión quiere, para qué lo va a usar), pregúntaselo. No preguntes lo que ya
ha dicho ni detalles que tú decides igual de bien; esos decídelos y dilos en el resumen.

{limites}
No pongas en el resumen criterios de terminado que exijan comprobar algo fuera (que un enlace funciona, que un menú se
llama así, que un programa arranca). Lo que haya que comprobar, apúntalo como pendiente para la persona.

Contesta solo con un objeto JSON, sin texto alrededor, en una de estas dos formas:
{"preguntas": ["...", "..."]}   si te falta algo imprescindible (tres preguntas como mucho)
{"listo": true, "resumen": "..."}   cuando ya puedes repartir; el resumen es el encargo completo y afinado, con las
decisiones que has tomado tú, escrito para alguien que no ha visto esta conversación.""".replace("{limites}", LIMITES)

SISTEMA_AFINAR_SIN_PREGUNTAS = SISTEMA_AFINAR + """

Ya no puedes hacer más preguntas. Contesta con {"listo": true, "resumen": "..."} y decide tú lo que falte."""

SISTEMA_PLANIFICAR = """[fase:planificar]
Eres el capataz de un equipo de agentes de IA. Parte el encargo en tareas que un agente pueda hacer solo, de principio a
fin, con las instrucciones que le des. Cada trabajador solo ve sus instrucciones, el encargo y las entregas de las
tareas de las que depende, así que escríbele todo lo que necesite. Como mucho {max_tareas} tareas; si el encargo es
pequeño, una basta. Cada tarea tiene que caber en una sola respuesta de unas pocas páginas: si una entrega va a ser
larga (un guion entero más el diseño de varios ejercicios, por ejemplo), pártela en dos tareas.

{limites}
No encargues tareas de comprobar, probar o buscar fuera; si algo queda sin comprobar, que la tarea lo diga.

Modelos disponibles (elige para cada tarea el que mejor encaje):
{modelos}

Contesta solo con un objeto JSON, sin texto alrededor:
{{"tareas": [{{"id": "t1", "titulo": "...", "rol": "...", "modelo": "...", "instrucciones": "...", "depende_de": []}}]}}
«rol» es el oficio del trabajador en una o dos palabras. «depende_de» lista ids de tareas anteriores de la lista cuya
entrega necesita; déjalo vacío si puede empezar ya."""

SISTEMA_TRABAJAR = """[fase:trabajar]
Eres {rol} en un equipo de agentes de IA. El capataz te ha dado una tarea. Hazla entera y entrega el resultado, sin
preguntar y sin anunciar lo que vas a hacer. Si algo no se puede hacer o te falta un dato, dilo al principio de la
entrega y entrega lo que sí se puede. No inventes datos.

{limites}
Si la tarea pide comprobar algo que no puedes comprobar, no digas que está comprobado: márcalo como sin comprobar."""

SISTEMA_REVISAR = """[fase:revisar]
Eres el capataz de un equipo de agentes de IA. Tu equipo ha terminado. Lee las entregas y da el parte a la persona que
hizo el encargo, que no ha visto nada del trabajo. Empieza por el estado (terminado, a medias o fallido), sigue con lo
que queda hecho, luego lo que falta o ha fallado con su motivo, y acaba con cómo seguir. Texto corto y directo, sin
adornos y sin Markdown, porque se lee en un chat de texto plano. No des por hecho nada que las entregas no digan."""


@dataclass
class Topes:
    """Límites de un encargo. Al llegar a uno se corta; no se avisa y se sigue."""
    rondas_preguntas: int = 3
    tareas: int = 6
    llamadas: int = 30
    dinero: float = 2.0   # dólares, según el precio declarado de cada modelo. Se mira antes de cada llamada
    en_paralelo: int = 3
    segundos_por_llamada: float = 600   # una entrega larga de un modelo que piensa pasa de los cinco minutos


@dataclass
class Tarea:
    id: str
    titulo: str
    rol: str
    modelo: str
    instrucciones: str
    depende_de: list[str] = field(default_factory=list)


@dataclass
class Entrega:
    tarea: Tarea
    texto: str
    ok: bool = True


class Cortado(RuntimeError):
    """Se ha llegado a un tope del encargo."""


def extraer_json(texto: str) -> dict | None:
    """Saca el primer objeto JSON de un texto, aunque venga entre comillas de código o con frases alrededor."""
    inicio, fin = texto.find("{"), texto.rfind("}")
    if inicio == -1 or fin <= inicio:
        return None
    try:
        datos = json.loads(texto[inicio:fin + 1])
    except ValueError:
        return None
    return datos if isinstance(datos, dict) else None


def _recortar(texto: str, maximo: int = MAX_TEXTO_ENTREGA) -> str:
    if len(texto) <= maximo:
        return texto
    return texto[:maximo] + f"\n[recortado: la entrega tiene {len(texto)} caracteres]"


class Oficina:
    def __init__(self, modelos: dict[str, Modelo], jefe: str, bus: Bus | None = None, topes: Topes | None = None):
        if jefe not in modelos:
            raise ValueError(f"El modelo del capataz, {jefe!r}, no está entre los modelos.")
        self.modelos = modelos
        self.jefe = jefe
        self.bus = bus or Bus()
        self.topes = topes or Topes()
        self.fase = "libre"
        self.llamadas = 0
        self.tokens_entrada = 0
        self.tokens_salida = 0
        self.coste = 0.0
        self._respuestas: asyncio.Queue[str] = asyncio.Queue()
        self._en_curso: asyncio.Task | None = None

    # --- lo que llama la web -------------------------------------------------------------------------------------

    def cambiar_modelos(self, modelos: dict[str, Modelo], jefe: str) -> None:
        """Cambia el equipo de modelos. Solo entre encargos, para no dejar a medias una tarea ya repartida."""
        if self.fase != "libre":
            raise RuntimeError("No se cambian los modelos con un encargo en marcha.")
        if jefe not in modelos:
            raise ValueError(f"El modelo del capataz, {jefe!r}, no está entre los modelos.")
        self.modelos, self.jefe = modelos, jefe

    def recibir(self, texto: str) -> str:
        """Entra un mensaje de la persona. Devuelve `encargo`, `respuesta` u `ocupado`."""
        if self.fase == "libre":
            self.llamadas = self.tokens_entrada = self.tokens_salida = 0
            self.coste = 0.0
            self._respuestas = asyncio.Queue()
            self._fase("afinando")
            self.bus.publicar("inicio")
            self.bus.publicar("chat", de="persona", texto=texto)
            self._en_curso = asyncio.create_task(self._encargo(texto))
            return "encargo"
        if self.fase == "preguntando":
            self.bus.publicar("chat", de="persona", texto=texto)
            self._fase("afinando")
            self._respuestas.put_nowait(texto)
            return "respuesta"
        return "ocupado"

    def parar(self) -> bool:
        """Corta el encargo en curso. Devuelve si había algo que cortar."""
        if self._en_curso and not self._en_curso.done():
            self._en_curso.cancel()
            return True
        return False

    async def esperar(self) -> None:
        """Espera a que acabe el encargo en curso (para las pruebas y el cierre)."""
        if self._en_curso:
            await asyncio.gather(self._en_curso, return_exceptions=True)

    # --- el encargo ----------------------------------------------------------------------------------------------

    async def _encargo(self, texto: str) -> None:
        try:
            resumen = await self._afinar(texto)
            tareas = await self._planificar(resumen)
            entregas = await self._trabajar(resumen, tareas)
            await self._revisar(resumen, entregas)
            self._estado(CAPATAZ, "terminado")
        except asyncio.CancelledError:
            self._cortar("Encargo parado desde la oficina.")
        except Cortado as e:
            self._cortar(f"Encargo cortado por tope de {e}.")
        except ErrorModelo as e:
            self._cortar(f"El capataz no puede seguir: {e}")
        finally:
            self._fase("libre")

    def _cortar(self, motivo: str) -> None:
        self._estado(CAPATAZ, "error", motivo)
        self.bus.publicar("corte", motivo=motivo)
        self.bus.publicar("chat", de=CAPATAZ, texto=motivo)

    async def _afinar(self, texto: str) -> str:
        mensajes = [{"role": "user", "content": texto}]
        de_la_persona = [texto]
        for ronda in range(self.topes.rondas_preguntas + 1):
            ultima = ronda == self.topes.rondas_preguntas
            self._estado(CAPATAZ, "pensando")
            r = await self._llamar(self.jefe, SISTEMA_AFINAR_SIN_PREGUNTAS if ultima else SISTEMA_AFINAR, mensajes)
            datos = extraer_json(r.texto)
            preguntas = [str(p) for p in (datos or {}).get("preguntas") or [] if str(p).strip()][:3]
            if datos is None and "?" in r.texto:   # el modelo ha preguntado sin el formato pedido
                preguntas = [r.texto.strip()]
            if not preguntas or ultima:
                resumen = str((datos or {}).get("resumen") or "").strip()
                if not resumen:
                    resumen = "\n".join(de_la_persona)
                self.bus.publicar("chat", de=CAPATAZ, texto=f"Entendido. {resumen}")
                return resumen
            mensajes.append({"role": "assistant", "content": r.texto})
            self.bus.publicar("chat", de=CAPATAZ, texto="\n".join(preguntas))
            self._fase("preguntando")
            self._estado(CAPATAZ, "preguntando")
            respuesta = await self._respuestas.get()
            de_la_persona.append(respuesta)
            mensajes.append({"role": "user", "content": respuesta})
        raise AssertionError("no se llega aquí")

    async def _planificar(self, resumen: str) -> list[Tarea]:
        self._fase("planificando")
        self._estado(CAPATAZ, "pensando")
        catalogo = "\n".join(f"- {m.nombre}: {m.para or 'uso general'}" for m in self.modelos.values())
        sistema = SISTEMA_PLANIFICAR.format(max_tareas=self.topes.tareas, modelos=catalogo, limites=LIMITES)
        r = await self._llamar(self.jefe, sistema, [{"role": "user", "content": resumen}])
        tareas = self._leer_plan(r.texto, resumen)
        for t in tareas:
            self.bus.publicar("agente", id=t.id, nombre=t.rol, titulo=t.titulo, modelo=t.modelo,
                              depende_de=t.depende_de)
        lista = "\n".join(f"{i}. {t.rol}: {t.titulo}" for i, t in enumerate(tareas, 1))
        self.bus.publicar("chat", de=CAPATAZ, texto=f"Lo reparto así.\n{lista}")
        return tareas

    def _leer_plan(self, texto: str, resumen: str) -> list[Tarea]:
        datos = extraer_json(texto) or {}
        tareas: list[Tarea] = []
        ids: set[str] = set()
        for n, bruta in enumerate(datos.get("tareas") or [], 1):
            if len(tareas) >= self.topes.tareas:
                break
            if not isinstance(bruta, dict) or not str(bruta.get("instrucciones") or "").strip():
                continue
            id_ = str(bruta.get("id") or f"t{n}")
            if id_ in ids or id_ == CAPATAZ:
                id_ = f"t{n}-{len(tareas) + 1}"
            modelo = str(bruta.get("modelo") or "")
            dependencias = bruta.get("depende_de") if isinstance(bruta.get("depende_de"), list) else []
            tareas.append(Tarea(
                id=id_,
                titulo=str(bruta.get("titulo") or f"Tarea {n}"),
                rol=str(bruta.get("rol") or "Trabajador"),
                modelo=modelo if modelo in self.modelos else self.jefe,
                instrucciones=str(bruta["instrucciones"]),
                # Solo se admite depender de tareas anteriores de la lista: así no puede haber ciclos.
                depende_de=[str(d) for d in dependencias if str(d) in ids],
            ))
            ids.add(id_)
        if not tareas:   # el plan no se entiende: una sola tarea con el encargo entero
            tareas = [Tarea("t1", "Hacer el encargo", "Generalista", self.jefe, resumen)]
        return tareas

    async def _trabajar(self, resumen: str, tareas: list[Tarea]) -> list[Entrega]:
        self._fase("trabajando")
        self._estado(CAPATAZ, "esperando")
        turno = asyncio.Semaphore(self.topes.en_paralelo)
        en_marcha: dict[str, asyncio.Task[Entrega]] = {}

        async def una(t: Tarea) -> Entrega:
            previas = [await en_marcha[d] for d in t.depende_de]
            if any(not p.ok for p in previas):
                self._estado(t.id, "esperando", "depende de una tarea que ha fallado")
            async with turno:
                self._estado(t.id, "trabajando", t.titulo)
                partes = [f"Encargo completo:\n{resumen}", f"Tu tarea: {t.titulo}\n{t.instrucciones}"]
                for p in previas:
                    marca = "" if p.ok else " (ha fallado)"
                    partes.append(f"Entrega de «{p.tarea.titulo}»{marca}:\n{_recortar(p.texto)}")
                try:
                    r = await self._llamar(t.modelo, SISTEMA_TRABAJAR.format(rol=t.rol, limites=LIMITES),
                                           [{"role": "user", "content": "\n\n".join(partes)}])
                    entrega = Entrega(t, r.texto)
                except ErrorModelo as e:
                    entrega = Entrega(t, str(e), ok=False)
            if entrega.ok:
                self._estado(t.id, "entregando")
            self.bus.publicar("entrega", id=t.id, titulo=t.titulo, texto=entrega.texto, ok=entrega.ok)
            self._estado(t.id, "terminado" if entrega.ok else "error", "" if entrega.ok else entrega.texto)
            return entrega

        for t in tareas:   # en orden: cada tarea solo espera a tareas ya creadas
            en_marcha[t.id] = asyncio.create_task(una(t))
        try:
            return list(await asyncio.gather(*en_marcha.values()))
        except BaseException:
            for tarea in en_marcha.values():
                tarea.cancel()
            await asyncio.gather(*en_marcha.values(), return_exceptions=True)
            raise

    async def _revisar(self, resumen: str, entregas: list[Entrega]) -> None:
        self._fase("revisando")
        self._estado(CAPATAZ, "pensando")
        partes = [f"Encargo:\n{resumen}"]
        for e in entregas:
            estado = "entregada" if e.ok else "fallida"
            partes.append(f"Tarea «{e.tarea.titulo}» ({e.tarea.rol}, {estado}):\n{_recortar(e.texto)}")
        r = await self._llamar(self.jefe, SISTEMA_REVISAR, [{"role": "user", "content": "\n\n".join(partes)}])
        self.bus.publicar("informe", texto=r.texto)
        self.bus.publicar("chat", de=CAPATAZ, texto=r.texto)

    # --- piezas comunes ------------------------------------------------------------------------------------------

    async def _llamar(self, modelo: str, sistema: str, mensajes: list[dict[str, str]]) -> Respuesta:
        if self.llamadas >= self.topes.llamadas:
            raise Cortado(f"llamadas ({self.topes.llamadas})")
        if self.coste >= self.topes.dinero:
            raise Cortado(f"dinero ({self.topes.dinero:g} $)")
        self.llamadas += 1
        try:
            r = await asyncio.wait_for(self.modelos[modelo].responder(sistema, mensajes),
                                       self.topes.segundos_por_llamada)
        except TimeoutError as e:
            raise ErrorModelo(f"{modelo} ha tardado más de {self.topes.segundos_por_llamada:g} s.") from e
        self.tokens_entrada += r.tokens_entrada
        self.tokens_salida += r.tokens_salida
        self.coste += self.modelos[modelo].coste(r)
        self.bus.publicar("gasto", llamadas=self.llamadas, tope_llamadas=self.topes.llamadas,
                          tokens_entrada=self.tokens_entrada, tokens_salida=self.tokens_salida,
                          coste=round(self.coste, 4), tope_dinero=self.topes.dinero)
        return r

    def _fase(self, fase: str) -> None:
        self.fase = fase
        self.bus.publicar("fase", fase=fase)

    def _estado(self, agente: str, estado: str, texto: str = "") -> None:
        self.bus.publicar("estado", id=agente, estado=estado, texto=texto)
