# Plan de concurrencia

Cómo va a atender StorageWeb muchas peticiones y transferencias a la vez, y cómo podrá usar otra base de datos. Está escrito para que cualquiera pueda seguirlo sin haber visto las conversaciones anteriores.

- **Estado:** hechas 58 de las 61 tareas, que salen en la 0.13.0. Unido a `master` el 31 de diciembre de 2026.
- **Queda:** de la 1.10, abrir un documento con Office directamente por HTTPS, que se puede probar en un solo equipo; la 3.7, decidir si se admiten más de 100 conexiones, y la 3.8, volver a mirar ASGI. Estas dos necesitan otro equipo.
- **Fecha:** aprobado el 29 de diciembre de 2026, sobre la versión 0.12.0, con las decisiones de más abajo.
- **Lo comprobado,** con sus datos: [al final](#lo-comprobado).

## Para seguir este plan

1. Lee `AGENTS.md` y la guía de `agents/` del módulo que vas a tocar.
2. Coge la primera tarea pendiente del *Orden recomendado* y márcala `[~]`.
3. Al acabar, apunta aquí el resultado y márcala `[x]`. Si algo cambia el plan, añádelo a *Cambios del plan*.

El detalle de cada hallazgo, con su archivo, su línea y el script que lo reproduce, está en `.dev/auditoria-concurrencia/HALLAZGOS.md`. Esa carpeta no se publica ni entra en git: solo está en el equipo donde se hizo la auditoría.

## Resumen

1. **Primero se corrigen fallos que ya existen.** Dos operaciones a la vez pueden pisarse, y eso no lo arregla ninguna arquitectura nueva: más concurrencia lo empeora.
2. **Se conservan Flask y Waitress, y ASGI queda abierto.** En lo medido, un servidor asíncrono no da más páginas por segundo, pero faltan medidas en Linux y con red real. Lo nuevo no se ata al servidor.
3. **Para atender más, varios procesos,** cuando todo sea compatible. De serie seguirá siendo uno.
4. **Habrá otros motores de base de datos.** SQLite sigue de serie; después, PostgreSQL, y MySQL y MariaDB. Una prueba decide cómo se hace.
5. **Lo que se confirma no se pierde:** la base principal y los archivos se aseguran en el disco antes de contestar.
6. **Una ubicación remota lenta se aísla** con tiempos máximos, límites por ubicación y comunes, y un corte que se recupera solo.
7. **Los bloqueos de WebDAV serán de verdad** y valdrán también para la web y la API.

### Decisiones aprobadas

| Decisión | Dónde |
|---|---|
| Seguir con Flask y Waitress, y cuándo se vuelve a mirar ASGI | [ADR 0025](../arquitectura/decisiones/0025-seguir-con-flask-y-waitress.md) |
| Otros motores de base de datos | [ADR 0026](../arquitectura/decisiones/0026-otros-motores-de-base-de-datos.md) |
| `FULL` en la base principal, `NORMAL` en el índice, y archivos asegurados en el disco | [ADR 0027](../arquitectura/decisiones/0027-lo-confirmado-no-se-pierde.md) |
| Bloqueos de WebDAV de verdad | [ADR 0028](../arquitectura/decisiones/0028-bloqueos-de-webdav.md) |
| Límites y corte por ubicación | [ADR 0029](../arquitectura/decisiones/0029-limites-de-las-ubicaciones-remotas.md) |
| Varios procesos, por elección | [ADR 0030](../arquitectura/decisiones/0030-varios-procesos.md) |
| 100 conexiones a la vez, como hasta ahora, hasta la tarea 3.7 | `MAX_CONNECTIONS`, en `cli/server.py` |

## Qué había al empezar

Es la 0.12.0. Cómo es ahora, en [Arquitectura](../arquitectura/index.md#procesos-y-concurrencia) y en [Flujos](../arquitectura/flujos.md).

Un proceso con ocho hilos (`server.threads`) que comparten la web, la API y WebDAV.

```mermaid
flowchart LR
    C[Navegador · VS Code · WebDAV · API] --> P[Proxy inverso]
    P --> M[Waitress<br/>hilo principal: red]
    M --> H[8 hilos<br/>Flask + core]
    H --> DB[(SQLite)]
    H --> L[/Disco local/]
    H --> R[/Ubicaciones remotas/]
    F[Programador · notificaciones<br/>trabajos · búsquedas] --> DB
    F --> L
    F --> R
```

Una petición ocupa un hilo desde que Waitress ha recibido todo su cuerpo hasta que la respuesta está entregada o cabe en la memoria de salida (16 MB).

### Lo que funciona y se conserva

- **Las capas.** `core`, `db`, `providers` y `settings` no importan Flask. Es la mejor base para cualquier cambio.
- **Una puerta por dato.** Fuera de `db/` no hay ningún `execute`: las 508 sentencias están en 27 archivos.
- **Idioma, zona horaria y quién actúa** van en `ContextVar`. No se ha encontrado ninguna fuga de datos entre personas.
- **Waitress aguanta bien las subidas lentas:** recibe el cuerpo en el hilo principal. Con 20 subidas paradas contesta en 3 ms.
- **Lo de un solo uso** (descargas de un enlace, códigos de recuperación, tokens ofrecidos) es atómico en la base de datos, y los ajustes se comparten por número de revisión.
- **Las subidas por partes** y el renombrado atómico en disco local.

### Dónde está el límite de verdad

La base de datos no es el cuello de botella de las páginas: hacen de 17 a 66 consultas que suman entre 3 y 15 ms. El límite es el **procesador**: Python ejecuta un solo hilo a la vez en cada proceso. Repartir el mismo trabajo en más hilos o en tareas asíncronas no lo mueve; repartirlo en más procesos, sí.

## Medidas de partida

Windows 10, Xeon E5-4657L v2 a 2,4 GHz (24 núcleos), Python 3.15.3, disco local, sin proxy ni HTTPS. Los clientes corren en el mismo equipo. Sirven para comparar entre sí, no como cifras de producción.

**StorageWeb de verdad:**

| Servidor | Páginas `/login` por segundo | Una descarga de 300 MB | `/login` con 8 descargas lentas | `/login` con 64 descargas lentas |
|---|---|---|---|---|
| Waitress, 8 hilos (hoy) | 70 a 80 | 44 a 50 MB/s | No contesta | No contesta |
| **Waitress, 8 hilos, con `feat/descargas-y-arbol`** | 89 | 354 MB/s | 24 ms | 25 ms |
| Waitress, 32 hilos, con esa rama | 75 | 306 MB/s | 19 ms | 19 ms |
| Uvicorn (asíncrono), 40 hilos, con el Flask de hoy | 75 | 20 MB/s | 22 ms | No contesta |

**Con más procesos** (Waitress con 8 hilos cada uno, el mismo puerto y la misma SQLite, también en Windows):

| Procesos | Páginas `/login` por segundo | p95 |
|---|---|---|
| 1 | 85 | 220 ms |
| 2 | 139 | 142 ms |
| 4 | 224 | 99 ms |

**Una aplicación mínima** (diez consultas y algo de texto por página), para comparar servidores. Dos rondas:

| Servidor | Páginas por segundo | Una subida | Memoria de más con 200 descargas lentas | ¿Contesta con 200? |
|---|---|---|---|---|
| Waitress y Flask, entregando el archivo a Waitress | 138 a 144 | 43 a 67 MB/s | 25 MB | Sí |
| Cheroot y Flask, 40 hilos | 150 a 151 | 81 a 256 MB/s | 34 MB | No |
| Uvicorn y Flask, 40 hilos | 100 a 110 | 72 a 138 MB/s | 146 MB | No |
| Quart y Hypercorn | 106 a 111 | 86 a 95 MB/s | 86 MB | Sí |
| Quart y Uvicorn | 113 a 115 | 145 a 164 MB/s | 124 MB | Sí |

Lo que dicen:

- Con descargas lentas, **Waitress entregando el archivo iguala a Quart** y gasta menos memoria.
- Quart sirve entre un 17 y un 26 % **menos** páginas que Flask con Waitress.
- Quart gana en **subidas**: no guarda el cuerpo antes de procesarlo.
- Poner Flask detrás de un servidor asíncrono no sirve: cada descarga lenta sigue ocupando un hilo.

No se ha medido: Linux, uvloop, red real, proxy, HTTPS, Python sin GIL ni ningún otro motor de base de datos.

### Carpetas grandes

`PROPFIND` de una carpeta entera por la unidad de red, con ocho hilos. Los clientes piden a la vez:

| Archivos | Clientes | Tiempo hasta el primer byte (p95) | Memoria de más | Disco temporal |
|---|---|---|---|---|
| 10.000 | 1 | 1,6 s | 19 MB | 0 MB |
| 10.000 | 8 | 15 s | 96 MB | 41 MB |
| 10.000 | 32 | 51 s | 47 MB | 28 MB |
| 10.000 | 64 | 103 s | 58 MB | 42 MB |
| 50.000 | 1 | 7,8 s | 142 MB | 35 MB |
| 50.000 | 8 | 69 s | 478 MB | 208 MB |
| 50.000 | 16 | 135 s | 304 MB | 139 MB |
| 100.000 | 1 | 15,8 s | 351 MB | 70 MB |
| 100.000 | 8 | 134 s | 884 MB | 417 MB |

- **La memoria no crece con los clientes, sino con los hilos:** como mucho se calculan ocho a la vez, y el resto espera. Con más clientes que hilos no sube.
- **Pero crece con la carpeta:** entre 2 y 4 MB por cada mil archivos y petición. Con ocho de 100.000 llega a 1 GB, y subir los hilos lo multiplicaría.
- **Lo que más se nota es la espera.** Todo es procesador, y ocho peticiones así dejan sin contestar a los demás más de un minuto.
- El primer byte sale casi al final: se calcula todo antes de enviar nada.

**Se decide** (tarea 3.6):

1. **Recorrer y escribir por partes.** El almacenamiento da las entradas de una en una, sin lista ni textos que nadie usa, y el XML se escribe según salen.
2. **La respuesta no depende de lo rápido que lea el cliente:** lo que no cabe en una memoria pequeña y fija va a un archivo temporal, que se envía como una descarga y deja libre el hilo.
3. **Un límite propio:** cuántos `PROPFIND` grandes a la vez, siempre menos que hilos, y cuántas entradas como mucho. Los pequeños no esperan.

Se acepta cuando, con 100.000 archivos: una petición gasta menos de 20 MB más; el primer byte sale en menos de un segundo, o se dice por qué no se puede; tarda la mitad que hoy, y con ocho a la vez una carpeta pequeña contesta en menos de un segundo.

**Cómo quedó** (3.6). «Antes» es con la 2.4, que ya lo había dejado en la mitad de la tabla de arriba:

| Archivos | Clientes | Tiempo, antes | Ahora | Memoria de más, antes | Ahora |
|---|---|---|---|---|---|
| 10.000 | 1 | 1,0 s | 0,4 s | 61 MB | 56 MB |
| 10.000 | 8 | 7,4 s | 3,2 s | 71 MB | 3 MB |
| 100.000 | 1 | 8,6 s | 4,3 s | 293 MB | 2 MB |
| 100.000 | 8 | 74 s | 13 s | 759 MB | 3 MB |

- La memoria de la primera fila es la de arrancar (la primera petición carga lo que faltaba), no la de la carpeta.
- Una carpeta de 100 archivos, mientras ocho clientes piden la de 100.000: 0,17 s de mediana y 0,6 s en el p95 (antes, 48 s).
- **El primer byte no sale en menos de un segundo, a propósito.** La respuesta se manda cuando está entera: si algo falla a mitad, tiene que ser un error, porque una lista a medias le parecería a quien sincroniza que se ha borrado el resto.
- **No hay un máximo de entradas** con `Depth: 1`: la memoria no crece, y con un máximo la carpeta dejaría de poder usarse.
- Las de más de 5.000 van con un tope (`server.listing_threads`, uno de cada cuatro hilos), que se espera hasta 5 segundos. Se pide antes de empezar si la última vez ya era grande. Contar antes lo que hay se probó y no vale: en Windows cuesta segundos si se está listando otra.

## Qué tecnologías

| Propuesta | Decisión | Por qué |
|---|---|---|
| Quart | **Ahora no** | Hay que rehacer 467 rutas en 155 archivos que usan Flask y 157 archivos de pruebas, y en lo medido sirve menos páginas. Se vuelve a mirar en la 3.8 |
| Hypercorn, Uvicorn | **Ahora no** | Sin código asíncrono detrás no aportan. Hypercorn tiene abierta la incidencia de que en Windows no se para ordenadamente |
| uvloop | **Ahora no** | No existe para Windows y solo acelera el bucle asíncrono |
| Cheroot | **No** | Lee las subidas al momento, pero con un hilo por cada una: 20 paradas lo bloquean |
| Waitress | **Se conserva** | Es lo que mejor va en lo medido, y funciona igual en Linux y Windows |
| `ThreadPoolExecutor` | **Sí** | Grupos con tope para lo que hoy crea hilos sin límite |
| `ProcessPoolExecutor` | **No** | Lo que más procesador gasta son las páginas. Se resuelve con más procesos del servidor |
| aiofiles, HTTPX, aiohttp | **No** | `httpclient` ya pone tiempos y tamaños máximos, y sus llamadas no son el problema |
| SQLAlchemy Core 2.1 (síncrono) | **No**, tras probarlo (6.2) | Contesta lo mismo, pero gasta unos 6 ms más por página y obliga a escribir de nuevo todos los repositorios |
| SQLAlchemy ORM | **No** | Los repositorios ya son funciones que devuelven filas. Un ORM añadiría otra forma de hacer lo mismo |
| SQLAlchemy Async, aiosqlite, asyncpg, asyncmy | **No** | Solo tienen sentido con una aplicación asíncrona de punta a punta: cambiarían las 452 funciones que ejecutan SQL y quien las llama. SQLite es síncrono igualmente |
| Alembic | **No**, tras medirlo (6.5) | No funciona sin SQLAlchemy, que tendría que instalar también quien usa SQLite. Nuestras migraciones valen en los cuatro motores con solo traducir los tipos |
| psycopg 3, PyMySQL | **Sí**, como extras opcionales | Mantenidos, y PyMySQL es Python puro. Solo se instalan si se usan |
| Redis | **No** | Lo que hay que compartir cabe en la base de datos |
| Prometheus | **Ya está** | `/metrics` existe. Se amplía |

Con Python 3.15 hay versión instalable de todo lo que se elige.

Las condiciones para volver a plantear lo asíncrono están en el [ADR 0025](../arquitectura/decisiones/0025-seguir-con-flask-y-waitress.md).

### Cuánto código depende de la base de datos

997 funciones reciben una conexión, pero eso no quiere decir que haya que cambiarlas todas:

| Qué hacen | Cuántas | Con otro motor | Con un controlador asíncrono |
|---|---|---|---|
| Ejecutan SQL | 452 | Cambia la consulta, dentro de `db/` | Cambian |
| Solo pasan la conexión a otra | 535 | Cambia la anotación | Cambian solo si esperan a una de las anteriores |
| Ninguna de las dos | 10 | Nada | Nada |

Además, 32 de ellas leen o escriben en el disco o la red.

## Lo que cambia respecto a la propuesta inicial

| Pedía | Se propone | Motivo |
|---|---|---|
| Migrar a ASGI | No migrar ahora, y no cerrar la puerta | Las medidas de arriba, que todavía no bastan para descartarlo |
| Transmitir toda subida de la red al almacenamiento | Comprobar quién sube y si cabe **antes** de recibir el cuerpo, y usar las subidas por partes para lo grande | Da casi todo el beneficio. En un modelo con hilos, leer de la red mientras se sube ocuparía un hilo por cliente |
| Compatibilidad con configuraciones y versiones antiguas | Las migraciones conservan los datos, sin código para nombres antiguos | `AGENTS.md`: no hay ninguna instalación en producción |
| Caché centralizada | Solo recordar unos segundos que una ubicación responde | No se ha medido nada que gane con otra. Los permisos no se guardan en caché |
| Un sistema de límites para quince tipos de operación | Cuatro: transferencias largas, operaciones por ubicación, trabajos en segundo plano y tamaño de la petición | Son los que evitan un bloqueo comprobado |
| Miniaturas, compresión y huellas en otros procesos | No | Las miniaturas ya tienen su tope, las huellas se calculan en las tareas y los ZIP entran en el límite de la 3.3 |
| Generar el XML de `PROPFIND` a trozos | Sí (tarea 3.6). La primera versión del plan decía que no | *Carpetas grandes*: con 100.000 archivos, una sola petición gasta 351 MB |

## Fases

```mermaid
flowchart LR
    F1[1. Corregir] --> F2[2. Lo barato]
    F1 --> F3[3. Transferencias<br/>e hilos]
    F3 --> F4[4. Ubicaciones]
    F1 --> F5[5. Varios procesos]
    F3 --> F5
    F1 --> F6[6. Otros motores]
    F5 --> F7[7. Varios equipos]
    F6 --> F7
```

Cada tarea es un commit que deja StorageWeb funcionando, con sus pruebas, su documentación y su línea en el registro de cambios. **Volver atrás** es deshacer ese commit; donde no basta, se dice.

Tamaño: **S**, unos pocos archivos; **M**, un módulo y sus pruebas; **L**, varios módulos y varios commits; **XL**, casi todo el proyecto.

Estado: `[ ]` pendiente, `[~]` en curso, o hecho y a falta de alguna prueba (se dice cuál), `[x]` hecho y comprobado, `[!]` parado. Una tarea no pasa a `[x]` hasta que han corrido todas sus pruebas.

### Fase 0. Auditoría y diseño

| | Tarea | Resultado |
|---|---|---|
| `[x]` | 0.1 Revisar base de datos, WebDAV, ubicaciones y estado en memoria | Resumen en esta página |
| `[x]` | 0.2 Medir hoy y comparar servidores | *Medidas de partida* |
| `[x]` | 0.3 Aprobar el plan | Aprobado con cambios: *Cambios del plan* |
| `[x]` | 0.4 Escribir las decisiones | ADR 0025 a 0030 |
| `[x]` | 0.5 La prueba de carga, dentro del repositorio: páginas, API, `PROPFIND`, `HEAD`, `GET`, `PUT`, `COPY`, `MOVE`, mixto y con descargas lentas. Con un servidor propio o contra uno instalado | `tools/load.py` |
| `[x]` | 0.6 Medir la memoria de `PROPFIND` con carpetas grandes y muchos clientes | *Carpetas grandes* |

### Fase 1. Corregir lo que ya falla

No cambia la arquitectura. Va antes que nada porque más hilos o más procesos multiplican estos fallos. Dentro de ella, primero lo que separa a unos usuarios de otros y lo que puede perder archivos.

| | Tarea | Necesita | Archivos | Tamaño | Se acepta cuando |
|---|---|---|---|---|---|
| `[x]` | 1.1 Cada ubicación SMB, con su propia conexión y sus propios datos | — | `core/backends/smb.py`, `tests/fakes.py` | M | Cada operación va con los datos de su ubicación, también al volver a conectar; una que no contesta no hace esperar a las demás |
| `[x]` | 1.2 **Una sola función para guardar un archivo**: con el destino reservado, vuelve a mirar las condiciones, elige el nombre y guarda. La usan la web, la API, WebDAV, los enlaces y el editor. Y una parte de una subida, una sola vez | — | `core/uploads.py`, `core/files/`, `web/writing.py`, `web/views/` | L | 500 subidas a la vez con el mismo nombre dejan 500 archivos; de dos escrituras con la misma versión, una recibe 412 |
| `[x]` | 1.3 Sustituir sin perder el original: en las ubicaciones remotas, a un temporal y renombrar; en `COPY` y `MOVE`, copiar antes de quitar | 1.2 | `core/backends/`, `web/views/dav.py`, `core/files/transfer.py` | M | Un corte a mitad deja el original entero, en cada tipo |
| `[x]` | 1.4 Cuotas con **reserva**: lo que se está subiendo ya cuenta, y una medida incompleta se trata como tal | 1.2 | `core/quota.py` y quien la llama | M | Ocho subidas a la vez no pasan de la cuota; una reserva de algo que falla se devuelve |
| `[x]` | 1.5 El estado de las tareas se cambia sin pisarse | — | `core/maintenance.py`, `db/repositories/state.py` | S | De 200 cambios a la vez quedan 200 |
| `[x]` | 1.6 Ninguna lectura de archivo con la base de datos bloqueada, y las carpetas se comparan distinguiendo mayúsculas | — | `core/finder/`, `db/connection.py` | S | Otro proceso escribe mientras se comprueba un archivo grande |
| `[x]` | 1.7 Los límites de intentos y de tokens, comprobados y apuntados en un solo paso | — | `core/throttle.py`, `core/tokens.py`, `core/blocking/` | M | El resultado es el mismo con cualquier número de hilos |
| `[x]` | 1.8 Parar bien: atender la señal de parada, dar un plazo a lo que está en marcha y vaciar las colas. Restaurar una copia para antes todo lo demás | — | `workload.py`, `cli/server.py`, `cli/service_host.py`, `web/background.py`, `core/backups/` | M | Al parar no se corta una petición corta, en Linux y en Windows |
| `[x]` | 1.9 WebDAV anuncia solo lo que cumple: clase 1 y sin `LOCK`, hasta la 1.10 | — | `web/views/dav.py` | S | `OPTIONS` no anuncia bloqueos y `LOCK` no confirma ninguno |
| `[~]` | 1.10 **Bloqueos de WebDAV de verdad**: exclusivos y compartidos, de archivo y de carpeta, con renovación, caducidad y token, guardados en la base de datos y respetados al escribir por cualquier vía | 1.2, 1.9 | `core/files/locks.py`, `db/`, `web/views/dav_locks.py`, la web y la API | L | *Cómo se comprueban los bloqueos* |
| `[x]` | 1.11 Lo confirmado aguanta un corte: archivos asegurados en el disco y movimientos que se terminan al arrancar | 1.2, 1.3 | `fsutil.py`, `core/backends/local.py`, `core/files/` | M | Matar el proceso en cada paso de guardar, mover, copiar y borrar no deja un apunte sin archivo ni un enlace sin destino |
| `[x]` | 1.12 **Restaurar encima de algo sin poder perderlo** (crítica) | 1.3, 1.11 | `core/trash/`, `core/files/operations.py` | M | Si falla la cuota, el permiso, el espacio o la propia restauración, lo que había sigue en su sitio y lo borrado, en la papelera |
| `[x]` | 1.13 Las propiedades que un cliente guarda por WebDAV (`PROPPATCH`) se guardan de verdad, o se contesta que no (alta) | 1.10 | `web/views/dav.py`, `core/files/`, `db/` | M | Nunca se confirma un cambio que no se ha hecho |
| `[x]` | 1.14 Los avisos con `notice is-warn` no tienen estilo: usar la pieza común (baja) | — | plantillas de *Integridad* y *Buscar* | S | Se ven como los demás avisos |
| `[x]` | 1.15 Guardar con Word o Excel por la unidad de red no pierde los enlaces ni los favoritos del documento (alta) | 1.10 | `core/files/saving.py`, `web/views/dav.py` | M | Tras guardar, el enlace, los favoritos y *Recientes* siguen en el documento, y la papelera no se llena de versiones |

**Cómo quedó la 1.11.** Lo que mueve, sustituye o borra se apunta en `pending_operations` antes de empezar y se quita al acabar. Lo que queda apuntado de un servidor que se cortó se termina según lo que haya en el almacenamiento (`core/files/operations.py`):

- la prueba (`tests/integration/files/test_cuts.py`) corta 15 acciones en cada paso, con la papelera y sin ella, y arranca desde cada uno. Otra mata el proceso de verdad. Sin la recuperación, 12 de las 13 de mover y renombrar fallan;
- solo se retoma lo que lleva tres minutos sin renovarse, porque varios servidores pueden compartir la base de datos. Durante ese rato un enlace puede no llevar a nada;
- una carpeta que se quedó a medias (al borrarla, o al moverla en S3 y Azure) se deja como está, y lo apuntado de cada archivo sigue a donde fue. No se vuelve a borrar nada por su cuenta;
- en una ubicación remota, un archivo temporal de un corte se queda allí: no se ve, y borrarlo obligaría a recorrerla entera;
- cuesta unos 4 ms por movimiento (de 17,6 a 22 ms) y nada con `durability: normal`.

**Cómo quedó la 1.12.** *Reemplazar* mandaba lo que había a la papelera antes de saber si lo restaurado cabía. Si luego fallaba, no volvía, y con la papelera apagada ya se había borrado.

- Primero se comprueba todo: permiso, cuarentena, lo que esté en uso y la cuota, contando el sitio que deja lo sustituido;
- lo que hay se aparta, se pone lo restaurado y solo entonces se da por borrado. Si algo falla en medio, vuelve;
- en S3 y Azure una carpeta se mueve archivo a archivo: si se corta, lo que ya había pasado vuelve también, y lo que no pueda volver sale en la papelera. Vale también al borrar;
- la prueba (`tests/integration/files/test_restore_over.py`) falla en cada paso, con la papelera y sin ella. Con el código de antes, fallan 17 de las primeras 21.

**Cómo quedó la 1.13.** Se guardan de verdad (`core/files/properties.py`, tabla `file_properties`), porque Windows las manda con cada archivo que copia y rechazarlas puede hacer fallar la copia:

- lo siguen al moverlo, al copiarlo y en la papelera; las que no se pueden cambiar reciben un 403, y entonces no se guarda ninguna;
- la fecha que apunta Windows vale mientras el archivo no cambie. Si no, un programa que sincroniza no vería el cambio;
- el grupo `props` de litmus pasa entero, en Debian;
- copiar con el Explorador de Windows 10 conserva la fecha de modificación y los atributos (oculto, solo lectura), a la unidad y de vuelta. Comprobado con ocho archivos y dos carpetas; a la vuelta, las carpetas llevan la fecha del día. La web y la API enseñan cuándo se subió, no la fecha que guarda Windows.

**Cómo se comprueban los bloqueos** (1.10):

- la prueba [litmus](http://www.webdav.org/neon/litmus/), sus grupos `locks` y `basic`, en Linux;
- dos personas con el mismo documento: a la segunda, 423 por WebDAV, y en la web y la API, quién lo tiene;
- renovar, caducar, soltar, reiniciar StorageWeb a mitad y presentar un token de otra persona o de otro archivo;
- la misma carpeta por dos direcciones distintas, y una carpeta bloqueada con todo lo de dentro;
- a mano, Word, Excel y el Explorador de Windows: abrir y guardar, y que otra cuenta no pueda cambiarlo mientras tanto. **Necesita Office instalado.**

**Cómo quedó la 1.10.** Como dice la [decisión 0028](../arquitectura/decisiones/0028-bloqueos-de-webdav.md) (`core/files/locks.py`):

- se comprueban al escribir, con el destino reservado o en la misma transacción que apunta la operación: nadie bloquea entre que se mira y se mueve;
- desde la web y la API no se toca lo que está en uso, tampoco lo de uno mismo: antes hay que soltarlo;
- al mover o borrar algo, sus bloqueos se acaban, como pide el RFC;
- soltar el de otro es cosa de un administrador, y queda en la auditoría;
- cuesta unos 3 ms por escritura en Windows (resolver la ruta de verdad) y 0,14 s en un listado de 10.000 archivos con 1.000 en uso;
- litmus pasa entero en Debian: 104 de 104. Las demás pruebas hablan el protocolo a mano (`tests/integration/files/test_webdav_locks.py`);
- **con Word y Excel de Microsoft 365, en un equipo** (31-12-2026, Windows 10, por HTTP): a través del cliente de Windows, el documento queda en uso al abrirlo, sigue en uso después de guardar dos veces y se suelta al cerrarlo. Mientras tanto, otra persona recibe 423 al cambiarlo o borrarlo por la unidad de red y por la API, y puede descargarlo. Al guardar queda libre unas tres décimas: Windows suelta el bloqueo, cambia un archivo por otro y vuelve a pedirlo;
- **abrir el documento directamente en la unidad falla**: Word y Excel ven que es una dirección web, usan su propio cliente y no mandan las credenciales de la unidad (401). Microsoft 365 [no deja pedirlas con autenticación básica](https://learn.microsoft.com/DeployOffice/security/basic-authentication-prompts-blocked) si no se permite el servidor en una directiva. Por eso las primeras pruebas se hicieron por otra letra (`subst`);
- **con el servidor en la directiva, Word abre directamente**: pide usuario y contraseña, reserva el documento, guarda dos veces encima y lo suelta al cerrarlo, sin dejarlo libre al guardar. La prueba iba por HTTP y necesitó además el ajuste `BasicAuthLevel` de Office. **Por HTTPS no se ha probado**;
- **no hace falta un segundo equipo**: un bloqueo es de una cuenta y de su token, y StorageWeb no mira desde qué equipo llega. Con otra cuenta en el mismo equipo se prueba lo mismo, y está probado. Lo único que no se ha visto es el aviso que enseña Word a esa otra persona, que es cosa de Word;
- **Falta por comprobar** abrirlo directamente por HTTPS.

**Cómo quedó la 1.15.** Word y Excel no escriben encima del documento: guardan uno nuevo, mueven el original a un `.tmp`, ponen el nuevo en su sitio y borran el `.tmp`. StorageWeb lo tomaba por un cambio de nombre y un borrado, y con la primera vez que se guardaba:

- los enlaces para compartir del documento se revocaban: quien los tenía recibía un 410;
- desaparecían sus favoritos, los de todos;
- la versión anterior iba a la papelera con un nombre como `4BCD3427.tmp`, una por cada vez que se guardaba.

Es anterior a este plan. Ahora, al apartar un archivo a un `.tmp` se apunta de dónde era, durante 10 minutos. Al borrarlo, si en su sitio ya hay otro, los enlaces, los favoritos y *Recientes* vuelven al documento y el `.tmp` se quita sin papelera, como cualquier archivo sustituido. Si no, es un borrado como los demás. Las pruebas están en `tests/integration/files/test_webdav_saving.py`, y se ha comprobado con Word, Excel y PowerPoint de Microsoft 365, guardando dos veces con cada uno.

**Cómo quedó la 1.8.** Un módulo, `workload.py`, lleva la cuenta de lo que este proceso tiene en marcha: peticiones, tareas y programador.

- **Parar** (`stop_server`, en `cli/server.py`): no se aceptan más conexiones, no empieza nada, se cancela lo que está en segundo plano y se espera a lo demás hasta `server.stop_seconds` (7 segundos, menos de los 10 de Docker). Con una segunda señal se corta ya. Sirve igual para `serve` y para el servicio de Windows.
- **Restaurar una copia** espera a que acabe todo lo que escribe, 30 segundos como mucho, y si no acaba no toca nada. Las descargas no cuentan: solo leen.
- **Waitress no sabe parar esperando**: se usan su mapa de conexiones y tres datos de cada una. Es otra dependencia de su interior, como la de la 3.2.
- **Es de un proceso.** Desde la 5.2, restaurar espera también a los demás.
- **Comprobado** con un proceso de verdad en Windows y en Debian (`tests/integration/system/test_stopping.py`), y con el servicio de systemd y el contenedor (`tools/linux/check.py systemd docker`): acaba la subida que estaba llegando y para en menos de 10 segundos.

**Riesgo:** 1.2 toca todas las formas de guardar. Se reduce haciendo primero las pruebas, que hoy fallan, y pasando cada vía a la función nueva en su propio commit.

### Fase 2. Lo barato que más se nota

| | Tarea | Archivos | Tamaño | Se acepta cuando |
|---|---|---|---|---|
| `[x]` | 2.1 No comparar todas las carpetas entre sí en cada página de un administrador | `core/server_folders.py` | S | Con 30 carpetas tarda como con 5 (hoy, 799 ms y 74 ms) |
| `[x]` | 2.2 Las conexiones a SQLite se reutilizan, en vez de abrir una por petición (5,6 ms cada una) | `db/pool.py`, `web/context.py` | M | Restaurar una copia sigue funcionando y ninguna petición hereda una transacción |
| `[x]` | 2.3 El índice de *Buscar*, a su propio archivo con `synchronous = NORMAL`. La base principal ya va con `FULL`, y el ajuste para cambiarlo (`durability`) ya está: se hizo en la 1.11 | `db/connection.py`, `core/finder/`, `core/backups/` | M | Los demás datos no esperan al índice, y borrar su archivo solo obliga a rehacerlo |
| `[x]` | 2.4 `PROPFIND` no prepara textos que no usa | `core/storage/listing.py` | S | Un tercio menos con 10.000 archivos |
| `[x]` | 2.5 Buscar ordena una sola vez lo que encuentra, desactivar un grupo es un solo paso y se quitan las consultas repetidas por fila | `db/repositories/finder_index.py`, `core/groups/`, `core/accounts/` | M | El número de consultas no crece con las filas |
| `[x]` | 2.6 Avisar si los datos están en un disco de red, donde el modo WAL de SQLite no funciona | `core/diagnostics.py` | S | El aviso sale en el Resumen |
| `[x]` | 2.7 La página de una carpeta: con 100 archivos se sirven 13 por segundo, y la API, con los mismos datos, 67 | `web/views/files.py`, `web/templating.py`, plantillas | M | Se sabe en qué se va el tiempo y se baja a la mitad |

**Cómo va quedando la fase 2** (medido en Windows, sin nada más en marcha):

- **2.1:** cada carpeta se resuelve una vez. Con 30 carpetas compartidas, el Resumen baja de 607 a 105 ms, y con 5, de 65 a 45. Lo que queda crece en línea recta: mirar si cada una existe y se puede escribir.
- **2.2:** las conexiones esperan en un conjunto (`db/pool.py`), tantas como hilos, y no una fija por hilo: así se pueden cerrar todas al restaurar una copia o al parar. Al devolver una se deshace lo que no se confirmó, y si queda una consulta a medias se cierra, porque seguiría viendo los datos de entonces. Una petición mínima (`/healthz`) baja de 9 a 2 ms.
- **2.3:** dos archivos y dos conexiones que van juntas ([ADR 0031](../arquitectura/decisiones/0031-indice-en-su-archivo.md)). Con la tarea indexando una carpeta de 24.000 archivos, guardar algo en la base de datos esperaba 787 ms en 5 de cada 100 veces, y hasta 3,7 s; ahora, 1,5 y 68 ms. Las copias llevan los dos archivos.
- **2.4:** listar una carpeta ya no escribe la fecha y el tamaño de cada archivo; lo pide quien los enseña y solo para las filas que pinta (`storage.with_texts`). `PROPFIND` de 10.000 archivos baja de 1,56 a 0,80 s de procesador.
- **2.5, Buscar:** la idea era pasar de página por clave, con un índice por fecha. Medido, no sirve: SQLite no usa la clave compuesta para saltar y, con el índice, buscar en una carpeta de 50 archivos subía a 2,5 s, porque recorre el sitio entero en desorden. En su lugar se ordenan una vez los ids y las filas se leen de 500 en 500. Recorrer 100.000 resultados tarda 2,9 s en total; antes, cada trozo de la mitad costaba 3,8.
- **2.5, los índices parciales:** SQLite solo usa un índice con `WHERE storage_id != ''` si la consulta repite esa condición. Sin ella, cada archivo nuevo recorría su sitio entero: en 12 segundos la tarea indexa ahora 21.260 archivos en vez de 6.460. Las copias de un archivo, que se piden al abrir cada carpeta, se buscan por su huella: de 158 a 0,2 ms con 100.000 archivos. Lo que queda al indexar es, casi la mitad, pedir a Windows el id de cada archivo, que hace falta para reconocer los que se mueven.
- **2.5, por persona:** *Personas*, *Enlaces* y las subidas a medias hacen las mismas consultas haya la gente que haya, y lo vigila `test_queries_per_row.py`. Activar o desactivar un grupo se confirma una vez, entero o nada. Se deja la última actividad de cada carpeta compartida: es una consulta por carpeta, por su índice.
- **2.6:** en Linux lo dice `/proc/self/mountinfo` (NFS, SMB, SSHFS, las carpetas de Windows dentro de WSL o Docker Desktop…) y en Windows, el tipo de unidad. Se avisa y se arranca igual: no se cambia de modo por su cuenta. Comprobado en Debian 13 con discos de verdad: en NFS arranca y avisa; en SMB el sistema no deja a SQLite bloquear el archivo, y ahora no arranca y dice por qué.
- **2.7:** dos tercios del tiempo se iban en pintar las filas: 15 textos y 5 direcciones por archivo, casi todos iguales. Lo que no cambia se prepara antes del bucle, cada dirección se pide una vez (`files._row_urls`) y traducir un texto en una plantilla ya no pasa por cuatro funciones de Jinja. También se guardan los textos del JavaScript y las direcciones de `static/`, que van en todas las páginas. Con 100 archivos, de 108 a 54 ms; a un administrador, de 122 a 67. El HTML es el mismo: se comparó en 640 combinaciones de permisos, cuarentena, papelera y columnas. La API sigue siendo más rápida (11 ms), porque no pinta nada.

### Fase 3. Transferencias e hilos

| | Tarea | Archivos | Tamaño | Se acepta cuando |
|---|---|---|---|---|
| `[x]` | 3.1 Las descargas del disco no ocupan un hilo, y el árbol entero se pide de una vez. Unido a esta rama, con 100 conexiones como hasta ahora | `web/transfers.py`, `web/downloads.py`, `web/views/dav.py` | L | Con 64 descargas lentas, `/login` contesta en 25 ms |
| `[x]` | 3.2 Comprobar con las cabeceras quién sube, cuánto y si cabe, antes de recibir el cuerpo. Lo recibido, en una carpeta de StorageWeb y con un tope | `web/body_check.py`, `web/receiving.py`, `cli/server.py` | L | *Cómo se hace la 3.2* |
| `[x]` | 3.3 Sitio reservado para la web: los ZIP y las ubicaciones remotas usan como mucho una parte de los hilos; sin sitio, 503 con `Retry-After`. Más hilos de serie, si la prueba de carga dice que ayudan | `web/downloads.py`, `settings/` | M | Con todas las transferencias ocupadas, `/login` contesta |
| `[x]` | 3.4 Un tope para los trabajos, las búsquedas y las medidas de cuota, con cola limitada | `core/workers.py`, `core/jobs/`, `core/finder/runs.py`, `web/background.py` | M | 60 carpetas por medir no crean 60 hilos |
| `[x]` | 3.5 Métricas: conexiones abiertas, hilos ocupados, peticiones en espera, transferencias, rechazos por falta de sitio y espera de la base de datos | `web/occupancy.py`, `metrics.py`, `db/connection.py`, *Mantenimiento* | M | Salen en `/metrics` y en la administración |
| `[x]` | 3.6 `PROPFIND` a trozos y con un límite propio | `web/views/dav.py`, `core/storage/listing.py`, `core/backends/`, `settings/` | L | *Carpetas grandes* |
| `[ ]` | 3.7 Decidir si se admiten más de 100 conexiones, con la memoria, el disco temporal y los archivos abiertos medidos en el peor caso. Necesita 3.2 y una aprobación técnica | `cli/server.py` | S | Aprobado con sus medidas, o se queda en 100 |
| `[ ]` | 3.8 Volver a mirar ASGI con las medidas de *Dónde y qué se mide* | — | M | Una prueba de WebDAV en ASGI nativo, comparada con la misma en Waitress |

**Cómo se hace la 3.2.** Waitress no ofrece una forma pública de mirar las cabeceras antes de recibir el cuerpo. Se decide en este orden:

1. Buscar una vía pública: opciones de `create_server`, límites del proxy, o pedir a los clientes que suban por partes, que ya se comprueban antes.
2. Si no basta, una **prueba aparte** con las clases de Waitress que se pueden sustituir. Se apunta de qué parte interna depende y qué pasa al actualizar.
3. Llevarla a StorageWeb solo si cumple todo esto:
    - el hilo de red **nunca** espera a la base de datos, al disco ni a un LDAP: la comprobación se hace en otro hilo;
    - lo que se comprueba antes **se vuelve a comprobar después**: identidad, permisos, cuota y tamaño siguen donde están;
    - funciona sin `Content-Length`, con `Transfer-Encoding: chunked`, con `Expect: 100-continue` y con varias peticiones por conexión;
    - si las clases internas cambian, StorageWeb arranca igual, sin esa comprobación, y lo avisa. Así una actualización de seguridad de Waitress nunca queda parada.

**Cómo quedó.** No hay vía pública: las opciones de Waitress solo ponen un tope igual para todos, un proxy no sabe quién puede subir, y WebDAV no sube por partes. La prueba aparte cumplió las cuatro condiciones y se llevó a StorageWeb:

- con un cuerpo de más de 1 MB (o a trozos, en cuanto lo pasa) la conexión se para tras las cabeceras y un hilo de trabajo pasa por la aplicación la misma petición sin el cuerpo. La comprobación es la de la propia vista, que se para justo antes de leer, así que no hay reglas repetidas;
- lo que se rechaza se contesta en milisegundos, y la conexión sigue abierta hasta 10 segundos para que el cliente llegue a leer la respuesta aunque siga mandando;
- el sitio en el disco se aparta entre todos: 507 si no cabe, 503 con `Retry-After` si lo ocupan otros. Un formulario cuenta el doble, porque Flask copia sus archivos aparte;
- en un formulario con varios archivos la cuota se mira al llegar, uno a uno, para poder guardar los que sí caben;
- cuesta unos 15 a 20 ms por cada cuerpo grande: una parte de 8 MB pasa de 139 a 157 ms, y 100 MB, de 1,35 a 1,41 s.

Depende de estas partes internas de Waitress 3.0.2, en `NEEDED` (`web/body_check.py`): `HTTPChannel`, `HTTPRequestParser`, `WSGITask`, los búferes de lo recibido y `trigger.pull_trigger`. Al actualizar Waitress, `tests/integration/files/test_body_check.py` dice si sigue valiendo.

**Cómo quedaron las demás.**

- **3.3:** un ZIP o un archivo remoto pide sitio antes de empezar (`core/slots.py`) y lo suelta al acabar de enviarse. De serie son la mitad de los hilos (`server.slow_threads`), y una persona se queda como mucho con tres de cada cuatro. No se espera a que quede sitio, porque esperar es ocupar un hilo. Las demás operaciones remotas (subir, listar…) entrarán en el mismo límite con la 4.3.
- **3.3, los hilos de serie:** siguen siendo 8. Con 16 y con 32 se hacen las mismas operaciones por segundo y los más lentos esperan más: con 100 clientes, el p95 de la API pasa de 1,2 a 1,8 y 2,5 s. Python solo usa un procesador a la vez para casi todo, y ese es el límite; repartirlo es la fase 5.
- **3.4:** cuatro trabajos y cuatro búsquedas a la vez (`server.jobs_at_once`, `server.searches_at_once`), en colas separadas para que una copia larga no pare *Buscar*. Los que esperan no ocupan un hilo, hasta 50; después, 503. No pasan por orden de llegada: va antes el de quien menos tiene en marcha. Cancelar uno que espera es inmediato, y al parar el servidor no empieza. Las cuotas ya se medían de una en una desde la 1.4.
- **3.5:** `web/occupancy.py` mira lo ocupado cuando se le pregunta, sin gastar nada en cada petición. La espera de la base de datos se mide empezando la transacción aparte, justo antes de la primera escritura, que es lo que ya hacía `sqlite3` por su cuenta.

### Fase 4. Aislar las ubicaciones remotas

Según el [ADR 0029](../arquitectura/decisiones/0029-limites-de-las-ubicaciones-remotas.md).

| | Tarea | Archivos | Tamaño | Se acepta cuando |
|---|---|---|---|---|
| `[x]` | 4.1 Todo fallo de red sale como error de ubicación, con uno propio para «no responde» | `core/backends/` | M | Ninguna ubicación caída da un 500 |
| `[x]` | 4.2 Tiempos máximos de conexión, de lectura y de escritura en todos los tipos, con su ajuste general y por ubicación | `core/backends/`, `settings/` | M | El peor caso, medido, baja de minutos a segundos, y una transferencia larga que avanza no se corta |
| `[x]` | 4.3 Límite de operaciones a la vez por ubicación y para todas juntas, y corte que se recupera solo | `core/backends/` | L | Con **todas** las ubicaciones colgadas, la web y el disco local van igual; al volver una, se usa sin reiniciar |
| `[x]` | 4.4 No conectar para lo que no lo necesita, y recordar unos segundos que una ubicación responde | `core/storage/roots.py`, `web/live.py` | S | Una pestaña abierta no conecta cada 5 s |
| `[x]` | 4.5 Reutilizar las conexiones de FTP y WebDAV | `core/backends/` | M | Se mide antes; si no se nota, no se hace |
| `[x]` | 4.6 Dos ubicaciones del mismo servidor, del todo separadas, en los seis tipos | `core/backends/`, `tests/` | M | Una prueba común a todos: usuarios distintos, permisos distintos, y ninguna usa la conexión de otra |
| `[x]` | 4.7 El estado de cada ubicación en la administración y en las métricas | *Ubicaciones*, `metrics.py` | S | Se ve cuál está cortada, desde cuándo y por qué |
| `[x]` | 4.8 Los tiempos de S3 y Azure, y el total de cada operación: conectar, leer, escribir, consultar datos y reintentos, cada uno por su lado | `core/backends/`, `settings/` | M | Ver una carpeta de una ubicación colgada falla mucho antes de los 62 y 65 segundos de ahora, y una transferencia larga que avanza no se corta |

- **4.1:** `UnreachableError` es «no responde» y se contesta con un 503 y `Retry-After`; lo demás que falla en un almacenamiento (`BackendError`), con un 502. Qué es cada cosa lo decide `core/backends/answers.py`, y se aplica a los seis tipos sin que cada uno tenga que acordarse. **Una ubicación que no respondía se contestaba con un 404**, que para un programa que sincroniza es «se ha borrado»: ya no.
- **4.2:** lo que tarda cada tipo en darse por vencido con un servidor que acepta la conexión y no contesta, medido con los tiempos de serie (10 s para conectar y 30 s de silencio):

  | Tipo | Antes | Ahora |
  |---|---|---|
  | FTP | 30 s | 10 s |
  | SFTP | 21 s; sin límite si la dirección no contesta | 31 s |
  | WebDAV | 30 s | 30 s |
  | SMB | 60 s; sin límite con la conexión ya abierta | 10 s; 30 s con la conexión ya abierta |
  | S3 | 242 s | 62 s |
  | Azure | 323 s | 65 s |

  S3 y Azure lo intentaban dos veces (lo cambia la 4.8). El tiempo es del silencio, no del total: en las pruebas, un archivo que tarda más que el máximo pero no deja de avanzar llega entero, al subirlo y al bajarlo.
- **4.8, en Linux:** el sistema se queda con hasta 4 MB escritos y sin mandar. Por una línea lenta, StorageWeb creía haber terminado y contaba como silencio lo que aún salía. Con `TCP_NOTSENT_LOWAT` escribir espera a que salga lo anterior: en la prueba, la espera del final baja de 3,3 a 0,3 s, y guardar no tarda más. Azure no lo necesita: manda trozos de 1 MB.
- **4.8:** cuánto se espera depende de lo que se pide (`core/backends/waits.py`), con un ajuste para cada cosa, en general y por ubicación:

  | Tiempo | De serie | Para qué |
  |---|---|---|
  | Conectar | 10 s | Que acepte la conexión |
  | Consultar | 15 s | Sin recibir nada al ver una carpeta, mirar un archivo o crear una carpeta, si alguien espera |
  | Consulta entera | 60 s | Lo mismo, aunque vaya contestando. Ni en segundo plano ni en transferencias |
  | Leer | 30 s | Sin recibir nada de un archivo, y al consultar en segundo plano |
  | Escribir | 60 s | Sin avanzar al guardar, mover o borrar |
  | Intentos | 2 | Lo que falla, en S3 y Azure |

  **Ver una carpeta de una ubicación colgada, medido con esos valores:** S3, 16 s (antes 62); Azure, 15 s (antes 65); WebDAV y SFTP, 15 s (antes 30 y 31); FTP, 10 s; SMB, 9 s.
  - **A quien no contesta no se le repite la pregunta**, que era esperar el doble. Al escribir sí: perder una parte estropearía una subida de horas. Ahí el peor caso son dos esperas de 60 s, y antes de escribir siempre se ha preguntado algo, así que una ubicación caída se nota en 15.
  - **La consulta entera se mira entre una pregunta y otra** (cada página de S3 y Azure, cada mensaje de SMB y SFTP, cada trozo de WebDAV). Puede pasarse de los 60 s lo que tarde la última. En FTP, el listado de una carpeta es una sola respuesta: ahí solo cuenta el silencio.
  - **Pasarse del máximo no corta la ubicación:** contesta, y puede ser solo una carpeta enorme.
- **4.3:** todo lo que va a una ubicación pasa por su puerta (`core/backends/gate.py`), que cuenta cuántas cosas hay dentro y la deja descansar tras tres fallos seguidos. El límite de todas juntas es el de las descargas lentas de la 3.3 (`core/slots.py`): cada petición tiene un sitio, lo pide lo primero lento que hace y le vale hasta el final.
  - **Tres clases que se dejan sitio:** lo corto (ver una carpeta), lo largo (leer o guardar un archivo) y lo que va en segundo plano. Con un solo límite, unas pocas descargas de un NAS impedirían ver sus carpetas, y una ubicación colgada se llevaría lo de las demás antes de cortarse.
  - **Quien espera sitio cuenta como un hilo ocupado,** y si solo queda uno libre no se espera. Sin eso, los que esperaban llenaban el servidor igual que los que estaban dentro.
  - **Quien esperaba a que otro abriera la conexión se lleva su fallo:** en SFTP y SMB la conexión es común, y probar cada uno por su cuenta eran 30 segundos por persona, en fila.
  - La prueba (`test_hung_locations.py`) usa Waitress con ocho hilos, tres ubicaciones que no contestan y 30 peticiones a la vez. La web, la unidad de red y las descargas del disco siguen contestando en menos de un segundo.
- **4.4:** que la carpeta de una ubicación está se recuerda diez segundos, y saber si algo ha cambiado (`/changes`, que cada pestaña pide cada cinco) ya no le pregunta nada.
- **4.5:** se nota, así que se hizo. En FTP, abrir la sesión eran cinco de las nueve idas y vueltas de cada operación; en WebDAV, una de dos, y más con HTTPS. Tiempo de ver una carpeta, según lo lejos que esté el servidor:

  | Ida y vuelta | FTP, antes | FTP, ahora | WebDAV, antes | WebDAV, ahora |
  |---|---|---|---|---|
  | 0,5 ms | 16 ms | 8 ms | 7 ms | 3 ms |
  | 5 ms | 57 ms | 27 ms | 16 ms | 9 ms |
  | 30 ms | 272 ms | 127 ms | 66 ms | 34 ms |

  - Lo hace `core/backends/idle.py`: la conexión que acaba bien queda libre 20 segundos, como mucho ocho, y lo siguiente la coge antes de abrir otra. Son de una ubicación con sus datos: al cambiar algo de ella, se abren nuevas.
  - **Solo vuelve la que ha quedado limpia.** Una descarga a medias, un error de red o una respuesta sin leer la cierran, y un error cierra también las demás que estaban libres.
  - **En WebDAV, lo que cambia algo va en una conexión nueva.** Si el servidor cierra una libre justo al usarla, no se sabe si llegó a hacer lo pedido: leer se repite, y mover o eliminar no.
- **4.6:** ya lo estaban, salvo SMB, que se corrigió en la 1.1. Ahora lo vigila una prueba común (`test_location_isolation.py`): dos personas en el mismo servidor, a la vez y tras perder la conexión, con la biblioteca de verdad de cada tipo. Compartiendo el cliente a propósito, falla en los seis.
- **4.7:** un corte cuenta como una prueba fallida mientras dura, así que lo enseñan los mismos sitios que ya decían que una ubicación fallaba (la lista, su *Resumen*, la banda y el aviso), sin esperar a la prueba siguiente. En las métricas, `storageweb_location_in_use`, `storageweb_location_in_use_limit`, `storageweb_location_cut` y `storageweb_location_cuts_total`.

### Fase 5. Varios procesos

Según el [ADR 0030](../arquitectura/decisiones/0030-varios-procesos.md). De serie seguirá siendo **uno**. El número se elige con un ajuste, que no se ofrece hasta que toda la fase esté hecha: a medias, algunas garantías valdrían una vez por proceso.

| | Tarea | Tamaño | Se acepta cuando |
|---|---|---|---|
| `[x]` | 5.1 A la base de datos, lo que vale una sola vez: retos de passkeys, respuestas SAML, códigos de `/connect`, códigos de recuperación recién creados y pruebas de inicio de sesión | L | Lo usado en un proceso no vale en otro, ni al restaurar una copia |
| `[x]` | 5.2 A un archivo común, lo que se consulta desde otra petición: trabajos, búsquedas, versión de cada página, restauración en marcha | L | Un trabajo se sigue y se cancela desde cualquier proceso |
| `[x]` | 5.3 Las reservas y el uso de las cuotas, comunes. Guardar un archivo, con un bloqueo que vale entre procesos | M | Las pruebas de 1.2, 1.4 y 1.10, con cuatro procesos |
| `[x]` | 5.4 Un solo proceso hace las tareas y envía las notificaciones, con un turno que caduca si se para | M | Ninguna de las 24 tareas se repite; si ese proceso cae, otro sigue |
| `[x]` | 5.5 Migraciones con el bloqueo puesto antes de leer la versión | S | Cuatro procesos arrancan a la vez con una base nueva |
| `[x]` | 5.6 Los límites de concurrencia, para el conjunto: los trabajos y las búsquedas, los de las ubicaciones y los intentos de inicio de sesión | M | Con cuatro procesos, el límite total es el mismo que con uno |
| `[x]` | 5.7 Arrancar, vigilar y parar los procesos en Linux, Docker y el servicio de Windows, y sumar sus métricas | L | La prueba de carga con 1, 2 y 4; parar no deja ninguno suelto |
| `[x]` | 5.8 Si un proceso muere: se arranca otro, y sus trabajos, reservas y turnos se liberan | M | Se mata uno en mitad de una subida, de un trabajo y de una tarea, y todo sigue |
| `[x]` | 5.9 Esperar menos para escribir: el turno de la base de datos, repartido; lo que se apunta en la auditoría, junto; y ninguna escritura en cada petición que no haga falta | M | Con 50 clientes, guardar y descargar no van peor con cuatro procesos que con uno, y nadie espera segundos |

- **5.1, cómo tiene que ser** (aprobado): sin atar a nadie a un proceso. Lo que solo se compara se guarda como hash; lo que hay que recuperar, cifrado y autenticado con la clave que ya usa StorageWeb, que está fuera de la base de datos. Cada dato se gasta en un solo paso, caduca aunque la limpieza no se haga, no sale en registros ni métricas y no revive al restaurar una copia. Se prueba con varios procesos a la vez.
- **5.1, hecho** (`core/one_time.py`, tabla `one_time_values`): usa el cifrado que ya había (AES-256-GCM, de `cryptography`), ahora atado a la fila, para que un valor movido a otra o con otra caducidad no se abra.
    - Con cuatro procesos de verdad gastando lo mismo a la vez, solo uno lo consigue.
    - Los códigos de recuperación recién creados se borran al enseñarlos, también de las páginas libres del archivo. Los definitivos siguen guardándose solo como hash.
    - Las copias de seguridad llevan la clave de cifrado, así que no se llevan estas filas. Al restaurar una, tampoco vale lo que se empezó antes.
    - De paso, un inicio con Microsoft por código a medias ya no se pierde al reiniciar.
- **5.2, hecho** (`core/processes.py`): probado con dos servidores de verdad. Un trabajo empezado en uno se ve, se cancela y se quita de la lista desde el otro; el máximo por persona cuenta los de todos; una búsqueda da lo mismo en los dos; una página se entera de lo que cambia por el otro, y al restaurar una copia, el otro para antes y vuelve con lo restaurado.
    - Lo que se pregunta a otro proceso puede tener medio segundo de retraso.
    - Con un solo proceso, todo sigue en la memoria y no se escribe nada más.
    - Va en un archivo propio (`storageweb-shared.db`), no en la base de datos: apuntar algo cuesta 0,06 ms y no 2,5, y no hay que conservarlo tras un corte.
    - La prueba del estado en memoria ya está (`tests/unit/test_module_state.py`): lo que falta para la 5.7 está en su lista.
- **5.3, hecho** (`core/quota_ledger.py`, `core/processes.py`): con cuatro servidores de verdad y ocho peticiones a la vez, entran en la cuota las tres que caben; de ocho que sustituyen la misma versión, una; ocho con el mismo nombre dejan ocho archivos, y nadie guarda con el bloqueo de la unidad de red ya dado.
    - Las pruebas de 1.2 y 1.4 se pasan además dos veces: con la cuenta en memoria y en el archivo común.
    - Guardar un archivo cuesta alrededor de 1 ms más cuando hay varios procesos. Con uno, nada.
    - Lo que tenía apartado un proceso que muere se devuelve al quitarlo de la lista. Quitarlo es de la 5.8.
- **5.4, hecho** (`core/processes.has_turn`, `core/claims.py`): con dos servidores mirando cada medio segundo, cada tarea se hace una vez y cada notificación se envía una vez; se mata al que las hace y sigue el otro.
    - El turno caduca a los 15 segundos sin renovarlo. Aunque dos creyeran tenerlo, ninguna tarea se repetiría: cada una se reserva mientras se hace, y al empezar se vuelve a mirar si le toca.
    - *En segundo plano* enseña lo mismo desde cualquier proceso, y la comprobación de vulnerabilidades se sigue desde todos.
    - Lo que escribe un proceso lo sabe al momento el que lista para el índice. Sin eso, Integridad daría por cambiado desde fuera lo que se subió por otro proceso.
- **5.6, hecho** (`core/seats.py`): con cuatro servidores y cuarenta contraseñas malas a la vez, se prueban cinco, las mismas que con uno. Un trabajo pedido en otro proceso espera su turno, y el reparto entre personas cuenta los de todos.
    - Lo que se le pregunta a una ubicación se cuenta entre todos. Si deja de contestar, lo ve uno y los demás tampoco le preguntan.
    - **Las peticiones lentas a la vez siguen siendo por proceso.** Ese límite guarda hilos libres para lo demás, y cada proceso tiene los suyos: con uno común, un proceso podría quedarse sin hilos mientras a otro le sobran.
    - Cada operación con una ubicación y cada intento de inicio de sesión cuestan unos 0,4 ms más cuando hay varios procesos. Con uno, nada.
- **5.5:** con cuatro procesos a la vez y una base nueva, fallaban 18 de cada 24 arranques; ahora, ninguno de 120, tampoco con una base de la 0.12.0. Además de leer la versión sin bloquear, SQLite no espera cuando dos ponen el diario WAL a la vez, y hay que volver a intentarlo. Quien llega tarde espera hasta cinco minutos, porque una migración puede mover muchos datos. Sirve también hoy: un comando de la consola mientras arranca el servidor.

- **5.7, cómo quedó** (`cli/supervisor.py`, ajuste `server.processes`): uno abre el puerto, arranca a los demás y los vigila, sin atender peticiones. Todos aceptan en el mismo puerto, en Linux y en Windows. El primero arranca solo, para que las migraciones y los fallos de configuración se vean una vez.
    - Probarlo sacó un fallo de Windows: un proceso se quedaba parado al aceptar una conexión que ya se había llevado otro, y no contestaba por las que tenía abiertas. Ahora aceptan por turno (`cli/shared_socket.py`).
    - Las métricas son la suma de todos, las diga quien las diga; la memoria y el procesador, los de cada uno.
    - `server.threads`, las 100 conexiones y las peticiones lentas son de cada proceso. Con cuatro caben, por tanto, 400 conexiones.
- **5.8, cómo quedó:** se mata un proceso a mitad de una subida, de un trabajo y con el turno de las tareas: entra otro en su sitio, lo que tenía apartado se devuelve y la subida se puede repetir. El trabajo hay que pedirlo otra vez. Comprobado además con systemd y con Docker, matando uno y parando el servicio ([cómo se repite](../desarrollo/pruebas-en-linux.md)). El servicio de Windows se prueba sin registrarlo. Si muere quien los vigila, los demás se dan cuenta y paran (`tests/integration/system/test_supervisor.py`).
- **5.9, por qué y cómo quedó:** al medir la 5.7, cuatro procesos apenas mejoraban a uno, y guardar iba tres veces peor.
    - SQLite espera durmiendo cada vez más, y en Windows 15 ms como poco: con muchos a la vez, a alguno no le llegaba el turno en 10 segundos y acababa en un error. Ahora los hilos de cada proceso van en orden y solo compite el primero (`db/connection.Writer`). Sin turno en 10 segundos, 503 con `Retry-After`.
    - La unidad de red apuntaba un intento de inicio de sesión en cada petición, aunque trajera un token bueno, y cada uso de un token se escribía. Ahora solo es un intento lo que hay que probar, y el último uso se apunta una vez por minuto.
    - Ver una carpeta, usar la API o descargar escribe una fila en la auditoría, y cada confirmación espera al disco. Las filas que llegan a la vez se guardan juntas; nadie contesta antes de que la suya esté en el disco.

#### Varios procesos, medidos

50 clientes a la vez, operaciones por segundo y p95. En Windows, 24 procesadores y disco local; en Debian, una máquina virtual con 4 procesadores y un disco lento (unos 32 ms por confirmación). Las del principio son con un proceso: en Windows, antes de la 5.9; en Debian, sin guardar juntas las filas de la auditoría.

| Operación | Windows, antes | 1 proceso | 4 procesos | Debian, antes | 1 proceso | 2 procesos | 4 procesos |
|---|---|---|---|---|---|---|---|
| `PROPFIND` | 114 | 118 (0,5 s) | 364 (0,2 s) | — | 161 (0,4 s) | 326 (0,2 s) | 828 (0,1 s) |
| Página de una carpeta | 27 | 22 (3,0 s) | 62 (1,2 s) | 27 | 36 (1,7 s) | 56 (1,5 s) | 78 (1,1 s) |
| API | 102 | 117 (0,5 s) | 353 (0,2 s) | 27 | 62 (1,1 s) | 98 (0,8 s) | 74 (1,4 s) |
| Descargar | 108 | 191 (0,3 s) | 436 (0,2 s) | 27 | 83 (0,8 s) | 104 (0,7 s) | 89 (1,1 s) |
| Guardar | 99 | 111 (0,5 s) | 165 (0,5 s) | 22 | 41 (1,5 s) | 58 (1,6 s) | 56 (1,9 s) |

- **Con ocho procesos**, en Windows, `PROPFIND` llega a 495 y las carpetas a 90. Lo que escribe ya no mejora: en la base de datos escribe uno solo cada vez.
- **Memoria:** unos 120 MB por proceso con carga.
- **En un disco lento** ayuda más guardar las filas juntas que añadir procesos: se descarga el triple, y la API y guardar van al doble. Es la media de cuatro vueltas alternando las dos formas. Con cincuenta guardando a la vez y sin pausa, el último sigue esperando casi dos segundos: ahí manda el disco.
- **Con las cifras de Debian, cuidado:** de una vez a otra cambian hasta la mitad. Sirven para comparar dos cosas medidas seguidas.

**Una hora de trabajo**, en Windows, con cuatro procesos y 50 clientes: 20 bajan 50 MB a 1 MB/s, 10 suben, 18 navegan y 2 sincronizan, con tareas de mantenimiento cada minuto (`--scenarios office`). Unas 290.000 operaciones, ningún error y ningún tiempo agotado.

| Operación | p50 | p95 | p99 |
|---|---|---|---|
| `PROPFIND` | 21 ms | 72 ms | 227 ms |
| Descargar | 24 ms | 112 ms | 339 ms |
| API | 37 ms | 279 ms | 796 ms |
| Guardar | 53 ms | 171 ms | 391 ms |
| Página de una carpeta | 119 ms | 410 ms | 1,1 s |
| Subir 50 MB | 2,1 s | 3,5 s | 4,2 s |

Nada crece con el tiempo: entre los cuatro, unos 500 MB desde el minuto 19 hasta el final, 56 hilos, unos 1.240 archivos abiertos y ningún temporal.

**Riesgo:** un estado en memoria que se quede sin ver. Una prueba recorre el código y falla con cualquier estado de módulo que cambie y no esté en una lista revisada.

**Volver atrás:** poner el ajuste en uno.

### Fase 6. Otros motores de base de datos

Según el [ADR 0026](../arquitectura/decisiones/0026-otros-motores-de-base-de-datos.md). El índice de *Buscar* se queda en SQLite, en su propio archivo (2.3).

| | Tarea | Tamaño | Se acepta cuando |
|---|---|---|---|
| `[x]` | 6.1 Nada nuevo fuera de `db/` depende de SQLite. Vale **desde la fase 1** | S | Una prueba guarda la lista de lo que ya depende, y solo puede bajar |
| `[x]` | 6.2 **Prueba**: dos repositorios, uno sencillo (favoritos) y el más difícil (auditoría), en SQLAlchemy Core contra los cuatro motores | M | Se decide **cómo** se hace, con medidas: líneas, tiempo por consulta y qué hay que escribir distinto. Si Core no sirve, se repite con SQL propio por motor |
| `[x]` | 6.3 La conexión, propia de StorageWeb: `core` y `web` dejan de nombrar `sqlite3` (casi siempre, solo la anotación) | L | Ningún módulo fuera de `db/` importa `sqlite3` |
| `[x]` | 6.4 Pasar los repositorios a SQL que valga en todos, con una pieza por diferencia | L | Las mismas pruebas pasan antes y después con SQLite |
| `[x]` | 6.5 El esquema en los demás motores, con nuestras migraciones traducidas | L | Una base de la 0.12.0 se actualiza sin perder nada, y en cada motor sale el mismo esquema |
| `[x]` | 6.6 PostgreSQL: su forma de cada pieza, ajustes, TLS, conexiones, copias, página *Base de datos* y CI con un servidor de verdad. También los bloqueos de filas donde hoy se bloquea la base entera | L | Toda la batería pasa con PostgreSQL |
| `[x]` | 6.7 Pasar los datos de un motor a otro: comprobar, simular, copiar por lotes, verificar. El origen no se toca y el destino tiene que estar vacío | M | De ida y vuelta, los mismos datos |
| `[x]` | 6.8 MySQL y MariaDB | L | Lo mismo que 6.6 |

- **6.1, hecho** (`tests/unit/test_layers.py`): eran 17 archivos. Con la 6.3 no queda ninguno.
- **6.2, hecha: SQL propio con piezas** (aprobado). Las dos formas contestan lo mismo que hoy en SQLite, PostgreSQL 17, MariaDB 11.8 y MySQL 8.4: 80 consultas de la auditoría con 60.000 filas, y añadir, mover y borrar favoritos. Las dos sirven; cambia lo que cuestan.

  | | SQLAlchemy Core | SQL propio, con una pieza por diferencia |
  |---|---|---|
  | Líneas de las consultas de la auditoría (hoy, 471) | 313, escritas de nuevo | Las mismas, con unas 50 cambiadas |
  | Aparte, para todos los repositorios | 50 de piezas y las tablas | 80: piezas, filas y conexión |
  | Procesador de más por consulta en SQLite | 0,2 ms; 0,03 si se construye una sola vez | Nada |
  | En una página, con 16 a 33 consultas y 23 a 46 ms | Unos 6 ms más | Nada |
  | Quien usa SQLite instala | SQLAlchemy | Nada nuevo |
  | Quedan por pasar | 37 archivos, enteros | Los mismos, solo lo que cambia |

    - **Por qué:** el procesador es lo que limita a cada proceso, y las consultas ya están afinadas para SQLite. Se pasa archivo a archivo, sin escribir nada de nuevo. En contra: un error en el SQL de otro motor solo se ve al ejecutarlo, así que el CI tiene que pasar las pruebas en todos.
    - **Lo que cada motor escribe distinto:** el día y la hora en la zona de StorageWeb, comparar sin tildes ni mayúsculas, si una IP está en una red, leer un número dentro de un texto, insertar si no está, y qué índice usar.
    - **Lo que hay que cambiar para todos**, y vale también en SQLite: `UPDATE OR IGNORE` no existe en los demás; no se puede pedir una columna que no se agrupa, sumar una comparación ni dejar sin nombre una subconsulta.
    - **PostgreSQL elige mal algunas consultas cuando las deja preparadas:** las direcciones de una persona pasan de 0,8 a 9 ms. Se arregla no preparándolas. Buscar un texto en la auditoría sigue en 140 ms y necesita su índice.
    - **MySQL y MariaDB no indexan una ruta larga entera.** En la prueba, las de los favoritos se quedaron en 600 caracteres; de verdad hará falta una huella de la ruta.
    - **Sin probar todavía:** en PostgreSQL, un error deja inservible la transacción hasta deshacerla. Hay que mirar dónde se captura un error y se sigue, como en la auditoría.

- **6.3, hecho** (`db/types.py`): más de 120 archivos dejan de nombrar `sqlite3`, también los repositorios. Lo que solo sabe hacer SQLite (copiar una base que se está usando, abrirla para solo leer) está en `db/copies.py` y `db/readonly.py`.
    - Los errores son por ahora los de SQLite con otro nombre. La conexión de cada motor nuevo lanzará los suyos con esos nombres.

- **6.4, hecho** (`db/sql.py`, `tests/unit/test_layers.py`): los repositorios usan SQL común, y lo que cada motor escribe distinto está en una pieza con nombre. Hoy cada pieza tiene solo la forma de SQLite; las otras llegan en 6.6 y 6.8, cuando el CI las pueda probar.
    - **Comprobado en los cuatro motores:** las 674 consultas distintas que hacen las pruebas, ejecutadas en PostgreSQL 17, MariaDB 11.8 y MySQL 8.4 con cada pieza en la forma de ese motor. Las que buscan por una red de IP se probaron en la 6.2.
    - **Siguen siendo solo de SQLite**, y la prueba guarda la lista: el índice de *Buscar* y los cinco repositorios del archivo que comparten los procesos de un equipo.
    - ***Recientes* gana un `id`** (migración 011). El orden de lo usado en el mismo segundo dependía de `rowid`, que solo existe en SQLite.
    - **Al buscar personas y grupos** ya no cuentan las tildes, y `%` y `_` son letras como las demás.
    - **Los bloqueos de filas pasan a 6.6:** en SQLite no existen, así que hoy no se podrían probar.

- **6.5, hecho** (`db/schema.py`, `tests/unit/test_schema.py`): **sin Alembic** (aprobado). Cada migración se sigue escribiendo una vez, para SQLite, donde no cambia nada.
    - **Comprobado en PostgreSQL 17, MariaDB 11.8 y MySQL 8.4:** aplicadas las once migraciones, las tablas, las columnas y su orden, las claves ajenas y los índices son los mismos que en SQLite. También lo es lo que no se puede repetir (una ruta de 1.200 letras, un nombre de cuenta con otras mayúsculas), el orden de los textos y lo que cuentan los disparadores de la papelera.
    - **Una base de la 0.12.0,** con una fila en cada tabla, se actualiza y lo conserva todo.
    - **Las rutas largas en MySQL y MariaDB:** son únicas por su huella y se buscan por cómo empiezan.
    - **Para 6.6 y 6.8:** guardar en cada base por qué migración va, activar `citext` en PostgreSQL y permitir los disparadores en MySQL. Si eso último estorba, la papelera se puede contar desde el código y quitarlos.
    - Estas pruebas necesitan un servidor. Se hacen a mano en la máquina de Debian; en el CI, con 6.6 y 6.8.

**MySQL y MariaDB van los últimos** porque cuestan más: no tienen índices parciales, no indexan una ruta larga entera, comparan sin distinguir mayúsculas y un cambio de esquema a medias no se deshace.

- **6.6, hecha** (`databases.py`, `db/postgresql.py`, `db/transfer.py`): `database` admite `postgresql://…`, con la contraseña aparte ([cómo se usa](../instalacion/base-de-datos.md)).
    - **Toda la batería pasa con PostgreSQL 17** (4.241 pruebas; se saltan las que son de un archivo de SQLite). Sacó tres fallos que solo pasaban con un servidor: la CLI sin la carpeta de datos, el arranque con varios procesos y la espera sin motivo entre dos StorageWeb de la misma base.
    - **La conexión se usa como la de SQLite,** así que no ha cambiado ninguno de los sitios que abren una, y de los repositorios, solo quien pide un bloqueo.
    - **Los bloqueos no son de filas, sino con nombre** (`pg_advisory_xact_lock`). Lo que se protege casi nunca es una fila: es «que quede un administrador» o «quién tiene este archivo», que a veces aún no tiene fila. Solo espera quien pide el mismo.
    - **Las copias son siempre un archivo de SQLite,** y se restauran en cualquiera de los dos.
    - **Los certificados:** la biblioteca de PostgreSQL trae su propio OpenSSL y no encuentra las autoridades del sistema en Windows, en Docker ni con pip. Se le da el archivo (`tls.authorities_file`). Comprobado en Windows con una autoridad que el sistema conoce y con una que no.
    - **Buscar un texto en la auditoría** sigue sin índice: 140 ms con 60.000 filas.
    - **En el CI pasa toda la batería con PostgreSQL 16,** y las pruebas que hablan con el servidor, con la 18. La primera vez se paró al 23 %: el contenedor de las pruebas tiene 64 MB de memoria compartida, y con más de mil esquemas no llegan. Ahora tiene 1 GB.
- **6.7, hecha** (`core/database_copy.py`, `cli/database.py`): la orden `db-copy` ([cómo se usa](../instalacion/base-de-datos.md)).
    - **Comprobado de ida y vuelta,** de SQLite a PostgreSQL y otra vez a SQLite: las tablas salen iguales, comparadas fila a fila con una suma.
    - **El origen no se toca:** se lee de una copia hecha al empezar. El destino tiene que estar vacío, y se mira antes si la cuenta puede crear tablas.
    - **Tarda poco:** 60.000 filas (30 MB), 7 s de ida y 8 s de vuelta, con el servidor en otra máquina de la red.
- **6.8, hecha** (`db/mysql.py`, `db/server.py`): `database` admite también `mysql://…` y `mariadb://…` ([cómo se usa](../instalacion/base-de-datos.md)).
    - **Toda la batería, con MySQL 8.4 y con MariaDB 11.8.** En MariaDB pasa entera (4.262 pruebas). En MySQL pasaron 4.245 y fallaron 17, ninguna por leer o guardar mal: casi todas eran pruebas escritas solo para SQLite o PostgreSQL. Corregidas, pasan. Con MariaDB 10.11 y 12 y con MySQL 9, las que hablan con el servidor.
    - **MySQL 9 ya no tiene `SHA1`,** y así salió: la usaba el bloqueo de las migraciones. Ahora es `SHA2`, que está en todas.
    - **Una migración cortada sigue por donde iba.** Comprobado parándola a la mitad en un MySQL con su configuración de serie. Si el servidor no deja crear los disparadores, se para y dice qué ajuste cambiar.
    - **Las consultas van bien sin decirle qué índice usar.** Con 60.000 filas en la auditoría y 20.000 en la papelera, casi todas tardan entre 2 y 60 ms, contando la red. La más lenta, lo último que ha pasado en 50 carpetas: 86 ms en MySQL, 163 en MariaDB y 74 en SQLite.
    - **`db-copy` tarda más que con PostgreSQL:** 80.000 filas, 36 s a MySQL y 44 s a MariaDB, y 19 s de vuelta. Casi la mitad es crear las tablas.
    - **En el CI pasan enteras las baterías de MySQL 8.4 y MariaDB 10.11** (4.278 pruebas cada una), y las que hablan con el servidor en MySQL 9 y MariaDB 12.
    - **Hasta que pasaron salieron tres defectos, ninguno del motor,** ya corregidos:
        - Con varios procesos, una búsqueda se podía quedar «en marcha» para siempre: se marcaba como terminada antes de apuntar cuándo acabó.
        - Una conexión SFTP o SMB que se caía con tres operaciones en marcha contaba como tres fallos seguidos, y se dejaba 30 segundos sin preguntar a una ubicación sana (4.3).
        - Una descarga a medias, al cerrarse, podía soltar el sitio de otra petición del mismo hilo (3.3).
    - **La batería guardaba en memoria la aplicación de cada prueba.** Con miles, el recolector de Python se paraba unos 10 segundos y fallaba una prueba que mide lo que se tarda. Ahora se sueltan al acabar cada una.

**Antes de 6.6, hecho:** las descargas y los ZIP devuelven la conexión a la base de datos mientras se envían (`web/downloads.py`). La retenían hasta el final, y unas pocas lentas habrían agotado las disponibles.

**Volver atrás:** hasta 6.4, deshacer los commits. Desde 6.5, restaurar la copia que se hace antes de actualizar.

### Fase 7. Varios equipos

Sin diseñar. Necesita las fases 5 y 6 y un almacenamiento común para los archivos. No se empieza sin que alguien lo necesite.

## Riesgos

| Riesgo | Cómo se reduce |
|---|---|
| Arreglar una carrera y abrir otra | Cada arreglo lleva una prueba que hoy falla, con varios hilos a la vez, y desde la fase 5 con varios procesos |
| Pruebas de concurrencia que fallan a ratos | Se fuerza el cruce en un punto concreto, sin depender del tiempo |
| Un límite demasiado bajo rechaza trabajo legítimo | El valor sale de la prueba de carga, se puede cambiar y cada rechazo se cuenta en las métricas |
| Que algo funcione en SQLite y no en otro motor | El CI ejecuta la batería contra los motores de verdad |
| Que la manera elegida para varios motores no sirva | La tarea 6.2 lo descubre con dos repositorios, antes de tocar los demás |
| Que las cifras no se repitan en otro equipo | La prueba de carga queda en el repositorio y se pasa en Linux antes de cerrar la fase 3 |

## Cómo se comprueba

- **Cada tarea:** su prueba, la batería entera y las comprobaciones de `AGENTS.md`.
- **Cada fase:** la prueba de carga antes y después, en el mismo equipo y sin nada más en marcha, con los resultados en esta página, también los que empeoren.
- **Escenario mixto**, al cerrar las fases 3, 4 y 5: 20 descargas, 10 subidas, 18 personas navegando, dos extensiones de VS Code sincronizando y las tareas de mantenimiento en marcha (`tools/load.py --scenarios office --clients 50`).
- **Aguante**, al cerrar la fase 5: una hora de ese escenario (`--seconds 3600`) sin que crezcan la memoria, los hilos, los archivos abiertos ni los temporales.

### Dónde y qué se mide

`python tools/load.py` mide cada operación por separado con 10, 25, 50, 100, 250 y 500 clientes: operaciones por segundo, p50, p95 y p99, primer byte, errores, tiempos agotados, procesador, memoria y disco temporal. Las conclusiones no se basan en `/login`: se mira WebDAV, la API y la página de una carpeta.

Son tres cosas distintas, y se cuentan aparte: las **conexiones abiertas** (los clientes), las **operaciones en marcha** (como mucho, los hilos) y las **peticiones en espera**. Las dos últimas las da el servidor desde la 3.5.

| Dónde | Estado | Qué hace falta |
|---|---|---|
| Windows, disco local, sin HTTPS | Hecho: la batería, la carga con 1, 2, 4 y 8 procesos y una hora seguida | — |
| Linux: Debian 13 | Hecho: la batería, litmus y la carga con 1, 2 y 4 procesos | [Cómo se repite](../desarrollo/pruebas-en-linux.md) |
| Docker | Hecho, con tres procesos: arrancar, matar uno y parar. La carga no se ha medido aparte | Docker, dentro de esa máquina |
| HTTPS y proxy inverso (Caddy y nginx) | Hecho, con archivos de 100 MB y 20 descargas lentas | La misma máquina |
| Red real, con otro equipo de cliente | Pendiente | Dos equipos |
| NFS y SMB | Hecho: los archivos, y el aviso si está ahí la base de datos. Sin medir la carga | La misma máquina |
| S3 compatible (SeaweedFS) | Hecho: los archivos, colgado, caído y de vuelta. Sin medir la carga | Su binario, en la misma máquina |
| PostgreSQL, MySQL y MariaDB | Hecho: la batería con cada uno. Sin medir la carga | Un servidor de cada uno |

Para lo pendiente, la herramienta ya trabaja contra un servidor instalado, con lo que tenga delante y detrás:

```bash
LOAD_TOKEN=… python tools/load.py --url https://files.example.com --user ana --clients 10,50,100
```

### Lo comprobado

**La batería entera**, en el CI de `master`, el 31 de diciembre de 2026. Ninguna falla. Las que se saltan piden algo que ahí no hay: un servidor de base de datos en las de SQLite, o un archivo de SQLite en las demás.

| Dónde | Base de datos | Pasan |
|---|---|---|
| Windows | SQLite | 4.277 |
| Ubuntu | SQLite | 4.274 |
| Ubuntu | PostgreSQL 16 | 4.288 |
| Ubuntu | MySQL 8.4 | 4.291 |
| Ubuntu | MariaDB 10.11 | 4.291 |

Con PostgreSQL 18, MySQL 9 y MariaDB 12 pasan las que hablan con el servidor: 55, 44 y 44.

**Con programas de verdad:**

| Qué | Con qué | Resultado |
|---|---|---|
| Los bloqueos y la unidad de red | litmus, en Debian 13 | 104 de 104 |
| Guardar por la unidad de red | Word, Excel y PowerPoint de Microsoft 365, en Windows 10 | Los enlaces y los favoritos siguen, y la papelera queda vacía |
| Copiar por la unidad de red | El Explorador de Windows 10, ocho archivos y dos carpetas | Conserva las fechas y los atributos |
| HTTPS | nginx y Caddy, con archivos de 100 MB y 20 descargas lentas | Bien |
| Una ubicación S3 que se cuelga, se cae y vuelve | SeaweedFS | Bien |
| Los archivos y la base de datos en un disco de red | NFS y SMB | En NFS avisa; en SMB no arranca y dice por qué |
| Matar un proceso y parar el servicio | systemd y Docker, con tres procesos | Entra otro, y para en menos de 10 segundos |
| Actualizar desde la 0.12.0 | Dos instalaciones de prueba, en Windows | Aplica las migraciones 006 a 011, y el índice de *Buscar* pasa con sus 500 huellas iguales |
| Volver a la 0.12.0 | Una de ellas, con la copia hecha antes | Sin restaurarla no arranca y dice por qué; restaurada, funciona |

Las medidas de tiempo y memoria están en cada fase.

## Orden recomendado

1. La prueba de carga y sus primeras medidas (0.5 y 0.6).
2. Lo que separa a los usuarios y lo que puede perder archivos: 1.1, 1.2, 1.3, 1.4 y 1.9.
3. 3.2, que no depende de nada de lo anterior.
4. El resto de la fase 1: 1.5, 1.6 y 1.7; después 1.11, 1.10 y 1.8.
5. Fase 2.
6. Lo que queda de la fase 3 y la fase 4, salvo 3.8.
7. Volver a medir en Linux, y entonces 3.8.
8. Fase 5 y fase 6. La 6.2 puede adelantarse: no toca nada de lo demás.

## Cambios del plan

| Fecha | Qué | Por qué |
|---|---|---|
| 29-12-2026 | Primera versión | — |
| 29-12-2026 | Aprobado con cambios: ASGI queda abierto; varios motores es un requisito; `FULL` en la base principal; límites comunes a todas las ubicaciones; bloqueos de WebDAV de verdad; medidas nuevas de `PROPFIND` | Revisión del plan |
| 29-12-2026 | El índice de *Buscar* pasa de la fase 6 a la 2.3 | `NORMAL` solo en el índice exige que tenga su archivo |
| 29-12-2026 | Tarea nueva 1.11 | `FULL` no sirve de mucho si los archivos no se aseguran también |
| 29-12-2026 | Corregido lo de «997 funciones a `async`» | Más de la mitad solo pasan la conexión |
| 29-12-2026 | Tareas nuevas 1.12 (crítica, antes que la fase 5), 1.13 (alta) y 1.14 (baja) | Fallos encontrados al hacer la fase 4 |
| 29-12-2026 | Tarea nueva 4.8 | 62 y 65 segundos son demasiados para ver una carpeta |
| 29-12-2026 | 1.8, 1.10 y 2.6 vuelven a `[~]` | Están hechas, pero les faltan pruebas en Linux |
| 29-12-2026 | Las pruebas de Linux, en una máquina virtual con Debian 13, sin Docker Desktop | En el equipo de desarrollo no funciona |
| 29-12-2026 | En la 5.6, el límite de peticiones lentas (3.3) queda por proceso | Protege los hilos de cada proceso, y uno común dejaría de hacerlo |
| 30-12-2026 | Tarea nueva 5.9 | Con cuatro procesos, guardar iba peor que con uno: esperaban a la base de datos |
| 30-12-2026 | Corregidas las medidas de Debian de la fase 5 | Las primeras se tomaron con otro programa gastando procesador en la máquina, y sin alternar |
| 30-12-2026 | SQL propio con una pieza por diferencia, y no SQLAlchemy Core | Medido en la 6.2: el mismo resultado sin gastar más procesador ni escribir de nuevo los repositorios |
| 30-12-2026 | La 6.5, con nuestras migraciones y sin Alembic | Obliga a instalar SQLAlchemy también a quien usa SQLite, que era la condición para no adoptarlo |
| 30-12-2026 | En la 6.6, bloqueos con nombre en vez de bloqueos de filas | Lo que se protege casi nunca es una fila |
| 30-12-2026 | Los bloqueos de filas pasan de la 6.4 a la 6.6, y las columnas que no distinguen mayúsculas, a la 6.5 | Con SQLite no se pueden probar los primeros, y las segundas son del esquema |
| 31-12-2026 | Tarea nueva 1.15 (alta) | Fallo encontrado al probar la 1.10 con Word y Excel |
| 2-1-2027 | La 1.10 ya no pide dos equipos | El bloqueo es de la cuenta, no del equipo: con otra cuenta en el mismo PC se prueba lo mismo. Queda abrir por HTTPS |
