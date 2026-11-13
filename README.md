# Capataz

Sistema para trabajar con agentes de IA sin estar en cada mensaje. Óscar entrega un encargo,
Capataz lo planifica, reparte el trabajo entre agentes, verifica el resultado y aprende de las
correcciones de una sesión para la siguiente.

**Estado: idea.** No hay código todavía. Creado el 13/11/2026.

## Piezas previstas

1. **Orquestador con dos puertas.** Encargo → plan con criterios de "terminado" → aprobación de
   Óscar → ejecución en paralelo → verificación adversarial → informe corto → aprobación de Óscar.
2. **Repaso (el "sueño").** Lee las sesiones pasadas, localiza dónde se corrigió, rehízo o revirtió
   algo y propone cambios a la memoria (CLAUDE.md, AGENTS.md, skills) como diff en git. Nunca
   escribe directo.
3. **Skills propuestas.** Si un flujo se repite, propone convertirlo en skill.

Primer paso acordado: la pieza 2 en modo solo lectura, sobre un ámbito que no tenga material de
cliente.

## Instalación

TODO: confirmar.

## Pruebas

TODO: confirmar.
