# Capataz

[English](README.en.md)

Una oficina de agentes de IA que corre en tu equipo. Le escribes un encargo al capataz, él pregunta lo que le falta, lo
parte en tareas y manda cada una al modelo que mejor encaja. Cuando el equipo entrega, revisa el trabajo y te cuenta qué
está hecho, qué falta y cuánto ha costado.

Se ve en una página local, con cada agente en su mesa.

![La oficina con el capataz al fondo, cuatro agentes en sus mesas y el chat a la derecha](docs/oficina.png)

Es un prototipo. Sirve para encargos de texto. Los agentes escriben, pero todavía no crean ficheros ni ejecutan órdenes.

## Pruébalo

Necesitas [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/oscaar90/capataz
cd capataz
uv sync
uv run capataz
```

Abre http://127.0.0.1:8600. Sin ningún modelo conectado arranca en modo demostración, que enseña el recorrido con
respuestas fijas y no gasta nada.

## Conecta tus modelos

Pulsa «Modelos», elige proveedor, pega tu clave y escoge un modelo de la lista. Claude va con el SDK oficial de Anthropic.
Gemini, OpenAI, Grok, un servidor local o cualquier otro van por la API compatible con la de OpenAI. Puedes tener varios
proveedores a la vez.

La clave se guarda en el llavero del sistema, nunca en un fichero. Para eso hace falta `secret-tool`, que es de Linux. Sin
él, exporta la variable de la clave antes de arrancar, por ejemplo `CAPATAZ_CLAVE_CLAUDE`.

Tú decides quién reparte. En manual marcas qué modelos trabajan. En automático eliges solo al capataz, y él decide cuántos
agentes pone y con qué modelo va cada uno, según su precio y para qué sirve.

## Qué hace

- Pregunta antes de repartir, con un máximo de rondas.
- Reparte hasta 6 tareas, en paralelo cuando se puede, y explica por qué elige cada modelo y por qué descarta los demás.
- Lee los ficheros que adjuntes y las páginas web que cites en el encargo.
- Revisa las entregas y, si ve algo que el equipo puede arreglar solo, lanza una ronda de corrección.
- Separa lo que está terminado de lo que tienes que decidir tú.
- Deja un informe en HTML con cada prompt, cada respuesta, el tiempo y el coste.
- Se puede parar cuando quieras sin perder lo que ya está entregado.

## Lo que he medido hasta ahora

Son dos encargos inventados, con trampas puestas a propósito. El coste sale de los precios de cada proveedor.

| Encargo | Modelos | Tareas | Llamadas | Tiempo | Coste |
|---|---|---|---|---|---|
| Preparar la apertura de una panadería | Opus 5.6, Sonnet 5.6 y Haiku 5.5 | 10 | 16 | 5 min 35 s | 0,82 $ |
| Comentarios, cartel y cuentas de un taller de bicis | Opus 5.6, Haiku 5.5 y Gemini 3.6 Flash | 7 | 12 | 2 min 50 s | 0,39 $ |

En el segundo, el capataz se llevó el 96 % del gasto y dejó las respuestas casi hechas antes de repartir. Todavía no sé si
el equipo compensa frente a un modelo solo. Es lo siguiente que voy a medir.

## Limitaciones conocidas

- Los encargos viven en memoria y se pierden al cerrar la oficina. Descarga el informe antes.
- El tope de dinero viene desactivado. Lo que frena una petición son 30 llamadas, 6 tareas y el tiempo de cada llamada.
- Con Gemini, el coste que se ve es menor que el real, porque no se cuentan los tokens que gasta en pensar.
- Al revisar, el capataz no sabe qué modelo hizo cada tarea.
- El filtro de las capturas de webs no comprueba las redirecciones. No cites páginas de las que no te fíes.
- El informe descargado carga las imágenes externas que un modelo haya puesto en su texto.
- Solo está probado en Linux, y la página está en español.

## Privacidad

La oficina escucha solo en tu equipo y no manda nada a ningún servidor propio. Lo que sí sale es el texto del encargo y de
los adjuntos, que va a los proveedores de los modelos que conectes. No pongas ahí nada que no quieras enviarles.

## Para saber más

- [Cómo funciona por dentro](docs/funcionamiento.md)
- [Normas para los agentes que trabajan en este código](AGENTS.md)

Las 147 pruebas usan modelos de mentira. No llaman a ninguna IA ni salen a la red.

```sh
uv run pytest -q
```

Lo construyo con ayuda de Claude Code. Si lo pruebas y algo falla, abre un issue y cuéntame qué estabas haciendo.

## Licencia

[MIT](LICENSE)
