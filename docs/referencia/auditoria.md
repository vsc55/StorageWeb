# Registro de auditoría

Cada acción relevante se guarda en la tabla `audit_log`. Se puede consultar en *Seguridad → Auditoría*, filtrando por usuario, acción y nivel, o con `storageweb-admin audit-list`.

![Seguridad → Auditoría](../img/admin/auditoria.webp)

| Campo | Contenido |
|---|---|
| `at` | Fecha y hora en UTC (ISO 8601) |
| `username` | Usuario que hace la acción, con el nombre que tenía entonces (en Entra ID, su UPN; `cli` para comandos de administración, `system` para lo que hace StorageWeb solo) |
| `user_uid` | La cuenta de quien la hace: sigue siendo la misma aunque se renombre (vacío para un usuario que no existe; `system` y `cli` tienen uno fijo, `00000000-0000-1000-8000-000000000001` y `…0002`) |
| `action` | Tipo de suceso (tabla siguiente) |
| `target` | Objeto afectado: `raíz:/ruta` en archivos, nombre de usuario o archivo de copia |
| `target_uid` | La cuenta a la que le pasa la acción: la que cambia un administrador (objetivo = su nombre), la que se añade o se quita de un grupo (`member=` en el detalle) o la dueña de un enlace (`owner=` en el detalle) |
| `ip` | IP del cliente (real si `server.behind_proxy` está activo detrás de un proxy) |
| `detail` | Lo demás, en pares `clave=valor` (ver [*Las claves del detalle*](#las-claves-del-detalle)) |
| `level` | Nivel del suceso: `debug`, `info`, `warning`, `error` o `critical` (ver *Niveles*) |

Las cuentas (`user_uid`, `target_uid`) se guardan al escribir el suceso, cuando el nombre aún es de esa cuenta. Por eso la página enseña a cada persona con su **nombre visible de ahora** (su cuenta, al pasar el ratón; una cuenta ya eliminada, con el nombre guardado), y filtrar por una persona, *Mi actividad* y su ficha incluyen lo que hizo con un nombre anterior (el UPN de Entra ID puede cambiar). El CSV y el SIEM llevan lo guardado tal cual: el nombre de entonces y las cuentas.

## Niveles

Cada suceso tiene un nivel, según su acción (columna *Nivel* de la tabla de acciones; `storageweb/audit_levels.py`):

| Nivel | Qué es | Ejemplos |
|---|---|---|
| `debug` | Consultas y preferencias | Listar una carpeta, buscar, abrir en el visor, favoritos, tema e idioma |
| `info` | Lo que se hace normalmente | Entrar y salir, subir, descargar, editar, crear, renombrar, cambiar ajustes |
| `warning` | Intentos rechazados y pruebas que fallan | Contraseña o código erróneo, acceso denegado, CSRF no válido, cuota llena |
| `error` | Fallos del sistema | Una copia automática que no se hizo o no se pudo enviar fuera del servidor |
| `critical` | Incidentes de seguridad y cambios que no se deshacen | Bloqueo por intentos, IP bloqueada, restaurar una copia, borrar un usuario, borrar entradas de la auditoría |

- **Qué se guarda:** *Seguridad → Auditoría → Ajustes → Guardar en la auditoría desde el nivel* (`audit.min_level`). Predeterminado: `debug`: **todo**. Subirlo a `info` deja fuera las consultas, que son la mayoría de los sucesos.
- **Qué se reenvía al SIEM:** `audit.forward_min_level` (predeterminado: `info`), en la misma página. La severidad del mensaje syslog sale del nivel (`debug` 7, `info` 6, `warning` 4, `error` 3, `critical` 2) y en CEF también (1, 3, 6, 8 y 10).
- **Consultarlos:** en *Seguridad → Auditoría* cada suceso lleva su nivel y se puede filtrar «desde un nivel» (por ejemplo, *Advertencia +*); la exportación CSV incluye la columna `level`.

## Acciones

### Las claves del detalle

El detalle son siempre pares `clave=valor` separados por espacios: `size=1532 via=vscode token="Visual Studio Code (PC-ANA)"`. Los nombres, las rutas y los textos van entre comillas, como en JSON (un `=` de dentro se escribe `\u003d`); los códigos y los números, sin ellas; un sí o no es `yes`/`no`, y varias cosas, separadas por comas. Una misma clave quiere decir lo mismo en todas las acciones. En la ventana de una entrada, cada clave y cada código salen con su nombre (*Motivo*: *Contraseña equivocada*); como están guardados, al pasar el ratón:

| Clave | Qué es |
|---|---|
| `method` | La forma de iniciar sesión: `local`, `pam`, `ldap-<uid>`, `oidc-<uid>`, `saml-<uid>` |
| `source` | De dónde viene una cuenta o un grupo (`local`, `oidc-<uid>`…), o una lista descargada |
| `flow` | Por qué camino, si no es el normal: `sso`, `desktop`, `frontchannel`, `connect`, `connect-desktop`, `import`, `offer` (el token que preparó un administrador y recoge su dueño), `service` (el de una cuenta de servicio) |
| `stage` | En qué paso: `verify`, `passkey`, `enroll`, `manage`, `mfa` |
| `mfa` | Cómo se hizo la verificación en dos pasos |
| `trigger` | Quién lo lanzó: `auto`, `manual`, `forced`, `web`, `api`, `cli` |
| `by` | Quién cambió un enlace, en la actividad del enlace |
| `result` | Cómo fue una prueba: `ok` o `failed` |
| `reason` | Por qué, un código de una lista cerrada |
| `error` | Lo que dijo el fallo, en palabras |
| `status`, `http_method` | El código HTTP con que se contestó; el método de la petición |
| `fixed` | Lo que arregló una reparación, en palabras |
| `note` | Lo que escribió una persona |
| `label`, `prefix`, `replaces` | El nombre de un token de API, que se puede repetir; cómo empieza (`sw_` y seis caracteres, lo que se ve en las listas), que dice cuál es; y cómo empezaba el anterior, al rotarlo |
| `locked` | `yes` si el dueño de un token preparado por un administrador no puede cambiar cuándo caduca |
| `scope` | El alcance de un token de API: `read`, `write` o `admin` |
| `kind` | De qué clase, cuando la acción vale para varias |
| `mode` | Cómo se hizo: `view`, `zip`, `trash`, `forever`, `upload`, `download`, `list`, `shortcut` |
| `action` | Dentro de qué se hizo: `move`, `copy`, `edit` |
| `name` | Un nombre: el de una cuenta de Telegram, el de una imagen o el que se probó y estaba puesto como trampa |
| `from`, `to` | De dónde a dónde, o el valor de antes y el de ahora |
| `path`, `where` | Una ruta (`carpeta:/ruta`); la dirección de una carpeta o de una ubicación |
| `location`, `root_key` | El nombre de una ubicación; la carpeta de la que es la papelera que se vació |
| `home` | La carpeta personal al renombrarse la cuenta: `moved` (también se renombró) o `kept` (se queda la de antes) |
| `size`, `size_before`, `size_after` | Un tamaño en bytes |
| `size_complete` | `no` si no dio tiempo a medirlo entero |
| `count`, `failed_count`, `error_count`, `removed_count`, `trashed_count`, `group_count`, `user_count`, `link_count`, `event_count`, `left_count`, `repeat_count`, `checked_count`, `vulnerable_count`, `advisory_count`, `behind_count` | Cuántos: `count`, de lo que dice la acción; los demás, los que fallaron, los eliminados, los que fueron a la papelera, los códigos de recuperación que quedan (`left_count`), los bloqueos anteriores de la misma IP (`repeat_count`)… |
| `old_count`, `oversize_count` | Cuántos elementos de la papelera se eliminaron por llevar demasiado tiempo y cuántos por pasarse del tamaño |
| `sessions_closed`, `rows` | Las sesiones que se cerraron con ello; las filas copiadas a la otra base de datos |
| `days`, `hours`, `minutes`, `wait` | Cuánto tiempo; `wait`, en segundos |
| `since`, `until`, `created_at`, `expires_at` | Desde cuándo, hasta cuándo, cuándo se hizo (una copia) y cuándo caduca |
| `owner`, `member` | La cuenta dueña de un enlace o de un token de API, o la que tenía algo en uso; la que entra o sale de un grupo |
| `role`, `permissions`, `enabled` | El rol; los permisos de un rol; si queda activado |
| `access`, `read_only` | Quién entra en una carpeta compartida y cómo (`quién:write` o `quién:read`); `yes` si es de solo lectura para todos |
| `external_id`, `tenant_id`, `client_id` | El identificador de un grupo en su proveedor; el del tenant y el de la aplicación, en Entra ID |
| `delegated` | `yes` si la aplicación de correo usa los permisos de la cuenta que envía |
| `preset` | La plantilla con que se creó un proveedor |
| `session_ip` | La IP de la sesión que se cerró |
| `services` | A qué servicios afecta un bloqueo (`web`, `webdav`, `api`…); sin ella, a todos |
| `uid`, `event_id` | El identificador de un elemento de la papelera; el número de un caso de *Integridad* |
| `link` | El inicio del identificador de un enlace para compartir |
| `password`, `max_downloads` | `yes` si el enlace lleva contraseña (`no` si se le quitó); su límite de descargas |
| `section`, `fields`, `profile` | La página de ajustes; los campos o ajustes; el perfil de ajustes |
| `theme`, `locale`, `widgets`, `browse`, `details` | Las preferencias de una persona: el tema, el idioma, las piezas de su Inicio, las columnas de su explorador y `off` si tiene cerrado el panel de detalles |
| `channels`, `channel`, `email`, `telegram` | Los canales encendidos de las notificaciones de una persona; el que se probó; los avisos que le llegan por cada uno |
| `query`, `page`, `fragment` | Lo que se buscó; la página de una lista y, si solo se pidió el trozo siguiente, `rows` |
| `format` | El formato de una descarga: `csv` o `json` |
| `version`, `schema_from`, `schema_to`, `safety` | De una copia que se restaura: la versión de StorageWeb, la de su base de datos y a la que se llevó, y la copia que se hizo antes |
| `sha256_before`, `sha256_after` | La huella de antes y la de ahora |
| `draft` | `yes` si se probó lo escrito, sin guardar |
| `via`, `token` | Por dónde se hizo y con qué token (abajo), siempre al final |
| `task` | La tarea de mantenimiento (en la ventana, con su nombre); detrás van sus cifras (abajo) |

Las cifras de una tarea de mantenimiento (`maintenance_ran`, `maintenance_scheduled` y `maintenance_failed`) dicen cuántos hubo de cada cosa; solo `freed` va en KB:

| Clave | Qué es |
|---|---|
| `checked`, `changed`, `removed`, `skipped`, `pending`, `measured`, `missing` | En varias tareas: lo comprobado, lo nuevo o cambiado, lo eliminado, lo que no se pudo mirar, lo que queda para la próxima vez, lo medido y lo que ya no estaba |
| `disabled`, `updated`, `groups`, `unknown`, `lifted` | Cuentas: las desactivadas, las que cambian de grupos o de rol, los grupos puestos al día, las que el directorio no dejó leer y las desbloqueadas |
| `closed`, `expired`, `withdrawn` | Sesiones caducadas que se cierran; tokens de API que caducaron; tokens preparados que nadie recogió a tiempo |
| `links`, `events` | Enlaces eliminados, o de los que se avisó porque caducan pronto; entradas antiguas de su actividad |
| `packages`, `vulnerable`, `advisories`, `behind` | Bibliotecas comprobadas y con vulnerabilidades; vulnerabilidades conocidas; bibliotecas con una versión más nueva |
| `offsite_failed`, `problems`, `freed` | Copias que no salieron del servidor; problemas de la base de datos; los KB que se liberaron al compactarla |
| `listed`, `texts`, `moved`, `hashed`, `outside`, `mismatch` | El buscador e *Integridad*: carpetas miradas, textos leídos, archivos movidos, huellas calculadas, cambios hechos fuera de StorageWeb y archivos que no coinciden con su huella |
| `places`, `adopted`, `leftover` | Carpetas con papelera; huérfanos recuperados; restos eliminados |
| `incomplete`, `near`, `over` | Cuotas: carpetas demasiado grandes para medirlas enteras, cerca de su límite y por encima |
| `shares`, `locations`, `down`, `disks`, `failing` | Almacenamiento: carpetas compartidas medidas, ubicaciones, las que no contestan, discos del servidor y ubicaciones que no contestaron |
| `new`, `worse`, `reminders`, `resolved`, `purged` | Avisos nuevos, los que pasaron a urgentes, los recordados y los resueltos; notificaciones antiguas eliminadas |

### Qué se apunta

| Acción | Nivel | Cuándo | `detail` |
|---|---|---|---|
| `login` | `info` | Inicio de sesión correcto | `method=` (`local`, `pam`, `ldap-<uid>`, `oidc-<uid>`, `saml-<uid>`) y `mfa=`, cómo se hizo la verificación en dos pasos: `totp` (código de la aplicación), `passkey`, `recovery` (código de recuperación) o `passkey-only` (sin contraseña); por un proveedor, `yes` si la pidió él, `no` si dijo que no, y sin `mfa=` si no lo dijo (su claim `amr`) |
| `login_failed` | `warning` | Contraseña incorrecta, error del proveedor SSO o credenciales de la unidad de red no válidas | `method=` si fue por un proveedor o con una passkey, `flow=desktop` desde VS Code con la cuenta de Windows, y `reason=`: `account_disabled` (contraseña o token buenos de una cuenta desactivada: no cuenta como intento fallido); de un proveedor, `invalid_state`, `invalid_signature`, `invalid_issuer`, `invalid_nonce`, `unreachable`… (con SAML de Entra ID, `other_certificate`: firmada con un certificado de la aplicación que no es el que está en uso, ver *SAML 2.0*); en WebDAV (`via=webdav`), `token_invalid`, `bad_password`, `password_not_allowed` (se usó la contraseña de la cuenta sin estar admitida), `mfa_requires_token` (contraseña correcta de una cuenta con verificación en dos pasos: en la unidad de red solo valen tokens), `token_expired` o `network_not_allowed` (un token de administración desde fuera de `security.admin_token_allowed_networks`). Sin `reason=`, usuario o contraseña que no valen |
| `login_blocked` | `critical` | Intento durante un bloqueo por intentos fallidos (de la IP, o de la cuenta al llegar a `security.account_max_failures`) | `wait=` los segundos que faltan y `stage=mfa` si fue al escribir el código del segundo paso (`stage=manage`, al cambiarla en *Mi perfil*); `method=passkey` al entrar solo con una passkey |
| `login_throttled` | `warning` | Intento que llega antes de tiempo tras unos fallos de esa cuenta (cada fallo hace esperar el doble: 1 s, 2 s, 4 s… hasta un minuto). Se rechaza sin mirar la contraseña y no cuenta como fallo | `wait=` los segundos que faltaban y `stage=mfa` en el segundo paso |
| `mfa_enrolled` | `info` | Verificación en dos pasos activada (el primer factor de la cuenta) | `kind=app` o `kind=passkey`, y `trigger=forced` si la política la exigía y se configuró al iniciar sesión (sin él, desde *Mi perfil*) |
| `mfa_enroll_started` | `debug` | Empezó a configurar la verificación en dos pasos en *Mi perfil* (aún sin activar) |  |
| `mfa_failed` | `warning` | Código o passkey del segundo paso rechazados (cuenta como intento fallido) | `stage=`: `verify` (código al entrar), `passkey` (passkey al entrar), `enroll` (al activarla o añadir una passkey) o `manage` (al cambiarla en *Mi perfil*); y `reason=`: `empty`, `bad_code` o, con una passkey, la comprobación que falló (`signature_does_not_verify`, `challenge_does_not_match`, `no_challenge`, `unknown_credential`…) |
| `mfa_recovery_used` | `info` | Se gastó un código de recuperación | `left_count=` los que quedan |
| `mfa_recovery_regenerated` | `info` | Juego nuevo de códigos de recuperación (los anteriores dejan de valer) |  |
| `mfa_disabled` | `warning` | Verificación en dos pasos desactivada por su dueño | `kind=all` (todo: app, passkeys y códigos) o `kind=app` (solo la aplicación de autenticación) |
| `passkey_added` | `info` | Passkey añadida a la cuenta (objetivo: su nombre) |  |
| `passkey_renamed` | `info` | Passkey renombrada (objetivo: el nombre nuevo) | `from=` el nombre anterior |
| `passkey_removed` | `warning` | Passkey quitada por su dueño (objetivo: su nombre) |  |
| `mfa_reset_by_admin` | `critical` | Un administrador (o `cli`, con `mfa-reset`) quitó la verificación en dos pasos de otra cuenta |  |
| `login_denied` | `warning` | Cuenta de un proveedor SSO rechazada (tenant, grupo, conflicto, no dada de alta, desactivada), también al entrar desde VS Code con la cuenta de Windows | `method=`, `flow=desktop` desde VS Code y `reason=` (`tenant`, `not_allowed`, `claims`, `conflict`…) |
| `logout` | `info` | Cierre de sesión | `method=` y `flow=frontchannel` si la cerró el proveedor (cierre de sesión de canal frontal) |
| `login_cancelled` | `info` | Se canceló el inicio de sesión cuando pedía el código del segundo paso | `stage=mfa` |
| `csrf_rejected` | `warning` | Formulario rechazado: el token CSRF faltaba o no valía (una página abierta hace mucho, o una petición falsificada desde otra web) | `http_method=` |
| `access_denied` | `warning` | Alguien con sesión pidió algo sin permiso (escribir en una carpeta de solo lectura, una acción que su rol no tiene, la administración sin ser administrador). *target* = la ruta pedida | `http_method=` y `error=`, lo que se contestó |
| `user_provisioned` | `info` | Usuario de un proveedor SSO creado automáticamente | `source=` `role=` |
| `user_linked` | `info` | Usuario de Entra dado de alta antes, vinculado en su primer login | `source=` |
| `user_imported` | `info` | Persona importada del directorio (*Personas → Usuarios → Importar de Microsoft Entra ID*) antes de que entre, o vinculada con la cuenta que se dio de alta antes a mano | `method=`, `role=` y `kind=created` o `kind=linked` |
| `role_changed` | `info` | Rol recalculado en el login o en la revisión periódica a partir de `role_mappings` | `from=` y `to=`, los dos roles, `method=` y `reason=directory` en la revisión periódica |
| `role_kept` | `warning` | Al único administrador activo le tocaba otro rol por sus grupos y no se le quitó: no quedaría ninguno. En la revisión periódica, solo cuando cambian sus grupos | `from=` y `to=`, el que tiene y el que le tocaba, `method=` y `reason=directory` en la revisión periódica |
| `user_renamed` | `info` | Cuenta de Entra renombrada al entrar porque cambió su UPN | `from=`, `to=` y `home=moved` (carpeta personal renombrada) o `home=kept` (se conserva la antigua como ruta propia) |
| `user_rename_failed` | `warning` | No se pudo renombrar: el nombre nuevo ya es de otra cuenta (`taken`), le daría la carpeta personal de otra (`folder`), o las carpetas compartidas que la nombran están fijadas en `config.json` | `from=`, `to=` y `reason=taken` o `reason=folder` |
| `directory_synced` | `info` | Revisión periódica de las cuentas contra el directorio de su método de inicio de sesión que cambió algo | `method=` y el recuento: `checked=`, `disabled=`, `enabled=`, `updated=`, `unknown=`… |
| `user_created` | `info` | Alta de usuario, desde la web, la API o la CLI (*usuario* = `cli`) | `source=` `role=` |
| `user_updated` | `info` | Edición de usuario, desde la web, la API o la CLI | `role=` y `enabled=`, y `fields=` con los campos cambiados si fue por la CLI; la contraseña va aparte, en `password_reset_by_admin` |
| `user_deleted` | `critical` | Baja de usuario, desde la web, la API o la CLI |  |
| `user_disabled` | `info` | Cuenta desactivada desde la web, la API o la CLI (*usuario* = `cli`), o por la revisión contra Entra ID o LDAP (*usuario* = `system`) | `source=`, y por el directorio también `reason=` (`deleted`, `disabled`, `not_allowed`) y `sessions_closed=` |
| `user_enabled` | `info` | Cuenta activada de nuevo desde la web, la API o la CLI, o sola cuando Entra ID o LDAP la vuelven a dejar entrar | `source=` y, si lo hizo el directorio o el propio inicio de sesión, `reason=directory` o `reason=login` |
| `group_created` | `info` | Alta de grupo (también al clonar, al importar de Entra ID o al dar de alta uno detectado) | `source=`, `external_id=`, `from=` el grupo clonado o `flow=import` al importar |
| `group_enabled` | `info` | Grupo activado de nuevo (*Personas → Grupos*) |  |
| `group_disabled` | `info` | Grupo desactivado: se conserva, pero no da carpetas, rol ni cuota a sus miembros |  |
| `group_updated` | `info` | Edición de grupo | `source=` `external_id=`, o `fields=` si es el de administradores |
| `group_role_changed` | `info` | Cambió el rol que un grupo da a sus miembros (*Personas → Grupos*) | `role=`, o `role=none` si ya no da ninguno |
| `role_created` | `info` | Se creó un rol propio (*Acceso → Roles*) | `permissions=`, separados por comas |
| `role_updated` | `info` | Se cambió un rol propio | `permissions=`, separados por comas |
| `role_deleted` | `info` | Se borró un rol propio: sus personas pasan a Usuario y sus grupos dejan de dar rol | `user_count=` `group_count=` |
| `group_deleted` | `info` | Baja de grupo |  |
| `group_member_added` | `info` | Usuario añadido a mano a un grupo (*target* = grupo) | `member=`, el usuario |
| `group_member_removed` | `info` | Usuario quitado de un grupo (*target* = grupo) | `member=`, el usuario |
| `group_access_updated` | `info` | Cambios guardados en la matriz de accesos | `access="grupo@carpeta:nivel, …"` |
| `share_created` | `info` | Carpeta compartida creada en *Acceso → Carpetas compartidas* (*target* = carpeta) | `where=`, su ruta |
| `share_updated` | `info` | Carpeta compartida guardada (nombre, ruta o quién entra) | `access="quién:nivel, …"` y `read_only=yes` |
| `share_deleted` | `info` | Carpeta compartida eliminada (los archivos se quedan en el servidor) | `where=`, su ruta |
| `location_created` | `info` | Ubicación de almacenamiento creada en *Sistema → Almacenamiento* (*target* = ubicación) | `where=`, su dirección (`s3://…`, `\\servidor\recurso`) |
| `location_updated` | `info` | Ubicación de almacenamiento guardada | `where=` |
| `location_tested` | `info` (`warning` si falla) | Prueba de conexión de una ubicación | `result=`, `error=` si falla y `draft=yes` si se probó lo escrito sin guardar |
| `location_deleted` | `info` | Ubicación eliminada (los archivos se quedan donde estaban) | `where=` |
| `location_paused` | `warning` | Ubicación puesta en mantenimiento: sus carpetas no se abren y no se conecta a ella (también las de config.json) | `note=` (el mensaje) y `until=` (la hora de vuelta), si los hay |
| `location_set_read_only` | `info` | Ubicación puesta en solo lectura por ahora | `note=` y `until=`, si los hay |
| `location_browsed` | `info` | Un administrador abre una carpeta de una ubicación en *Sistema → Almacenamiento*, pestaña *Explorar* (*target* = ubicación) | `path=` (`/` = la raíz) |
| `location_folder_deleted` | `warning` | Carpeta de una ubicación que no usaba ninguna carpeta de StorageWeb, borrada para siempre desde *Explorar* (*target* = `ubicación:ruta`) | `size=` lo que se sabía que ocupaba, y `size_complete=no` si es al menos eso |
| `credential_created` | `info` | Credencial creada en *Seguridad → Credenciales* (también *Guardarla como credencial* desde una ubicación; *target* = credencial) | `kind=` (`password`, `ssh_key`…) y `from=` la ubicación de la que salió |
| `credential_updated` | `info` | Credencial guardada | `fields=secret` si cambió lo que la hace entrar; `fields=details` si solo el nombre, la descripción o la fecha |
| `credential_deleted` | `info` | Credencial eliminada (no la usaba nada) | `kind=` |
| `credential_linked` | `info` | Un sitio pasa a entrar con la credencial | `kind=` del sitio (`location`, `ldap`, `smtp`, `oidc`, `m365`) y `location=` su nombre |
| `credential_tested` | `info` (`warning` si no entra en alguno) | *Probar en todas* o *Probar con lo escrito* (sin guardar: `draft:`) | `result=`, `count=` los sitios probados, `failed_count=` y `draft=yes` |
| `disk_browsed` | `info` | Un administrador abre una carpeta del disco del servidor en *Almacenamiento → Disco del servidor → Explorar* (solo lectura; *target* = la carpeta) |  |
| `location_enabled` | `info` | Ubicación activa otra vez (a mano; pasada la hora de vuelta lo está sola, sin entrada) |  |
| `profile_updated` | `info` | El usuario guarda su perfil | `fields=`, los campos guardados |
| `preferences_updated` | `debug` | Cambio de tema o de idioma (desde el menú; también antes de entrar), de las piezas del Inicio o de los avisos personales | `theme=` o `locale=`; las piezas del [Inicio](../uso/inicio.md), `widgets=<piezas, en orden>` o `widgets=default` (*Restablecer*); el explorador, `browse=<columnas>` y `details=off`; las [notificaciones](../uso/cuenta.md#notificaciones) que quiere, `channels=` los canales encendidos y cada canal con las suyas (`email=`, `telegram=`; `none` si ninguna) |
| `telegram_connected` | `info` | La persona vinculó su Telegram en *Mi perfil → Notificaciones* (sus [avisos personales](../uso/cuenta.md#notificaciones) pueden llegar allí) | `name=`, el nombre del chat |
| `telegram_disconnected` | `info` | La persona desvinculó su Telegram |  |
| `alert_snoozed` | `debug` | Un administrador pospuso un aviso del Resumen (vista *Pendientes*); *target* la clave del aviso | `days=` |
| `alert_woken` | `debug` | Un administrador volvió a enseñar un aviso que había pospuesto; *target* la clave del aviso |  |
| `password_changed` | `info` | El usuario cambia su contraseña desde su perfil | `sessions_closed=` |
| `password_reset_by_admin` | `warning` | Un administrador pone una contraseña nueva a otra cuenta (*Cambiar contraseña* en *Personas*); se cierran sus sesiones | `sessions_closed=` |
| `password_change_failed` | `warning` | Intento de cambio de contraseña con la contraseña actual incorrecta |  |
| `settings_updated` | `info` | Ajustes guardados, desde la web o la API | `section=`, las páginas de esos ajustes (`general`, `auth`…), o `fields=` si se guardó un ajuste suelto. Desde *Resumen → Funciones*, los dos y `enabled=` (`yes` o `no`) |
| `provider_created` | `info` | Un administrador da de alta un proveedor de inicio de sesión, apagado: OAuth2 / OIDC o SAML 2.0 (*Seguridad → Inicio de sesión → Añadir SSO*), o un directorio LDAP o Active Directory (*LDAP / AD*) (*target* = `oidc-<uid>`, `saml-<uid>` o `ldap-<uid>`) | `preset=`, la plantilla: `google`, `adfs`, `ad`… |
| `provider_deleted` | `info` | Un administrador elimina un proveedor de inicio de sesión (solo sin cuentas ni grupos suyos) (*target* = `oidc-<uid>`, `saml-<uid>` o `ldap-<uid>`) |  |
| `ldap_tested` | `info` | Un administrador prueba la conexión con un directorio LDAP (*Probar conexión*: llegar, la cuenta de servicio, encontrar personas y grupos), sin que nadie entre: el guardado o, al darlo de alta, lo escrito | `method=ldap-<uid>` o `draft=yes`, y `result=` |
| `saml_metadata_read` | `info` | Un administrador relee o sube los metadatos de un proveedor SAML (su certificado nuevo, sus direcciones) | `method=saml-<uid>` |
| `entraid_app_registered` | `info` | Un administrador crea desde StorageWeb la aplicación en Entra ID (*target* = ID de cliente): la de un proveedor OAuth2 / OIDC (*Registrar en Entra ID*), la SAML de un proveedor SAML (*Regístrala por mí*: aplicación empresarial en modo SAML, su certificado de firma y sus metadatos leídos) o la del correo de las notificaciones | `method=` y `tenant_id=`; la del correo, `section=notifications` (`delegated=yes` si solo tiene permisos delegados) |
| `entraid_cert_rotated` | `info` | Un administrador crea un certificado de firma nuevo, ya activo, en la aplicación SAML de Entra ID de un proveedor SAML (*Renovar el certificado en Entra ID*), y se releen sus metadatos (*target* = ID de cliente) | `method=saml-<uid>` y `expires_at=` |
| `login_diagnostics_cleared` | `info` | Un administrador borra lo que guardó un proveedor de inicio de sesión en su último inicio de sesión (*Diagnóstico → Eliminar lo guardado*) | `method=` |
| `entraid_app_repaired` | `info` | *Reparar automáticamente* revisó la aplicación de Entra ID (la del inicio de sesión, la SAML de un proveedor SAML o, con `section=notifications`, la del correo de las notificaciones) y arregló lo que faltaba | `method=` (o `section=notifications`) y `fixed=`, lo arreglado |
| `entraid_app_failed` | `warning` | Falló algo de la aplicación en Entra ID: registrarla, repararla, renovar su secreto o su certificado, o darle permisos | `stage=` el paso en que falló, `section=` (`saml`, `notifications`), `kind=` lo que se hacía (`register`, `rotate`, `repair`, `groups`…) y `error=` |
| `entraid_secret_rotated` | `info` | Secreto de Entra ID renovado con *Renovar secreto*, el del inicio de sesión o el de la aplicación de correo de las notificaciones (*target* = ID de cliente) | `method=` y `expires_at=`; el del correo, `section=notifications` y `fixed=` |
| `entraid_groups_granted` | `info` | Se concedió `Group.Read.All` a la aplicación (*target* = ID de cliente) |  |
| `entraid_tested` | `info` (`warning` si falla) | Comprobación de la conexión con Entra ID (*Probar la conexión*): la de un Entra ID con OpenID Connect o, sin iniciar sesión, la aplicación de un proveedor SAML de Entra ID | `method=` y `result=` |
| `entraid_flow_started` | `info` | Empezó un inicio de sesión con Microsoft para registrar, reparar o dar permisos a la aplicación, o para el correo de las notificaciones (*target* = ID de cliente) | `section=` (`saml`, `notifications`) y `kind=` (`register`, `rotate`, `repair`, `grant_groups`, `connect`) |
| `entraid_flow_cancelled` | `info` | Se canceló ese inicio de sesión con Microsoft | `section=` `kind=` |
| `session_closed` | `info` | Un admin o el propio usuario cerró una sesión; o el servidor, al usarla: llevaba abierta más de `session.max_hours`, o la verificación en dos pasos es ahora obligatoria para la cuenta y no la tiene | `session_ip=`; si la cerró el servidor, `reason=max_age` o `reason=mfa_required` |
| `sessions_closed` | `info` | Se cerraron varias sesiones: las de un usuario (web o `sessions-close`), todas (*target* `*`), las seleccionadas (`selected`) o las inactivas (`idle>Nh`) | `count=`, y `kind=selected` o `kind=idle` con `hours=` |
| `api_token_created` | `info` | El usuario creó un token de API (en *Mi perfil*, o una aplicación al canjear su autorización: `flow=connect`; al entrar desde VS Code con la cuenta de Windows: `flow=connect-desktop`), recogió el que le preparó un administrador (`flow=offer`), o un administrador lo creó para una cuenta de servicio (`flow=service`) | `label=`, `prefix=`, `owner=` y `scope=`, el token (*target* = su nombre); `until=`, el último día que vale (`never`: no caduca); `flow=`, si no lo creó en *Mi perfil* |
| `api_token_offered` | `info` | Un administrador preparó un token de API para una persona (*Personas → Sesiones y tokens → Tokens → Nuevo token*, su ficha o la API), que tiene que recogerlo en *Mi perfil* | `label=`, `owner=` y `scope=`, el token, para quién es y su alcance; `until=`, el último día que valdrá (`never`: no caduca); `locked=yes` si su dueño no podrá cambiarlo; `note=`, el mensaje para su dueño |
| `api_token_offer_withdrawn` | `info` | Un token de API por recoger ya no se puede recoger: lo retiró un administrador, su dueño no lo quiso o pasaron los siete días | `label=`, `owner=` y `scope=`, el token, para quién era y su alcance, y `reason=admin`, `owner` o `late` |
| `app_authorized` | `info` | El usuario permitió a una aplicación (la extensión de VS Code) conectarse a su cuenta desde el navegador, o entró con ella con la cuenta de Windows; el token se crea al canjearlo (`api_token_created`) | `label=`, el equipo; con la cuenta de Windows, `method=` y `flow=desktop` |
| `api_token_rotated` | `info` | El usuario rotó un token de API (*Mi perfil*, o al conectar una aplicación eligiendo *Reutilizar uno de mis tokens*: `flow=connect`): uno nuevo con el mismo nombre, alcance y caducidad; el anterior deja de valer | `label=`, `prefix=`, `owner=` y `scope=`, el token nuevo (*target* = su nombre); `until=`, el último día que vale; `replaces=`, cómo empezaba el anterior; `flow=connect` si fue al conectar una aplicación |
| `api_token_revoked` | `info` | Token de API revocado por su usuario o por un admin (también *Revocar el token* de un equipo en *Seguridad → VS Code → Conexión*); o por el servidor, cuando una aplicación de escritorio vuelve a canjear el mismo token de Microsoft (`flow=connect-desktop`: el nuevo sustituye al anterior) o al eliminar la cuenta de su dueño | `label=`, `prefix=`, `owner=` y `scope=`, el token (cómo se llama, cómo empieza, de quién es y su alcance); `reason=`, por qué: `owner`, `admin`, `reconnected` o `account_deleted`; `note=`, el motivo que escribió; `flow=connect-desktop` |
| `api_token_expiry_changed` | `info` | Un administrador cambió cuándo caduca un token de API (*Personas → Sesiones y tokens → Tokens*, o la API) o si su dueño puede cambiarlo | `label=`, `prefix=`, `owner=` y `scope=`, el token (cómo se llama, cómo empieza, de quién es y su alcance); `from=` y `to=`, el último día que valía y el nuevo (`never`: no caduca); `locked=yes` o `no` si se fijó o se dejó de fijar; `note=`, el motivo |
| `api_token_disabled` | `info` | Un administrador dejó en pausa un token de API (*Personas → Sesiones y tokens → Tokens*, o la API): no vale hasta que se active | `label=`, `prefix=`, `owner=` y `scope=`, el token (cómo se llama, cómo empieza, de quién es y su alcance); `note=`, el motivo |
| `api_token_enabled` | `info` | Un administrador activó otra vez un token de API en pausa: vuelve a valer con el mismo secreto | `label=`, `prefix=`, `owner=` y `scope=`, el token (cómo se llama, cómo empieza, de quién es y su alcance); `note=`, el motivo |
| `api_token_expired` | `info` | Un token de API caducó, por su fecha o por `security.api_token_max_days` (lo apunta la tarea *Tokens de API caducados*) | `label=`, `prefix=`, `owner=` y `scope=`, el token (cómo se llama, cómo empieza, de quién es y su alcance), y `reason=date` o `reason=max_days` |
| `webdav_tested` | `info` | Un administrador probó WebDAV (*Seguridad → API y WebDAV → WebDAV → Probar la conexión*): una petición a su dirección, como un cliente | `result=` `error=` |
| `login_tested` | `info` | Un administrador probó una cuenta (*Seguridad → Inicio de sesión → Probar*): usuario y contraseña como en la página de inicio de sesión o con una forma concreta (las que lo permiten: locales, PAM, LDAP), sin entrar ni crear la cuenta (nunca la contraseña), o un inicio de sesión de prueba con un proveedor (*Probar SSO*: *objetivo* = la cuenta que trajo el proveedor), sin abrir sesión. Un usuario o una contraseña que no valen cuentan en el freno de intentos | `method=` (sin él, como en la página de inicio de sesión), `flow=sso` si fue un inicio de sesión de prueba, `result=` y `reason=`: `no_user`, `bad_password`, `not_allowed`, `unavailable`, `disabled`, `sso_only`, `method_off`, `nobody_creates` o `not_testable` (con un directorio LDAP, también `unreachable`, `service_bind`, `disabled_in_directory`, `password_expired`, `locked`, `not_permitted`, `no_username` u `other_person`; con SSO, el motivo del proveedor, `conflict`, `not_provisioned` o `disabled`) |
| `ip_banned` | `critical` | IP bloqueada (automática por infracciones o manual) | `trigger=auto` con `reason=` (la infracción; `trap`, un nombre trampa, en `name=`; `names`, muchos nombres que no existen), `count=` y `repeat_count=` si es reincidente (cuántos bloqueos automáticos antes en 30 días); o `trigger=manual` con `note=`, y `services=` si vale solo en esos servicios |
| `ip_unbanned` | `info` | IP desbloqueada (web o `ip-unban`) | `note=`, el motivo; con `ip-unban --all`, `count=` |
| `login_throttle_removed` | `info` | Un administrador quitó el freno por intentos fallidos de una dirección o de una cuenta (*Seguridad → Bloqueos → Ahora*: sus fallos, no un bloqueo de IP) | `kind=ip` o `kind=account` (el objetivo es la dirección o la cuenta), `kind=all` (`throttle-remove --all`: el objetivo es `*`) |
| `account_blocked` | `warning` | Una cuenta bloqueada un tiempo (*Seguridad → Bloqueos → Cuentas* o la API de administración): desactivada hasta su hora de vuelta (el objetivo es la cuenta) | `minutes=` (`0` = hasta desbloquearla) y `note=` |
| `account_unblocked` | `info` | Una cuenta bloqueada, desbloqueada: a mano o sola al llegar su hora (el objetivo es la cuenta) | `reason=expired` si volvió sola |
| `service_closed` | `warning` | Un servicio parado para todos durante un mantenimiento (*Sistema → Mantenimiento → Servicios* o la API de administración): WebDAV, la API o los enlaces para compartir contestan 503 `service_closed` | `until=` (la hora de vuelta) y `note=` |
| `service_opened` | `info` | Un servicio cerrado, abierto otra vez (el objetivo es el servicio) |  |
| `ip_ban_updated` | `info` | Se cambió cuánto dura un bloqueo, desde ahora (*Seguridad → Bloqueos*, botón *Duración*) | `minutes=` (`0` = para siempre) |
| `ip_ban_reviewed` | `info` | Un bloqueo automático marcado como revisado (botón *Revisado*) en *Seguridad → Bloqueos*: sigue bloqueado y deja de estar por revisar; quién lo revisó, en su fila y en el historial de la dirección |  |
| `ip_allowed` | `info` | IP o red añadida a la lista de permitidas | `note=` |
| `ip_allow_removed` | `info` | IP o red quitada de la lista de permitidas |  |
| `common_passwords_updated` | `info` | Nueva lista propia de contraseñas comunes (*Seguridad → Contraseñas*, `common-passwords` o la tarea *Lista de contraseñas comunes*); objetivo: los archivos (el nombre de cada uno, o el subido) | `source=download` (a mano: el botón *Descargar ahora*, *Ejecutar ahora* o la CLI), `upload` o `auto` (la tarea programada), y `count=` |
| `common_passwords_reset` | `info` | Se borró la lista propia de contraseñas comunes: vuelve la predeterminada |  |
| `audit_cleaned` | `critical` | Entradas de auditoría borradas por la retención | `count=` |
| `audit_exported` | `info` | Auditoría exportada a CSV o JSON | `format=` `count=` |
| `ip_rules_exported` | `info` | Lista de direcciones bloqueadas o permitidas descargada (*Seguridad → Bloqueos*) | `kind=ban` o `kind=allow`, `format=` `count=` |
| `accounts_exported` | `info` | Lista de cuentas frenadas o bloqueadas descargada (*Seguridad → Bloqueos*) | `format=` `count=` |
| `trash_exported` | `info` | Lo que hay en la papelera, por carpeta, descargado (*Sistema → Papelera*) | `format=` `count=` |
| `uploads_exported` | `info` | Lista de subidas a medias descargada (*Sistema → Archivos*) | `format=` `count=` |
| `backups_exported` | `info` | Lista de copias de seguridad descargada (no las copias) | `format=` `count=` |
| `duplicates_exported` | `info` | Lista de archivos duplicados descargada (*Buscar → Duplicados*) | `format=` `count=` |
| `vscode_extension_downloaded` | `info` | La extensión de VS Code descargada de StorageWeb (*target* = el archivo, `storageweb-sync-<versión>.vsix`) |  |
| `vscode_policies_downloaded` | `info` | Las plantillas de directivas de la extensión descargadas (*Seguridad → VS Code*) | `count=`, los archivos del .zip |
| `activity_exported` | `info` | Una persona exporta su *Mi actividad* (Mi perfil) | `format=` `count=` |
| `database_copied` | `info` | La base de datos se ha traído aquí con [`db-copy`](cli.md#db-copy) (en la de destino) | `rows=` |
| `db_vacuumed` | `info` | Base de datos compactada | `size_before=` `size_after=` |
| `finder_index_cleared` | `info` | Se vació el índice de búsqueda (*Sistema → Buscador*, en segundo plano) | `count=`, las filas quitadas |
| `duplicates_resolved` | `info` | «Quedarme con una» de *Buscar → Duplicados*: las otras copias de los archivos elegidos, a la papelera, o para siempre si su carpeta no tiene (en segundo plano; cada una deja además su `delete`) | `group_count=` `removed_count=` `trashed_count=` `error_count=` |
| `maintenance_ran` | `info` | Un administrador ejecutó ahora una tarea de mantenimiento (*Sistema → Mantenimiento*); se apunta al terminar | `task=` y lo que encontró, por ejemplo `task=trash_check checked=120 missing=0 adopted=0 leftover=0 places=3 skipped=0` (lo revisado, lo que ya no estaba, los huérfanos recuperados, los restos borrados, los sitios con papelera y los que no respondían) |
| `maintenance_scheduled` | `info` / `debug` | El programador ejecutó una tarea de mantenimiento (usuario `system`); se apunta al terminar. `info` si cambió algo o encontró algo que revisar; `debug` si todo estaba en orden (solo se guarda con `audit.min_level` en `debug`) | `task=` y lo que encontró, como en `maintenance_ran` |
| `maintenance_failed` | `error` | Una tarea de mantenimiento falló, a mano (quien la lanzó) o programada (usuario `system`) | `task=`, lo que llevaba y `error=` |
| `backup_created` | `info` | Copia de seguridad creada (web, automática o `storageweb backup-create`) | `trigger=`: `web`, `api`, `auto` (también `backup-create --scheduled`) o `cli`, y `removed_count=` si se eliminaron copias que la [retención](../administracion/sistema/copias.md#retencion) ya no guarda |
| `backup_downloaded` | `info` | Copia de seguridad descargada desde la web |  |
| `backup_deleted` | `info` | Copia de seguridad borrada desde la web | `reason=missing` si su archivo ya no estaba y solo se quitó de la lista |
| `backup_protected` | `info` | Copia de seguridad protegida, para que no se elimine sola |  |
| `backup_unprotected` | `info` | Copia de seguridad que deja de estar protegida |  |
| `backup_info_rebuilt` | `info` | Metadatos de una copia de seguridad (su `.tar.gz.json`) regenerados desde la web, leyéndola entera | `result=` `error=` |
| `backup_uploaded` | `info` | Copia de seguridad subida desde la web (de este u otro servidor) | `size=` |
| `backup_restored` | `critical` | Copia restaurada desde la web (en la base de datos restaurada) | `schema_from=` `schema_to=`, `safety=` (la copia previa) y `sessions_closed=`; por la CLI, `created_at=` y `version=` de la copia |
| `encryption_key_rotated` | `critical` | Clave de cifrado cambiada con `encryption-key-rotate` (*usuario* = `cli`) | `count=`, los secretos vueltos a cifrar (los de un mismo juego de ajustes cuentan como uno) |
| `backup_failed` | `error` | Falló una copia automática | `error=` |
| `audit_forward_tested` | `info` (`warning` si falla) | Suceso de prueba del reenvío al SIEM (*Seguridad → Auditoría → SIEM*) | `result=` `error=` |
| `notification_tested` | `info` (`warning` si falla) | Notificación de prueba de un canal (*Sistema → Notificaciones*), o *Probar la conexión* de Microsoft 365; *objetivo* = `email`, `teams`, `telegram`, `webhook`, `email:m365-check`, `telegram:check` (*Probar conexión* de Telegram, sin enviar nada) o `profile` (*Enviar una prueba* en *Mi perfil → Notificaciones*, a quien la pide) | `result=` `error=`; `kind=connection` si solo se probó la conexión, sin enviar nada; y `channel=` si la persona se envió una prueba (*objetivo* `profile`) |
| `mail_account_connected` | `info` | Alguien inició sesión con la cuenta de Microsoft 365 que envía el correo de las notificaciones (*Sistema → Notificaciones*; *objetivo* = la cuenta) | `client_id=`, el cliente con que inició sesión |
| `mail_account_disconnected` | `info` | Se desconectó esa cuenta: StorageWeb borra su token (*objetivo* = la cuenta) | `reason=client_changed` si se cambió la aplicación |
| `mail_app_unregistered` | `info` | El correo deja de usar una aplicación de Entra ID (*objetivo* = su id.): con una cuenta, la propia de iniciar sesión (vuelve el cliente público de Microsoft y la cuenta conectada se desconecta); con `app` en el detalle, la del modo aplicación (se borran tenant, cliente y secreto, y el correo se apaga si iba con ella) | `kind=app` si era la del modo aplicación |
| `backup_sent_offsite` | `info` | Copia enviada fuera del servidor (`maintenance.offsite_location`; *usuario* = `system` si es la automática, `cli` desde `storageweb backup-create`) | `to=`, la dirección de la carpeta, y `removed_count=` si se borraron copias antiguas de allí |
| `backup_offsite_failed` | `error` | No se pudo enviar la copia fuera del servidor (la del servidor sí se hizo) | `to=` `error=` |
| `backup_fetched` | `info` | Copia traída de la ubicación remota a este servidor, para restaurarla | `from=`, la dirección de la carpeta |
| `branding_logo_updated` | `info` | Logo propio subido | `name=`, el archivo |
| `branding_logo_removed` | `info` | Logo propio quitado |  |
| `branding_login_image_updated` | `info` | Imagen propia del inicio de sesión subida | `name=`, el archivo |
| `branding_login_image_removed` | `info` | Imagen propia del inicio de sesión quitada (vuelve la predeterminada) |  |
| `branding_link_image_updated` | `info` | Foto propia del fondo de la página de un enlace para compartir subida | `name=`, el archivo |
| `branding_link_image_removed` | `info` | Foto propia del fondo de la página de un enlace para compartir quitada |  |
| `settings_field_reset` | `info` | Un ajuste vuelve a su valor predeterminado (*Restablecer*) | `fields=`, la ruta del ajuste |
| `metrics_token_created` | `info` | Token nuevo de las métricas para Prometheus, generado en *Sistema → Monitorización → Acceso* (el de antes deja de valer; el token no se guarda en la auditoría) |  |
| `metrics_token_revoked` | `info` | Token de las métricas revocado: desde entonces solo leen las redes permitidas o, sin ellas, el propio servidor |  |
| `browse_layout_reset` | `info` | Un administrador devuelve el explorador de una persona (o de todas) a lo predeterminado, desde *Sistema → Archivos → Explorador* | `count=` si fue para todas (*target* `*`) |
| `browse_layout_updated` | `info` | Un administrador cambia el explorador de una persona (columnas, su orden, anchos, panel de detalles) desde *Sistema → Archivos → Explorador* | `browse=<columnas, en orden>`, `details=off` si plegó el panel y `widths=` cuántos anchos propios |
| `settings_reset` | `critical` | Ajustes web descartados (web o `settings-reset`) | `profile=` por la CLI |
| `system_report_downloaded` | `info` | Informe de *Sistema → Información* descargado (versión, máquina, base de datos, carpetas y componentes; sin secretos) | `format=txt` o `format=json` |
| `vulnerabilities_checked` | `info` | Comprobadas las bibliotecas instaladas contra PyPI, npm y OSV.dev (*Seguridad → Vulnerabilidades*: el botón *Comprobar ahora* o la comprobación automática, con *usuario* `system`; sale a internet) | `checked_count=` `vulnerable_count=` `advisory_count=` `behind_count=`, y `error=` si OSV.dev no contestó |
| `upload` | `info` | Archivo subido (también al copiar por la unidad de red) | `size=`, en bytes; `mode=shortcut` el acceso directo que deja *Quedarme con una* |
| `download` | `info` (`debug` en el visor) | Archivo descargado | `mode=view` si se abrió en el visor; `mode=zip` dentro de un ZIP; `mode=trash` desde la papelera |
| `link_created` | `info` | Se creó un enlace para compartir (*Compartir enlace* en el explorador); *target* `carpeta:/ruta` | `mode=` (`download` o `upload`), `days=`, `password=yes` y `max_downloads=` si los tiene |
| `link_revoked` | `info` | Se quitó un enlace: su dueño (*Mi perfil → Enlaces*) o un administrador (*Acceso → Enlaces para compartir*). No se borra: deja de funcionar y conserva su historial | `owner=` |
| `link_updated` | `info` | Se cambió un enlace activo desde la columna *Compartido* del explorador (su dueño o un administrador): cuánto dura, la contraseña, el límite de descargas o el mensaje; *target* `carpeta:/ruta` | Lo que cambió: `days=`, `password=yes` o `password=no`, `max_downloads=`… |
| `link_downloaded` | `info` | Alguien descargó con un enlace (sin cuenta: sin usuario) | `link=` (el inicio de su identificador), `owner=`, y `mode=zip` si fue una carpeta entera |
| `link_uploaded` | `info` | Alguien subió un archivo a un buzón | `link=` `owner=` `size=` |
| `link_password_failed` | `warning` | Contraseña equivocada al abrir un enlace (cuenta en el limitador de intentos y como infracción de la IP) | `link=` `owner=` |
| `link_cleaned` | `info` | La limpieza diaria borró enlaces revocados o caducados hace más de `links.keep_days` días (su historial sigue: filtro *Eliminados*) o historial más viejo que `links.history_keep_days` | `link_count=` `event_count=` |
| `link_activity_exported` | `info` | Se descargó en CSV el historial de un enlace (su dueño o un administrador) | `format=` `owner=` |
| `edit` | `info` | Archivo de texto editado y guardado desde el navegador (permiso *Editar archivos de texto*) | `size=`, el tamaño nuevo |
| `lock_released` | `info` | Se liberó, desde el explorador o la API, algo que un programa tenía en uso por la unidad de red: lo suyo o, un administrador, lo de otra persona. Que el programa lo suelte al cerrarlo no se apunta | `owner=`, quien lo tenía |
| `mkdir` | `info` | Carpeta creada | `mode=upload` si la creó la subida de una carpeta |
| `rename` | `info` | Archivo o carpeta renombrado (en su misma carpeta) | `to=`, el nombre nuevo |
| `move` | `info` | Archivo o carpeta movido a otra carpeta (*Mover a…*, arrastrar, la unidad de red, la API); el objeto es donde estaba | `to=`, a dónde fue (`carpeta:/ruta`); `reason=interrupted` si el servidor se cortó a mitad y se apunta después |
| `copy` | `info` | Archivo o carpeta copiado (*Copiar a…*, la unidad de red, la API); el objeto es la copia nueva | `from=`, de dónde viene (`carpeta:/ruta`) |
| `delete` | `info` | Archivo o carpeta eliminado: a la papelera si la hay en esa carpeta, o para siempre | `mode=trash` si fue a la papelera; `mode=forever` si se eligió *Eliminar para siempre*; `reason=replaced` lo que se sustituyó al mover o copiar encima (una carpeta por la unidad de red, `Overwrite: T`, o *Reemplazar* en la web, con `action=move` o `action=copy`) y la versión anterior de un documento que un programa guarda por la unidad de red; `reason=interrupted` si el servidor se cortó a mitad y se apunta después |
| `trash_restored` | `info` | Se restauró algo de la papelera, entero o solo algo de dentro de una carpeta (objetivo: dónde quedó) | `from=`, la ruta original, si se restauró con otro nombre o en otra carpeta (*Restaurar en otra carpeta…*) |
| `trash_purged` | `info` | Quien ve la papelera eliminó para siempre algo de ella, entero o solo algo de dentro de una carpeta (vaciar y la limpieza no dejan una por elemento: `trash_emptied`, `trash_cleaned`) | `reason=user` |
| `trash_emptied` | `info` | Alguien vació la papelera (lo que veía, o lo de una carpeta): una sola entrada, no una por elemento | `count=` y, si fue de una carpeta, `root_key=` (`home` o el `uid` de la compartida) |
| `trash_cleaned` | `info` | La limpieza de cada hora eliminó lo que llevaba demasiado tiempo en la papelera o lo más antiguo de una papelera que pasaba de su límite (también al borrar, si así se pasa); una sola entrada, no una por elemento | `old_count=` por tiempo y `oversize_count=` por tamaño |
| `integrity_changed` | `warning` | *Integridad*: un archivo cambió, apareció o desapareció fuera de StorageWeb (si bloquea, además `integrity_blocked`) | `kind=` (`modified`, `created`, `removed`), los tamaños (`size_before=` y `size_after=`) y las huellas SHA-256 enteras que se sepan, `sha256_before=` y `sha256_after=` |
| `integrity_mismatch` | `error` | *Integridad*: al verificarlo, su contenido ya no coincide con su huella (mismo tamaño y fecha) | `sha256_before=` `sha256_after=`, enteras |
| `integrity_mass_changed` | `critical` | *Integridad*: muchos archivos de una carpeta cambiados fuera de StorageWeb en poco tiempo (posible ransomware) | `count=` `since=` `until=` |
| `integrity_blocked` | `warning` | *Integridad*: un archivo queda **en cuarentena** (un caso nuevo que bloquea —cambiado o aparecido fuera, no coincide con su huella— con el bloqueo encendido); va aparte del aviso de lo que pasó (`integrity_changed`/`integrity_mismatch`), y se libera con `integrity_accepted` o `integrity_restored` | `kind=`, el tipo de caso |
| `integrity_refused` | `warning` | *Integridad*: alguien intentó usar algo en cuarentena (abrir, descargar, editar, mover, copiar, borrar, compartir…) y se le negó (`423`, o la página genérica de un enlace). Un mismo intento (persona —o IP, sin sesión—, archivo y vía) se apunta como mucho una vez cada 10 minutos: un cliente que sincroniza lo reintentaría sin parar | `action=` lo que quiso hacer, siempre con la vía: `action=download via=web`, `action=GET via=webdav`, `action=file_content via=api`, `action=public_download via=links`…; desde los trabajos en segundo plano, solo `action=move`, `copy` o `delete` |
| `integrity_accepted` | `info` | *Integridad*: un administrador dijo «Es correcto» (se libera el archivo) | `kind=`, el tipo de caso |
| `integrity_restored` | `info` | *Integridad*: el archivo volvió a ser el de antes del cambio (la misma huella o, sin ella, el mismo tamaño y fecha) y su caso se cerró solo (se libera el archivo) | `kind=`, el tipo de caso |
| `integrity_gone` | `info` | *Integridad*: el archivo de un caso abierto ya no está (lo borraron fuera de StorageWeb, o la carpeta entera): su caso se cierra solo. Si estaba movido y el índice lo encuentra en otro sitio, el caso se vuelve a abrir allí | `kind=`, el tipo de caso |
| `integrity_quarantined` | `info` | *Integridad*: un administrador puso una carpeta en cuarentena (*Poner una carpeta en cuarentena…*): lo que el índice tiene en ella queda bloqueado (casos *En cuarentena a mano*) hasta que se acepte. Una línea por carpeta | `count=`, los archivos |
| `integrity_downloaded` | `warning` | *Integridad*: un administrador con el permiso de cuarentena (rol *Analista de cuarentena*) descargó un archivo en cuarentena para analizarlo (además de su `download`) |  |
| `integrity_set_read_only` | `info` | *Integridad*: la carpeta de un cambio masivo puesta en solo lectura desde el aviso | `event_id=`, el número del aviso |
| `trash_missing` | `warning` | La comprobación diaria no encontró algo que la papelera tenía apuntado (alguien lo borró a mano): sale de ella | `uid=`, su identificador en `.sw-trash/` |
| `trash_adopted` | `info` | La comprobación diaria encontró en `.sw-trash/` algo que la papelera no tenía apuntado (p. ej. tras restaurar una copia de la base de datos) y lo vuelve a listar | `uid=`, su identificador en `.sw-trash/` |
| `folder_listed` | `debug` | Se listó una carpeta: el explorador (cada página o trozo de una carpeta grande) o la API. No las de la unidad de red (PROPFIND), que los clientes de sincronización repiten sin parar | `page=` `query=` `fragment=` |
| `search` | `debug` | Búsqueda por nombre (*target* = `raíz:/carpeta` o `*:/` en todas) | `query=` y `count=`, cuántos resultados |
| `favorite_added` | `debug` | Archivo o carpeta añadido a favoritos |  |
| `favorite_removed` | `debug` | Quitado de favoritos (con la estrella, el panel de detalle o la X de la lista) | `mode=list` si fue con la X de la lista |
| `favorite_added_by_admin` | `info` | Un administrador añade un favorito a otra persona (ficha del usuario); *objetivo* = la persona | `path=` (`carpeta:/ruta`) |
| `favorite_removed_by_admin` | `info` | Un administrador quita un favorito de otra persona; *objetivo* = la persona | `path=` (`carpeta:/ruta`) |
| `recent_removed` | `debug` | Quitado un archivo de *Recientes* (la X de su fila; solo de la lista, el archivo no se toca) |  |
| `recent_cleared` | `debug` | *Recientes* vaciado (solo la lista: ni los archivos ni la auditoría se tocan) | `count=` |
| `favorites_cleared_by_admin` | `info` | Un administrador quita todos los favoritos de otra persona; *objetivo* = la persona | `count=` |
| `upload_started` | `debug` | Empezó una subida por partes (la API o el explorador); al terminar, `upload` | `size=` |
| `upload_failed` | `warning` | Una subida por partes que no salió: el servidor rechazó una de sus peticiones (nombre no válido, demasiado grande, sin permiso, error al escribir…; la cuota llena es `quota_exceeded`) o el navegador la dio por perdida porque se cortó la conexión (lo cuenta él cuando puede, también más tarde). También, con `status=413`, un archivo que pasa del tamaño máximo en el formulario del explorador o en `POST /api/v1/files/…` | `status=` y `error=`; si lo contó el navegador, `reason=client` y `error=` |
| `upload_discarded` | `info` | Un administrador descartó una subida a medias de otra persona (*Sistema → Archivos*, pestaña *Subidas*): se borra lo que llevaba; las que descarta la tarea *Subidas a medias* no se apuntan aquí | `size=` `owner=` |
| `download_cut` | `warning` | Una descarga (archivo, ZIP, unidad de red o enlace para compartir) cortada a mitad porque dejó de poder hacerse: se comprueba cada 30 segundos mientras se envía | `reason=`: `account_disabled`, `signed_out` (sesión cerrada), `token_invalid` (token revocado o caducado), `no_access` (ya no tiene la carpeta), `no_permission`, `hidden` (la ruta pasó a estar oculta) o, en un enlace (con `link=` y `owner=`), `link_closed` (revocado o caducado) |
| `quota_exceeded` | `warning` | Algo no se subió, copió, movió o guardó porque no cabía en la cuota de la carpeta | `size=`, y `action=` (`edit`, `copy`, `move`) si no fue una subida |

**Por dónde y con qué programa.** Lo que no se hace desde la web lo dice al final de su detalle: `via=webdav` (la unidad de red), `via=vscode` (la extensión de VS Code, que se presenta en su cabecera `X-StorageWeb-Agent`) o `via=api` (la API). Lo de un enlace para compartir lo dice su acción (`link_downloaded`, `link_uploaded`…). Si se usó un token de API, detrás va `token="<nombre del token>"`. Por ejemplo, una subida de 1532 bytes desde VS Code es `size=1532 via=vscode token="Visual Studio Code (PORTATIL-ANA)"` (el nombre que pone la extensión al conectarse), y una desde el Explorador de Windows con otro token, `size=1532 via=webdav token="Disco Z"`. Lo de la extensión sigue contando como suyo en *Seguridad → VS Code → Ahora* aunque el token sea uno hecho a mano o ya no exista. Con la contraseña de la cuenta no hay token y el detalle no lo lleva. Pon a cada token un nombre que diga dónde se usa.

Listar carpetas por la unidad de red (`PROPFIND`) no se registra: los clientes lo hacen continuamente. La primera sincronización de VS Code de cada sesión sube y borra un archivo de prueba `.storageweb-probe-…`.

## Cuánto se guarda

De forma predeterminada, **siempre**: la tabla crece mientras no se le ponga un plazo. Con `maintenance.audit_keep_days` (en días; `0` = siempre), la tarea diaria *Retención de la auditoría* elimina lo más antiguo. Para no esperar a la tarea, *Eliminar las antiguas ahora* en [*Seguridad → Auditoría*](../administracion/seguridad/auditoria.md), o `POST /api/v1/admin/audit/cleanup`. En los tres casos queda `audit_cleaned`, con cuántas.
