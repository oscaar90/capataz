# Cómo funciona Capataz por dentro

La portada con lo básico está en el [README](../README.md). Aquí está el detalle.

## Modelos y claves

Los modelos se añaden desde el botón **Modelos** de la página: se elige el proveedor, se pega la clave, se elige el
modelo de la lista que da el proveedor y se pulsa «Guardar y probar», que hace una llamada mínima y dice si funciona.
La clave va del navegador a la oficina y de ahí al llavero del sistema; no se guarda en el fichero ni vuelve a la
página. Los cambios valen al momento, pero solo entre encargos.

Caben varios proveedores a la vez. El panel los lista con el estado de su clave y los modelos que hay de cada uno. La
clave de cada proveedor se pone una vez y vale para todos sus modelos; cada modelo se añade por separado, con el botón
«Añadir modelo» de su proveedor.

El panel escribe `~/.config/capataz/modelos.toml` (o la ruta de `$CAPATAZ_MODELOS` o de `--modelos`), que también se
puede editar a mano con la oficina parada, partiendo de `modelos.ejemplo.toml`. Al guardar desde el panel el fichero se
reescribe entero y los comentarios puestos a mano se pierden. Un modelo al que le falta la clave se queda fuera de la
oficina y el panel lo dice, sin impedir el arranque.

Un Claude necesita sus dos precios para guardarse desde el panel. Si el fichero trae uno sin precio y es de los que la
oficina conoce, se le pone al arrancar.

## Quién elige el modelo de cada tarea

Se elige en el panel **Modelos** y se guarda en el fichero (`reparto`):

- **Manual** (por defecto). Cada modelo tiene la casilla «Trabaja en el equipo» (`agente = false` si está quitada) y el
  capataz reparte solo entre los marcados. Con todos sin marcar, lo hace el capataz.
- **Automático.** Solo se elige el capataz. Él decide cuántos agentes pone (hasta 6, `Topes.tareas`) y con qué modelo va
  cada uno, entre todos los que tienen su clave, viendo de cada uno la versión, el precio y para qué sirve, si se ha
  puesto.

En los dos, el chat y el informe dicen qué modelo se lleva cada tarea y por qué, y en automático también por qué se quedan
fuera los demás. Es la explicación que da el capataz, no una comprobación. Si el capataz nombra uno que no está en el
equipo, la tarea va al capataz, o al primer modelo del equipo si el capataz no trabaja.

La clave de cada modelo se busca en el entorno y, si no está, en el llavero. A mano:

```sh
secret-tool store --label='Capataz' servicio capataz variable CAPATAZ_CLAVE_CLAUDE   # pide la clave por teclado
secret-tool clear servicio capataz variable CAPATAZ_CLAVE_CLAUDE                     # la borra
```

## Ficheros de contexto

Al iniciar un encargo o responder a una pregunta se pueden añadir ficheros de texto o elegir una carpeta. La carpeta
solo muestra candidatos: hay que marcar los ficheros que se quieren incluir. Se omiten formatos no admitidos, ficheros
ocultos, cachés, dependencias y algunos nombres o extensiones de credenciales. Se admiten hasta 20 ficheros y 40.000 caracteres en total, con un máximo de
20.000 caracteres extraídos por fichero. Se aceptan Markdown, texto, CSV/TSV, JSON, YAML, TOML, HTML, varios formatos
de código, PDF con texto seleccionable y DOCX; XLSX y comprimidos no se extraen. Los PDF escaneados necesitan OCR.

Los adjuntos solo valen para el encargo actual. El capataz, los trabajadores y el revisor reciben su texto en memoria;
Capataz no los guarda en disco. El contenido se envía a los modelos elegidos en cada fase y, si son externos, sale del
equipo hacia sus proveedores. Revisa la selección antes de enviar.

## Páginas web

