# Registro de auditoría

Cada acción relevante se guarda en la tabla `audit_log`. Se puede consultar en *Seguridad → Auditoría*, filtrando por usuario, acción y nivel, o con `storageweb-admin audit`.

![Seguridad → Auditoría](../img/admin/auditoria.webp)

| Campo | Contenido |
|---|---|
| `ts` | Fecha y hora en UTC (ISO 8601) |
| `username` | Usuario que hace la acción, con el nombre que tenía entonces (en Entra ID, su UPN; `cli` para comandos de administración, `system` para lo que hace StorageWeb solo) |
| `user_uid` | La cuenta de quien la hace: sigue siendo la misma aunque se renombre (vacío para un usuario que no existe; `system` y `cli` tienen uno fijo, `00000000-0000-1000-8000-000000000001` y `…0002`) |
| `action` | Tipo de evento (tabla siguiente) |
| `target` | Objeto afectado: `raíz:/ruta` en archivos, nombre de usuario o fichero de copia |
| `target_uid` | La cuenta a la que le pasa la acción: la que cambia un administrador (objetivo = su nombre), la que se añade o se quita de un grupo (detalle = su nombre) o la dueña de un enlace (`owner=` en el detalle) |
| `ip` | IP del cliente (real si `server.behind_proxy` está activo detrás de un proxy) |
| `detail` | Información adicional |
| `level` | Nivel del evento: `debug`, `info`, `warning`, `error` o `critical` (ver *Niveles*) |

Las cuentas (`user_uid`, `target_uid`) se guardan al escribir el evento, cuando el nombre aún es de esa cuenta. Por eso la página enseña a cada persona con su **nombre visible de ahora** (su cuenta, al pasar el ratón; una cuenta ya eliminada, con el nombre guardado), y filtrar por una persona, *Mi actividad* y su ficha incluyen lo que hizo con un nombre anterior (el UPN de Entra ID puede cambiar). El CSV y el SIEM llevan lo guardado tal cual: el nombre de entonces y las cuentas.

## Niveles

Cada evento tiene un nivel, según su acción (columna *Nivel* de la tabla de acciones; `storageweb/audit_levels.py`):

| Nivel | Qué es | Ejemplos |
|---|---|---|
| `debug` | Consultas y preferencias | Listar una carpeta, buscar, abrir en el visor, favoritos, tema e idioma |
| `info` | Lo que se hace normalmente | Entrar y salir, subir, descargar, editar, crear, renombrar, cambiar ajustes |
| `warning` | Intentos rechazados y pruebas que fallan | Contraseña o código erróneo, acceso denegado, CSRF no válido, cuota llena |
| `error` | Fallos del sistema | Una copia automática que no se hizo o no se pudo enviar fuera del servidor |
| `critical` | Incidentes de seguridad y cambios que no se deshacen | Bloqueo por intentos, IP bloqueada, restaurar una copia, borrar un usuario, purgar la auditoría |

- **Qué se guarda:** *Seguridad → Auditoría → Ajustes → Guardar en la auditoría desde el nivel* (`audit.min_level`). De serie, `debug`: **todo**. Subirlo a `info` deja fuera las consultas, que son la mayoría de los eventos.
- **Qué se reenvía al SIEM:** `audit.forward_min_level` (de serie, `info`), en la misma página. La severidad del mensaje syslog sale del nivel (`debug` 7, `info` 6, `warning` 4, `error` 3, `critical` 2) y en CEF también (1, 3, 6, 8 y 10).
- **Consultarlos:** en *Seguridad → Auditoría* cada evento lleva su nivel y se puede filtrar «desde un nivel» (por ejemplo, *Aviso y superiores*); la exportación CSV incluye la columna `level`.

## Acciones

