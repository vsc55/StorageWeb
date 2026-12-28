# Auditoría y SIEM

*Seguridad → Auditoría* reúne el registro de lo que pasa (quién hizo qué, cuándo y desde dónde) y sus ajustes: cuánto
tiempo se guarda, desde qué nivel, qué ve cada persona de lo suyo y el envío a un SIEM. Arriba, una banda dice cuántos
días se guarda, cuántas entradas hay y desde cuándo, cuántos avisos o más hubo en 24 horas y si el SIEM las recibe (en
naranja si los envíos fallan), con **Eliminar las antiguas ahora**: borra ya lo que pasa de la retención, sin esperar a la tarea de
cada noche (sin recargar la página). Debajo, cuatro pestañas. La página **se pone al día sola** con lo que se va
guardando (cada `storage.live_seconds`): cambian solo las cifras, el gráfico y las listas que tienen algo nuevo, y en el
registro entran las filas nuevas arriba, iluminadas un momento. Lo que estés escribiendo, desplegando o leyendo se queda
como está. Si miras otra página del registro, u otro orden, sus filas no se mueven: avisa con *Actualizar*.

Qué acciones hay, con su nivel y lo que lleva cada una en el detalle: [Registro de auditoría](../../referencia/auditoria.md).

## Registro

![Seguridad → Auditoría, pestaña Registro: los filtros en dos líneas y cada suceso en una frase](../../img/admin/auditoria.webp)

- **Filtros, a la vista en dos líneas**, sin botón *Filtrar*: cada uno se aplica al elegirlo y la página no se mueve
  (solo cambia el registro).
    - **Buscar en todo** (persona, acción, objeto, IP y detalle, sin distinguir tildes ni mayúsculas): al dejar de
      escribir o con Intro.
    - **Quién**: un buscador de personas (por nombre, usuario o correo; también *StorageWeb* y la línea de comandos).
      Elegir una enseña todo lo suyo, también lo de antes de renombrarse. Al final salen, como *sin cuenta*, los nombres
      de la auditoría que no son una cuenta de ahora (un intento con un usuario que no existe, una cuenta borrada):
      filtran por ese nombre tal cual, como escribir uno y pulsar Intro.
    - **Periodo**: 24 horas, 7 días, 30 días o todo; **Fechas…**, de un día a otro (los dos incluidos; uno vacío, sin
      ese límite).
    - **Nivel**, desde: todos, *Información +*, *Advertencia +*, *Error +* o solo *Crítico*.
    - **Qué**: los temas (entrar, archivos, compartir, seguridad, administración), un desplegable con casillas y lo que
      reúne cada uno; varios a la vez, se aplica al cerrarlo.
    - **IP o red**: una dirección (`203.0.113.7`) o una red (`203.0.113.0/24`, también IPv6).

    Lo que hay puesto se ve en su propio control, resaltado y con una ✕ que lo quita (los demás se quedan); una acción
    elegida desde la tabla sale como un control más mientras está puesta. *Quitar filtros* vuelve a empezar, y la
    paginación dice cuántas hay en total («1–25 de 2.662 · 72.174 en total»).
- **Exportar** (CSV o JSON), a la derecha de *Columnas*, se lleva lo que enseñan los filtros puestos.
- **Desde la tabla**: pulsar quién, el nivel, la acción o la IP de una fila filtra por eso (el nivel: desde ese).
- **Fuera de la primera página** (o con otro orden), lo que va llegando no cambia las filas que estás leyendo: avisa
  con *Hay entradas nuevas* y *Actualizar*.