Si el encargo o una respuesta lleva una dirección completa (`https://…`, `http://…` o `www.…`), la oficina la descarga
antes de que el capataz piense, junto con las páginas de ese mismo sitio enlazadas desde ella (8 como mucho, 20 por
encargo, `Topes.paginas_web`). Su texto, títulos, descripción para buscadores, campos de formulario y enlaces llegan al
equipo como una fuente más, igual que un adjunto, y el chat dice qué se ha leído y qué no. Lo hace la oficina, no el
modelo: ningún modelo decide qué dirección se abre. Una dirección sin `http` ni `www` («ana.com») no se abre.

Solo se abren direcciones públicas. Se rechaza todo lo que apunte a la propia máquina o a la red local, también tras
cada redirección y al conectar, para que una web no pueda hacer que la oficina lea su propia API o el router. Los
enlaces del sitio que redirigen a otro sitio (una agenda de Google, por ejemplo) se anotan sin leerlos. No se usan los
proxies del entorno. La petición sale del equipo hacia esa web con la dirección y nada más.

Lee el HTML tal como lo sirve el servidor. Una web que pinta su contenido con JavaScript llega casi vacía y la fuente lo
avisa; para esas sirven las capturas.

## Capturas

De la página pedida se sacan capturas con un Chromium sin ventana (Playwright): 3 pantallas de escritorio (1440 px) y 2
de móvil (390 px), unos 5 segundos y unos 400 KB. Las ven el capataz al afinar, repartir y revisar, y las tareas que él
marca como de diseño, si su modelo es un Claude. Los demás reciben de momento solo el texto. Cada captura son unos 1.500 tokens en cada llamada que la lleva. Como mucho 10 por
encargo (`MAX_CAPTURAS`).

El navegador abre la página en un perfil vacío, sin cookies ni sesiones, sin service workers, descargas ni websockets.
Todas sus conexiones salen por un túnel de la propia oficina (`tunel.py`), que resuelve cada nombre, comprueba que es una
dirección pública y conecta con la que ha comprobado. Una redirección o un nombre que cambie de dirección no llegan a tu
equipo ni a tu red local.

Solo ejecuta el JavaScript de la web si arranca aislado (sandbox de Chromium). Si no puede, las capturas salen **sin
JavaScript** y lo dicen, y de una página muy corta puede no salir ninguna. Pasa por ejemplo en Ubuntu cuando restringe los espacios de nombres sin privilegios (`kernel.apparmor_restrict_unprivileged_userns = 1`).
Para tenerlas con JavaScript hace falta un perfil de AppArmor para el binario de Playwright, que es un cambio del sistema.

Las capturas son opcionales. El navegador vive en `~/.cache/ms-playwright`, fuera del repositorio, y se instala con
`uv run playwright install --only-shell chromium`. Al instalar, Playwright borra de esa carpeta las versiones que ya no usa ninguna instalación.

## Seguir un encargo e informes

Cuando el capataz da el parte, lo separa en lo que el equipo puede arreglar solo y lo que es tuyo. Si hay algo del
equipo, lanza una ronda de corrección (una como mucho, `Topes.rondas_correccion`) que parte de las entregas ya hechas.
Cada tarea dice a qué entregas sustituye. Las demás siguen valiendo: el capataz las relee antes de dar el parte de la
corrección y salen en las entregas finales del informe.
Después, lo que escribas sigue el mismo encargo: el capataz sabe lo pedido, el parte y las entregas, y el equipo
corrige o amplía sobre ellas. El enlace «Empezar uno nuevo», encima del cuadro de texto, abre otro. El tope de
llamadas vale para cada petición tuya con su corrección; el informe da el total.

Si una petición se corta (por un tope, por el botón o por un fallo), lo ya entregado se conserva: sale en el informe, y
el siguiente mensaje sigue desde ahí sabiendo qué quedó sin hacer. Las llamadas que estaban en marcha en ese momento se
cancelan y su trabajo se pierde.

