# Reglas de Capataz (cualquier agente)

## Diseño

- **El producto es genérico.** El código no contiene rutas, nombres ni contenido de quien lo usa ni
  de sus clientes. Lo que dependa de una máquina va en configuración, fuera del repo.
- **La memoria va por ámbito.** Lo que se aprenda de las sesiones de un cliente solo se propone para
  la carpeta de ese cliente. Nunca se mezcla material de dos clientes ni se lleva a otro ámbito.
- **Nada se escribe sin aprobación.** Los cambios a la memoria se entregan como diff y los acepta
  la persona. El sistema no edita CLAUDE.md, AGENTS.md ni skills por su cuenta.
- **Todo corre en local.** Las sesiones y lo que se saque de ellas no salen de la máquina. Nada de
  rutinas en la nube para material de cliente.
- **Claves fuera del repo.** El fichero de modelos vive en `~/.config/capataz/` y solo nombra la
  variable de cada clave, que se lee del entorno o del llavero (`secret-tool`, atributos
  `servicio capataz` y `variable <NOMBRE>`). Con un modelo de pago, el texto del encargo sale hacia
  ese proveedor: por la oficina no pasa material de cliente.
- **El fichero de modelos es la única fuente.** El panel de la página lo reescribe; no se guarda
  configuración de modelos en ningún otro sitio. La clave nunca vuelve del servidor a la página.
- **Claude va con el SDK oficial** (`anthropic`, en `claude.py`), no por la API compatible.
- **Topes antes que autonomía.** Cada petición tiene tope de llamadas, de tareas y de tiempo por
  llamada, y al llegar al de llamadas se corta. El de dinero existe y viene desactivado. Los
  trabajadores todavía no escriben ficheros ni ejecutan órdenes; cuando lo hagan, cada encargo en su
  carpeta y sin salir de ella.
- **Temporizadores y servicios** (systemd, cron) son cambios fuera del repo y necesitan un "hazlo"
  explícito de la persona.

## Pruebas

- Solo con encargos y sesiones inventados, y con modelos de mentira (`tests/conftest.py`). Ninguna
  prueba llama a una IA ni sale a la red. Una llamada real a un modelo de pago gasta dinero: se hace
  a mano, con encargo inventado, y se dice lo que ha costado.
- Comandos reales: `uv sync` y `uv run pytest -q`. Arrancar la oficina: `uv run capataz`
  (http://127.0.0.1:8600).
