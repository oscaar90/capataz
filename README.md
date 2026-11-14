# Capataz

Oficina local de agentes de IA. Óscar le da un encargo al capataz por el chat, el capataz pregunta lo que le falta, lo
parte en tareas, manda cada una al modelo que mejor encaje y, cuando el equipo entrega, cuenta en qué estado queda todo
y cómo seguir. En la página se ve a cada agente como un muñeco que entra, trabaja en su mesa y lleva su entrega al
capataz, en tiempo real.

**Estado: prototipo.** Primera tanda y conexión con Claude hechas el 14/11/2026. Creado como idea el 13/11/2026.

## Qué hace hoy y qué no

| Hace | Todavía no |
|---|---|
| Página local con la oficina, el chat con el capataz y los muñecos moviéndose con lo que pasa de verdad | Voz. El encargo va por escrito |
| El capataz pregunta antes de repartir, con un tope de rondas | Los trabajadores entregan texto. No escriben ficheros ni ejecutan órdenes |
| Reparto en tareas con dependencias, en paralelo, y cada tarea al modelo elegido | Subagentes de un trabajador |
| Parte final del capataz con lo hecho, lo que falta y cómo seguir | Guardar los encargos al cerrar. Viven en memoria |
| Topes por encargo (llamadas, tareas, tiempo por llamada y dinero) y botón de parar | Cambiar los topes sin tocar el código |
| Claude con el SDK oficial de Anthropic, y cualquier modelo con API de chat compatible con la de OpenAI | Gemini, OpenAI y Grok están en el panel por la API compatible, sin probar con una clave |
| Panel «Modelos» en la página: añadir, probar, cambiar, quitar y elegir capataz sin reiniciar | Un modelo local. No hay servidor de modelos instalado en el equipo |
| Modo demostración sin IA, para ver la oficina moverse | Las piezas 2 y 3 de abajo |

## Probarlo

Requiere `uv`. Las dependencias se instalan en `.venv`, dentro del proyecto.

```sh
uv sync
uv run capataz            # http://127.0.0.1:8600
uv run pytest -q          # pruebas
```

Sin fichero de modelos arranca en **modo demostración**: el capataz y los trabajadores contestan un guion fijo y lo
dicen. Sirve para ver el recorrido, no hace trabajo real.

Los modelos se añaden desde el botón **Modelos** de la página: se elige el proveedor, se pega la clave, se elige el
modelo de la lista que da el proveedor y se pulsa «Guardar y probar», que hace una llamada mínima y dice si funciona.
La clave va del navegador a la oficina y de ahí al llavero del sistema; no se guarda en el fichero ni vuelve a la
página. Los cambios valen al momento, pero solo entre encargos.

El panel escribe `~/.config/capataz/modelos.toml` (o la ruta de `$CAPATAZ_MODELOS` o de `--modelos`), que también se
puede editar a mano con la oficina parada, partiendo de `modelos.ejemplo.toml`. Al guardar desde el panel el fichero se
reescribe entero y los comentarios puestos a mano se pierden. Un modelo al que le falta la clave se queda fuera de la
oficina y el panel lo dice, sin impedir el arranque.

La clave de cada modelo se busca en el entorno y, si no está, en el llavero. A mano:

```sh
secret-tool store --label='Capataz' servicio capataz variable CAPATAZ_CLAVE_CLAUDE   # pide la clave por teclado
secret-tool clear servicio capataz variable CAPATAZ_CLAVE_CLAUDE                     # la borra
```

Con una clave de pago, el texto del encargo sale del equipo hacia ese proveedor. Cada modelo declara su precio en el
fichero y el encargo se corta al llegar a 2 $ (`Topes.dinero`). El tope se mira antes de cada llamada, así que las que
ya están en marcha terminan y el gasto puede pasarlo un poco.

### Primer encargo real (14/11/2026)

Una guía de copias de seguridad para una persona inventada, con Claude Opus 5.5 de capataz: 5 llamadas, 214 segundos y
0,52 $ según los precios declarados. Sacó dos fallos, ya corregidos: el capataz lo decidió todo sin preguntar, y las
entregas se pasaban recortadas a 6.000 caracteres, con lo que ni el revisor ni el capataz leyeron la guía entera.
Después de corregirlo solo se ha repetido con Claude la fase de preguntas (ahora pregunta). El encargo entero no se ha
vuelto a lanzar.

## Cómo está hecho

| Fichero | Qué es |
|---|---|
| `src/capataz/oficina.py` | El encargo de principio a fin: afinar, planificar, trabajar y revisar. Topes y parada |
| `src/capataz/modelos.py` | Interfaz de modelo, adaptador de la API compatible con la de OpenAI y lectura del fichero de modelos |
| `src/capataz/claude.py` | Adaptador de Claude con el SDK oficial de Anthropic |
| `src/capataz/registro.py` | El fichero de modelos visto desde el panel: validar, guardar, quitar y la lista de proveedores |
| `src/capataz/claves.py` | Lectura y guardado de claves en el entorno y en el llavero (`secret-tool`) |
| `src/capataz/demo.py` | El modelo de demostración |
| `src/capataz/eventos.py` | Bus de eventos numerados. Todo lo que se ve en la página sale de aquí |
| `src/capataz/web.py` | La web local: página, mensaje, parar, estado, historial, eventos en vivo (SSE) y la API del panel de modelos |
| `src/capataz/estatico/` | La página: `oficina.js` dibuja la sala en un lienzo y mueve los muñecos con los eventos; `modelos.js` es el panel de modelos |
| `tests/` | 77 pruebas con modelos y llavero de mentira: recorrido completo, dependencias, plan mal formado, topes, fallos, parada, la API, el adaptador de Claude, el registro y el panel |

Solo escucha en `127.0.0.1` y rechaza peticiones con otro nombre de host o desde otra página.

## Piezas previstas

1. **Orquestador con dos puertas.** Encargo → plan con criterios de "terminado" → aprobación de Óscar → ejecución en
   paralelo → verificación adversarial → informe corto → aprobación de Óscar. La oficina de esta tanda es su primera
   versión: tiene el encargo afinado con preguntas, el reparto en paralelo y el informe. Le faltan las dos aprobaciones
   y la verificación.
2. **Repaso (el "sueño").** Lee las sesiones pasadas, localiza dónde se corrigió, rehízo o revirtió algo y propone
   cambios a la memoria (CLAUDE.md, AGENTS.md, skills) como diff en git. Nunca escribe directo.
3. **Skills propuestas.** Si un flujo se repite, propone convertirlo en skill.

El 13/11 el primer paso acordado era la pieza 2 en modo solo lectura. El 14/11 Óscar pidió empezar por la oficina
(«tener en el navegador una página local con muñecos que serán mis trabajadores y se mueven en tiempo real», con un
principal al que le da la tarea «por escrito o por voz»), y por ahí se ha empezado.

## Siguientes tandas (propuesta del modelo, sin decidir)

Hecho el 14/11: un modelo de verdad conectado (Claude), un encargo real de punta a punta, el tope en dinero y el panel
de modelos. La página y el panel se han visto en un navegador real ese día, con los tres modelos de Claude.

1. Los trabajadores escriben ficheros, cada encargo en su carpeta y sin poder salir de ella.
2. Voz en el chat con el `whisper.cpp` que ya está instalado en el equipo.
3. Subagentes, y las dos aprobaciones de la pieza 1.
4. Probar Gemini, OpenAI y Grok con una clave de cada uno, y un modelo local.