- **La tabla**, por páginas (la misma paginación arriba y abajo) y ordenada en el servidor al pulsar una cabecera:
  cada suceso en una frase y en una línea («Intento fallido como admin», «Bloqueó la IP 203.0.113.9»; la
  acción y la IP, al pasar el ratón y al abrirla; también en sus columnas *Acción* e *IP*, ocultas de forma predeterminada: se
  enseñan con *Columnas*), el detalle `clave=valor` en etiquetas, en una línea (si no cabe, ⌄ lo despliega con
  formato solo en esa fila, un campo por línea) y, desde *Advertencia*, una raya del color del nivel a la izquierda.
  *Cuándo*, *Nivel*, *Quién* y *Qué ha pasado* miden lo que su texto más largo (lo que pasa, como mucho el 45 % de la
  tabla: lo demás con puntos suspensivos) y *Detalle* se queda con el resto. El borde de cada cabecera **se arrastra**
  para ensanchar o estrechar esa columna (lo que gana o pierde sale de *Detalle*); doble clic en él, el ancho justo para
  lo más largo. Se recuerda en ese navegador, como las columnas que se ocultan con *Columnas*.
- **Al pulsar una línea** (o Enter sobre ella) se abre con todos sus datos: la fecha exacta, el detalle entero
  (separado en campos si es del tipo `stage=passkey error=…`), enlaces para filtrar por esa persona o esa acción (el
  modal se cierra y cambia el registro) y *Copiar como JSON*.
- En la dirección, `?action=` filtra por una acción; una que acaba en `*` filtra por cómo empieza: `integrity_*` enseña
  todo lo de *Integridad*. Los enlaces de otras páginas (*Resumen*, *Integridad*, la ficha de una persona…) llevan
  aquí con su filtro puesto.