| Acción | Nivel | Cuándo | `detail` |
|---|---|---|---|
| `login` | `info` | Inicio de sesión correcto | Origen: `local`, `pam` o la clave de un proveedor OAuth2 / OIDC (`oidc-<uid>`, también Entra ID); con verificación en dos pasos, `+totp` (código de la aplicación), `+passkey` o `+recovery` (código de recuperación): `local+totp`; por un proveedor, `oidc-<uid>+mfa` si pidió el segundo paso y `oidc-<uid>+no-mfa` si no (su claim `amr`; sin él, solo `oidc-<uid>`) |
| `login_failed` | `warning` | Contraseña incorrecta, error del proveedor SSO o credenciales de la unidad de red no válidas | `oidc-<uid>:<código>` o `saml-<uid>:<código>` en SSO (`invalid_state`, `invalid_signature`, `invalid_issuer`, `invalid_nonce`, `unreachable`…; con SAML de Entra ID, `other_certificate`: firmada con un certificado de la aplicación que no es el que está en uso, ver *SAML 2.0*); en WebDAV, `webdav:bad_token`, `webdav:bad_password`, `webdav:password_not_allowed` (se usó la contraseña de la cuenta sin estar admitida) `webdav:mfa_requires_token` (contraseña correcta de una cuenta con verificación en dos pasos: en la unidad de red solo valen tokens), `webdav:token_expired` (token caducado), `webdav:network_not_allowed` (un token de administración desde fuera de `security.admin_token_networks`) o `webdav:account_disabled` (token o contraseña buenos de una cuenta desactivada); `account_disabled` en la página de entrada (contraseña buena de una cuenta desactivada: no cuenta como intento fallido); `oidc-<uid>:desktop:<motivo>` si VS Code manda un token de Microsoft que no vale (`invalid_token`, `expired`, `client`, `tenant`…) |
| `login_blocked` | `critical` | Intento durante un bloqueo por intentos fallidos (de la IP, o de la cuenta al llegar a `security.account_lockout_failures`) | `wait=<segundos>` que faltan; `mfa wait=…` si fue al escribir el código del segundo paso |
| `login_wait` | `warning` | Intento que llega antes de tiempo tras unos fallos de esa cuenta (cada fallo hace esperar el doble: 1 s, 2 s, 4 s… hasta un minuto). Se rechaza sin mirar la contraseña y no cuenta como fallo | `wait=<segundos>` que faltaban; `mfa wait=…` en el segundo paso |
| `mfa_enrolled` | `info` | Verificación en dos pasos activada (el primer factor de la cuenta) | `self` (desde *Mi perfil*) o `forced` (la política la exigía y se configuró al iniciar sesión), seguido de ` passkey` si fue con una passkey |
| `mfa_enrol_started` | `debug` | Empezó a configurar la verificación en dos pasos en *Mi perfil* (aún sin activar) |  |
| `mfa_failed` | `warning` | Código o passkey del segundo paso rechazados (cuenta como intento fallido) | `stage=verify` (código al entrar), `passkey` (passkey al entrar), `enrol` (al activarla o añadir una passkey) o `manage` (al cambiarla en *Mi perfil*), y `error=empty`, `bad_code` o, con una passkey, la comprobación que falló (`signature_does_not_verify`, `challenge_does_not_match`, `no_challenge`, `unknown_credential`…) |
| `mfa_recovery_used` | `info` | Se gastó un código de recuperación | `left=<los que quedan>` |
| `mfa_recovery_regenerated` | `info` | Juego nuevo de códigos de recuperación (los anteriores dejan de valer) | |
| `mfa_disabled` | `warning` | Verificación en dos pasos desactivada por su dueño | `self` (todo: app, passkeys y códigos) o `self app` (solo la app de códigos) |
| `passkey_added` | `info` | Passkey añadida a la cuenta (objetivo: su nombre) | |
| `passkey_renamed` | `info` | Passkey renombrada (objetivo: el nombre nuevo) | `from=<nombre anterior>` |
| `passkey_removed` | `warning` | Passkey quitada por su dueño (objetivo: su nombre) | |
| `mfa_reset_by_admin` | `critical` | Un administrador (o `cli`, con `mfa-reset`) quitó la verificación en dos pasos de otra cuenta | |
| `login_denied` | `warning` | Cuenta de un proveedor SSO rechazada (tenant, grupo, conflicto, no dada de alta, desactivada), también al entrar desde VS Code con la cuenta de Windows | `oidc-<uid>:<motivo>` (`tenant`, `not_allowed`, `claims`, `conflict`…); desde VS Code, `oidc-<uid>:desktop:<motivo>` |
| `logout` | `info` | Cierre de sesión | `oidc-<uid>:frontchannel` si la cerró el proveedor (Microsoft) (cierre de sesión de canal frontal) |
| `login_cancelled` | `info` | Se canceló el inicio de sesión cuando pedía el código del segundo paso | `mfa` |
| `csrf_rejected` | `warning` | Formulario rechazado: el token CSRF faltaba o no valía (una página abierta hace mucho, o una petición falsificada desde otra web) | Método HTTP |
| `access_denied` | `warning` | Alguien con sesión pidió algo sin permiso (escribir en una carpeta de solo lectura, una acción que su rol no tiene, la administración sin ser administrador). *target* = la ruta pedida | Método y motivo |
| `user_provisioned` | `info` | Usuario de un proveedor SSO creado automáticamente | `oidc-<uid>:<rol>` |
| `user_linked` | `info` | Usuario de Entra dado de alta antes, vinculado en su primer login | |
| `user_imported` | `info` | Persona importada del directorio (*Personas → Usuarios → Importar de Microsoft Entra ID*) antes de que entre, o enlazada con la cuenta que se dio de alta antes a mano | `<método>:<rol> created` o `<método>:<rol> linked` |
| `role_changed` | `info` | Rol recalculado en el login o en la revisión periódica a partir de `role_mappings` | `anterior->nuevo (oidc-<uid>)` o `(oidc-<uid>:directory)` |
| `user_renamed` | `info` | Cuenta de Entra renombrada al entrar porque cambió su UPN | `anterior -> nuevo`, y `home moved` (carpeta personal renombrada) o `home kept` (se conserva la antigua como ruta propia) |
| `user_rename_failed` | `warning` | No se pudo renombrar: el nombre nuevo ya es de otra cuenta (`taken`), le daría la carpeta personal de otra (`folder`), o las carpetas compartidas que la nombran están fijadas en `config.json` | Motivo |
| `directory_synced` | `info` | Revisión periódica de las cuentas contra el directorio de su método de inicio de sesión que cambió algo | Recuento: revisadas, desactivadas, reactivadas, actualizadas, sin respuesta, grupos |
| `user_created` | `info` | Alta de usuario desde la web | `origen:rol` |
| `user_updated` | `info` | Edición de usuario desde la web | Rol y estado (`role=… enabled=…`); la contraseña va aparte, en `password_reset_by_admin` |
| `user_deleted` | `critical` | Baja de usuario desde la web | |
| `user_disabled` | `info` | Cuenta desactivada desde la web (botón *Desactivar*) o por la revisión contra Entra ID (*usuario* = `system`) | Origen de la cuenta, o `oidc-<uid>:deleted` / `oidc-<uid>:disabled` / `oidc-<uid>:not_allowed` y las sesiones cerradas |
| `user_enabled` | `info` | Cuenta activada de nuevo desde la web, o sola cuando Entra ID la vuelve a dejar entrar | Origen de la cuenta, o `oidc-<uid>:directory` / `oidc-<uid>:signin` |
| `group_created` | `info` | Alta de grupo (también al clonar, al importar de Entra ID o al dar de alta uno detectado) | `origen:grupo externo`, y ` copy=<grupo>` al clonar o ` import` al importar |
| `group_enabled` | `info` | Grupo activado de nuevo (*Personas → Grupos*) | |
| `group_disabled` | `info` | Grupo desactivado: se conserva, pero no da carpetas, rol ni cuota a sus miembros | |
| `group_updated` | `info` | Edición de grupo | `origen:grupo externo` |
| `group_role_changed` | `info` | Cambió el rol que un grupo da a sus miembros (*Personas → Grupos*) | La clave del rol, o `-` si ya no da ninguno |
| `role_created` | `info` | Se creó un rol propio (*Acceso → Roles*) | Sus permisos, separados por comas |
| `role_updated` | `info` | Se cambió un rol propio | Sus permisos, separados por comas |
| `role_deleted` | `info` | Se borró un rol propio: sus personas pasan a Usuario y sus grupos dejan de dar rol | `users=N groups=N` |
| `group_deleted` | `info` | Baja de grupo | |
| `group_member_added` | `info` | Usuario añadido a mano a un grupo (*target* = grupo) | Usuario |
| `group_member_removed` | `info` | Usuario quitado de un grupo (*target* = grupo) | Usuario |
| `group_access_updated` | `info` | Cambios guardados en la matriz de accesos | `grupo@carpeta=nivel, …` |
| `share_created` | `info` | Carpeta compartida creada en *Acceso → Carpetas compartidas* (*target* = carpeta) | Ruta |
| `share_updated` | `info` | Carpeta compartida guardada (nombre, ruta o quién entra) | `quién=nivel, …` |
| `share_deleted` | `info` | Carpeta compartida quitada (los archivos se quedan en el servidor) | Ruta |
| `location_created` | `info` | Ubicación de almacenamiento creada en *Sistema → Almacenamiento* (*target* = ubicación) | Dirección (`s3://…`, `\servidor
ecurso`) |
| `location_updated` | `info` | Ubicación de almacenamiento guardada | Dirección |
| `location_tested` | `info` (`warning` si falla) | Prueba de conexión de una ubicación | `ok` o el error |
| `location_deleted` | `info` | Ubicación quitada (los archivos se quedan donde estaban) | Dirección |
| `location_maintenance` | `warning` | Ubicación puesta en mantenimiento: sus carpetas no se abren y no se conecta a ella (también las de config.json) | El mensaje y `until=` (la hora de vuelta), si los hay |
| `location_read_only` | `info` | Ubicación puesta en solo lectura por ahora | El mensaje y `until=`, si los hay |
| `location_browsed` | `info` | Un administrador abre una carpeta de una ubicación en *Almacenamiento externo → Explorar* (*target* = ubicación) | La ruta (`/` = la raíz) |
| `location_folder_deleted` | `warning` | Carpeta de una ubicación que no usaba ninguna carpeta de StorageWeb, borrada para siempre desde *Explorar* (*target* = `ubicación:ruta`) | Lo que se sabía que ocupaba (`+` = al menos) |
| `credential_created` | `info` | Credencial creada en *Seguridad → Credenciales* (también *Guardarla como credencial* desde una ubicación; *target* = credencial) | Su tipo (`password`, `ssh_key`…) y `from=` la ubicación de la que salió |
| `credential_changed` | `info` | Credencial guardada | `secret` si cambió lo que la hace entrar; `details` si solo el nombre, la descripción o la fecha |
| `credential_deleted` | `info` | Credencial quitada (no la usaba nada) | Su tipo |
| `credential_linked` | `info` | Un sitio pasa a entrar con la credencial | `location=`, `ldap=`, `smtp=`, `oidc=` o `m365=` y su nombre |
| `credential_tested` | `info` (`warning` si no entra en alguno) | *Probar en todas* o *Probar con lo escrito* (sin guardar: `draft:`) | `ok` o `N/M fail` |
| `disk_browsed` | `info` | Un administrador abre una carpeta del disco del servidor en *Almacenamiento → Disco del servidor → Explorar* (solo lectura; *target* = la carpeta) | |
| `location_enabled` | `info` | Ubicación activa otra vez (a mano; pasada la hora de vuelta lo está sola, sin entrada) | |
| `profile_updated` | `info` | El usuario guarda su perfil | Campos guardados |
| `preference_changed` | `debug` | Cambio de tema o de idioma (desde el menú; también antes de entrar), de las piezas del Inicio o de los avisos personales | `theme=<tema>` o `locale=<idioma>`; las piezas del [Inicio](../uso/inicio.md), `home=<piezas, en orden>` o `home=default` (*Restablecer*); las [notificaciones](../uso/cuenta.md#notificaciones) que quiere, por canal: `email=<avisos> telegram=<avisos> via=<canales encendidos>` (`-` si ninguno) |
| `telegram_linked` | `info` | La persona vinculó su Telegram en *Mi perfil → Notificaciones* (sus [avisos personales](../uso/cuenta.md#notificaciones) pueden llegar allí) | El nombre del chat |
| `telegram_unlinked` | `info` | La persona desvinculó su Telegram | |
| `alert_snoozed` | `debug` | Un administrador pospuso un aviso del Resumen (vista *Pendientes*); *target* la clave del aviso | Cuántos días (`7d`) |
| `alert_unsnoozed` | `debug` | Un administrador volvió a enseñar un aviso que había pospuesto; *target* la clave del aviso | |
| `password_changed` | `info` | El usuario cambia su contraseña desde su perfil | |
| `password_reset_by_admin` | `warning` | Un administrador pone una contraseña nueva a otra cuenta (*Cambiar contraseña* en *Personas*); se cierran sus sesiones | `sessions_closed=<n>` |
| `password_change_failed` | `warning` | Intento de cambio de contraseña con la contraseña actual incorrecta | |
| `settings_updated` | `info` | Ajustes web guardados | Sección (`general`, `auth`…) |
| `oidc_provider_added` | `info` | Un administrador da de alta un proveedor OAuth2 / OIDC (*Seguridad → Inicio de sesión → Añadir SSO*), apagado | `oidc-<uid>:<plantilla>`: `oidc-c4d8a2f1-…:google` |
| `ldap_provider_added` | `info` | Un administrador da de alta un directorio LDAP o Active Directory (*Seguridad → Inicio de sesión → LDAP / AD*), apagado | `ldap-<uid>:<plantilla>`: `ldap-5a3c7e1b-…:ad` |
| `ldap_provider_removed` | `info` | Un administrador quita un directorio LDAP (solo sin cuentas ni grupos suyos) | `ldap-<uid>` |
| `ldap_tested` | `info` | Un administrador prueba la conexión con un directorio LDAP (*Probar conexión*: llegar, la cuenta de servicio, encontrar personas y grupos), sin que nadie entre: el guardado o, al darlo de alta, lo escrito | `ldap-<uid>:ok`, `ldap-<uid>:problems` o `draft:ok`/`draft:problems` |
| `saml_provider_added` | `info` | Un administrador da de alta un proveedor SAML 2.0 (*Añadir SSO*, eligiendo SAML), apagado | `saml-<uid>:<plantilla>`: `saml-5a3c7e1b-…:adfs` |
| `saml_provider_removed` | `info` | Un administrador quita un proveedor SAML (solo sin cuentas ni grupos suyos) | `saml-<uid>` |
| `saml_metadata_read` | `info` | Un administrador relee o sube los metadatos de un proveedor SAML (su certificado nuevo, sus direcciones) | `saml-<uid>` |
| `saml_entra_registered` | `info` | Un administrador registra desde StorageWeb la aplicación SAML de un proveedor SAML de Entra ID (*Regístrala por mí*): aplicación empresarial en modo SAML, su certificado de firma y sus metadatos leídos (*target* = Client ID) | Tenant |
| `saml_entra_cert_renewed` | `info` | Un administrador crea un certificado de firma nuevo, ya activo, en la aplicación SAML de Entra ID de un proveedor SAML (*Renovar el certificado en Entra ID*), y se releen sus metadatos (*target* = Client ID) | Nueva caducidad |
| `signin_diagnostics_cleared` | `info` | Un administrador borra lo que guardó un proveedor de inicio de sesión en su última entrada (*Diagnóstico → Borrar lo guardado*) | `oidc-<uid>` o `saml-<uid>` |
| `oidc_provider_removed` | `info` | Un administrador quita un proveedor OAuth2 / OIDC (solo sin cuentas ni grupos suyos) | `oidc-<uid>` |
| `entra_app_registered` | `info` | Aplicación creada en Entra ID con *Registrar en Entra ID* o, para el correo de las notificaciones, *Registrar la aplicación en Entra ID* (*target* = Client ID) | Tenant, o `notifications` |
| `entra_app_repaired` | `info` | *Reparar automáticamente* revisó la aplicación de Entra ID (la del inicio de sesión, la SAML de un proveedor SAML o, con detalle `notifications…`, la del correo de las notificaciones) y arregló lo que faltaba | Lo arreglado (o `-` si nada) |
| `entra_app_register_failed` | `warning` | Falló el registro automático en Entra ID | Motivo |
| `entra_secret_rotated` | `info` | Secreto de Entra ID renovado con *Renovar secreto*, el del inicio de sesión o el de la aplicación de correo de las notificaciones (*target* = Client ID) | Nueva caducidad |
| `entra_groups_granted` | `info` | Se concedió `Group.Read.All` a la aplicación (*target* = Client ID) |  |
| `entra_tested` | `info` (`warning` si falla) | Comprobación de la conexión con Entra ID (*Probar la conexión*): la de un Entra ID con OpenID Connect o, sin iniciar sesión, la aplicación de un proveedor SAML de Entra ID | `ok` o `problems`; con un proveedor SAML de Entra ID, `ok; saml-<uid>` |
| `entra_flow_started` | `info` | Empezó un inicio de sesión con Microsoft para registrar, reparar o dar permisos a la aplicación, o para el correo de las notificaciones (*target* = Client ID) | `register`, `rotate`, `repair`, `grant_groups`, `notifications-register` o `notifications-connect` |
| `entra_flow_cancelled` | `info` | Se canceló ese inicio de sesión con Microsoft | El mismo tipo |
| `session_closed` | `info` | Un admin o el propio usuario cerró una sesión; o el servidor, al usarla: llevaba abierta más de `session.max_hours`, o la verificación en dos pasos es ahora obligatoria para la cuenta y no la tiene | IP de la sesión; si la cerró el servidor, `max_age` o `mfa_required` |
| `sessions_closed` | `info` | Se cerraron varias sesiones: las de un usuario (web o `sessions-close`), todas (*target* `*`), las seleccionadas (`selected`) o las inactivas (`idle>Nh`) | Número de sesiones |
| `api_token_created` | `info` | El usuario creó un token de API (en *Mi perfil*, o una aplicación al canjear su autorización: detalle `connect`; al entrar desde VS Code con la cuenta de Windows: `connect-desktop`) | Nombre del token |
| `app_authorized` | `info` | El usuario permitió a una aplicación (la extensión de VS Code) conectarse a su cuenta desde el navegador, o entró con ella con la cuenta de Windows; el token se crea al canjearlo (`api_token_created`) | Nombre del equipo; con la cuenta de Windows, `oidc-<uid>:desktop` |
| `api_token_rotated` | `info` | El usuario rotó un token de API (*Mi perfil*, o al conectar una aplicación eligiendo *Reutilizar uno de mis tokens*: detalle `connect`): uno nuevo con el mismo nombre, alcance y caducidad; el anterior deja de valer | Nombre del token |
| `api_token_revoked` | `info` | Token de API revocado por su usuario o por un admin (también *Revocar el token* de un equipo en *Seguridad → VS Code → Conexión*); o por el servidor, cuando una aplicación de escritorio vuelve a canjear el mismo token de Microsoft (detalle `connect-desktop`: el nuevo sustituye al anterior) | Nombre del token |
| `webdav_checked` | `info` | Un administrador probó WebDAV (*Seguridad → API y WebDAV → WebDAV → Probar la conexión*): una petición a su dirección, como un cliente | `ok` o `error=<qué pasó>` |
| `login_tested` | `info` | Un administrador probó una cuenta (*Seguridad → Inicio de sesión → Probar*): usuario y contraseña como en la página de entrada o con una forma concreta (las que lo permiten: locales, PAM), sin entrar ni crear la cuenta (nunca la contraseña), o una entrada de prueba con un proveedor (*Probar SSO*: *objetivo* = la cuenta que trajo el proveedor), sin abrir sesión. Un usuario o una contraseña que no valen cuentan en el freno de entradas | `<forma>:<resultado>`: la forma (`login` = como en la página de entrada, o `local`, `pam`…) y `ok`, `no_user`, `bad_password`, `not_allowed`, `unavailable`, `disabled`, `sso_only`, `method_off`, `nobody_creates` o `not_testable` (con un directorio LDAP, también `unreachable`, `service_bind`, `disabled_in_directory`, `password_expired`, `locked`, `not_permitted`, `no_username` u `other_person`): `login:ok`, `pam:not_allowed`; con SSO, `<forma>:sso:<resultado>` (`ok`, `error`, el motivo del proveedor, `conflict`, `not_provisioned`, `disabled`): `oidc-<uid>:sso:ok` |
| `ip_banned` | `critical` | IP bloqueada (automática por infracciones o manual) | `auto:<tipo>:<n>` (faltas), `auto:trap:<nombre>` (un nombre trampa), `auto:names:<n>` (probó muchos nombres que no existen), con `:repeat<n>` si es reincidente (cuántos bloqueos automáticos antes en 30 días), o `manual:<motivo>` (con ` services=dav,api…` si vale solo en esos servicios) |
| `ip_unbanned` | `info` | IP desbloqueada (web o `ip-unban`) |  |
| `login_throttle_released` | `info` | Un administrador quitó el freno por intentos fallidos de una dirección o de una cuenta (*Seguridad → Bloqueos → Ahora*: sus fallos, no un bloqueo de IP) | `ip` o `account` (el objetivo es la dirección o la cuenta), `all` (`throttle-release --all`: el objetivo es `*`) |
| `account_blocked` | `warning` | Una cuenta bloqueada un tiempo (*Seguridad → Bloqueos → Cuentas* o la API de administración): desactivada hasta su hora de vuelta (el objetivo es la cuenta) | `minutes=<n>` (`0` = hasta desbloquearla) y el motivo |
| `account_unblocked` | `info` | Una cuenta bloqueada, desbloqueada: a mano o sola al llegar su hora (el objetivo es la cuenta) | `expired` si volvió sola |
| `service_closed` | `warning` | Un servicio parado para todos durante un mantenimiento (*Sistema → Mantenimiento → Servicios* o la API de administración): WebDAV, la API o los enlaces públicos contestan 503 `service_closed` | El servicio (`dav`, `api`, `links`; también el objetivo), `until=` (la hora de vuelta) y el motivo, si los hay |
| `service_opened` | `info` | Un servicio cerrado, abierto otra vez (el objetivo es el servicio) |  |
| `ip_ban_changed` | `info` | Se cambió cuánto dura un bloqueo, desde ahora (*Seguridad → Bloqueos*, botón *Duración*) | `minutes=<n>` (`0` = para siempre) |
| `ip_ban_reviewed` | `info` | Un bloqueo automático marcado como revisado (botón *Revisado*) en *Seguridad → Bloqueos*: sigue bloqueado y deja de estar por revisar; quién lo revisó, en su fila y en el historial de la dirección |  |
| `ip_allowed` | `info` | IP o red añadida a la lista blanca | Nota |
| `ip_allow_removed` | `info` | IP o red quitada de la lista blanca |  |
| `password_list_updated` | `info` | Nueva lista propia de contraseñas comunes (*Seguridad → Contraseñas*, `password-list` o la tarea *Lista de contraseñas comunes*); objetivo: los ficheros (el nombre de cada uno, o el subido) | `download` (a mano: el botón *Descargar ahora*, *Ejecutar ahora* o la CLI), `upload` o `auto` (la tarea programada), y `count=` las contraseñas que tiene la lista |
| `password_list_reset` | `info` | Se borró la lista propia de contraseñas comunes: vuelve la predeterminada |  |
| `audit_purged` | `critical` | Entradas de auditoría borradas por la retención | Número de entradas |
| `audit_exported` | `info` | Auditoría exportada a CSV | Número de filas |
| `ip_rules_exported` | `info` | Lista de direcciones bloqueadas o permitidas descargada (*Seguridad → Bloqueos*) | `ban` o `allow`, formato y cuántas (`ban csv 12`) |
| `accounts_exported` | `info` | Lista de cuentas frenadas o bloqueadas descargada (*Seguridad → Bloqueos*) | Formato y cuántas (`csv 40`) |
| `trash_exported` | `info` | Lo que hay en la papelera, por carpeta, descargado (*Sistema → Papelera*) | Formato y cuántas carpetas (`csv 12`) |
| `uploads_exported` | `info` | Lista de subidas a medias descargada (*Sistema → Archivos*) | Formato y cuántas (`csv 3`) |
| `backups_exported` | `info` | Lista de copias de seguridad descargada (no las copias) | Formato y cuántas (`csv 14`) |
| `duplicates_exported` | `info` | Lista de archivos duplicados descargada (*Buscar → Duplicados*) | Formato y cuántos (`csv 30`) |
| `vscode_extension_downloaded` | `info` | La extensión de VS Code descargada de StorageWeb | El fichero (`storageweb-sync-<versión>.vsix`) |
| `vscode_policies_downloaded` | `info` | Las plantillas de directivas de la extensión descargadas (*Seguridad → VS Code*) | Cuántos ficheros lleva el .zip (`4 files`) |
| `activity_exported` | `info` | Una persona exporta su *Mi actividad* (Mi perfil) | Formato y cuántas entradas (`csv 120`) |
| `db_vacuum` | `info` | Base de datos compactada | Tamaño antes→después (bytes) |
| `search_index_cleared` | `info` | Se vació el índice de búsqueda (*Sistema → Buscador*, en segundo plano) | Filas quitadas |
| `duplicates_resolved` | `info` | «Quedarme con una» de *Buscar → Duplicados*: las otras copias de los archivos elegidos, a la papelera (en segundo plano; cada una deja además su `delete`) | `groups=<grupos> removed=<quitadas> trash=<a la papelera> errors=<fallos>` |
| `maintenance_run` | `info` | Un administrador ejecutó ahora una tarea de mantenimiento (*Sistema → Mantenimiento*); se apunta al terminar | `task=` y lo que encontró, por ejemplo `task=trash_check checked=120 missing=0 adopted=0 leftover=0 places=3 skipped=0` (lo revisado, lo que ya no estaba, los huérfanos recuperados, los restos borrados, los sitios con papelera y los que no respondían) |
| `maintenance_scheduled` | `info` / `debug` | El programador ejecutó una tarea de mantenimiento (usuario `system`); se apunta al terminar. `info` si cambió algo o encontró algo que revisar; `debug` si todo estaba en orden (solo se guarda con `audit.min_level` en `debug`) | `task=` y lo que encontró, como en `maintenance_run` |
| `maintenance_failed` | `error` | Una tarea de mantenimiento falló, a mano (quien la lanzó) o programada (usuario `system`) | `task=`, lo que llevaba y `error=` |
| `backup_created` | `info` | Copia de seguridad creada (web, automática o `storageweb backup`) | `web`, `auto` o `cli` |
| `backup_downloaded` | `info` | Copia de seguridad descargada desde la web |  |
| `backup_deleted` | `info` | Copia de seguridad borrada desde la web |  |
| `backup_uploaded` | `info` | Copia de seguridad subida desde la web (de este u otro servidor) | Tamaño en bytes |
| `backup_restored` | `critical` | Copia restaurada desde la web (en la base de datos restaurada) | Versión del esquema, copia previa y sesiones cerradas |
| `secrets_key_rotated` | `critical` | Clave de los secretos cambiada con `rotate-secrets-key` (*usuario* = `cli`) | Juegos de ajustes vueltos a cifrar |
| `backup_failed` | `error` | Falló una copia automática | Error |
| `audit_forward_test` | `info` (`warning` si falla) | Evento de prueba del reenvío al SIEM (*Seguridad → Auditoría → SIEM*) | `ok` o el error |
| `notification_test` | `info` (`warning` si falla) | Notificación de prueba de un canal (*Sistema → Notificaciones*), o *Probar la conexión* de Microsoft 365; *objetivo* = `email`, `teams`, `telegram`, `webhook`, `email:m365-check`, `telegram:check` (*Probar conexión* de Telegram, sin enviar nada) o `profile` (*Enviar una prueba* en *Mi perfil → Notificaciones*, a quien la pide) | `ok` o `error: ` y el motivo; en `profile`, cada canal: `email=ok telegram=error: …` |
| `mail_account_connected` | `info` | Alguien inició sesión con la cuenta de Microsoft 365 que envía el correo de las notificaciones (*Sistema → Notificaciones*; *objetivo* = la cuenta) | El cliente con que inició sesión |
| `mail_account_disconnected` | `info` | Se desconectó esa cuenta: StorageWeb borra su token (*objetivo* = la cuenta) |  |
| `mail_app_unlinked` | `info` | El correo deja de usar una aplicación de Entra ID (*objetivo* = su id.): con una cuenta, la propia de iniciar sesión (vuelve el cliente público de Microsoft y la cuenta conectada se desconecta); con `app` en el detalle, la del modo aplicación (se borran tenant, cliente y secreto, y el correo se apaga si iba con ella) | `app` |
| `backup_offsite` | `info` | Copia enviada fuera del servidor (`maintenance.offsite_location`; *usuario* = `system` si es la automática, `cli` desde `storageweb backup`) | Dirección de la carpeta; `(-N)` si se borraron N copias antiguas de allí |
| `backup_offsite_failed` | `error` | No se pudo enviar la copia fuera del servidor (la del servidor sí se hizo) | Dirección y error |
| `backup_fetched` | `info` | Copia traída de la ubicación externa a este servidor, para restaurarla | Dirección de la carpeta |
| `branding_logo_updated` | `info` | Logo propio subido | Fichero |
| `branding_logo_removed` | `info` | Logo propio quitado |  |
| `branding_login_image_updated` | `info` | Imagen propia del inicio de sesión subida | Fichero |
| `branding_login_image_removed` | `info` | Imagen propia del inicio de sesión quitada (vuelve la de serie) |  |
| `branding_share_image_updated` | `info` | Foto propia del fondo de la página de un enlace para compartir subida | Fichero |
| `branding_share_image_removed` | `info` | Foto propia del fondo de la página de un enlace para compartir quitada |  |
| `settings_field_reset` | `info` | Un ajuste vuelve a su valor predeterminado (*Restablecer*) | Ruta del ajuste |
| `metrics_token_created` | `info` | Token nuevo de las métricas para Prometheus, generado en *Sistema → Monitorización → Acceso* (el de antes deja de valer; el token no se guarda en la auditoría) |  |
| `metrics_token_removed` | `info` | Token de las métricas quitado: desde entonces solo leen las redes permitidas o, sin ellas, el propio servidor |  |
| `browse_layout_reset` | `info` | Un administrador devuelve el explorador de una persona (o de todas) a lo de serie, desde *Sistema → Archivos → Explorador* | La persona; para todas, sin persona y `all=<cuántas>` |
| `browse_layout_changed` | `info` | Un administrador cambia el explorador de una persona (columnas, su orden, anchos, panel de detalles) desde *Sistema → Archivos → Explorador* | La persona; `browse=<columnas, en orden>`, ` details=off` si plegó el panel y ` widths=<cuántos anchos propios>` |
| `settings_reset` | `critical` | Ajustes web descartados (web o `settings-reset`) | |
| `system_report` | `info` | Informe de *Sistema → Información* descargado (versión, máquina, base de datos, carpetas y componentes; sin secretos) | Formato: `txt` o `json` |
| `dependencies_checked` | `info` | Comprobadas las bibliotecas instaladas contra PyPI, npm y OSV.dev (*Seguridad → Vulnerabilidades*: el botón *Comprobar ahora* o la comprobación automática, con *usuario* `system`; sale a internet) | `packages=N vulnerable=N advisories=N behind=N`, y `error=…` si OSV.dev no contestó |
| `upload` | `info` | Archivo subido (también al copiar por la unidad de red) | Tamaño en bytes; por la unidad de red, `webdav:<bytes>`; `shortcut` el acceso directo que deja *Quedarme con una* |
| `download` | `info` (`debug` en el visor) | Archivo descargado | Por la unidad de red, `webdav`; abierto en el visor, `view` |
| `link_created` | `info` | Se creó un enlace para compartir (*Compartir enlace* en el explorador); *target* `carpeta:/ruta` | Tipo (`download` o `upload`), días, `password` y `max=N` si los tiene |
| `link_revoked` | `info` | Se quitó un enlace: su dueño (*Mi perfil → Enlaces*) o un administrador (*Acceso → Enlaces para compartir*). No se borra: deja de funcionar y conserva su historial | `owner=<dueño>` |
| `link_changed` | `info` | Se cambió un enlace activo desde la columna *Compartido* del explorador (su dueño o un administrador): cuánto dura, la contraseña, el límite de descargas o el mensaje; *target* `carpeta:/ruta` | Días (`Nd`), `password` o `no-password`, `max=N` |
| `link_download` | `info` | Alguien descargó con un enlace (sin cuenta: sin usuario) | `link=<inicio del identificador> owner=<dueño>`, y `zip` si fue una carpeta entera |
| `link_upload` | `info` | Alguien subió un archivo a un buzón (enlace de subida) | `link=… owner=…` y el tamaño en bytes |
| `link_password_failed` | `warning` | Contraseña equivocada al abrir un enlace (cuenta en el limitador de intentos y como infracción de la IP) | `link=… owner=…` |
| `links_purged` | `info` | La limpieza diaria borró enlaces quitados o caducados hace más de `sharing.keep_days` días (su historial sigue: filtro *Borrados*) o historial más viejo que `sharing.history_days` | `links=<n> events=<n>` |
| `link_activity_exported` | `info` | Se descargó en CSV el historial de un enlace (su dueño o un administrador) | `owner=<dueño>` |
| `edit` | `info` | Archivo de texto editado y guardado desde el navegador (permiso *Editar archivos de texto*) | Tamaño nuevo en bytes |
| `mkdir` | `info` | Carpeta creada | Por la unidad de red, `webdav` |
| `rename` | `info` | Archivo o carpeta renombrado (en su misma carpeta) | `to="<nombre nuevo>"`; por la unidad de red, con `webdav` delante, y por la API, con `api` |
| `move` | `info` | Archivo o carpeta movido a otra carpeta (*Mover a…*, arrastrar, la unidad de red, la API); el objeto es donde estaba | `to="<carpeta>:/<ruta>"`, a dónde fue; por la unidad de red, con `webdav` delante, y por la API, con `api` |
| `copy` | `info` | Archivo o carpeta copiado (*Copiar a…*, la unidad de red, la API); el objeto es la copia nueva | `from="<carpeta>:/<ruta>"`, de dónde viene; por la unidad de red, con `webdav` delante, y por la API, con `api` |
| `delete` | `info` | Archivo o carpeta eliminado: a la papelera si la hay en esa carpeta, o para siempre | `trash` si fue a la papelera; `forever` si se eligió *Eliminar para siempre*; por la unidad de red, `webdav` o `webdav:trash`; una carpeta sustituida al mover o copiar encima (`Overwrite: T`), `webdav:replaced:trash` o `webdav:replaced` (eliminada para siempre); lo que había en el destino al elegir *Reemplazar* al mover o copiar en la web, `replaced:move` o `replaced:copy` |
| `trash_restored` | `info` | Se restauró algo de la papelera, entero o solo algo de dentro de una carpeta (objetivo: dónde quedó) | La ruta original si se restauró con otro nombre o en otra carpeta (*Restaurar en otra carpeta…*) |
| `trash_purged` | `info` | Quien ve la papelera eliminó para siempre algo de ella, entero o solo algo de dentro de una carpeta (vaciar y la limpieza no dejan una por elemento: `trash_emptied`, `trash_cleaned`) | `user` |
| `trash_emptied` | `info` | Alguien vació la papelera (lo que veía, o lo de una carpeta): una sola entrada, no una por elemento | Cuántos y, si fue de una carpeta, cuál (`home:<id>` o la compartida) |
| `trash_cleaned` | `info` | La limpieza de cada hora eliminó lo que llevaba demasiado tiempo en la papelera o lo más antiguo de una papelera que pasaba de su límite (también al borrar, si así se pasa); una sola entrada, no una por elemento | `days=<n> size=<n>` |
| `integrity_changed` | `warning` | *Integridad*: un archivo cambió, apareció o desapareció fuera de StorageWeb (si bloquea, además `integrity_blocked`) | En pares: `change=` (`modified`, `created`, `removed`), `size=` (`<antes> -> <ahora> bytes`, o el que hay) y las huellas SHA-256 enteras que se sepan, `sha256_before=` y `sha256_after=` |
| `integrity_mismatch` | `error` | *Integridad*: al verificarlo, su contenido ya no coincide con su huella (mismo tamaño y fecha) | Las huellas SHA-256 enteras: `sha256_before=<…> sha256_after=<…>` |
| `integrity_mass_change` | `critical` | *Integridad*: muchos archivos de una carpeta cambiados fuera de StorageWeb en poco tiempo (posible ransomware) | `<n> files <desde>..<hasta>` |
| `integrity_blocked` | `warning` | *Integridad*: un archivo queda **en cuarentena** (un caso nuevo que bloquea —cambiado o aparecido fuera, no coincide con su huella— con el bloqueo encendido); va aparte del aviso de lo que pasó (`integrity_changed`/`integrity_mismatch`), y se libera con `integrity_accepted` o `integrity_restored` | El tipo de caso (`modified`, `created`, `mismatch`) |
| `integrity_refused` | `warning` | *Integridad*: alguien intentó usar algo en cuarentena (abrir, descargar, editar, mover, copiar, borrar, compartir…) y se le negó (`423`, o la página genérica de un enlace). Un mismo intento (persona —o IP, sin sesión—, archivo y vía) se apunta como mucho una vez cada 10 minutos: un cliente que sincroniza lo reintentaría sin parar | `<vía>:<qué>`: `web:download`, `webdav:GET`, `api:file_content`, `link:public_download`, `web:share`; desde las tareas, `move`, `copy` o `delete` |
| `integrity_accepted` | `info` | *Integridad*: un administrador dijo «Es correcto» (se libera el archivo) | El tipo de caso |
| `integrity_restored` | `info` | *Integridad*: el archivo volvió a ser el de antes del cambio (la misma huella o, sin ella, el mismo tamaño y fecha) y su caso se cerró solo (se libera el archivo) | El tipo de caso |
| `integrity_gone` | `info` | *Integridad*: el archivo de un caso abierto ya no está (lo borraron fuera de StorageWeb, o la carpeta entera): su caso se cierra solo. Si estaba movido y el índice lo encuentra en otro sitio, el caso se vuelve a abrir allí | El tipo de caso |
| `integrity_review` | `info` | *Integridad*: un administrador puso una carpeta en revisión (*Poner en revisión una carpeta…*): lo que el índice tiene en ella queda bloqueado (casos *En revisión*) hasta que se acepte. Una línea por carpeta | `files=<cuántos>` |
| `integrity_download` | `warning` | *Integridad*: un administrador con el permiso de cuarentena (rol *Analista de cuarentena*) descargó un archivo en cuarentena para analizarlo (además de su `download`) | `quarantine` |
| `integrity_read_only` | `info` | *Integridad*: la carpeta de un cambio masivo puesta en solo lectura desde el aviso | El número del aviso |
| `trash_missing` | `warning` | La comprobación diaria no encontró algo que la papelera tenía apuntado (alguien lo borró a mano): sale de ella | Su identificador en `.sw-trash/` |
| `trash_adopted` | `info` | La comprobación diaria encontró en `.sw-trash/` algo que la papelera no tenía apuntado (p. ej. tras restaurar una copia de la base de datos) y lo vuelve a listar | Su identificador en `.sw-trash/` |
| `folder_listed` | `debug` | Se listó una carpeta: el explorador (cada página o trozo de una carpeta grande) o la API. No las de la unidad de red (PROPFIND), que los clientes de sincronización repiten sin parar | `page=`, `q=`, `rows=` o `api` |
| `search` | `debug` | Búsqueda por nombre (*target* = `raíz:/carpeta` o `*:/` en todas) | Lo buscado y cuántos resultados |
| `favorite_added` | `debug` | Archivo o carpeta añadido a favoritos |  |
| `favorite_removed` | `debug` | Quitado de favoritos (con la estrella, el panel de detalle o la X de la lista) | `list` si fue con la X de la lista |
| `favorite_added_by_admin` | `info` | Un administrador añade un favorito a otra persona (ficha del usuario); *objetivo* = la persona | `carpeta:/ruta` |
| `favorite_removed_by_admin` | `info` | Un administrador quita un favorito de otra persona; *objetivo* = la persona | `carpeta:/ruta` |
| `recent_removed` | `debug` | Quitado un archivo de *Recientes* (la X de su fila; solo de la lista, el archivo no se toca) |  |
| `recent_cleared` | `debug` | *Recientes* limpiado (solo la lista: ni los archivos ni la auditoría se tocan) | cuántos quitó |
| `favorites_cleared_by_admin` | `info` | Un administrador quita todos los favoritos de otra persona; *objetivo* = la persona | `removed=N` |
| `upload_started` | `debug` | Empezó una subida por partes (la API o el explorador); al terminar, `upload` | Tamaño en bytes |
| `upload_failed` | `warning` | Una subida por partes que no salió: el servidor rechazó una de sus peticiones (nombre no válido, demasiado grande, sin permiso, error al escribir…; la cuota llena es `quota_exceeded`) o el navegador la dio por perdida porque se cortó la conexión (lo cuenta él cuando puede, también más tarde) | `<código>: <motivo>`, o `client: <motivo>` si lo contó el navegador |
| `upload_discarded` | `info` | Un administrador descartó una subida a medias de otra persona (*Sistema → Archivos*, pestaña *Subidas*): se borra lo que llevaba; las que descarta la tarea *Subidas a medias* no se apuntan aquí | `owner=<cuenta> size=<bytes>` |
| `download_cut` | `warning` | Una descarga (archivo, ZIP, unidad de red o enlace para compartir) cortada a mitad porque dejó de poder hacerse: se comprueba cada 30 segundos mientras se envía | `account_disabled`, `signed_out` (sesión cerrada), `token_invalid` (token revocado o caducado), `no_access` (ya no tiene la carpeta), `no_permission`, `hidden` (la ruta pasó a estar oculta) o, en un enlace (`link=… owner=… <motivo>`), `link_closed` (revocado o caducado) |
| `quota_exceeded` | `warning` | Algo no se subió, copió, movió o guardó porque no cabía en la cuota de la carpeta | Tamaño en bytes; `api:`, `edit:`, `copy:`, `move:` o `webdav:` delante según por dónde |
| `restore` | `critical` | Copia restaurada | Fecha y versión de la copia |

**Con qué programa.** Si la acción con archivos se hizo con un token de API, su detalle termina en `token=<nombre del token>`. Es el caso de la unidad de red, la extensión de VS Code y los scripts. Si lo hizo la extensión de VS Code (se presenta en su cabecera `X-StorageWeb-Agent`), lleva antes `app=vscode` (`webdav:1532 app=vscode token=WebDev`): sigue contando como suyo en *Seguridad → VS Code → Ahora* aunque el token sea uno hecho a mano o ya no exista. Así se distingue, por ejemplo, un guardado desde VS Code (`webdav:1532 app=vscode token=Visual Studio Code (PORTATIL-ANA)`, el nombre que pone la extensión al conectarse) de uno desde el Explorador de Windows con otro token. Con la contraseña de la cuenta, o desde la web, no hay token y el detalle no lo lleva. Pon a cada token un nombre que diga dónde se usa.

Listar carpetas por la unidad de red (`PROPFIND`) no se registra: los clientes lo hacen continuamente. La primera sincronización de VS Code de cada sesión sube y borra un archivo de prueba `.storageweb-probe-…`.

La tabla crece indefinidamente. Si necesitas purgarla, hazlo con SQL sobre una copia, o con el servicio parado:

```sql
DELETE FROM audit_log WHERE ts < '2025-01-01';
VACUUM;
```
