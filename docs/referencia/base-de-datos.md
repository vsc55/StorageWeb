<!-- Generado por tools/gen_docs.py: no editar a mano -->

# Base de datos

Todas las tablas de `storageweb.db` (SQLite) y qué es cada columna. Es el esquema de la versión 11, la última migración (`PRAGMA user_version`). Las que empiezan por `finder_` están en otro archivo, `storageweb-finder.db`, con su propia cuenta de versiones. Cómo está pensado —nombres, vacíos, listas y quién cambió cada fila— está en [Datos](../arquitectura/datos.md).

Con la base de datos en [un servidor](../instalacion/base-de-datos.md) las tablas y las columnas son las mismas, con los tipos de cada uno. La versión está en la tabla `schema_version`, y MySQL y MariaDB llevan además `named_locks`, para los bloqueos, y unas columnas ocultas que acaban en `_print`: la huella de los textos largos que no se pueden repetir. El índice de *Buscar* y lo que comparten los procesos siguen en sus archivos.

!!! warning "No la cambies a mano"
    Mirarla no tiene riesgo si se abre en solo lectura (`sqlite3 -readonly storageweb.db`; en un servidor, con una cuenta que solo pueda leer). Cambiarla por fuera se salta las comprobaciones, la auditoría y el cifrado: usa la web, la [línea de comandos](cli.md) o la [API](api.md).

