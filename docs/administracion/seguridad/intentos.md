# Intentos fallidos y bloqueo de IPs

Todo está en *Seguridad → Bloqueos*. Arriba, una banda dice si el bloqueo automático está encendido (verde) o apagado
(naranja), cuántas direcciones hay bloqueadas, cuántos intentos fallidos hubo en 24 horas y cuántas cuentas está
frenando el servidor ahora. Debajo, seis pestañas. La página **se pone al día sola** (cada `storage.live_seconds` mientras está a la vista) con cada intento fallido, cada cuenta frenada y cada cambio en las reglas de IP; cambian solo las cifras, los gráficos y las listas con algo nuevo, y lo que estés escribiendo o tengas desplegado se queda como está (si lo que cambia es justo eso, avisa con *Actualizar*).


- **Ahora**, de las últimas 24 horas, 7 días, 30 días o de todo lo apuntado (*Todos*, por días o, con más de tres meses, por semanas; se elige arriba y se recuerda; a su izquierda, **Actualizar**
  vuelve a pedir los datos sin recargar), con la forma de *Inicio de sesión → Ahora*. Cuatro cifras con su desglose:
  intentos fallidos por servicio (web, WebDAV, enlaces), direcciones (bloqueadas, frenadas, por revisar), cuentas
  (bloqueadas, frenadas, nombres probados) y servicios en servicio. A la izquierda, **Activo ahora**: lo que impide
  entrar en este momento, lo más grave primero (servicios cerrados, cuentas bloqueadas, cuentas y direcciones frenadas,
  direcciones bloqueadas), cada cosa con lo que le queda y su acción (*Abrir*, *Desbloquear*, *Quitar el freno*; las
  direcciones bloqueadas, en su pestaña); los intentos fallidos en columnas apiladas **por tipo** (contraseña, WebDAV,
  código de dos pasos, contraseña de un enlace, formulario rechazado), con una raya roja donde se bloqueó una dirección;
  y, lado a lado, **Por qué se bloquea** (las direcciones bloqueadas en el periodo por infracciones, por un nombre trampa,
  por probar muchos nombres o a mano, las cuentas o direcciones que frenó el limitador, y cuántos reincidentes) y **Por
  servicio** (de la web, WebDAV, la API y los enlaces: sus fallos en el periodo y lo que lo bloquea ahora; la API no
  apunta sus tokens no válidos uno a uno); y debajo, lado a lado, las **cuentas más intentadas** (un nombre que no
  existe dice *no existe*: alguien está probando nombres; la casilla *Mostrar los nombres que no existen* los oculta, y se
  recuerda en el navegador) y las **direcciones con más intentos**, cada una con su origen,
  y arriba el reparto de **de dónde vienen** (internet, redes privadas, permitidas, este equipo), que también sale como
  segunda línea de la leyenda del gráfico. A la derecha, **Lo que ha pasado**: los fallos seguidos de la misma cuenta y
  dirección en una línea, con lo que provocaron (la dirección acabó bloqueada, los intentos que luego rechazó un
  freno), y cada bloqueo que se puso o quitó, con su motivo. Sale de la auditoría y de lo bloqueado ahora.