Cada encargo guarda cada llamada tal cual (instrucciones, mensajes, respuesta, tokens, coste y tiempo). Al acabar, el
chat da el enlace al informe y el botón **Informes** lista los de la sesión. El informe es un único HTML que no carga nada
de fuera, y las imágenes que ponga un modelo salen como enlace: resumen con cifras, la conversación y las capturas, el reparto por rondas, un cronograma de llamadas, los costes
por modelo, fase y ronda, cada prompt, los pendientes y las entregas finales. Los encargos viven en memoria: al parar la
oficina se pierden, así que descarga lo que quieras guardar.

Con una clave de pago, el texto del encargo sale del equipo hacia ese proveedor. Cada modelo declara su precio en el
fichero, y con él se calcula el gasto que se ve en la página y en el informe. Se suma también lo que gasta una respuesta
que no sirve (vacía o rechazada). No se puede sumar lo de un modelo sin precio ni lo de una llamada que se corta sin
decir sus tokens: la página cuenta las primeras y el informe, las dos. La cifra buena es siempre la del proveedor.

**El tope de dinero está desactivado** (`Topes.dinero_activo = False`), y lo único que frena una petición son las 30
llamadas, las 6 tareas y el tiempo por llamada. Con `True`, la petición se corta al llegar a 2 $ (`Topes.dinero`). Se
mira antes de cada llamada, y las que estén en marcha en ese momento se cancelan, así que el gasto puede pasarlo un poco.

## Cómo está hecho

| Fichero | Qué es |
|---|---|
| `src/capataz/oficina.py` | El encargo de principio a fin: afinar, planificar, trabajar y revisar, por rondas. Expediente con cada llamada, topes y parada |
| `src/capataz/modelos.py` | Interfaz de modelo, adaptador de la API compatible con la de OpenAI y lectura del fichero de modelos |
| `src/capataz/claude.py` | Adaptador de Claude con el SDK oficial de Anthropic |
| `src/capataz/registro.py` | El fichero de modelos visto desde el panel: validar, guardar, quitar y la lista de proveedores |
| `src/capataz/claves.py` | Lectura y guardado de claves en el entorno y en el llavero (`secret-tool`) |
| `src/capataz/capturas.py` | Capturas de la web con Playwright, con el filtro de direcciones y sin JavaScript si no hay sandbox |
| `src/capataz/tunel.py` | El único camino a la red del navegador de las capturas. Solo conecta con direcciones públicas |
| `src/capataz/informe.py` | El informe de un encargo en un HTML que se basta solo |
| `src/capataz/lector_web.py` | Lectura de las webs pedidas en el mensaje: busca las direcciones, comprueba que son públicas, descarga y pasa el HTML a texto |
| `src/capataz/demo.py` | El modelo de demostración |
| `src/capataz/eventos.py` | Bus de eventos numerados. Todo lo que se ve en la página sale de aquí |
| `src/capataz/web.py` | La web local: página, mensaje, parar, estado, historial, eventos en vivo (SSE) y la API del panel de modelos |
| `src/capataz/estatico/` | La página: `oficina.js` dibuja la sala en un lienzo y mueve los muñecos con los eventos; `modelos.js` es el panel de modelos |
| `tests/` | 153 pruebas con modelos, llavero, servidor web y capturador de mentira: recorrido completo, dependencias, plan mal formado, topes, fallos, parada, la API, el adaptador de Claude, el registro, el panel, la lectura de webs, las capturas, seguir un encargo, la corrección, el informe, los cortes, el gasto, el reparto, el túnel de las capturas y el cierre con Ctrl+C |

Solo escucha en `127.0.0.1` y rechaza peticiones con otro nombre de host o desde otra página.

## Hacia dónde va

1. Comparar un equipo con un modelo solo, y capataces de distintos proveedores entre sí, con el mismo encargo.
2. Que los agentes escriban ficheros, cada encargo en su carpeta y sin poder salir de ella.
3. Aprobar el plan antes de que se ejecute y el resultado antes de darlo por bueno.
4. Voz en el chat.
