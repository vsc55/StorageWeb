# 0025. Seguir con Flask y Waitress, sin cerrar la puerta a ASGI

- **Estado:** Aceptada
- **Fecha:** 2026-12-29

## Contexto

Se propuso pasar a un servidor asíncrono (Quart o Uvicorn) para atender más peticiones a la vez. Se midió antes de decidir; las cifras están en el [plan de concurrencia](../../proyecto/plan-de-concurrencia.md#medidas-de-partida):

- El límite de las páginas es el procesador, no la espera. Con varios procesos se sirven más; con un servidor asíncrono, no.
- Las descargas lentas que ocupaban un hilo se resolvieron con lo que Waitress ya ofrece (`wsgi.file_wrapper`).

Esas medidas **no bastan para descartar ASGI**: son de un solo Windows, sin red real, HTTPS ni proxy; Quart se probó con una aplicación mínima; poner Flask detrás de Uvicorn no es lo mismo que una aplicación ASGI, y la página `/login` no se parece a lo que hace WebDAV.

## Decisión

- **Flask y Waitress se conservan** en esta refactorización. Confirma el [0001](0001-python-flask-waitress.md).
- **ASGI queda abierto**, para toda la aplicación o solo para algunas rutas. Se vuelve a mirar al cerrar la fase 3 del plan, con la prueba de carga en Linux, con red real, HTTPS y proxy, y siempre que se cumpla una de estas condiciones:
    - hacen falta muchas conexiones abiertas sin hacer nada (avisos al momento, WebSocket);
    - las subidas siguen limitadas por recibir el cuerpo entero antes de procesarlo;
    - los ZIP o las ubicaciones remotas necesitan más transferencias a la vez que hilos hay.
- **Lo nuevo no se ata al servidor:**
    - Waitress solo se nombra en `cli/server.py`, `cli/service_host.py` y `web/transfers.py`. Una prueba lo vigila.
    - `core`, `db`, `providers` y `settings` siguen sin conocer la petición: reciben datos, archivos o iteradores, nunca `request`.
    - Los límites y las esperas se piden a un objeto de `core`, no al hilo que atiende.
    - Lo que dura (transferencias, trabajos, bloqueos) se identifica por un valor guardado, no por el hilo ni por la conexión.
- **Waitress no se queda en una versión.** El rango de `pyproject.toml` sigue abierto. Si hace falta fijarla un tiempo, se apunta en el plan con su fecha y nunca impide instalar una corrección de seguridad.

## Alternativas consideradas

- **Quart:** rehacer 467 rutas en 155 archivos y sus pruebas. En la aplicación mínima sirve de un 17 a un 26 % menos páginas; a cambio, recibe mejor las subidas.
- **Flask detrás de Uvicorn o Hypercorn:** cada petición sigue ocupando un hilo, y se añade otra capa.
- **Cheroot:** lee las subidas al momento, pero 20 subidas paradas lo bloquean.

## Consecuencias

- No se rehace nada de lo que funciona, y los fallos de concurrencia se corrigen donde están.
- Una petición sigue ocupando un hilo mientras se procesa: hacen falta los límites de la fase 3.
- La decisión caduca: si las medidas nuevas dicen otra cosa, se escribe un ADR que sustituye a este.