- **Direcciones** y **Cuentas**: lo que ahora impide entrar, cada cosa en su pestaña, con su caja de
  añadir arriba, su tabla debajo y sus acciones al momento, sin recargar la página; la pestaña lleva un punto naranja
  cuando hay algo. *Direcciones*: las bloqueadas ([bloquear y quitar](#bloqueo-de-ips)) y, arriba, las **frenadas por
  intentos fallidos**: las que llegaron a `security.ip_max_failures` fallos (desde ellas nadie puede intentarlo un
  rato, con ninguna cuenta: por eso una conexión con un token revocado puede frenar a las demás del mismo equipo), en
  qué inicio de sesión (web, WebDAV, contraseñas de enlaces), cuántos fallos y hasta cuándo. *Cuentas*: las
  [bloqueadas](#bloquear-una-cuenta) y las frenadas, con su espera o su bloqueo. **Quitar el freno** olvida los fallos al momento (queda en
  la auditoría como `login_throttle_removed`); lo frenado no lo puso nadie: se pasa solo, y los fallos se guardan en
  la base de datos (un reinicio no los olvida).
- **Permitidas**: la lista de permitidas, con permitir y quitar al momento, sin recargar la página.
- En las listas de direcciones, un bloqueo **automático** queda *por revisar* (el punto de la pestaña y la cifra de *Ahora*) hasta
  que pulsas **Revisado**: sigue bloqueado, pero deja de avisar, y la fila dice quién lo revisó y cuándo (queda en la auditoría como `ip_ban_reviewed`) (si la misma
  dirección se vuelve a bloquear sola, vuelve a estar por revisar). Los que pones a mano nunca avisan: ya los conoces.
  Para añadir una, la caja de arriba dice **mientras escribes** qué va a pasar: si tu dirección está dentro (entonces
  no se puede bloquear), cuántas direcciones son (y si es una red enorme), si choca con las permitidas o ya está, y al
  permitir, qué bloqueo deja sin efecto. Cada fila (y cada dirección de *Ahora*) tiene un botón con sus
  **estadísticas** de los últimos 30 días: intentos fallidos por día y tipo, si alguien entró desde ella, con qué
  nombres, sus direcciones (si es una red) y su historial de bloqueos. Lo mismo para una **cuenta** (botón en las
  cuentas de *Ahora* y en las de las estadísticas de una dirección): si existe (o «no existe»: alguien probando
  nombres) y si el servidor la frena ahora, sus fallos por tipo con los días que quedó bloqueada, desde qué
  direcciones y de dónde vienen, y su historial de seguridad (bloqueos, cambios de contraseña, verificación en dos
  pasos, passkeys, si se desactivó…). Las dos ventanas tienen periodo (30 días, 6 meses, 1 año o todo); al pasar por
  encima de una cuenta en la de una dirección, el gráfico resalta sus fallos.
- **Reglas**: lo de abajo, con la barra de guardar. Encima de los campos, una **escalera** dibuja con los valores que hay
  escritos (también sin guardar) lo que le pasa a una cuenta fallo tras fallo, y debajo, lo de una dirección.
- **Notificaciones**: por qué canales salen las de esta página y las últimas que salieron (ver [más abajo](#bloqueo-de-ips)).

![Seguridad → Bloqueos, pestaña Ahora: las cifras, lo que está bloqueado, los intentos fallidos por tipo y lo que ha pasado](../../img/admin/bloqueos.webp)

![Seguridad → Bloqueos, pestaña Direcciones: la caja de añadir avisando mientras se escribe, la lista y el desplegable Exportar](../../img/admin/bloqueos-bloqueadas.webp)

![Las estadísticas de una dirección: cifras, fallos por día y tipo con los días bloqueada, con qué nombres y su historial de bloqueos](../../img/admin/bloqueos-estadisticas-ip.webp)

![Las estadísticas de una cuenta: si existe, sus fallos, desde qué direcciones y su historial de seguridad](../../img/admin/bloqueos-estadisticas-cuenta.webp)

## Intentos fallidos

*Seguridad → Bloqueos*, pestaña *Reglas*, tarjeta *Intentos fallidos*. Cuentan las contraseñas equivocadas, los códigos de la verificación en dos pasos y las contraseñas de los enlaces; la unidad de red lleva su propia cuenta (una unidad mal configurada que reintenta sola no bloquea la web).

- **Por IP** (`security.ip_max_failures`, 5 de forma predeterminada): con esos fallos desde una misma dirección, queda bloqueada `security.block_minutes` (15 de forma predeterminada) para cualquier cuenta.
- **Por cuenta** (`security.account_max_failures`, 20 de forma predeterminada), desde cualquier IP: **no se bloquea a la primera**. Los primeros fallos no hacen esperar (`security.account_free_failures`, 2 de forma predeterminada); desde el siguiente, cada uno obliga a esperar **el doble** que el anterior antes de poder intentarlo otra vez, empezando por 1 segundo, hasta la espera más larga (`security.account_max_wait_seconds`, 60 de forma predeterminada), y al llegar al límite se bloquea `security.block_minutes`. Con los valores predeterminados:

    | Fallos de la cuenta | 1–2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 y siguientes | El límite (20) |
    |---|---|---|---|---|---|---|---|---|---|
    | Espera antes del siguiente intento | — | 1 s | 2 s | 4 s | 8 s | 16 s | 32 s | 1 min | Bloqueada 15 min |

    Lo que llega antes de tiempo se rechaza **sin mirar la contraseña** (ni la buena entra) y **no cuenta** como fallo: la persona ve *inténtalo de nuevo en N segundos* y en la auditoría queda `login_throttled` (aviso). Acertar borra la cuenta de fallos. La espera no la hace el servidor (no deja un hilo parado): rechaza al momento.

!!! note "Por qué la cuenta espera en vez de bloquearse"
    Si una cuenta se bloquease a los 5 fallos, **cualquiera, desde cualquier sitio, podría dejar fuera a una persona** (por ejemplo, a un administrador) mandando 5 contraseñas malas a su nombre cada 15 minutos. Con las esperas, quien prueba contraseñas de una cuenta desde muchas IPs va como mucho a un intento por cada espera más larga (uno por minuto, de forma predeterminada), y bloquearla a propósito le cuesta unos 12 minutos de intentos seguidos. Subir la espera más larga frena más a quien adivina; bajar el límite deja bloquearla antes. Desde una sola IP, el límite por IP lo para mucho antes.

Los fallos se guardan en la base de datos (`login_failures`): un reinicio del servicio no los olvida, y los que ya no cuentan se borran solos. Para quitarlos antes de tiempo, *Quitar el freno* en *Ahora* o, si no puedes entrar, `storageweb-admin throttle-remove <ip o cuenta>` (`--all`, todos). Si ves a todo el mundo bloqueado a la vez, mira [Solución de problemas](../../operacion/solucion-problemas.md).

## Bloqueo de IPs

*Seguridad → Bloqueos*: las reglas, en la pestaña *Reglas* (tarjeta *Bloqueo automático de IPs*); las listas, en *Direcciones*, *Cuentas* y *Permitidas*; a quién se avisa, en *Notificaciones*:

- **Automático:** con `security.ip_ban_threshold` infracciones (contraseña errónea, código de dos pasos equivocado, CSRF no válido, token de API no válido) en `ip_ban_window_minutes`, la IP queda bloqueada `ip_ban_minutes` (0 = hasta que la quites). Las direcciones de loopback nunca se bloquean: sin `server.behind_proxy`, todo el tráfico de un proxy local llega como 127.0.0.1. Una IPv4 que llega como IPv6 (`::ffff:203.0.113.7`, un servidor que escucha en `::` con doble pila) cuenta como su IPv4: los bloqueos, la lista de permitidas, las redes permitidas y la auditoría la ven igual.
- **Manual:** bloquea una IP o una red CIDR, con duración, **en todo o solo en unos servicios** (la línea *En*, debajo de la caja: la web, WebDAV —`/dav`—, la API —`/api/v1`, el canje de `/connect` (donde VS Code consigue su token) y cualquier petición con un token— y los enlaces para compartir —`/s/…`—; todos marcados, de forma predeterminada, es en todo). Bloqueada solo en unos, en los demás entra; la fila lo dice («solo en: WebDAV») y la auditoría lleva `services=webdav,…` (`web`, `webdav`, `api` y `links`). Si el bloqueo automático salta con una dirección bloqueada solo en unos servicios, la bloquea en todos. No puedes bloquear la dirección que estás usando en la web (en los demás sí: sirve para probar cómo se ve la unidad de red bloqueada). Se pueden poner varias de una vez, separadas por comas, espacios o líneas (lo mismo en las permitidas); las que no valen se dicen y el resto se añaden. El reloj de cada fila cambia **cuánto dura** un bloqueo, contando desde ahora (1 hora, 1 día, 1 semana o siempre); queda en la auditoría como `ip_ban_updated`.
- **Servicios cerrados:** parar WebDAV, la API o los enlaces para compartir durante un mantenimiento está en [Mantenimiento](../sistema/mantenimiento.md#servicios). Mientras uno está cerrado, *Ahora* lo dice (en *Activo ahora*, con *Abrir*, y en *Por servicio*) y la banda también.
- **Desbloquear** pide el motivo (queda en la auditoría y en el historial de la dirección) y deja añadirla a la vez a las permitidas, con su nota, para que no se vuelva a bloquear.
- **Lista de permitidas:** redes que nunca se bloquean (la oficina, la VPN): ni a mano, ni solas, ni frenadas por intentos fallidos (sus cuentas sí siguen con su espera y su bloqueo: nadie prueba contraseñas sin límite contra una cuenta, ni desde una permitida). Una frenada que se añade deja de estarlo al momento. Si tu dirección no está, la pestaña *Permitidas* lo avisa y la añade de un clic (*Añadirla*, con la nota «Mi dirección»). Las dos listas se descargan (el desplegable *Exportar*, a la derecha de la paginación: CSV o JSON).
- **Reincidentes** (`security.ip_ban_escalate`, encendido de forma predeterminada): cada bloqueo automático de la misma dirección en 30 días dura más que el anterior: el de `ip_ban_minutes`, luego 1 día, 1 semana y para siempre. El motivo dice «reincidente» y el detalle de la auditoría lleva `repeat_count=<n>`, cuántos tuvo antes.
- **Muchos nombres que no existen** (`ip_ban_names_threshold`, 10, en `ip_ban_names_window_minutes`, 60): una dirección que prueba tantos nombres de cuenta distintos que no existen queda bloqueada (`trigger=auto reason=names count=<n>`). Solo cuentan los nombres que no existen: quien prueba cuentas reales sigue las reglas de arriba. 0 = no se mira.
- **Nombres trampa** (`ip_ban_trap_names`: admin, root, test, oracle…): si ninguna cuenta se llama así, la dirección que lo prueba queda bloqueada en el acto (`trigger=auto reason=trap name=<nombre>`). Si una cuenta real tiene ese nombre, deja de ser trampa.
- **Direcciones compartidas** (`ip_ban_shared_accounts`, 3): una dirección desde la que entraron bien al menos tantas personas distintas en 7 días (una oficina o una VPN que sale a internet con una sola IP, con decenas o cientos de personas detrás) es **compartida**: ni los reincidentes, ni los nombres, ni las trampas se le aplican —un nombre trampa cuenta como una infracción más—, para que un error de unos pocos no deje fuera a todos. Solo le llega el bloqueo automático normal. En *Ahora* lleva la etiqueta «compartida · N personas». 0 = ninguna es compartida. La lista de permitidas manda siempre sobre todo esto.
- **Un proxy que no es de confianza:** si casi todos los fallos (el 80 %, con al menos 20) vienen de una sola dirección de la red local, la banda lo avisa: probablemente es un proxy inverso que StorageWeb no reconoce, ve su dirección en lugar de la de cada persona y bloquearla dejaría fuera a todo el mundo. Revisa *Sistema → Red y HTTPS* (los proxies de confianza).
- **Notificaciones:** la pestaña *Notificaciones* es de solo lectura (los canales se eligen en [Sistema → Notificaciones](../sistema/notificaciones.md), con el botón *Cambiar en Notificaciones*). *Por dónde llegan*: la de una IP bloqueada (`ip_banned`) y la de un inicio de sesión bloqueado (`login_blocked`) con sus canales (tachado, un canal apagado que no envía nada); cada una lleva a su fila de *Sistema → Notificaciones*. Tres cifras: las enviadas en 7 días (de cuántos sucesos), las fallidas (la última, con su canal) y cuándo salió la última. Y *Lo que salió*, en línea de tiempo: un suceso por línea (qué dirección o cuenta, por qué: automático —cuántas infracciones, el nombre trampa, reincidente— o a mano) con cómo salió por cada canal (enviado, falló, en espera). Si no le llegan a ningún canal encendido, la pestaña lleva el punto naranja. Al pie de *Reglas*, los enlaces a lo que vive en otras páginas: la tarea de mantenimiento que quita los bloqueos caducados, la retención de la auditoría (de ella depende hasta dónde llega el historial) y los proxies de confianza.
- **Rescate** si te bloqueas: `sudo storageweb-admin ip-unban --all` (o `ip-unban <ip>`); `ip-list` muestra las reglas y `ip-allow <ip o red>` añade una a las permitidas. Las mismas listas se gestionan desde la API de administración, en `/api/v1/admin/ip-rules`.

## Bloquear una cuenta

En la pestaña *Cuentas*, la caja de arriba (su nombre, 1 hora, 1 día, 1 semana o siempre, y un motivo: «Contraseña filtrada», «En revisión») la desactiva con su hora de vuelta: no entra por ningún sitio (la web, la unidad de red, sus tokens de API —contestan `401` `account_disabled`—, sus enlaces), se cierran sus sesiones abiertas y sus subidas a medias. Al intentar entrar se le dice **hasta cuándo y por qué** («Tu cuenta está bloqueada hasta el …»). Llegada su hora, **vuelve sola**: si intenta entrar (con contraseña, SSO, un token o la unidad de red) en el momento y, si no, la tarea de mantenimiento *Cuentas bloqueadas* (`account_unblock`, cada 5 minutos). *Desbloquear* la deja entrar ya. No puedes bloquear tu propia cuenta ni al último administrador. Las bloqueadas salen en la tabla de *Cuentas* (con las frenadas, por páginas, y el desplegable *Exportar*: CSV o JSON) con su motivo y su hora, y la banda las cuenta; en la ficha de la persona sale como desactivada (activarla o desactivarla a mano borra el bloqueo). Queda en la auditoría (`account_blocked`, `account_unblocked`; con `reason=expired` cuando vuelve sola). También desde la API de administración (`PUT`/`DELETE /api/v1/admin/users/{uid}/blocked`) y, como rescate, `storageweb-admin user-update <cuenta> --enable`.

![Seguridad → Bloqueos, pestaña Reglas: la escalera de una cuenta con los valores predeterminados y el bloqueo automático](../../img/admin/bloqueos-reglas.webp)

![Seguridad → Bloqueos, pestaña Notificaciones: por dónde llegan, las tres cifras y lo que salió, un suceso por línea](../../img/admin/bloqueos-avisos.webp)
