# Tareas de mantenimiento

StorageWeb hace solo una serie de tareas de limpieza y comprobación: cerrar las sesiones caducadas, purgar lo que
sobra, comprobar la papelera, hacer la copia automática, revisar las cuentas contra su directorio… Las ejecuta el
**programador**, un hilo del propio servicio, **aunque nadie esté usando la web**. Todo se ve y se ajusta en
*Sistema → Mantenimiento*.

![Sistema → Mantenimiento: las tareas programadas, cada cuánto, la última vez y lo que encontraron](../../img/admin/mantenimiento.webp)

## Las tareas

| Tarea | Qué hace | De serie | Solo si… | Lo que encuentra se ve en |
|---|---|---|---|---|
| Cerrar las sesiones caducadas | Quita las sesiones que pasaron de su duración: sin actividad (`session.lifetime_hours`) o desde que se iniciaron (`session.max_hours`) | cada hora | | *Personas → Sesiones y tokens* |
| Subidas a medias | Borra los trozos de las subidas grandes que nunca se terminaron | cada hora | | |
| Lista de contraseñas comunes | Vuelve a descargar la lista de contraseñas comunes de `security.password_list_urls` (sale a internet) | nunca | la comprobación de contraseñas comunes está activa y hay direcciones | *Seguridad → Contraseñas* |
| Revisar las cuentas | Deshabilita las cuentas borradas o deshabilitadas donde inician sesión, las vuelve a habilitar cuando vuelven y actualiza sus grupos y su rol | cada hora | hay un método de inicio de sesión con directorio activado (hoy, [Entra ID](../personas/entra-id.md#cuentas-al-dia-con-entra-id)) | *Personas → Usuarios* |
| Bloqueos de IP caducados | Quita los bloqueos de IP que ya caducaron | cada hora | | *Seguridad → Bloqueos* |
| Retención de la auditoría | Borra las entradas más antiguas que la retención | cada día | `maintenance.audit_retention_days` no es 0 | *Seguridad → Auditoría* |
| Copia automática | Hace una copia de seguridad y la envía fuera del servidor si está configurado (cuántas se guardan y dónde, en su página) | nunca | | [*Sistema → Copias de seguridad*](copias.md) |
| Vulnerabilidades | Comprueba las bibliotecas instaladas contra las vulnerabilidades conocidas (sale a internet) | cada día | | *Seguridad → Vulnerabilidades* |
| Medidas de la monitorización | Mide las carpetas compartidas y prueba las ubicaciones para las métricas | cada 10 minutos | `metrics.enabled` ([monitorización](monitorizacion.md)) | *Sistema → Almacenamiento externo* |
| Uso de las cuotas | Vuelve a medir cuánto usa cada carpeta con cuota (las que llevan más sin medirse primero, como mucho 5 minutos por vez), para recoger lo que otros cambien directamente en el almacenamiento; su intervalo es también cuándo una medida se considera vieja | cada hora | | *Acceso → Cuotas* |
| Miniaturas | Borra las miniaturas antiguas cuando su caché está llena | cada día | `preview.thumbnails` | *Sistema → Vista previa* |
| Espacio del almacenamiento | Anota cuánto espacio queda en los discos del servidor y en cada ubicación (se conecta a ellas), y guarda la historia de lo usado para el Resumen | cada día | | *Resumen → Espacio* |
| Enlaces para compartir | Purga los enlaces revocados y caducados, y su historial antiguo | cada día | | *Acceso → Enlaces para compartir* |
| Limpieza de la papelera | Elimina para siempre lo que pasa de los días o del tamaño de la papelera | cada hora | | *Sistema → Papelera* |
| Comprobar la papelera | Saca de la papelera lo que ya no está en el almacenamiento y recupera lo huérfano de `.sw-trash` | cada hora | | *Sistema → Papelera* |
| Medir la papelera | Termina de medir las carpetas grandes que se borraron | cada hora | | *Sistema → Papelera* |

Cada tarea cuenta **lo que encontró** con cifras (sesiones cerradas, enlaces purgados, elementos revisados, huérfanos
recuperados…), de las que sale un titular: *Todo en orden*, *4 cambios hechos, 1 problema*. Las cifras que tienen su
entrada en la auditoría (las cuentas desactivadas, los huérfanos recuperados…) llevan a la auditoría filtrada por esa
acción.

## Cómo funciona el programador

El programador es un hilo (`storageweb-scheduler`) que arranca con el servicio: con `storageweb serve` y con el
[servicio de Windows](../../instalacion/windows.md). No corre en los comandos de la CLI ni en los tests; con `serve --dev`, solo en el
proceso que atiende (no en el que vigila los cambios para reiniciar).

Da una **vuelta** poco después de arrancar (a los 15 segundos, para no frenar el arranque) y luego cada
`maintenance.scheduler_seconds` (de 10 a 300; de serie, 60). En cada vuelta vuelve a leer los ajustes, así que un
cambio en *Programación* vale desde la siguiente, sin reiniciar. Mira las tareas una a una, en su orden, y ejecuta
las que tocan:

```mermaid
flowchart TD
    A([Arranca el servicio]) --> B[Espera 15 s]
    B --> C[Vuelta: lee los ajustes]
    C --> D{¿Quedan tareas<br/>por mirar?}
    D -- no --> W["Espera maintenance.scheduler_seconds<br/>(10–300 s; de serie, 60)"]
    W --> C
    D -- sí --> E{¿Está activa?<br/>cada cuánto ≠ Nunca<br/>y tiene lo que necesita}
    E -- no --> D
    E -- sí --> F{¿Le toca?<br/>su hora fija o<br/>su intervalo desde la última vez}
    F -- no --> D
    F -- sí --> G{¿Ya está en marcha<br/>en este proceso?}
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
  papelera trabajan con un tiempo máximo por vuelta y siguen donde lo dejaron en la siguiente.
- **Nunca dos veces a la vez.** Una tarea que ya está en marcha (por ejemplo, porque alguien pulsó *Ejecutar ahora*)
  no se vuelve a lanzar: el programador la salta y la mira en la vuelta siguiente. Este bloqueo es del proceso: con
  un solo servicio por carpeta de datos, que es lo normal con SQLite, basta.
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

- **La zona horaria** es la de StorageWeb, en *Sistema → General* (`timezone`; de serie, `Europe/Madrid`) o, vacía,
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
    P->>BD: maintenance_state: cuándo terminó<br/>y lo último que encontró
    P->>BD: maintenance_runs: una fila del historial<br/>(se guardan las 200 últimas de cada tarea)
    P->>A: maintenance_scheduled (usuario system)<br/>o maintenance_failed
```

En la **auditoría** cada ejecución deja una entrada con sus cifras (`task=trash_check checked=120 missing=0 …`), que
la ventana de la entrada separa en campos:

| Acción | Cuándo | Usuario | Nivel |
|---|---|---|---|
| `maintenance_scheduled` | la ejecutó el programador | `system` | `info` si cambió algo o encontró algo que revisar; `debug` si todo estaba en orden (solo se guarda con `audit.min_level` en `debug`, para no llenar la auditoría) |
| `maintenance_run` | alguien pulsó *Ejecutar ahora* | quien la lanzó | `info` |
| `maintenance_failed` | falló, programada o a mano | `system` o quien la lanzó | `error` |

Además, cada tarea apunta en la auditoría lo que cambia (sesiones, cuentas desactivadas, `trash_cleaned`,
`links_purged`…), siempre como `system` cuando la lanza el programador. Ver la
[referencia de la auditoría](../../referencia/auditoria.md).

## Ejecutar ahora

En *Tareas programadas*, **Ejecutar ahora** hace una tarea una vez, sin esperar a que le toque, y **entera** (por
ejemplo, la comprobación de la papelera da la vuelta completa aunque la programada hiciera una parte hace poco). Con
las casillas se eligen varias para **Ejecutar las elegidas**, y **Ejecutar todas** lanza las activas; van una detrás
de otra en una sola tarea en segundo plano.

```mermaid
sequenceDiagram
    actor Admin
    participant Web as Navegador
    participant S as Servidor
    participant J as Tarea en segundo plano
    Admin->>Web: Ejecutar ahora
    Web->>S: POST /jobs {action: maintenance, task}
    alt ya está en marcha
        S-->>Web: 409: ya se está ejecutando
    else
        S->>J: la lanza en su propio hilo
        S-->>Web: el id de la tarea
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

*Sistema → Mantenimiento* tiene cinco pestañas.

### Tareas programadas

De cada tarea, qué hace, cada cuánto, la última vez, la próxima y **lo último que encontró**. El reloj de cada fila
abre su **historial**: las últimas ejecuciones, programadas o a mano, con quién, cuánto tardó y lo que encontró.

La lista se ve de cinco formas (la barra de encima; se recuerda): **Compacta** (una línea por tarea; la flecha
despliega la descripción y las cifras), **Por tema** (Sesiones y accesos, Archivos, Papelera, Copias y auditoría,
Supervisión; cada grupo con *Ejecutar el grupo*), **Agenda** (lo que viene, por la próxima ejecución, y lo último que
se hizo), **Paneles** (la lista y, al lado, la tarea elegida con su informe y su historial) y **Salud** (las últimas
12 ejecuciones de cada una en barras de color).

![El historial de una tarea](../../img/admin/mantenimiento-historial.webp)

### Programación

Cada cuánto se ejecuta cada tarea: de cada 5 minutos a cada semana, o **Nunca** (solo a mano). Se guarda en
`maintenance.schedule`, en minutos por tarea, y solo lo que no va como de serie; *Restablecer* devuelve una tarea a lo
de serie. Arriba, **El programador mira cada** cambia `maintenance.scheduler_seconds`; debajo dice en qué zona
horaria van las horas fijas, con un enlace para cambiarla en *Sistema → General*.

- Cada tarea se pone **Cada cierto tiempo** o **A una hora**: *Cada día*, *Unos días de la semana* (se marcan con
  las letras L M X J V S D) o *Unos días del mes* (`1, 15`), y la hora o varias (`03:00, 15:00`). En **Paneles**, con
  el selector de texto y los botones de frecuencia; en **Tabla** y **Por tema**, en la misma línea de cada tarea, con
  dos iconos (⟳ cada cierto tiempo, el reloj a una hora) y, al lado, el desplegable o los días y la hora. Cada cuánto
  lo dice entero: *Lunes, miércoles y viernes a las 03:00*, *Cada mes, el día 1 a las 04:30*. Las horas de *Ayer, hoy
  y mañana* van en la zona horaria de StorageWeb.

- Las tareas que solo tienen sentido con algo activado (las miniaturas, las métricas, la retención de la auditoría,
  la revisión de las cuentas) dicen *Apagada ahora: hay que activar algo en…* con un enlace a ese ajuste.

Se ve de tres formas: **Tabla** (un desplegable por tarea, lo de serie y la próxima), **Por tema** (las tareas
agrupadas) y **Paneles**: la lista de tareas y, al lado, la elegida con

- **Ayer, hoy y mañana:** una línea de 48 horas con *ahora* en medio; las ejecuciones de las últimas 24 horas, del
  color de cómo fueron (verde, ámbar o rojo; al pasar el ratón, cuándo y qué encontró), y las que tocan en las
  próximas 24, en azul;
- **Cada cuánto**, con botones (10 min, 1 h, 6 h, 1 día, 1 semana, *Nunca*) y *Otra…* para cualquier número de
  minutos, horas o días; el punto marca la de serie;
- **La última:** cuándo, cómo fue y lo que encontró, con el enlace a donde verlo, y las últimas 12 en barras de
  color.

![Programación: cada cuánto se ejecuta cada tarea](../../img/admin/mantenimiento-programacion.webp)

![Programación, vista Paneles: ayer, hoy y mañana de una tarea, cada cuánto y la última ejecución](../../img/admin/mantenimiento-paneles.webp)

### En segundo plano

Lo que corre ahora en el servicio:

- el **programador**: si está en marcha en este proceso, desde cuándo, la última vuelta (cuándo, cuánto tardó y qué
  tareas hizo) y la próxima;
- las **tareas en segundo plano** de todas las personas (eliminar, mover o copiar varios, restaurar o vaciar la
  papelera, *Ejecutar ahora*): las que van y las que acaban de terminar, con quién, cómo van y cuánto tardaron;
- los **hilos del servicio**: el reenvío de la auditoría al SIEM con su cola, las mediciones de cuotas, la
  comprobación de vulnerabilidades.

Si el programador no está en marcha (por ejemplo, la web corre en un servidor de otro tipo sin `storageweb serve`),
las tareas solo se hacen a mano.

![En segundo plano: el programador, las tareas y los hilos del servicio](../../img/admin/mantenimiento-segundo-plano.webp)

### Servicios

Parar un servicio entero durante un mantenimiento, para todos y desde cualquier dirección: WebDAV, la API o los enlaces públicos, 1 hora, 1 día, 1 semana o hasta abrirlo, con un motivo («Mantenimiento programado», «Cambio de discos»). La tabla enseña los tres, *En servicio* o *Cerrado* (con su motivo, quién y hasta cuándo) y *Abrir*. Quien llega recibe `503` [`service_closed`](../../referencia/codigos-de-error.md) con el motivo y la hora de vuelta (la extensión de VS Code lo dice y lo reintenta más tarde, sin avisos). La web, la API de administración (con ella se abre: `PUT`/`DELETE /api/v1/admin/services/{servicio}/closed`), `/metrics` y `/healthz` no se cierran nunca. Mientras esté cerrado, la pestaña lleva su punto naranja y lo dicen el *Resumen* y [*Seguridad → Bloqueos → Ahora*](../seguridad/intentos.md); *Abrir* lo abre al momento y, llegada su hora, se abre solo. Queda en la auditoría (`service_closed`, `service_opened`) y se guarda en la base de datos: vale igual tras reiniciar.

### Base de datos

Su tamaño y lo que hay, y compactarla (a mano: mientras dura, la base de datos no se puede usar). Limpiar la
auditoría antigua y exportarla a CSV están en *Seguridad → Auditoría*.

## Ajustes

| Ajuste | Qué es |
|---|---|
| `maintenance.schedule` | Cada cuánto va cada tarea, en minutos (`0` = *Nunca*); solo las que no van como de serie. Por ejemplo `{"trash_check": 360}` |
| `maintenance.scheduler_seconds` | Cada cuántos segundos mira el programador qué toca (10–300; de serie, 60) |
| `maintenance.schedule_at` | Las tareas que van a una hora: `"03:00"` (todos los días), `"1,3,5 03:00"` (esos días de la semana, 1 = lunes), `"m1,15 04:30"` (esos días del mes); una o varias horas (`"03:00,15:00"`). Por ejemplo `{"backup": "1,3,5 03:00"}` |
| `timezone` | La zona horaria de StorageWeb, en *Sistema → General* (de serie, `Europe/Madrid`); vacía, la del sistema (`TZ`). Con variable de entorno: `STORAGEWEB_TIMEZONE` |

Se cambian en *Programación* y, como el resto, se pueden fijar en `config.json` o con variables de entorno
(entonces salen bloqueados en la página). Los detalles, en la [referencia de la configuración](../../referencia/configuracion.md).