- **Sin la web:** `storageweb-admin audit-list` ([sus opciones](../../referencia/cli.md#audit-list)) y la
  [API de administración](../../referencia/api.md) (`/api/v1/admin/audit`, con `/export` y `/cleanup`).

## Ahora

![Seguridad → Auditoría, pestaña Ahora: por niveles en el tiempo, lo importante y lo más frecuente](../../img/admin/auditoria-resumen.webp)

Solo datos, del periodo elegido (a su izquierda, **Actualizar** vuelve a pedir los datos sin recargar): **24 horas** (por horas), **7 días** o **30 días** (por días), **6 meses** (por
semanas), **1 año** o **todo** (por meses). Cuántas entradas, avisos o más, personas y direcciones; un gráfico de
columnas por nivel (información, aviso, error o más); **lo importante** (los últimos avisos y errores, cada uno en una
frase); y las acciones **más frecuentes**, **quién hace más** (con su nombre) y **desde dónde** (las direcciones, con las
bloqueadas marcadas). Cada cifra, barra o fila lleva al *Registro* con ese filtro. Cada columna es una hora, un día,
una semana (desde el lunes) o un mes de la zona horaria de StorageWeb (*Sistema → General*). Se calcula al abrir la
pestaña, no al cargar la página: con muchas entradas cuesta, y casi siempre se mira el registro.

## Ajustes

![Seguridad → Auditoría, pestaña Ajustes: la retención, los niveles y Mi actividad](../../img/admin/auditoria-ajustes.webp)

- **Cuánto se guarda**: los días de ahora, cuántas entradas hay y desde cuándo, y *Eliminar las antiguas ahora*. Se cambia en
  [*Mantenimiento → Cuánto se guarda*](../sistema/mantenimiento.md#cuanto-se-guarda) (`maintenance.audit_keep_days`), con atajos (30, 90, 365, *Siempre* = 0) y, mientras escribes, cuántas
  entradas **se borrarían** con ese valor. Lo más antiguo lo borra cada noche la tarea *Retención de la auditoría*.
- **Niveles**, dos filas con los mismos botones (y los del *Desde* del SIEM): cada una cuenta desde el nivel elegido
  hacia arriba, y una barra a su lado pinta los niveles que abarca. Debajo, los ejemplos de cada nivel.
    - **Se guarda** (`audit.min_level`): lo de debajo no se guarda, se descarta al momento. De forma predeterminada, *Depuración*:
      todo.
    - **Lo ve cada persona** (`audit.own_activity_level`), en *Mi perfil → Mi actividad*: con *Información*, por
      ejemplo, no ve lo de depuración (listar carpetas, buscar, abrir en el visor, favoritos).

    Lo que no se guarda no lo puede ver nadie ni se puede enviar: en esta fila y en el *Desde* del SIEM esos niveles
    salen tachados (al cambiar *Se guarda*, al momento).
- **Cada persona ve su propia actividad** (`audit.own_activity_enabled`): apagado, nadie tiene *Mi actividad* y la fila *Lo ve
  cada persona* no se aplica.

## SIEM

![Seguridad → Auditoría, pestaña SIEM: cómo va el envío, adónde y qué se envía con un suceso de ejemplo](../../img/admin/auditoria-siem.webp)

Para tenerla además en el SIEM de la empresa, o fuera del servidor donde nadie que entre en él pueda borrarla. Arriba,
**cómo va el envío** desde que arrancó el servicio: enviados (y el último que llegó), en cola, perdidos y errores; si
no llega, **adónde iba, el error y una pista** (¿falta la CA del colector?, ¿está en marcha y abierto su puerto?, un
cortafuegos, un nombre que no se resuelve, permisos del archivo), con **Enviar una prueba**. Debajo, en dos columnas,
**adónde** (syslog y archivo, CA y facilidad, comprobar el certificado) y **qué se envía**: desde qué nivel y en qué
formato, en botones, con un suceso de ejemplo tal como saldrá en el formato elegido: cada parte con su color (la
prioridad, la fecha, el servidor, la acción, cada campo y su valor; una leyenda debajo y, al pasar el ratón, qué es).

- **Syslog** (`audit.syslog`): `udp://host:514`, `tcp://host:514` (un mensaje por línea) o `tls://host:6514` (RFC 5425, con la longitud delante). Con TLS se comprueba el certificado del colector (`audit.syslog_tls_verify`); si lo firma una CA propia, indica su archivo PEM en `audit.syslog_ca_file`.
- **Formato** (`audit.syslog_format`), siempre con cabecera RFC 5424 (facilidad `audit.syslog_facility`, `local0` de forma predeterminada; la severidad sale del [nivel](../../referencia/auditoria.md#niveles) de cada suceso: `debug` 7, `info` 6, `warning` 4, `error` 3 y `critical` 2, que es el de `login_blocked` e `ip_banned`; `MSGID` = la acción):
    - `rfc5424`: datos estructurados `[storageweb@32473 level="info" username="ana" user_uid="…" ip="…" target="home:/informe.pdf" detail="…"]`.
    - `json`: el suceso en JSON (`at`, `username`, `user_uid`, `action`, `target`, `target_uid`, `ip`, `detail`, `level` y `app`): Graylog, Logstash, Wazuh.
    - `cef`: Common Event Format (`suser`, `suid`, `src`, `fname`, `duid`, `msg`): ArcSight, QRadar, Microsoft Sentinel.

    `username` es el nombre de quien lo hizo en ese momento (en Entra ID, su UPN); `user_uid`, su cuenta, que no cambia aunque se renombre; `target_uid`, la cuenta a la que le pasa la acción (la que cambió un administrador, la que se añadió a un grupo, la dueña de un enlace).
- **Desde qué nivel se envía** (`audit.forward_min_level`).
- **Archivo JSON** (`audit.file`): un suceso por línea para un agente (Filebeat, Fluent Bit, Wazuh); se abre en cada escritura, así que se puede rotar con logrotate.

Se envía desde una cola en segundo plano: un colector lento o caído nunca frena el servicio. Si la cola (10 000 sucesos) se llena, los que no caben se pierden **solo para el SIEM** (en la base de datos están todos) y se cuentan en `storageweb_audit_forward_dropped_total`. Con syslog y archivo a la vez, cada uno va por su lado: si el colector no contesta, el suceso se escribe igual en el archivo, y al revés. Lo que no llegó a uno de los dos no se vuelve a enviar. Si los envíos fallan, la pestaña y la banda lo dicen, el *Resumen* de la administración avisa y se cuenta en `storageweb_audit_forward_errors_total`. **Enviar una prueba** manda `audit_forward_tested` con los ajustes guardados y dice, sin recargar, si llegó o el error. La auditoría de la CLI (`storageweb-admin …`) también se reenvía.