| Tema | Tablas |
|---|---|
| Cuentas, grupos y roles | [`users`](#users), [`groups`](#groups), [`user_groups`](#user_groups), [`roles`](#roles) |
| Sesiones y tokens de API | [`sessions`](#sessions), [`api_tokens`](#api_tokens), [`api_token_offers`](#api_token_offers), [`one_time_values`](#one_time_values) |
| Verificación en dos pasos | [`mfa_factors`](#mfa_factors), [`mfa_recovery_codes`](#mfa_recovery_codes), [`mfa_passkeys`](#mfa_passkeys) |
| Bloqueos e intentos fallidos | [`ip_rules`](#ip_rules), [`ip_offenses`](#ip_offenses), [`login_failures`](#login_failures) |
| Ajustes y estado | [`settings_profiles`](#settings_profiles), [`settings_values`](#settings_values), [`state`](#state) |
| Carpetas y ubicaciones | [`shares`](#shares), [`share_access`](#share_access), [`locations`](#locations), [`location_options`](#location_options), [`uploads`](#uploads), [`file_locks`](#file_locks), [`file_properties`](#file_properties), [`pending_operations`](#pending_operations) |
| Varios procesos (`storageweb-shared.db`) | [`processes`](#processes), [`background_work`](#background_work), [`search_results`](#search_results), [`process_counters`](#process_counters), [`change_marks`](#change_marks), [`claims`](#claims), [`process_turns`](#process_turns), [`shown_values`](#shown_values), [`written_paths`](#written_paths), [`seats`](#seats), [`folder_usage`](#folder_usage), [`quota_reservations`](#quota_reservations), [`quota_measures`](#quota_measures) |
| Enlaces para compartir | [`share_links`](#share_links), [`share_link_events`](#share_link_events) |
| Lo de cada persona | [`favorites`](#favorites), [`recent_items`](#recent_items), [`alert_snoozes`](#alert_snoozes) |
| Papelera | [`trash_items`](#trash_items), [`trash_favorites`](#trash_favorites), [`trash_usage`](#trash_usage) |
| Índice del buscador (`storageweb-finder.db`) | [`finder_folders`](#finder_folders), [`finder_files`](#finder_files), [`finder_text`](#finder_text), [`finder_moves`](#finder_moves) |
| Integridad y vulnerabilidades | [`integrity_events`](#integrity_events), [`integrity_activity`](#integrity_activity), [`advisory_checks`](#advisory_checks) |
| Operación | [`audit_log`](#audit_log), [`notifications`](#notifications), [`maintenance_runs`](#maintenance_runs), [`maintenance_hours`](#maintenance_hours), [`metrics_reads`](#metrics_reads) |

## Lo que cuelga de qué

Al eliminar una fila de la izquierda se eliminan las suyas de la derecha. Las demás relaciones (quién creó o cambió algo) solo se quedan vacías.

```mermaid
erDiagram
    background_work ||--o{ search_results : ""
    groups ||--o{ user_groups : ""
    locations ||--o{ location_options : ""
    processes ||--o{ background_work : ""
    processes ||--o{ claims : ""
    processes ||--o{ process_turns : ""
    processes ||--o{ quota_measures : ""
    processes ||--o{ quota_reservations : ""
    processes ||--o{ seats : ""
    shares ||--o{ share_access : ""
    trash_items ||--o{ trash_favorites : ""
    users ||--o{ alert_snoozes : ""
    users ||--o{ api_token_offers : ""
    users ||--o{ favorites : ""
    users ||--o{ file_locks : ""
    users ||--o{ mfa_factors : ""
    users ||--o{ mfa_passkeys : ""
    users ||--o{ mfa_recovery_codes : ""
    users ||--o{ notifications : ""
    users ||--o{ one_time_values : ""
    users ||--o{ recent_items : ""
    users ||--o{ sessions : ""
    users ||--o{ share_links : ""
    users ||--o{ trash_favorites : ""
    users ||--o{ uploads : ""
    users ||--o{ user_groups : ""
```

## Columnas comunes

Significan lo mismo en todas las tablas que las llevan. Las fechas de toda la base de datos son texto ISO 8601 en UTC, salvo donde se dice otra cosa.

| Columna | Qué es |
|---|---|
| `created_at` | Cuándo se creó la fila. |
| `updated_at` | El último cambio de la fila; vacío si no ha cambiado nunca. |
| `created_by` | Quién la creó: el nombre que tenía entonces, `system` (StorageWeb) o `cli` (la línea de comandos). |
| `created_by_id` | La cuenta de quien la creó; vacío si fue `system` o `cli`, o si esa cuenta ya no existe. |
| `updated_by` | Quién la cambió por última vez, como `created_by`. |
| `updated_by_id` | La cuenta de quien la cambió por última vez, como `created_by_id`. |

## Cuentas, grupos y roles

### `users`

Las cuentas, de cualquier método de inicio de sesión.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Clave interna de las relaciones. No sale nunca en una dirección. |
| `uid` | texto, obligatoria, única | Identificador público (UUID): el de las direcciones, los formularios y la API. |
| `username` | texto, obligatoria, única | Nombre de usuario. No distingue mayúsculas. Puede cambiar si lo cambia su proveedor. |
| `display_name` | texto | Nombre visible. |
| `email` | texto | Dirección de correo, para las notificaciones personales. |
| `source` | texto, obligatoria | Clave de su método de inicio de sesión: `local`, `pam`, `oidc-<uid>`… |
| `external_id` | texto | Su identidad en el proveedor (el `oid` de Entra ID). Única junto con `source`. |
| `role` | texto, obligatoria, `'none'` si no se dice otro | `admin`, `user`, `none` o la clave de un rol propio. |
| `password_hash` | texto | Hash de la contraseña, solo en las cuentas locales. No se puede recuperar. |
| `external_groups` | texto, obligatoria, `''` si no se dice otro | Los grupos tal como los da el proveedor, separados por comas. |
| `effective_groups` | texto, obligatoria, `''` si no se dice otro | Esos más los uid de sus grupos activos, separados por comas: los que dan carpetas, rol y cuota. |
| `home_path` | texto | Ruta propia de su carpeta personal; vacío = la de la plantilla (`storage.home_template`). |
| `home_quota_mb` | entero | Cuota de su carpeta personal, en MB; vacío = la de sus grupos o la predeterminada; `0` = sin cuota. |
| `enabled` | entero, obligatoria, `1` si no se dice otro | `1` = puede entrar. |
| `disabled_reason` | texto | Por qué no puede: vacío = desactivada a mano; `directory` = ya no la deja entrar su proveedor; `blocked` = bloqueada un tiempo. |
| `blocked_until` | texto | Hasta cuándo dura el bloqueo; vacío = hasta que se desbloquee. |
| `blocked_note` | texto | El motivo del bloqueo, que se le dice al intentar entrar. |
| `blocked_at` | texto | Desde cuándo está bloqueada. |
| `blocked_by` | texto | Quién la bloqueó. |
| `blocked_by_id` | entero, [`users`](#users) | La cuenta de quien la bloqueó. |
| `locale` | texto | Idioma elegido; vacío = el del navegador. |
| `theme` | texto | Tema elegido (`system`, `light` o `dark`). |
| `last_login_at` | texto | Último inicio de sesión. |
| `home_widgets` | texto | Las piezas de su *Inicio* y su orden (lista JSON); vacío = las predeterminadas. |
| `notification_choices` | texto | Qué notificaciones personales quiere y por qué canales (JSON). |
| `telegram_chat_id` | texto | Su chat de Telegram, si lo ha vinculado. |
| `ui_prefs` | texto | Cómo quiere ver las páginas: columnas, vistas, historial de búsquedas… (JSON). |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **No se repite:** `source` + `external_id`.
- **Índices:** `idx_users_blocked`, `idx_users_external`.
- **Cuánto dura:** hasta que se elimina la cuenta.

### `groups`

Los grupos: los creados aquí y los que llegan de un proveedor.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Clave interna de las relaciones. |
| `uid` | texto, obligatoria, única | Identificador público (UUID): con él los nombran las carpetas, las cuotas y `config.json`. |
| `label` | texto, obligatoria | Nombre visible; en el grupo de serie, vacío = el traducido. |
| `description` | texto | Descripción. |
| `source` | texto, obligatoria, `'local'` si no se dice otro | `local` o la clave del método que lo trae. |
| `external_id` | texto | Su identidad en el proveedor: Object ID, App Role o grupo del sistema. |
| `builtin` | entero, obligatoria, `0` si no se dice otro | `1` = el grupo de serie *Administradores*. Sus miembros son las cuentas con rol `admin`. |
| `home_quota_mb` | entero | Cuota que da a la carpeta personal de sus miembros, en MB; vacío = no da ninguna; `0` = sin cuota. |
| `role` | texto | Rol que suma a sus miembros. Nunca `admin`. |
| `enabled` | entero, obligatoria, `1` si no se dice otro | `0` = desactivado: se conserva entero, pero no da nada. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **No se repite:** `source` + `external_id`.
- **Índices:** `idx_groups_external`.
- **Cuánto dura:** hasta que se elimina el grupo.

### `user_groups`

Quién está en cada grupo.

| Columna | Tipo | Qué es |
|---|---|---|
| `user_id` | entero, clave, [`users`](#users) | La cuenta. |
| `group_id` | entero, clave, [`groups`](#groups) | El grupo. |
| `origin` | texto, obligatoria, `'manual'` si no se dice otro | `manual` (lo puso un administrador) o `sync` (llegó al iniciar sesión: solo esas se reemplazan). |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_user_groups_group`.
- **Cuánto dura:** mientras dure la pertenencia.

### `roles`

Los roles propios. Los de serie (`admin`, `user`, `none`) no están aquí.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `key` | texto, obligatoria, única | La clave con la que se asigna en `users.role` y `groups.role`. |
| `label` | texto, obligatoria | Nombre visible. |
| `description` | texto | Descripción. |
| `permissions` | texto, obligatoria, `''` si no se dice otro | Sus [permisos](permisos.md), separados por comas. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Cuánto dura:** hasta que se elimina el rol.

## Sesiones y tokens de API

### `sessions`

Las sesiones abiertas en la web. Borrar la fila cierra la sesión.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | texto, clave | El identificador que lleva la cookie, firmada con `secret_key`. |
| `user_id` | entero, obligatoria, [`users`](#users) | De quién es. |
| `provider_sid` | texto | La sesión en el proveedor (`sid`), para cerrarla cuando se cierra allí. |
| `last_seen_at` | texto, obligatoria | Última actividad. |
| `ip` | texto | Dirección desde la que se usó la última vez. |
| `user_agent` | texto | El navegador, recortado. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_sessions_provider_sid`, `idx_sessions_user`.
- **Cuánto dura:** hasta que se cierra o caduca (`session.idle_hours`, sin usarla; `session.max_hours`, desde que se inició).

### `api_tokens`

Los tokens de API, también los que ya no valen.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `user_id` | entero, [`users`](#users) | De quién es; vacío si su cuenta ya no existe. |
| `username` | texto, obligatoria | El nombre de su dueño, que se conserva si se elimina la cuenta. |
| `user_uid` | texto, obligatoria | El uid de su dueño, que se conserva igual. |
| `label` | texto, obligatoria | El nombre que le puso. |
| `token_hash` | texto, obligatoria, única | SHA-256 del token. El token completo no se guarda. |
| `prefix` | texto, obligatoria | El principio del token, para reconocerlo. |
| `scope` | texto, obligatoria, `'read'` si no se dice otro | Alcance: `read`, `write` o `admin`. |
| `last_used_at` | texto | Último uso. |
| `last_ip` | texto | Dirección del último uso. |
| `last_user_agent` | texto | Programa del último uso, recortado. |
| `expires_at` | texto | Cuándo caduca; vacío = no caduca por fecha. |
| `expired_at` | texto | Cuándo dejó de valer por su fecha o por la política de días. |
| `revoked_at` | texto | Cuándo se revocó. |
| `revoked_by` | texto | Quién lo revocó. |
| `revoked_by_id` | entero, [`users`](#users) | La cuenta de quien lo revocó. |
| `revoke_reason` | texto | Por qué: `owner` (su dueño), `admin`, `rotated` (sustituido al renovarlo), `reconnected` (sustituido al volver a conectar la aplicación) o `account_deleted`. |
| `revoke_note` | texto | El motivo que escribió quien lo revocó. |
| `expiry_locked` | entero, obligatoria, `0` si no se dice otro | `1` = la caducidad la fijó un administrador: al renovarlo, se conserva. |
| `disabled_at` | texto | Desde cuándo está en pausa; vacío = no lo está. |
| `disabled_by` | texto | Quién lo desactivó. |
| `disabled_by_id` | entero, [`users`](#users) | La cuenta de quien lo desactivó. |
| `disable_note` | texto | El motivo que escribió. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_api_tokens_user`.
- **Cuánto dura:** los que ya no valen, `security.api_token_keep_days` días más; `0` = siempre.

### `api_token_offers`

Los tokens que un administrador ha preparado y su dueño aún no ha recogido. No llevan ningún secreto: se genera al recogerlo.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `user_id` | entero, obligatoria, [`users`](#users) | Para quién es. |
| `label` | texto, obligatoria | El nombre que tendrá. |
| `scope` | texto, obligatoria | El alcance que tendrá: `read` o `write`. |
| `expires_at` | texto | Cuándo caducará el token; vacío = nunca. |
| `expiry_locked` | entero, obligatoria, `0` si no se dice otro | `1` = su dueño no podrá cambiar esa fecha al renovarlo. |
| `note` | texto | Lo que el administrador le dice a su dueño. |
| `collect_until` | texto, obligatoria | Hasta cuándo se puede recoger. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_api_token_offers_user`.
- **Cuánto dura:** hasta que se recoge, se retira o pasa `collect_until`.

### `one_time_values`

Lo que vale una sola vez y unos minutos: los códigos para conectar una aplicación, los inicios de sesión a medias, los retos de las passkeys, las respuestas SAML ya usadas, los códigos de recuperación hasta que se enseñan y de dónde era lo que un programa aparta al guardar por la unidad de red. No va en las copias de seguridad.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `kind` | texto, obligatoria | Qué es. |
| `key_hash` | texto, obligatoria | SHA-256 de lo que lo nombra (el código, el reto…), que no se guarda. |
| `user_id` | entero, [`users`](#users) | De quién es, si ya se sabe. |
| `value_enc` | texto | Lo que hay que recuperar, **cifrado** (`enc:v1:…`) y atado a su fila. `NULL` = solo dice que ya se usó. |
| `expires_at` | texto, obligatoria | Hasta cuándo vale. Pasada esa hora no vale, aunque la fila siga. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **No se repite:** `kind` + `key_hash`.
- **Índices:** `idx_one_time_values_expires_at`, `idx_one_time_values_user_id`.
- **Cuánto dura:** hasta que se usa o caduca. Las caducadas las quita cada 15 minutos la tarea `one_time_cleanup`.

## Verificación en dos pasos

### `mfa_factors`

La aplicación de códigos (TOTP) de cada cuenta: una como mucho.

| Columna | Tipo | Qué es |
|---|---|---|
| `user_id` | entero, clave, [`users`](#users) | De quién es. |
| `method` | texto, obligatoria, `'totp'` si no se dice otro | El tipo de factor; hoy, solo `totp`. |
| `secret` | texto, obligatoria | La semilla, **cifrada** (`enc:v1:…`). |
| `confirmed` | entero, obligatoria, `0` si no se dice otro | `0` = el alta está a medias y no cuenta como factor. |
| `last_step` | entero, obligatoria, `-1` si no se dice otro | El último intervalo de 30 s aceptado, para que un código no valga dos veces. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Cuánto dura:** hasta que se quita.

### `mfa_recovery_codes`

Los códigos de recuperación de cada cuenta, de un solo uso.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `user_id` | entero, obligatoria, [`users`](#users) | De quién es. |
| `code_hash` | texto, obligatoria | Hash del código. El código solo se enseña al generarlo. |
| `used_at` | texto | Cuándo se usó; vacío = sigue valiendo. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_mfa_recovery_codes_user`.
- **Cuánto dura:** hasta que se generan otros o se quita la verificación.

### `mfa_passkeys`

Las passkeys de cada cuenta. Sus claves son públicas, así que no se cifran.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `user_id` | entero, obligatoria, [`users`](#users) | De quién es. |
| `credential_id` | texto, obligatoria, única | Identificador de la credencial, único en todo el servidor. |
| `public_key` | texto, obligatoria | Clave pública (COSE, en base64url). |
| `alg` | entero, obligatoria | Algoritmo, fijado al registrarla (ES256, EdDSA o RS256). |
| `sign_count` | entero, obligatoria, `0` si no se dice otro | Último contador de firmas: si deja de avanzar, la credencial se ha clonado. |
| `label` | texto, obligatoria | El nombre que le puso su dueño. |
| `aaguid` | texto | Modelo del autenticador, si lo dice. |
| `last_used_at` | texto | Último uso. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_mfa_passkeys_user`.
- **Cuánto dura:** hasta que se quita.

## Bloqueos e intentos fallidos

### `ip_rules`

Las direcciones y redes bloqueadas o permitidas siempre.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `kind` | texto, obligatoria | `ban` (bloqueada) o `allow` (nunca se bloquea). |
| `network` | texto, obligatoria | La IP o la red, en notación CIDR. |
| `note` | texto | Nota o motivo. |
| `automatic` | entero, obligatoria, `0` si no se dice otro | `1` = la bloqueó StorageWeb solo. |
| `services` | texto, obligatoria, `''` si no se dice otro | En qué servicios vale (`web`, `webdav`, `api`, `links`), separados por comas; vacío = en todos. |
| `expires_at` | texto | Hasta cuándo; vacío = para siempre. |
| `reviewed_at` | texto | Cuándo lo revisó un administrador; vacío en uno automático = por revisar. |
| `reviewed_by` | texto | Quién lo revisó. |
| `reviewed_by_id` | entero, [`users`](#users) | La cuenta de quien lo revisó. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **No se repite:** `kind` + `network`.
- **Cuánto dura:** hasta que se quita o caduca.

### `ip_offenses`

Las infracciones recientes de cada dirección, con las que se decide el bloqueo automático.

| Columna | Tipo | Qué es |
|---|---|---|
| `ip` | texto, obligatoria | La dirección. |
| `at` | texto, obligatoria | Cuándo. |
| `kind` | texto, obligatoria | Qué hizo: un intento fallido, un formulario sin su CSRF, un token que no vale… |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_ip_offenses_ip_at`.
- **Cuánto dura:** `security.ip_ban_window_minutes` minutos: las que cuentan para bloquear.

### `login_failures`

Los intentos fallidos que frenan una dirección o una cuenta.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `key` | texto, obligatoria | Qué se frena: `<entrada>:ip:<dirección>` o `<entrada>:user:<cuenta>`. Sin entrada, la web; `webdav`, la unidad de red; `links`, los enlaces con contraseña. |
| `at` | decimal, obligatoria | Cuándo, en **segundos desde 1970** con decimales: es la única fecha que no es texto, porque el freno cuenta esperas de un segundo. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_login_failures_at`, `idx_login_failures_key`.
- **Cuánto dura:** solo los de la última ventana de bloqueo (`security.block_minutes`).

## Ajustes y estado

### `settings_profiles`

Los perfiles de ajustes que usan esta base de datos.

| Columna | Tipo | Qué es |
|---|---|---|
| `name` | texto, clave | El nombre del perfil (`settings_profile`; `default` si no se dice otro). |
| `revision` | entero, obligatoria, `0` si no se dice otro | Sube en cada guardado: así cada proceso sabe que tiene que volver a leer los ajustes. |

Y las [comunes](#columnas-comunes): `updated_at`, `updated_by`, `updated_by_id`, `created_at`, `created_by`, `created_by_id`.

- **Cuánto dura:** siempre.

### `settings_values`

Los ajustes guardados desde la web: solo los que no tienen su valor predeterminado.

| Columna | Tipo | Qué es |
|---|---|---|
| `profile` | texto, clave | El perfil de ajustes al que pertenece (`settings_profile`). |
| `field` | texto, clave | La ruta del ajuste (`storage.hidden_patterns`). |
| `value` | texto, obligatoria | Su valor en JSON; los secretos, **cifrados** (`enc:v1:…`). |
| `is_secret` | entero, obligatoria, `0` si no se dice otro | `1` = lleva algún secreto cifrado. |

Y las [comunes](#columnas-comunes): `updated_at`, `updated_by`, `updated_by_id`, `created_at`, `created_by`, `created_by_id`.

- **Cuánto dura:** hasta que el ajuste vuelve a su valor predeterminado.

### `state`

Estado interno: cuándo corrió cada tarea, los servicios cerrados, el último inicio de sesión de cada método…

| Columna | Tipo | Qué es |
|---|---|---|
| `key` | texto, clave | `state:<qué>`. |
| `value` | texto, obligatoria | El contenido, en JSON. |
| `revision` | entero, obligatoria, `1` si no se dice otro | Sube en cada cambio. |

Y las [comunes](#columnas-comunes): `updated_at`, `updated_by`, `updated_by_id`, `created_at`, `created_by`, `created_by_id`.

- **Cuánto dura:** siempre.

## Carpetas y ubicaciones

### `shares`

Las carpetas compartidas creadas desde la web. Las de `config.json` no están aquí.

| Columna | Tipo | Qué es |
|---|---|---|
| `profile` | texto, clave | El perfil de ajustes al que pertenece (`settings_profile`). |
| `uid` | texto, clave | Su identidad (UUID). No cambia, y es lo que guardan los favoritos, los enlaces y la papelera. |
| `address` | texto, obligatoria | Su dirección (`/f/<address>/`, la unidad de red, la API). Se puede cambiar. |
| `label` | texto, obligatoria | Nombre visible. |
| `location_uid` | texto, obligatoria, `''` si no se dice otro | El uid de su ubicación; vacío = el disco del servidor. |
| `path` | texto, obligatoria | Ruta absoluta en el disco, o dentro de la ubicación. |
| `read_only` | entero, obligatoria, `0` si no se dice otro | `1` = nadie puede escribir en ella. |
| `quota_mb` | entero, obligatoria, `0` si no se dice otro | Cuota en MB; `0` = sin cuota. |
| `position` | entero, obligatoria, `0` si no se dice otro | Orden en la lista. |
| `trash_enabled` | entero, obligatoria, `1` si no se dice otro | `1` = tiene papelera, si está encendida (`trash.enabled`). |

Y las [comunes](#columnas-comunes): `created_at`, `created_by`, `created_by_id`, `updated_at`, `updated_by`, `updated_by_id`.

- **No se repite:** `profile` + `address`.
- **Cuánto dura:** hasta que se elimina la carpeta.

### `share_access`

Quién entra en cada carpeta compartida.

| Columna | Tipo | Qué es |
|---|---|---|
| `profile` | texto, clave | El perfil de ajustes al que pertenece (`settings_profile`). |
| `share_uid` | texto, clave | La carpeta. |
| `kind` | texto, clave | `all` (todos), `user` o `group`. |
| `ref` | texto, clave | `*`, el uid de la persona o el del grupo. |
| `access_level` | texto, obligatoria | `read` o `write`. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_share_access_ref`.
- **Cuánto dura:** hasta que se quita el acceso o la carpeta.

### `locations`

Las ubicaciones de almacenamiento remoto creadas desde la web.

| Columna | Tipo | Qué es |
|---|---|---|
| `profile` | texto, clave | El perfil de ajustes al que pertenece (`settings_profile`). |
| `uid` | texto, clave | Su identidad (UUID). |
| `label` | texto, obligatoria | Nombre visible. |
| `type` | texto, obligatoria | `s3`, `smb`, `sftp`, `ftp`, `azure` o `webdav`. |
| `position` | entero, obligatoria, `0` si no se dice otro | Orden en la lista. |

Y las [comunes](#columnas-comunes): `updated_at`, `updated_by`, `updated_by_id`, `created_at`, `created_by`, `created_by_id`.

- **Cuánto dura:** hasta que se elimina la ubicación.

### `location_options`

Las opciones de cada ubicación: dependen de su tipo, así que va una por fila.

| Columna | Tipo | Qué es |
|---|---|---|
| `profile` | texto, clave | El perfil de ajustes al que pertenece (`settings_profile`). |
| `location_uid` | texto, clave | La ubicación. |
| `name` | texto, clave | El nombre de la opción (`host`, `bucket`…). |
| `value` | texto, obligatoria | Su valor en JSON; los secretos, **cifrados**. |
| `is_secret` | entero, obligatoria, `0` si no se dice otro | `1` = es un secreto cifrado. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Cuánto dura:** lo que dure la ubicación.

### `uploads`

Las subidas por partes en curso. Lo recibido no se guarda aquí: es el tamaño del archivo `.part`.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | texto, clave | Identificador de la subida. |
| `user_id` | entero, obligatoria, [`users`](#users) | Quién sube. |
| `root_key` | texto, obligatoria | La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección. |
| `dir_rel` | texto, obligatoria | La carpeta de destino, dentro de ella. |
| `staging_dir` | texto, obligatoria | Dónde está el `.part` en el disco del servidor. |
| `name` | texto, obligatoria | El nombre que tendrá el archivo. |
| `size` | entero, obligatoria | Tamaño total, en bytes. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_uploads_updated`, `idx_uploads_user`.
- **Cuánto dura:** hasta que termina o pasa `uploads.keep_unused_hours` sin recibir nada.

### `file_locks`

Lo que alguien tiene en uso por la unidad de red (`LOCK` de WebDAV): nadie más lo cambia hasta que lo suelta o caduca.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `uid` | texto, obligatoria, única | Su identificador público: el token de WebDAV es `urn:uuid:<uid>`. |
| `place_key` | texto, obligatoria | El sitio de verdad: el tipo de almacenamiento y la ruta completa. El mismo desde cualquier carpeta compartida que llegue a él. |
| `root_key` | texto, obligatoria | La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección. |
| `rel` | texto, obligatoria | La ruta dentro de esa carpeta, por donde se pidió. |
| `shared` | entero, obligatoria, `0` si no se dice otro | 1 = lo pueden tener varios a la vez; 0 = es solo suyo. |
| `whole` | entero, obligatoria, `0` si no se dice otro | 1 = también todo lo que hay dentro de la carpeta. |
| `user_id` | entero, obligatoria, [`users`](#users) | Quién lo tiene. |
| `client_owner` | texto | Lo que el programa dice de quién lo pide (el XML `<owner>`). |
| `expires_at` | texto, obligatoria | Hasta cuándo, si no se renueva. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_file_locks_expires_at`, `idx_file_locks_place_key`, `idx_file_locks_user_id`.
- **Cuánto dura:** hasta que se suelta, se borra o se mueve lo bloqueado, o caduca. `updated_at` dice cuándo se renovó.

### `file_properties`

Lo que un programa le apunta a un archivo o a una carpeta por la unidad de red (`PROPPATCH` de WebDAV). Windows pone así sus fechas y sus atributos.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `place_key` | texto, obligatoria, única | El sitio de verdad, como en `file_locks`. |
| `props` | texto, obligatoria | Las propiedades, en JSON: su nombre, con su espacio de nombres, y su XML. |
| `version` | texto | Cómo era el archivo al apuntarlas (fecha y tamaño). Si ha cambiado, las fechas de Windows no se devuelven. `NULL` en una carpeta. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Cuánto dura:** mientras exista el archivo; lo sigue al moverlo, al copiarlo y en la papelera. Las de lo que se borró fuera de StorageWeb las quita cada día la tarea `property_cleanup`.

### `pending_operations`

Lo que se está moviendo, sustituyendo o borrando ahora mismo. Se apunta antes de empezar, para terminarlo si el servidor se corta a mitad.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `action` | texto, obligatoria | `move`, `copy` (encima de algo) o `delete`. |
| `user_id` | entero, [`users`](#users) | Quién lo hace. |
| `root_key` | texto, obligatoria | La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección. |
| `rel` | texto, obligatoria | Lo que se mueve, se copia o se borra, dentro de ella. |
| `new_root_key` | texto | La carpeta de destino. `NULL` al borrar. |
| `new_rel` | texto | La ruta que tendrá allí. |
| `incoming_rel` | texto | Con qué nombre se prepara lo nuevo. `NULL` si no se sustituye nada. |
| `aside_rel` | texto | Con qué nombre se aparta lo de antes mientras se sustituye. Al borrar, solo si se restaura algo en su lugar y no hay papelera. |
| `place_key` | texto | El sitio de verdad de lo que se mueve o se borra, como en `file_locks`: mientras dura, nadie lo bloquea. |
| `new_place_key` | texto | El del destino. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_pending_operations_user_id`.
- **Cuánto dura:** hasta que termina. `updated_at` se renueva mientras dura; la que lleva unos minutos sin renovarse es de un servidor que se cortó, y se resuelve sola.

## Varios procesos (`storageweb-shared.db`)

### `processes`

Los procesos que están sirviendo, si son varios. Con uno solo, el archivo no existe.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | texto, clave | Un nombre al azar, nuevo en cada arranque. |
| `os_pid` | entero, obligatoria | Su número en el sistema operativo. |
| `is_restoring` | entero, obligatoria, `0` si no se dice otro | `1` = está restaurando una copia. |
| `is_paused` | entero, obligatoria, `0` si no se dice otro | `1` = ha parado mientras otro restaura una copia. |
| `in_use` | texto, obligatoria, `'{}'` si no se dice otro | Lo que tiene ocupado y lo que gasta, en JSON, para las métricas. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Cuánto dura:** mientras sirve.

### `background_work`

Los trabajos en segundo plano y las búsquedas de cada proceso, para seguirlos y cancelarlos desde otro.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | texto, clave | El del trabajo o el de la búsqueda. |
| `kind` | texto, obligatoria | `job` (un trabajo) o `search` (una búsqueda). |
| `process_id` | texto, obligatoria, [`processes`](#processes) | El proceso que lo hace. |
| `user_id` | entero, obligatoria | Quién lo pidió. |
| `is_running` | entero, obligatoria, `1` si no se dice otro | `0` = ha acabado. |
| `cancel_requested` | entero, obligatoria, `0` si no se dice otro | `1` = alguien ha pedido pararlo. Lo ve quien lo hace. |
| `value` | texto, obligatoria | Cómo va, en JSON. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_background_work_process_id`, `idx_background_work_user_id`.
- **Cuánto dura:** una hora después de acabar (una búsqueda, diez minutos), o hasta que se quita de la lista.

### `search_results`

Lo que lleva encontrado cada búsqueda.

| Columna | Tipo | Qué es |
|---|---|---|
| `work_id` | texto, clave, [`background_work`](#background_work) | De qué búsqueda. |
| `position` | entero, clave | En qué orden se encontró, desde 0. |
| `value` | texto, obligatoria | El archivo o la carpeta, en JSON. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Cuánto dura:** lo que dura su búsqueda.

### `process_counters`

Los contadores de las métricas de cada proceso, para sumarlos.

| Columna | Tipo | Qué es |
|---|---|---|
| `name` | texto, clave | La métrica. |
| `labels` | texto, clave | Sus etiquetas, en JSON. |
| `process_id` | texto, clave | De qué proceso es. Vacío = lo que sumaron los que ya no están. |
| `value` | decimal, obligatoria | Lo que lleva contado. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Cuánto dura:** hasta volver a arrancar.

### `change_marks`

Lo que ha cambiado, para las páginas que se ponen al día solas.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Crece con cada cambio: la versión de una página es el mayor de lo que mira. |
| `watch_id` | texto, obligatoria, única | Lo que ha cambiado (una carpeta, la papelera…), como resumen: no dice cuál es. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_change_marks_created_at`.
- **Cuánto dura:** un día.

### `claims`

Lo que alguien está haciendo ahora mismo y no puede hacer nadie más a la vez.

| Columna | Tipo | Qué es |
|---|---|---|
| `claim_key` | texto, clave | Qué es: el sitio donde se guarda (el mismo desde cualquier carpeta que llegue a él) o una tarea de mantenimiento, entre otras. |
| `process_id` | texto, obligatoria, [`processes`](#processes) | El proceso que lo hace. Si muere, queda libre. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_claims_process_id`.
- **Cuánto dura:** lo que tarda en hacerse.

### `process_turns`

Quién hace lo que hace un solo proceso.

| Columna | Tipo | Qué es |
|---|---|---|
| `name` | texto, clave | `tasks` (las tareas de mantenimiento) o `notifications` (enviar las notificaciones). |
| `process_id` | texto, obligatoria, [`processes`](#processes) | El que lo hace. |
| `expires_mono` | decimal, obligatoria | Hasta cuándo, en segundos desde que arrancó el equipo. Lo renueva mientras sirve; si no, pasa a otro. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_process_turns_process_id`.
- **Cuánto dura:** mientras sirve.

### `shown_values`

Cómo va lo que hay una vez para todos, para enseñarlo desde cualquiera.

| Columna | Tipo | Qué es |
|---|---|---|
| `name` | texto, clave | `tasks` (el programador), `vulnerabilities` (la comprobación de vulnerabilidades) o el nombre de una ubicación (si está cortada). |
| `value` | texto, obligatoria | Cómo va, en JSON. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Cuánto dura:** hasta volver a arrancar.

### `written_paths`

Lo que ha escrito StorageWeb: el índice de *Buscar* repasa su carpeta, e Integridad no lo cuenta como cambiado por fuera.

| Columna | Tipo | Qué es |
|---|---|---|
| `place` | texto, clave | En qué almacenamiento y carpeta. |
| `rel` | texto, clave | La ruta dentro de `place`. |
| `is_pending` | entero, obligatoria, `1` si no se dice otro | `1` = el índice todavía no ha repasado su carpeta. |
| `written_mono` | decimal, obligatoria | Cuándo se escribió, en segundos desde que arrancó el equipo. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_written_paths_is_pending`.
- **Cuánto dura:** seis horas.

### `seats`

Los sitios ocupados de lo que tiene un límite entre todos: trabajos, búsquedas, operaciones con cada ubicación e intentos de inicio de sesión a medias.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | texto, clave | Uno por sitio. |
| `name` | texto, obligatoria | De qué es: `jobs`, `searches`, una ubicación o la dirección o la cuenta de un intento. |
| `who` | texto, obligatoria | De quién es o de qué clase, para repartir. Vacío si da igual. |
| `process_id` | texto, obligatoria, [`processes`](#processes) | El proceso que lo ocupa. Si muere, queda libre. |
| `is_waiting` | entero, obligatoria, `0` si no se dice otro | `1` = espera su turno. |
| `since_mono` | decimal, obligatoria | Desde cuándo, en segundos desde que arrancó el equipo. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_seats_name`, `idx_seats_process_id`.
- **Cuánto dura:** lo que dura lo que lo ocupa.

### `folder_usage`

Lo que ocupa cada carpeta con cuota: la última medida y lo apuntado desde entonces.

| Columna | Tipo | Qué es |
|---|---|---|
| `folder_key` | texto, clave | La ubicación y la ruta de la carpeta, o la que tenga en común con otras. |
| `used_bytes` | entero, obligatoria | Lo que ocupa. |
| `size_complete` | entero, obligatoria | `0` = no dio tiempo a contarla entera: ocupa al menos eso. |
| `is_stale` | entero, obligatoria, `0` si no se dice otro | `1` = hay que volver a medirla. |
| `is_unknown` | entero, obligatoria, `0` si no se dice otro | `1` = todavía no se ha podido medir. |
| `measured_mono` | decimal, obligatoria | Cuándo se midió, en segundos desde que arrancó el equipo. |
| `measured_at` | texto, obligatoria | Cuándo se midió. |
| `retry_mono` | decimal, obligatoria, `0` si no se dice otro | Si no se pudo medir, hasta cuándo no se vuelve a probar, en segundos desde que arrancó el equipo. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Cuánto dura:** hasta volver a arrancar.

### `quota_reservations`

Lo que se está guardando ahora en cada carpeta con cuota: ya cuenta, aunque no haya acabado.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | texto, clave | Uno por cada cosa que se guarda. |
| `folder_key` | texto, obligatoria | En qué carpeta (`folder_usage`). |
| `process_id` | texto, obligatoria, [`processes`](#processes) | El proceso que lo guarda. Si muere, se devuelve. |
| `held_bytes` | entero, obligatoria | Cuánto se ha apartado. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_quota_reservations_folder_key`, `idx_quota_reservations_process_id`.
- **Cuánto dura:** lo que tarda en guardarse.

### `quota_measures`

Las medidas en marcha, con lo que se escribe y se borra mientras tanto.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | texto, clave | Uno por medida. |
| `folder_key` | texto, obligatoria | De qué carpeta (`folder_usage`). |
| `process_id` | texto, obligatoria, [`processes`](#processes) | El proceso que la hace. |
| `added_bytes` | entero, obligatoria, `0` si no se dice otro | Lo que se ha escrito desde que empezó. |
| `removed_bytes` | entero, obligatoria, `0` si no se dice otro | Lo que se ha borrado desde que empezó. |
| `is_doubtful` | entero, obligatoria, `0` si no se dice otro | `1` = ha cambiado algo que no se sabe cuánto ocupa: al acabar, se mide otra vez. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_quota_measures_folder_key`, `idx_quota_measures_process_id`.
- **Cuánto dura:** lo que dura la medida.

## Enlaces para compartir

### `share_links`

Los enlaces para compartir con gente sin cuenta.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `uid` | texto, obligatoria, única | Identificador público del enlace. No es su dirección. |
| `owner_id` | entero, obligatoria, [`users`](#users) | Quién lo creó. Valen sus permisos de **ahora**, no los de entonces. |
| `token_hash` | texto, obligatoria, única | SHA-256 del token de la dirección, para encontrarlo. |
| `token_enc` | texto, obligatoria | El token, **cifrado**, para que su dueño pueda volver a copiarlo. |
| `root_key` | texto, obligatoria | La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección. |
| `rel` | texto, obligatoria | Lo que comparte, dentro de ella. |
| `is_dir` | entero, obligatoria, `0` si no se dice otro | `1` = es una carpeta. |
| `mode` | texto, obligatoria | `download` (ver y descargar) o `upload` (buzón: solo subir). |
| `password_hash` | texto | Hash de la contraseña del enlace, si la tiene. |
| `expires_at` | texto | Cuándo caduca; vacío = nunca. |
| `max_downloads` | entero | Cuántas descargas admite; vacío = sin límite. |
| `downloads` | entero, obligatoria, `0` si no se dice otro | Cuántas lleva. |
| `uploads` | entero, obligatoria, `0` si no se dice otro | Cuántos archivos ha recibido. |
| `note` | texto | Nota de quien lo creó. |
| `last_used_at` | texto | Último uso. |
| `revoked_at` | texto | Cuándo se revocó. |
| `revoked_by` | texto | Quién lo revocó. |
| `revoke_reason` | texto | Por qué: `owner`, `admin` o `deleted` (se eliminó lo compartido). |
| `revoked_by_id` | entero, [`users`](#users) | La cuenta de quien lo revocó. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_share_links_owner`, `idx_share_links_root`.
- **Cuánto dura:** los revocados o caducados, `links.keep_days` días más; `0` = siempre.

### `share_link_events`

Lo que ha pasado con cada enlace. No depende de que el enlace o la cuenta sigan existiendo.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `link_uid` | texto, obligatoria | El enlace. |
| `owner` | texto | El nombre de su dueño. |
| `target_key` | texto | Lo que compartía: `<clave de la carpeta>:/<ruta>`. |
| `event` | texto, obligatoria | `created`, `updated`, `opened`, `password_failed`, `unlocked`, `download`, `zip`, `upload`, `refused` o `revoked`. |
| `rel` | texto | El archivo, dentro de lo compartido. |
| `ip` | texto | Dirección de quien lo usó. |
| `user_agent` | texto | Su navegador o programa. |
| `detail` | texto | Lo demás que se sabe del suceso. |
| `at` | texto, obligatoria | Cuándo. |
| `owner_id` | entero | La cuenta de su dueño. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_share_link_events_at`, `idx_share_link_events_link`, `idx_share_link_events_owner`.
- **Cuánto dura:** `links.history_keep_days` días; `0` = siempre.

## Lo de cada persona

### `favorites`

Las carpetas y los archivos que cada persona marca con la estrella.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `user_id` | entero, obligatoria, [`users`](#users) | De quién es. |
| `root_key` | texto, obligatoria | La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección. |
| `rel` | texto, obligatoria | La ruta dentro de ella. |
| `is_dir` | entero, obligatoria, `1` si no se dice otro | `1` = es una carpeta. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **No se repite:** `user_id` + `root_key` + `rel`.
- **Índices:** `idx_favorites_root`.
- **Cuánto dura:** hasta que se quita o se elimina el archivo.

### `recent_items`

Lo último que cada persona abrió, descargó, subió, copió o editó en la web: una fila por archivo.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Su número, nuevo cada vez que se usa: dentro del mismo segundo, el mayor es lo último. |
| `user_id` | entero, obligatoria, [`users`](#users) | De quién es. |
| `root_key` | texto, obligatoria | La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección. |
| `rel` | texto, obligatoria | La ruta dentro de ella. |
| `rel_fold` | texto, obligatoria, `''` si no se dice otro | La ruta sin mayúsculas ni tildes, para buscar. |
| `action` | texto, obligatoria | Lo último que hizo: `download`, `upload`, `edit` o `copy`. |
| `last_used_at` | texto, obligatoria | Cuándo. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **No se repite:** `user_id` + `root_key` + `rel`.
- **Índices:** `idx_recent_items_last_used_at`, `idx_recent_items_root_rel`, `idx_recent_items_user_last_used_at`.
- **Cuánto dura:** `storage.recent_keep_days` días; `0` = siempre.

### `alert_snoozes`

Los avisos del Resumen que cada administrador ha pospuesto.

| Columna | Tipo | Qué es |
|---|---|---|
| `user_id` | entero, clave, [`users`](#users) | Quién lo pospuso. |
| `key` | texto, clave | La clave del [aviso](avisos.md). |
| `snoozed_until` | texto, obligatoria | Hasta cuándo no lo ve. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Cuánto dura:** hasta que se reactiva o el aviso se vuelve a posponer. Pasada la fecha, la fila sigue pero no cuenta.

## Papelera

### `trash_items`

Lo borrado de cada carpeta. El archivo está en `.sw-trash/` de esa misma carpeta. La fila no depende de que la cuenta o la carpeta sigan existiendo.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `uid` | texto, obligatoria, única | Identificador público. |
| `root_key` | texto, obligatoria | La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección. |
| `owner_id` | entero | Si era de una carpeta personal, de quién. |
| `owner` | texto | Su nombre. |
| `location_uid` | texto, obligatoria, `''` si no se dice otro | La ubicación donde está; vacío = el disco del servidor. |
| `base` | texto, obligatoria | La ruta de la carpeta de StorageWeb cuando se borró. Con `location_uid`, dice dónde está de verdad. |
| `rel` | texto, obligatoria | Dónde estaba. |
| `name` | texto, obligatoria | Su nombre. |
| `is_dir` | entero, obligatoria, `0` si no se dice otro | `1` = es una carpeta. |
| `size` | entero, obligatoria, `0` si no se dice otro | Lo que ocupaba, en bytes; en una carpeta, la suma. |
| `deleted_at` | texto, obligatoria | Cuándo se borró. |
| `deleted_by` | texto | Quién lo borró. |
| `deleted_by_id` | entero, [`users`](#users) | La cuenta de quien lo borró. |
| `via` | texto | Por dónde se borró: `web`, `webdav`… |
| `state` | texto, obligatoria, `'trash'` si no se dice otro | `trash` (en la papelera) o `purged` (eliminado para siempre). |
| `purged_at` | texto | Cuándo se eliminó para siempre. |
| `purged_by` | texto | Quién lo eliminó. |
| `purge_reason` | texto | Por qué: `user` (quien la ve), `days` o `size` (los límites), `missing` (ya no estaba), `direct` (esa carpeta no tiene papelera) o `forever` (se eliminó sin pasar por ella). |
| `job_id` | texto | El trabajo que lo borró, si se borraron varios a la vez. |
| `stored_rel` | texto, obligatoria, `''` si no se dice otro | Dónde está dentro de `.sw-trash/`. |
| `ext` | texto, obligatoria, `''` si no se dice otro | La extensión en mayúsculas, para ordenar por tipo; vacío en carpetas o sin extensión. |
| `name_fold` | texto, obligatoria, `''` si no se dice otro | El nombre sin mayúsculas ni tildes, para ordenar y buscar. |
| `size_complete` | entero, obligatoria, `1` si no se dice otro | `0` = se midió solo una parte: ocupa «al menos» eso. |
| `purged_by_id` | entero, [`users`](#users) | La cuenta de quien lo eliminó. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_trash_items_deleted_at`, `idx_trash_items_deleted_by`, `idx_trash_items_ext`, `idx_trash_items_job`, `idx_trash_items_name`, `idx_trash_items_place_deleted_at`, `idx_trash_items_place_uid`, `idx_trash_items_purged_at`, `idx_trash_items_root_deleted_at`, `idx_trash_items_root_ext`, `idx_trash_items_root_name`, `idx_trash_items_root_rel`, `idx_trash_items_root_size`, `idx_trash_items_size`, `idx_trash_items_size_complete`, `idx_trash_items_state_deleted_at`.
- **Cuánto dura:** en la papelera, lo que digan sus límites (`trash.*`); eliminado, lo que la auditoría (`maintenance.audit_keep_days`).

### `trash_favorites`

Las estrellas de lo que está en la papelera, por si se restaura.

| Columna | Tipo | Qué es |
|---|---|---|
| `trash_id` | entero, obligatoria, [`trash_items`](#trash_items) | Lo borrado. |
| `user_id` | entero, obligatoria, [`users`](#users) | De quién es la estrella. |
| `root_key` | texto, obligatoria | La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección. |
| `sub` | texto, obligatoria | La ruta dentro de lo borrado; vacío = lo borrado mismo. |
| `is_dir` | entero, obligatoria, `1` si no se dice otro | `1` = es una carpeta. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_trash_favorites_trash`.
- **Cuánto dura:** lo que esté en la papelera.

### `trash_usage`

Cuánto hay en la papelera de cada carpeta. La mantienen tres disparadores de `trash_items`: no se escribe desde el código.

| Columna | Tipo | Qué es |
|---|---|---|
| `location_uid` | texto, clave | La ubicación, como en `trash_items`. |
| `base` | texto, clave | La ruta, como en `trash_items`. |
| `root_key` | texto, obligatoria | La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección. |
| `owner_id` | entero | Si es una carpeta personal, de quién. |
| `owner` | texto | Su nombre. |
| `items` | entero, obligatoria, `0` si no se dice otro | Cuántos elementos hay. |
| `size` | entero, obligatoria, `0` si no se dice otro | Cuánto ocupan, en bytes. |
| `partial_items` | entero, obligatoria, `0` si no se dice otro | Cuántos están sin terminar de medir. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Cuánto dura:** mientras quede algo en esa papelera.

## Índice del buscador (`storageweb-finder.db`)

### `finder_folders`

Las carpetas de cada almacenamiento y cuándo se miraron por última vez.

| Columna | Tipo | Qué es |
|---|---|---|
| `place` | texto, clave | El almacenamiento: su tipo y su descripción, con una barra vertical en medio (el disco del servidor, con su ruta; una ubicación, con su dirección). |
| `rel` | texto, clave | La carpeta; vacío = la raíz. |
| `listed_at` | texto | Cuándo se listó por última vez; vacío = nunca. |
| `dirty` | entero, obligatoria, `0` si no se dice otro | `1` = algo ha cambiado y hay que volver a listarla. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_finder_folders_dirty`, `idx_finder_folders_listed`.
- **Cuánto dura:** se puede vaciar: el índice se rehace solo.

### `finder_files`

Los archivos y las carpetas del índice: lo que se busca sin abrir nada, y su huella.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `place` | texto, obligatoria | El almacenamiento: su tipo y su descripción, con una barra vertical en medio (el disco del servidor, con su ruta; una ubicación, con su dirección). |
| `rel` | texto, obligatoria | La ruta dentro de él. |
| `parent` | texto, obligatoria | La carpeta que lo contiene. |
| `name` | texto, obligatoria | El nombre. |
| `name_fold` | texto, obligatoria | El nombre sin mayúsculas ni tildes. |
| `ext` | texto, obligatoria, `''` si no se dice otro | La extensión. |
| `is_dir` | entero, obligatoria, `0` si no se dice otro | `1` = es una carpeta. |
| `size` | entero, obligatoria, `0` si no se dice otro | Tamaño en bytes. |
| `mtime` | decimal | Fecha del archivo según su almacenamiento, en segundos desde 1970. |
| `text_state` | texto, obligatoria, `''` si no se dice otro | Si se ha leído su texto: vacío = todavía no, `done` = sí, `none` = no tiene, `skip` = no se guarda. |
| `etag` | texto, obligatoria, `''` si no se dice otro | Marca de cambio del almacenamiento (S3, Azure, WebDAV). |
| `storage_id` | texto, obligatoria, `''` si no se dice otro | Identificador que sobrevive a moverlo o renombrarlo. |
| `head_hash` | texto, obligatoria, `''` si no se dice otro | SHA-256 de los primeros 64 KB, solo de los que comparten tamaño con otro. |
| `hash` | texto, obligatoria, `''` si no se dice otro | La huella del contenido. |
| `hash_kind` | texto, obligatoria, `''` si no se dice otro | Cuál es: `sha256` (la calcula StorageWeb) o la del servicio (`md5`, `sha1`, `s3-etag`). |
| `gone_at` | texto | Cuándo dejó de estar; se guarda un rato por si aparece en otro sitio. |
| `verified_at` | texto | La última vez que se leyó entero y coincidía con su huella. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **No se repite:** `place` + `rel`.
- **Índices:** `idx_finder_files_gone`, `idx_finder_files_hash`, `idx_finder_files_parent`, `idx_finder_files_size`, `idx_finder_files_storage_id`, `idx_finder_files_text`, `idx_finder_files_verified`.
- **Cuánto dura:** lo que exista el archivo, y `finder.gone_keep_hours` más.

### `finder_text`

El texto de dentro de los archivos. Es una tabla virtual FTS5 (trigramas): `rowid` es el `id` de `finder_files`. SQLite crea para ella otras cinco, `finder_text_*`, que no se tocan.

| Columna | Tipo | Qué es |
|---|---|---|
| `body` | texto | El texto sin mayúsculas ni tildes, para buscar. |
| `raw` | texto | El texto tal cual, para enseñar el trozo que coincide. |

- **Cuánto dura:** lo que dure su archivo en el índice.

### `finder_moves`

Los archivos que el índice reconoció en otro sitio, movidos o renombrados, desde StorageWeb o fuera.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `place` | texto, obligatoria | El almacenamiento: su tipo y su descripción, con una barra vertical en medio (el disco del servidor, con su ruta; una ubicación, con su dirección). |
| `rel` | texto, obligatoria | Dónde estaba. |
| `new_rel` | texto, obligatoria | Dónde está. |
| `at` | texto, obligatoria | Cuándo se vio. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_finder_moves_at`, `idx_finder_moves_to`.
- **Cuánto dura:** `finder.moves_keep_days` días; `0` = siempre.

## Integridad y vulnerabilidades

### `integrity_events`

Lo que hay que revisar en *Integridad*, un caso por fila.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `kind` | texto, obligatoria | `modified` o `created` (fuera de StorageWeb), `mismatch` (mismo tamaño y fecha, otro contenido), `mass` (muchos cambios en poco tiempo) o `review` (en cuarentena a mano). |
| `place` | texto, obligatoria | El almacenamiento: su tipo y su descripción, con una barra vertical en medio (el disco del servidor, con su ruta; una ubicación, con su dirección). |
| `root_key` | texto, obligatoria | La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección. |
| `root_label` | texto, obligatoria | El nombre visible que tenía la carpeta. |
| `rel` | texto, obligatoria | El archivo; vacío en `mass`, que es la carpeta. |
| `seen_at` | texto, obligatoria | Cuándo se vio. |
| `changed_at` | texto | Cuándo cambió el archivo. |
| `before_size` | entero | Tamaño de lo último comprobado bien. |
| `before_mtime` | decimal | Su fecha. |
| `before_hash` | texto | Su huella. |
| `before_verified_at` | texto | Cuándo se comprobó. |
| `after_size` | entero | Tamaño de ahora. |
| `after_mtime` | decimal | Fecha de ahora. |
| `after_hash` | texto | Huella de ahora. |
| `count` | entero, obligatoria, `0` si no se dice otro | En `mass`, cuántos archivos. |
| `detail` | texto | En `mass`, los datos del cambio (JSON); en `review`, quién lo puso. |
| `state` | texto, obligatoria, `'open'` si no se dice otro | `open` o `closed`. |
| `closed_reason` | texto | `accepted` (*Es correcto*) o `gone` (el archivo ya no está). |
| `closed_at` | texto | Cuándo se cerró. |
| `closed_by` | texto | Quién lo cerró. |
| `closed_by_id` | entero, [`users`](#users) | La cuenta de quien lo cerró. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_integrity_events_file`, `idx_integrity_events_state`.
- **Cuánto dura:** abierto, hasta que se cierra; cerrado, `integrity.closed_keep_days` días más (`0` = siempre).

### `integrity_activity`

Cuántos archivos han cambiado fuera de StorageWeb o se han comprobado, por trozos de 10 minutos.

| Columna | Tipo | Qué es |
|---|---|---|
| `place` | texto, clave | El almacenamiento: su tipo y su descripción, con una barra vertical en medio (el disco del servidor, con su ruta; una ubicación, con su dirección). |
| `bucket` | texto, clave | El trozo, en UTC (`2026-12-05T02:40`). |
| `kind` | texto, clave | `modified`, `created`, `removed`, `verified` o `mismatch`. |
| `count` | entero, obligatoria, `0` si no se dice otro | Cuántos. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_integrity_activity_bucket`.
- **Cuánto dura:** `integrity.activity_keep_days` días; `0` = siempre.

### `advisory_checks`

Cada comprobación de vulnerabilidades de las bibliotecas.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `at` | texto, obligatoria | Cuándo acabó. |
| `packages` | entero, obligatoria, `0` si no se dice otro | Bibliotecas comprobadas. |
| `vulnerable` | entero, obligatoria, `0` si no se dice otro | Cuántas tienen vulnerabilidades. |
| `advisories` | entero, obligatoria, `0` si no se dice otro | Vulnerabilidades en total. |
| `ready` | entero, obligatoria, `0` si no se dice otro | Bibliotecas listas para actualizar. |
| `wait` | entero, obligatoria, `0` si no se dice otro | Bibliotecas con una versión nueva que aún no cumple el plazo. |
| `data` | texto, obligatoria, `'{}'` si no se dice otro | El detalle de cada una (JSON). |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_advisory_checks_at`.
- **Cuánto dura:** `vulnerabilities.history_keep_days` días; `0` = siempre.

## Operación

### `audit_log`

La [auditoría](auditoria.md): quién ha hecho qué.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `at` | texto, obligatoria | Cuándo pasó. |
| `username` | texto | Quién lo hizo: el nombre que tenía entonces. |
| `action` | texto, obligatoria | Qué hizo ([las acciones](auditoria.md)). |
| `target` | texto | Sobre qué: una ruta, una cuenta, un ajuste… |
| `ip` | texto | Desde qué dirección. |
| `detail` | texto | Lo demás, como `clave=valor`. |
| `level` | texto, obligatoria, `'info'` si no se dice otro | `debug`, `info`, `warning`, `error` o `critical`. |
| `user_uid` | texto | Quién lo hizo, por su uid, que no cambia. |
| `target_uid` | texto | Si es sobre una persona, su uid. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`, `created_by`, `created_by_id`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_audit_log_action_at`, `idx_audit_log_at`, `idx_audit_log_at_level_ip`, `idx_audit_log_level`, `idx_audit_log_target_at`, `idx_audit_log_target_uid_at`, `idx_audit_log_user_uid_at`, `idx_audit_log_username_at`.
- **Cuánto dura:** `maintenance.audit_keep_days` días; `0` = siempre.

### `notifications`

La cola de notificaciones y su historial: una fila por suceso y canal.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `event` | texto, obligatoria | El [tipo de notificación](../administracion/sistema/notificaciones.md#que-se-avisa). |
| `channel` | texto, obligatoria | `email`, `teams`, `telegram` o `webhook`. |
| `audience` | texto, obligatoria | `admin` (a los destinatarios del canal) o `user` (a una persona). |
| `user_id` | entero, [`users`](#users) | A quién, si es personal. |
| `dedupe_key` | texto | Lo que identifica el suceso, para no repetirlo. |
| `payload` | texto, obligatoria, `'{}'` si no se dice otro | Los datos para escribirla (JSON). |
| `state` | texto, obligatoria, `'pending'` si no se dice otro | `pending`, `sent`, `failed` (agotó los intentos) o `skipped` (no había a quién enviarla). |
| `tries` | entero, obligatoria, `0` si no se dice otro | Cuántas veces se ha intentado. |
| `next_try_at` | texto | Cuándo se vuelve a intentar. |
| `sent_at` | texto | Cuándo salió. |
| `recipient` | texto | A quién se envió. |
| `error` | texto | El último fallo. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_notifications_created`, `idx_notifications_dedupe_key`, `idx_notifications_pending`.
- **Cuánto dura:** `notifications.history_keep_days` días; `0` = siempre.

### `maintenance_runs`

Las últimas ejecuciones de cada tarea de mantenimiento, enteras.

| Columna | Tipo | Qué es |
|---|---|---|
| `id` | entero, clave | Identificador interno de la fila. |
| `task` | texto, obligatoria | La clave de la tarea. |
| `started_at` | texto, obligatoria | Cuándo empezó. |
| `finished_at` | texto, obligatoria | Cuándo acabó. |
| `duration_seconds` | decimal, obligatoria, `0` si no se dice otro | Cuánto tardó. |
| `by_hand` | entero, obligatoria, `0` si no se dice otro | `1` = la lanzó una persona con *Ejecutar ahora*. |
| `result` | texto, obligatoria, `'{}'` si no se dice otro | Lo que encontró: cifras, notas y error (JSON). |

Y las [comunes](#columnas-comunes): `created_by`, `created_by_id`, `created_at`, `updated_at`, `updated_by`, `updated_by_id`.

- **Índices:** `idx_maintenance_runs_task`.
- **Cuánto dura:** las últimas `maintenance.max_history_runs` de cada tarea.

### `maintenance_hours`

El resumen por hora de las tareas de mantenimiento.

| Columna | Tipo | Qué es |
|---|---|---|
| `task` | texto, clave | La clave de la tarea. |
| `hour` | texto, clave | La hora, en punto y en UTC. |
| `runs` | entero, obligatoria, `0` si no se dice otro | Cuántas veces se ejecutó. |
| `fixed` | entero, obligatoria, `0` si no se dice otro | Cuántas cambiaron algo. |
| `warn` | entero, obligatoria, `0` si no se dice otro | Cuántas dejaron algo por revisar. |
| `failed` | entero, obligatoria, `0` si no se dice otro | Cuántas fallaron. |
| `manual_runs` | entero, obligatoria, `0` si no se dice otro | Cuántas se lanzaron a mano. |
| `duration_seconds` | decimal, obligatoria, `0` si no se dice otro | Lo que tardaron en total. |
| `figures` | texto, obligatoria, `'{}'` si no se dice otro | La suma de cada cifra (JSON). |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Índices:** `idx_maintenance_hours_hour`.
- **Cuánto dura:** `maintenance.summary_keep_days` días; `0` = siempre.

### `metrics_reads`

Quién lee `/metrics`, sumado por hora.

| Columna | Tipo | Qué es |
|---|---|---|
| `hour` | texto, clave | La hora, en punto y en UTC. |
| `ip` | texto, clave | Desde qué dirección. |
| `access_method` | texto, clave | Cómo entró: `token`, `network`, `local` o `refused`. |
| `reason` | texto, clave, `''` si no se dice otro | Si se rechazó, por qué: `token_invalid` o `network_not_allowed`; vacío = se dejó leer. |
| `reads` | entero, obligatoria, `0` si no se dice otro | Cuántas lecturas. |
| `duration_seconds` | decimal, obligatoria, `0` si no se dice otro | Lo que se tardó en responder, en total. |
| `bytes` | entero, obligatoria, `0` si no se dice otro | Lo que se envió, en total. |
| `user_agent` | texto | El programa de la última lectura. |
| `last_at` | texto, obligatoria | Cuándo llegó la última. |

Y las [comunes](#columnas-comunes): `created_at`, `updated_at`.

- **Cuánto dura:** `metrics.reads_keep_days` días; `0` = siempre.
