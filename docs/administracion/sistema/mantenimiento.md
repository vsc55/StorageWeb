# Tareas de mantenimiento

StorageWeb hace solo una serie de tareas de limpieza y comprobación: cerrar las sesiones caducadas, borrar lo que
sobra, comprobar la papelera, hacer la copia automática, revisar las cuentas contra su directorio… Las ejecuta el
**programador**, un hilo del propio servicio, **aunque nadie esté usando la web**. Todo se ve y se ajusta en
*Sistema → Mantenimiento*.

![Sistema → Mantenimiento: las tareas programadas, cada cuánto, la última vez y lo que encontraron](../../img/admin/mantenimiento.webp)

## Las tareas

| Tarea | Qué hace | Predeterminado | Solo si… | Lo que encuentra se ve en |
|---|---|---|---|---|
| Cerrar las sesiones caducadas | Quita las sesiones que pasaron de su duración: sin actividad (`session.idle_hours`) o desde que se iniciaron (`session.max_hours`) | cada hora | | *Personas → Sesiones y tokens* |
| Tokens de API caducados | Apunta los tokens que han caducado, retira los que nadie [recogió](../personas/sesiones.md#para-una-persona) a tiempo y borra del histórico los que terminaron hace más de `security.api_token_keep_days` días | cada hora | | *Personas → Sesiones y tokens → Tokens* |
| Códigos de un solo uso caducados | Quita los códigos y los inicios de sesión a medias que ya no valen. Dejan de valer a su hora aunque la tarea no se haga | cada 15 minutos | | |
| Subidas a medias | Borra los trozos de las subidas grandes que nunca se terminaron | cada hora | | |
| Propiedades de archivos eliminados | Quita lo que los programas apuntaron por la [unidad de red](../../uso/unidad-de-red.md#para-programas) sobre archivos que ya no están, porque se borraron fuera de StorageWeb | cada día | | |
| Recientes antiguos | Quita de los *Recientes* de todos lo de hace más de `storage.recent_keep_days` días (los archivos no se tocan) | cada día | `storage.recent_keep_days` no es 0 | |
| Lista de contraseñas comunes | Vuelve a descargar la lista de contraseñas comunes de `security.password_common_urls` (sale a internet) | nunca | la comprobación de contraseñas comunes está activa y hay direcciones | *Seguridad → Contraseñas* |
| Revisar las cuentas | Desactiva las cuentas borradas o desactivadas donde inician sesión, las vuelve a activar cuando vuelven y actualiza sus grupos y su rol | cada hora | hay un método de inicio de sesión con directorio activado ([Entra ID](../personas/entra-id.md#cuentas-al-dia-con-entra-id) o [LDAP](../personas/ldap.md#importar-y-revisar)) | *Personas → Usuarios* |
| Cuentas bloqueadas | Vuelve a activar las cuentas [bloqueadas](../seguridad/intentos.md#bloquear-una-cuenta) cuya hora de vuelta ha llegado | cada 5 minutos | | *Seguridad → Bloqueos* |
| Bloqueos de IP caducados | Quita los bloqueos de IP que ya caducaron | cada hora | | *Seguridad → Bloqueos* |
| Retención de la auditoría | Borra las entradas más antiguas que la retención | cada día | `maintenance.audit_keep_days` no es 0 | *Seguridad → Auditoría* |
| Copia automática | Hace una copia de seguridad y la envía fuera del servidor si está configurado (cuántas se guardan y dónde, en su página) | nunca | | [*Sistema → Copias de seguridad*](copias.md) |
| Vulnerabilidades | Comprueba las bibliotecas instaladas contra las vulnerabilidades conocidas (sale a internet) | cada día | | *Seguridad → Vulnerabilidades* |
| Medidas de la monitorización | Mide las carpetas compartidas y prueba las ubicaciones para las métricas | cada 10 minutos | `metrics.enabled` ([monitorización](monitorizacion.md)) | *Sistema → Almacenamiento* |
| Uso de las cuotas | Vuelve a medir cuánto usa cada carpeta con cuota (las que llevan más sin medirse primero, como mucho 5 minutos por vez), para recoger lo que otros cambien directamente en el almacenamiento; su intervalo es también cuándo una medida se considera vieja | cada hora | | *Acceso → Cuotas* |
| Miniaturas | Borra las miniaturas antiguas cuando su caché está llena | cada día | `preview.thumbnails` | [*Sistema → Vista previa*](vista-previa.md#miniaturas) |
| Espacio del almacenamiento | Anota cuánto espacio queda en los discos del servidor y en cada ubicación (se conecta a ellas), qué ocupa cada carpeta del disco del servidor y el historial de lo usado, para el Resumen | cada día | | *Resumen → Espacio* |
| Enlaces para compartir | Borra los enlaces revocados y caducados, y su historial antiguo | cada día | | *Acceso → Enlaces para compartir* |
| Limpieza de la papelera | Elimina para siempre lo que pasa de los días o del tamaño de la papelera | cada hora | | *Sistema → Papelera* |
| Comprobar la papelera | Saca de la papelera lo que ya no está en el almacenamiento y recupera lo huérfano de `.sw-trash` | cada hora | | *Sistema → Papelera* |
| Medir la papelera | Termina de medir las carpetas grandes que se borraron | cada hora | | *Sistema → Papelera* |
| Notificaciones | Avisa de lo nuevo en el Resumen, lo recuerda si sigue pendiente, avisa de los enlaces a punto de caducar y borra el historial antiguo de envíos | cada 5 minutos | hay algún canal encendido | [*Sistema → Notificaciones*](notificaciones.md) |
| Índice de búsqueda | Pone al día el [índice](buscador.md#motor): lista las carpetas por partes y lee el texto de lo nuevo o cambiado | cada 15 minutos | el buscador usa el índice | [*Sistema → Buscador*](buscador.md) |
| Verificar la integridad | Busca lo que cambió fuera de StorageWeb y vuelve a leer los archivos, por partes, para compararlos con su huella | cada día | la verificación está encendida | [*Seguridad → Integridad*](../seguridad/integridad.md) |
| Comprobar la base de datos | Lee el archivo entero de la base de datos en busca de daños (`PRAGMA integrity_check`); no cambia nada | nunca | | *Sistema → Mantenimiento → Base de datos* |
| Compactar la base de datos | Reescribe el archivo de la base de datos sin su espacio libre; mientras dura, la web espera | nunca | | *Sistema → Mantenimiento → Base de datos* |

Cada tarea cuenta **lo que encontró** con cifras (sesiones cerradas, enlaces eliminados, elementos revisados, huérfanos
recuperados…), de las que sale un titular: *Todo en orden*, *4 cambios hechos, 1 problema*. Las cifras que tienen su
entrada en la auditoría (las cuentas desactivadas, los huérfanos recuperados…) llevan a la auditoría filtrada por esa
acción.

## Cómo funciona el programador

El programador es un hilo (`storageweb-scheduler`) que arranca con el servicio: con `storageweb serve` y con el
[servicio de Windows](../../instalacion/windows.md). No corre en los comandos de la CLI ni en los tests; con `serve --dev`, solo en el
proceso que atiende (no en el que vigila los cambios para reiniciar).

Da una **vuelta** poco después de arrancar (a los 15 segundos, para no frenar el arranque) y luego cada
`maintenance.scheduler_seconds` (de 10 a 300; predeterminado: 60). En cada vuelta vuelve a leer los ajustes, así que un
cambio en *Programación* vale desde la siguiente, sin reiniciar. Mira las tareas una a una, en su orden, y ejecuta
las que tocan:

```mermaid
flowchart TD
    A([Arranca el servicio]) --> B[Espera 15 s]
    B --> C[Vuelta: lee los ajustes]
    C --> D{¿Quedan tareas<br/>por mirar?}
    D -- no --> W["Espera maintenance.scheduler_seconds<br/>(10–300 s; predeterminado: 60)"]
    W --> C
    D -- sí --> E{¿Está activa?<br/>cada cuánto ≠ Nunca<br/>y tiene lo que necesita}
    E -- no --> D
    E -- sí --> F{¿Le toca?<br/>su hora fija o<br/>su intervalo desde la última vez}
    F -- no --> D
    F -- sí --> G{¿Ya está en marcha?}
    G -- sí --> D
    G -- no --> H[La ejecuta]
    H --> D
```

- **Cuándo toca.** Sin hora fija, una tarea toca cuando, desde la última vez que **terminó**, ha pasado su intervalo
  (con medio minuto de margen, para que una tarea de cada hora no se vaya a la vuelta siguiente por unos segundos).
  La última vez cuenta también si se ejecutó a mano con *Ejecutar ahora*: después, la siguiente programada va un
  intervalo más tarde. [A una hora](#a-una-hora), toca a esa hora.
- **Retraso máximo.** Como solo mira en cada vuelta, una tarea puede empezar hasta `maintenance.scheduler_seconds`
  más tarde de lo que le toca.
- **Una detrás de otra.** Las tareas de una vuelta van seguidas, nunca a la vez. Una tarea larga (una copia grande,
  la comprobación de muchas papeleras) retrasa la vuelta siguiente, nunca se queda a medias por eso. Las de la
  papelera trabajan con un tiempo máximo por ejecución y siguen donde lo dejaron en la siguiente.
- **Nunca dos veces a la vez.** Una tarea que ya está en marcha (por ejemplo, porque alguien pulsó *Ejecutar ahora*)
  no se vuelve a lanzar: el programador la salta y la mira en la vuelta siguiente. Vale para todos los
  [procesos](../../instalacion/configuracion.md#varios-procesos) de este StorageWeb, y las tareas programadas las hace uno
  de ellos: si se cae, sigue otro.
- **Un fallo no para nada.** Si una tarea falla, queda registrado (con el error), cuenta como hecha y se reintenta
  en su siguiente intervalo; las demás siguen. Si falla la vuelta entera (por ejemplo, la base de datos no
  responde), el programador sigue con la siguiente.

### A una hora

Cada tarea va de una de dos formas:

- **Cada cierto tiempo:** cada 5 minutos, cada 5 horas, cada día… contado desde la última vez que terminó
  (`maintenance.schedule`, en minutos).
- **A una hora** (`maintenance.schedule_at`):
  - **todos los días** a una o varias horas (a las 03:00; a las 03:00 y a las 15:00);
  - **unos días de la semana** a esa hora (lunes, miércoles y viernes a las 03:00);
  - **unos días del mes** (el 1 y el 15 a las 04:30). Si el mes no llega a ese día, va el último (el 31, en
    febrero, el 28).

A una hora:

- **La zona horaria** es la de StorageWeb, en *Sistema → General* (`timezone`; predeterminado: `Europe/Madrid`) o, vacía,
  la del sistema (en Docker o con systemd, la variable `TZ`). Va por el reloj de esa zona: con el cambio de hora, las
  03:00 siguen siendo las 03:00.
- **Si el servicio estaba parado a esa hora**, la hace en cuanto arranca (una vez, aunque se hubiera saltado
  varias). Si nunca se había hecho, espera a su primera hora.
- *Ejecutar ahora* no la mueve: la siguiente sigue siendo a su hora.

```mermaid
flowchart TD
    A[Vuelta del programador] --> B{¿Va a una hora?}
    B -- no: cada cierto tiempo --> C{¿Ha pasado su intervalo<br/>desde que terminó la última?}
    C -- sí --> R[La ejecuta]
    C -- no --> N[Todavía no]
    B -- sí --> D[La última de sus horas que ya pasó<br/>sus días, en la zona horaria de StorageWeb]
    D --> E{¿Se hizo después<br/>de esa hora?}
    E -- sí --> N
    E -- no --> F{¿Se había hecho<br/>alguna vez?}
    F -- sí --> R
    F -- no --> G{¿Esa hora fue hace<br/>menos de una hora?}
    G -- sí --> R
    G -- no --> N
```

### Lo que deja cada ejecución

```mermaid
sequenceDiagram
    participant P as Programador
    participant T as Tarea
    participant BD as Base de datos
    participant A as Auditoría
    P->>T: la ejecuta (Run)
    T->>T: hace su trabajo y cuenta lo que encontró<br/>(cifras y notas)
    T-->>P: termina (o falla con su error)
    P->>BD: state:maintenance: cuándo terminó<br/>y lo último que encontró
    P->>BD: maintenance_runs: una fila del historial<br/>(las últimas de cada tarea: maintenance.max_history_runs, 200 de forma predeterminada)
    P->>A: maintenance_scheduled (usuario system)<br/>o maintenance_failed
```

En la **auditoría** cada ejecución deja una entrada con sus cifras (`task=trash_check checked=120 missing=0 …`), que
la ventana de la entrada separa en campos:

| Acción | Cuándo | Usuario | Nivel |
|---|---|---|---|
| `maintenance_scheduled` | la ejecutó el programador | `system` | `info` si cambió algo o encontró algo que revisar; `debug` si todo estaba en orden (solo se guarda con `audit.min_level` en `debug`, para no llenar la auditoría) |
| `maintenance_ran` | alguien pulsó *Ejecutar ahora* | quien la lanzó | `info` |
| `maintenance_failed` | falló, programada o a mano | `system` o quien la lanzó | `error` |

Además, cada tarea apunta en la auditoría lo que cambia (sesiones, cuentas desactivadas, `trash_cleaned`,
`link_cleaned`…), siempre como `system` cuando la lanza el programador. Ver la
[referencia de la auditoría](../../referencia/auditoria.md).

## Ejecutar ahora

En *Tareas programadas*, **Ejecutar ahora** hace una tarea una vez, sin esperar a que le toque, y **entera** (por
ejemplo, la comprobación de la papelera da la vuelta completa aunque la programada hiciera una parte hace poco). Con
las casillas se eligen varias para **Ejecutar las elegidas**, y **Ejecutar todas** lanza las activas; van una detrás
de otra en un solo trabajo en segundo plano.

```mermaid
sequenceDiagram
    actor Admin
    participant Web as Navegador
    participant S as Servidor
    participant J as Trabajo en segundo plano
    Admin->>Web: Ejecutar ahora
    Web->>S: POST /jobs {action: maintenance, task}
    alt ya está en marcha
        S-->>Web: 409: ya se está ejecutando
    else
        S->>J: la lanza, o espera su turno<br/>(server.jobs_at_once)
        S-->>Web: el id del trabajo
        loop cada poco
            Web->>S: ¿cómo va?
            S-->>Web: porcentaje, lo que hace ahora
        end
        J->>J: run_task (como la programada, pero entera)
        J-->>S: lo que encontró
        S-->>Web: el informe
        Web->>Admin: titular, cifras y la fila al día
    end
```

Se abre una ventana, como la de eliminar o mover archivos, con el porcentaje, la barra y lo que está haciendo.
*Seguir en segundo plano* la deja como una línea abajo a la izquierda, que se ve en cualquier página y la vuelve a
abrir; **Cancelar** para antes de la siguiente tarea (y a mitad, en las de la papelera). Al terminar, la ventana dice
lo que encontró y en la tabla solo cambian sus filas.

![Ejecutar ahora: la ventana de la tarea, con lo que encontró](../../img/admin/mantenimiento-tarea.webp)

## La página

*Sistema → Mantenimiento* tiene siete pestañas y, encima de todas, una **banda** con cómo está todo: si el
programador está en marcha, cuántas tareas están activas, la última vuelta, las que hay que revisar, los servicios
cerrados y lo que ocupa la base de datos (en naranja si el programador no está en marcha en este proceso, hay algo que
revisar o un servicio cerrado), con **Ejecutar todas** a la derecha.

### Ahora

Lo que ha hecho el mantenimiento en un periodo (24 horas, 7 días, 30 días o todo lo que se guarda), solo datos. Arriba,
**Actualizar**, la vista (**Resumen** o **Cuadrícula**: se recuerda, como el periodo) y cuatro cifras: las
**ejecuciones** (cuántas a mano y el tiempo de trabajo), las que hicieron **cambios** (y cuántas cosas arreglaron o
pusieron al día), las que dejaron **advertencias** (de qué tareas) y las **fallidas** (o cuándo fue la última).

- **Resumen:** las ejecuciones por hora o por día, apiladas según cómo fueron (en orden, con cambios, con advertencias,
  fallidas); lo que más tiempo lleva; y **Lo que ha pasado**, la cronología de lo que cambió algo, avisó, falló o se
  lanzó a mano (las de rutina no salen).
- **Cuadrícula:** cada tarea en cada hora o día, del color del peor resultado (al pasar el ratón, cuántas veces y
  cómo fueron; un clic abre su historial); al lado, **Para revisar** (las tareas con advertencias o fallos y lo que dijeron)
  y **Lo que hizo** (lo arreglado, sumado: archivos puestos al día, sesiones cerradas, grupos actualizados…).

Cuenta todas las ejecuciones, también las de rutina que no dejan nada en el historial: al terminar cada una se suma a
un resumen por tarea y hora que se guarda 90 días (`maintenance.summary_keep_days`); el historial de cada tarea, en cambio,
guarda sus últimas 200 ejecuciones enteras (`maintenance.max_history_runs`). Los dos se cambian en *Cuánto se guarda*.

![Ahora, vista Resumen: las cifras, las ejecuciones por día y lo que ha pasado](../../img/admin/mantenimiento-ahora.webp)

![Ahora, vista Cuadrícula: cada tarea en cada día, lo que quedó para revisar y lo que hizo](../../img/admin/mantenimiento-ahora-cuadricula.webp)

### Tareas programadas

De cada tarea, qué hace, cada cuánto, la última vez, la próxima y **lo último que encontró**. El reloj de cada fila
abre su **historial**: las últimas ejecuciones, programadas o a mano, con quién, cuánto tardó y lo que encontró.

La lista se ve de cinco formas (la barra de encima; se recuerda): **Compacta** (una línea por tarea; la flecha
despliega la descripción y las cifras), **Por tema** (Sesiones y accesos, Archivos, Papelera, Copias y auditoría,
Monitorización; cada grupo con *Ejecutar el grupo*), **Agenda** (lo que viene, por la próxima ejecución, y lo último que
se hizo), **Paneles** (la lista y, al lado, la tarea elegida con su informe y su historial) y **Salud** (las últimas
12 ejecuciones de cada una en barras de color).

![El historial de una tarea](../../img/admin/mantenimiento-historial.webp)

### Programación

Cada cuánto se ejecuta cada tarea: de cada 5 minutos a cada semana, o **Nunca** (solo a mano). Se guarda en
`maintenance.schedule`, en minutos por tarea, y solo lo que no va como la predeterminada; *Restablecer* devuelve una tarea a lo
predeterminado. Arriba, **El programador mira cada** cambia `maintenance.scheduler_seconds`; debajo dice en qué zona
horaria van las horas fijas, con un enlace para cambiarla en *Sistema → General*.

- Cada tarea se pone **Cada cierto tiempo** o **A una hora**: *Cada día*, *Unos días de la semana* (se marcan con
  las letras L M X J V S D) o *Unos días del mes* (`1, 15`), y la hora o varias (`03:00, 15:00`). En **Paneles**, con
  el selector de texto y los botones de frecuencia; en **Tabla** y **Por tema**, en la misma línea de cada tarea, con
  dos iconos (⟳ cada cierto tiempo, el reloj a una hora) y, al lado, el desplegable o los días y la hora. Cada cuánto
  lo dice entero: *Lunes, miércoles y viernes a las 03:00*, *Cada mes, el día 1 a las 04:30*. Las horas de *Ayer, hoy
  y mañana* van en la zona horaria de StorageWeb.

- Las tareas que solo tienen sentido con algo encendido (las miniaturas, las métricas, la retención de la auditoría,
  la revisión de las cuentas) dicen *Apagada ahora: hay que encender algo en…* con un enlace a ese ajuste.

Se ve de tres formas: **Tabla** (un desplegable por tarea, lo predeterminado y la próxima), **Por tema** (las tareas
agrupadas) y **Paneles**: la lista de tareas y, al lado, la elegida con

- **Ayer, hoy y mañana:** una línea de 48 horas con *ahora* en medio; las ejecuciones de las últimas 24 horas, del
  color de cómo fueron (verde, ámbar o rojo; al pasar el ratón, cuándo y qué encontró), y las que tocan en las
  próximas 24, en azul;
- **Cada cuánto**, con botones (10 min, 1 h, 6 h, 1 día, 1 semana, *Nunca*) y *Otra…* para cualquier número de
  minutos, horas o días; el punto marca la predeterminada;
- **La última:** cuándo, cómo fue y lo que encontró, con el enlace a donde verlo, y las últimas 12 en barras de
  color.

![Programación: cada cuánto se ejecuta cada tarea](../../img/admin/mantenimiento-programacion.webp)

![Programación, vista Paneles: ayer, hoy y mañana de una tarea, cada cuánto y la última ejecución](../../img/admin/mantenimiento-paneles.webp)

### En segundo plano

El pulso del servicio, de lo que corre ahora en él:

- cuatro cifras: el **programador** (en marcha o no, desde cuándo y cada cuánto mira), su **última vuelta** (cuándo,
  qué tareas hizo y cuánto tardó), los **trabajos en segundo plano** que van y los que acaban de terminar, y los
  **hilos del servicio**;
- **Vueltas del programador**: una raya por minuto de la última hora, alta si hizo alguna tarea (al pasar el ratón,
  cuáles), baja si miró y no tocaba nada, y vacía si no hubo vuelta. Se guarda en memoria: tras reiniciar empieza de
  cero;
- **En uso ahora**: cuántas conexiones, peticiones, descargas, trabajos y búsquedas hay, de cuántas puede haber, y lo
  que espera. Arriba, cuántas peticiones se han quedado sin sitio desde que arrancó y lo que espera de media un cambio
  a la base de datos. Lo mismo sale en las [métricas](monitorizacion.md);
- los **trabajos en segundo plano** de todas las personas (eliminar, mover o copiar varios, restaurar o vaciar la
  papelera, *Ejecutar ahora*), con quién, su barra de avance, cómo van y cuándo empezaron. El servidor hace unos
  cuantos a la vez ([`server.jobs_at_once`](../../referencia/configuracion.md)); los demás salen *Esperando su turno*;
- los **hilos del servicio**: el programador, el envío de las notificaciones, el reenvío de la auditoría al SIEM con
  su cola, las mediciones de cuotas, la comprobación de vulnerabilidades y, si hay descargas en marcha, el que
  comprueba que pueden seguir.

Si el programador no está en marcha (por ejemplo, la web corre en un servidor de otro tipo sin `storageweb serve`),
las tareas solo se hacen a mano.

![En segundo plano: el programador, los trabajos y los hilos del servicio](../../img/admin/mantenimiento-segundo-plano.webp)

### Servicios

Parar un servicio entero durante un mantenimiento, para todos y desde cualquier dirección: WebDAV, la API o los
enlaces para compartir. Cada uno tiene su **interruptor**: apagarlo abre una ventana con cuánto tiempo (1 hora, 1 día, 1
semana o hasta abrirlo) y el motivo, que lee quien llega («Mantenimiento programado», «Cambio de discos»). Cerrado,
una franja dice desde cuándo y quién, cuándo vuelve y el motivo, con **Alargar 1 h** (una hora más sobre lo que le
quedaba, con el mismo motivo) y **Abrir ahora**; volver a encender el interruptor también lo abre. Nada de esto
recarga la página.

Al lado, **Lo que ve quien llega** a cada uno cerrado: la página de los enlaces para compartir y la respuesta que reciben la
unidad de red o VS Code (texto) y un programa con un token (JSON), con el texto de ahora o, si está abierto, el de un
cierre de una hora sin motivo. Quien llega recibe `503`
[`service_closed`](../../referencia/codigos-de-error.md) con el motivo y la hora de vuelta (la extensión de VS Code lo
dice y lo reintenta más tarde, sin avisos). Debajo, los **cierres anteriores** sacados de la auditoría: cuál, cuándo,
cuánto duró, el motivo, quién y cómo acabó (sigue cerrado, lo abrió alguien o se abrió solo); alargar uno sigue
siendo el mismo cierre.

La web, la API de administración (con ella se abre: `PUT`/`DELETE /api/v1/admin/services/{servicio}/closed`),
`/metrics` y `/healthz` no se cierran nunca. Mientras esté cerrado, la pestaña lleva su punto naranja y lo dicen la
banda, el *Resumen* y [*Seguridad → Bloqueos → Ahora*](../seguridad/intentos.md); llegada su hora, se abre solo. Queda
en la auditoría (`service_closed`, `service_opened`) y se guarda en la base de datos: vale igual tras reiniciar.

![Servicios: el interruptor de cada uno, lo que ve quien llega y los cierres anteriores](../../img/admin/mantenimiento-servicios.webp)

### Base de datos

La ficha de la base de datos:

- cuatro cifras: lo que **ocupa** (el archivo y su registro WAL), lo que **se puede recuperar** al compactar (las
  páginas libres y si compensa: a partir del 20 %), la última comprobación de **integridad** y el **esquema** (con
  el modo del diario y la versión de SQLite);
- **Lo que guarda** cada parte (la auditoría, el índice del buscador, las ejecuciones de tareas, la integridad, la
  papelera, los enlaces, las notificaciones, las cuentas), con un enlace a su página. La barra va por lo que ocupa
  cada parte si el SQLite del servidor trae `dbstat` (el de muchas distribuciones de Linux); si no (el de Python para
  Windows), por filas;
- **Cómo ha crecido**: lo que ocupaba cada día de los últimos 30 y cuánto crece al día de media. Lo anota una vez al
  día la tarea *Espacio del almacenamiento*; la gráfica sale a partir del segundo día;
- **Compactar** (reescribe el archivo sin el espacio libre; mientras dura, la web espera unos segundos; sin recargar,
  auditoría `db_vacuumed`) y **Comprobar la base de datos**: la tarea *Comprobar la base de datos* (`PRAGMA integrity_check`,
  lee el archivo entero), con la misma ventana de progreso que *Ejecutar ahora*; de forma predeterminada no se ejecuta sola, pero se
  puede programar en *Programación*. Lo que encuentra sale en la ficha y en el historial de la tarea. *Compactar* es
  igual: la tarea *Compactar la base de datos*, que pregunta antes y abre la misma ventana.

Con la base de datos en [un servidor](../../instalacion/base-de-datos.md), compactar y comprobar son cosa del servidor: los
dos botones, sus dos tareas, lo que se puede recuperar y la integridad son solo los del índice de *Buscar*, que sigue en un archivo. Lo
que ocupa cada parte se ve siempre.

![Base de datos: lo que ocupa, lo que guarda cada parte, cómo ha crecido y compactar](../../img/admin/mantenimiento-base-de-datos.webp)

Eliminar las entradas antiguas de la auditoría y exportarla a CSV están en *Seguridad → Auditoría*.

### Cuánto se guarda

En un solo sitio, todo lo que se borra solo, por temas (cada página de tema lo dice con un
enlace aquí): la auditoría (`maintenance.audit_keep_days`, con sus atajos y cuántas entradas se borrarían), los
enlaces revocados o caducados y su historial (`links.keep_days`, `links.history_keep_days`), los tokens de API revocados o
caducados (`security.api_token_keep_days`, 365 días de forma predeterminada), los envíos de las
notificaciones (`notifications.history_keep_days`), lo contado y los casos aceptados de Integridad
(`integrity.activity_keep_days`, `integrity.closed_keep_days`; solo con *Verificar la integridad* encendida), las búsquedas recordadas, las mudanzas y lo desaparecido del
buscador (`finder.max_history`, `finder.moves_keep_days`, `finder.gone_keep_hours`, en horas), las
subidas a medias (`uploads.keep_unused_hours`, en horas: lo que llevaban está en el disco), lo de *Recientes* de cada
persona (`storage.recent_keep_days`, 365 días de forma predeterminada), las lecturas de las métricas para Prometheus
(`metrics.reads_keep_days`, 30 días de forma predeterminada), las miniaturas sin usar
(`preview.thumbnail_keep_unused_days`), el historial de comprobaciones de vulnerabilidades (`vulnerabilities.history_keep_days`) y
lo que apuntan las tareas (`maintenance.max_history_runs`, `summary_keep_days`, `db_size_keep_days`, `space_history_keep_days`,
`location_max_sizes`). Tiene su propio *Guardar*.

Se ve de dos formas (arriba a la derecha; se recuerda): **Tabla** (cada límite con sus atajos 30 · 90 · 365 ·
*Siempre*, lo que hay, lo más antiguo y lo que se borraría esta noche —los de horas, en la limpieza siguiente, cada
hora—) y **Lista y ficha**, con las piezas de los paneles de *Usuarios*: los temas a la izquierda con sus valores y,
a la derecha, la ficha del elegido, con qué guarda y un enlace a su página. De cada límite, lo que hay ahora, lo más
antiguo y lo que ocupa (solo si el SQLite trae `dbstat`, como en *Base de datos*), su campo, un aviso (lo que se
borraría con el valor escrito; con *Siempre*, lo que se borraría con 365 días) y **Cómo ha crecido**: lo que hay,
acumulado por su fecha, al final de cada uno de los últimos 12 meses (se pide al abrir la ficha).

![Cuánto se guarda: lo que se borra solo, tema a tema](../../img/admin/mantenimiento-cuanto-se-guarda.webp)

## Ajustes

| Ajuste | Qué es |
|---|---|
| `maintenance.schedule` | Cada cuánto va cada tarea, en minutos (`0` = *Nunca*); solo las que no van como las predeterminadas. Por ejemplo `{"trash_check": 360}` |
| `maintenance.max_history_runs` | Cuántas ejecuciones enteras se guardan de cada tarea, para su historial (el reloj de cada una); `0` = todas. En *Cuánto se guarda* |
| `maintenance.summary_keep_days` | Cuántos días se guarda el resumen por tarea y hora de *Ahora*; `0` = siempre. En *Cuánto se guarda* |
| `maintenance.db_size_keep_days` | Cuántos días de tamaño de la base de datos se guardan (*Base de datos → Cómo ha crecido*); `0` = siempre |
| `maintenance.space_history_keep_days` | Cuántos días de espacio de discos y ubicaciones se guardan (el *Resumen* y *Almacenamiento*); `0` = siempre |
| `maintenance.location_max_sizes` | Cuántas medidas de carpetas guarda el explorador de cada ubicación |
| `maintenance.scheduler_seconds` | Cada cuántos segundos mira el programador qué toca (10–300) |
| `maintenance.schedule_at` | Las tareas que van a una hora: `"03:00"` (todos los días), `"1,3,5 03:00"` (esos días de la semana, 1 = lunes), `"m1,15 04:30"` (esos días del mes); una o varias horas (`"03:00,15:00"`). Por ejemplo `{"backup": "1,3,5 03:00"}` |
| `timezone` | La zona horaria de StorageWeb, en *Sistema → General*; vacía, la del sistema (`TZ`). Con variable de entorno: `STORAGEWEB_TIMEZONE` |

Se cambian en *Programación* y, como el resto, se pueden fijar en `config.json` o con variables de entorno
(entonces salen bloqueados en la página). Los valores predeterminados y los detalles, en la [referencia de la configuración](../../referencia/configuracion.md).
