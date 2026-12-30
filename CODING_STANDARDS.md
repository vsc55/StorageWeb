# Normas de código

Cómo se escribe el código de StorageWeb: las capas, los nombres, la base de datos, las rutas, la API, los formularios, los errores, la seguridad y las pruebas. Es para quien añade o cambia código, sea una persona o un agente. Lo que se ve en pantalla está en `DESIGN_SYSTEM.md`; las palabras de la interfaz, en `docs/desarrollo/TERMINOLOGY.md`; las recetas paso a paso, en `docs/desarrollo/extender.md`, y el detalle de cada módulo, en `agents/`.

## El principio: unificar por significado

**Si dos cosas son el mismo concepto, se llaman igual y siguen las mismas normas.** En la tabla, el código, la URL, el formulario, el JSON, el JavaScript y la auditoría. Y al revés: un nombre dice una sola cosa.

Lo que decide es el significado, no el parecido. Antes de poner un nombre, pregúntate qué es:

- ¿Ya existe esa cosa con un nombre? Usa ese.
- ¿Se parece, pero es otra? Dale otro nombre que lo diga.

| Caso | Mal | Bien | Por qué |
|---|---|---|---|
| Una sola cosa con cinco nombres | `ts`, `started`, `created`, `last_seen`, `when` | `at`, `started_at`, `created_at`, `last_seen_at`, `at_text` | Todos son un momento: acaban en `_at`; el que ya está escrito para leer, en `_text` |
| Un nombre para dos cosas | `Job.at` era la posición en la lista | `Job.current_run` | `at` es siempre un momento |
| Un nombre para tres cosas | `reason` era un código, un texto y una nota | `reason` (código de una lista cerrada), `message` (texto para la gente), `note` (lo que escribe una persona) | Son conceptos distintos |
| Dos cosas que se parecen | «bloqueado» para todo | `banned`, `blocked`, `throttled`, `closed`, `quarantined`, `locked` | Una dirección, una cuenta, un freno, un servicio, un archivo y un ajuste no se bloquean igual |

Lo mismo vale para el comportamiento: dos listas que se filtran, dos fichas o dos formas de revocar un token funcionan igual y usan la misma pieza.

## Arquitectura y capas

Las dependencias van en un solo sentido: `web → core → db / providers → settings`. Una capa solo importa las que tiene debajo.

| Capa | Qué lleva | Qué no puede hacer |
|---|---|---|
| `web/` | Vistas, API, plantillas, JavaScript, CSS | Tener reglas de negocio ni SQL |
| `core/` | Las reglas de negocio, un tema por archivo | Importar Flask |
| `db/` | Conexión, migraciones y repositorios | Decidir nada: solo consultas con nombre |
| `providers/` | Hablar con cada servicio de fuera y con cada método de inicio de sesión | Que otro módulo repita sus direcciones o su formato |
| `settings/` | Los ajustes, sus capas y su validación | Conocer la web |
| `cli/` | Los comandos | Copiar reglas que ya están en `core` |

- **Solo `web/` importa Flask** (y `app.py`, que monta la aplicación).
- **Los módulos sueltos** de `storageweb/` (`clock`, `text`, `uids`, `metrics`…) son herramientas: los usa cualquier capa y ellos no usan ninguna.
- **El servidor web, en sus tres archivos** (`cli/server.py`, `cli/service_host.py`, `web/transfers.py`): nada más nombra Waitress ([ADR 0025](https://vsc55.github.io/StorageWeb/arquitectura/decisiones/0025-seguir-con-flask-y-waitress/)).
- **SQLite, dentro de `db/`, y solo en los archivos que abren la base de datos.** Los demás, también los repositorios, usan los nombres de `db/types.py` (`Connection`, `Row`, `DatabaseError`, `IntegrityError`): ni `sqlite3` ni `PRAGMA` ([ADR 0026](https://vsc55.github.io/StorageWeb/arquitectura/decisiones/0026-otros-motores-de-base-de-datos/)).
- **Lo que va al revés está escrito**, con su porqué, en `EXCEPTIONS` de `tests/unit/test_layers.py`: los ajustes se guardan en la base de datos (`settings` importa `db`), las etiquetas de los permisos vienen de `core` y las órdenes que arrancan el servidor importan `web`. Añadir otra es cambiar una norma: se aprueba antes.
- **Una puerta por dato.** Cada repositorio de `db/repositories/` se usa solo desde su módulo de `core` (`DOORS` en `tests/unit/test_data_doors.py`). Los usuarios, por `core/people`; los grupos, por `core/groups`. Fuera de `db/` no hay ningún `execute`.
- **Solo `storageweb/httpclient.py` sale a internet**, salvo los protocolos propios que admite `tests/unit/test_network_boundary.py`.
- **Lo que se puede ampliar se registra solo** (ADR 0015): avisos, tareas, comandos, métodos de inicio de sesión, tipos de almacenamiento y resultados del buscador. No se añaden listas centrales.

```python
# Mal: una vista que va a la base de datos por su cuenta
from ...db.repositories import users
row = users.get_by_uid(conn, user_uid)

# Bien: por su puerta
from ...core import people
row = people.get_by_uid(conn, user_uid)
```

## Archivos y directorios

- **Un tema por archivo.** Un módulo que junta varios temas pasa a ser un paquete, y su `__init__` solo vuelve a exportar lo que se usa desde fuera (`core/storage/`, `core/links/`, `core/mfa/`). Sus submódulos se importan entre ellos directamente.
- **Un submódulo no se llama como una función del paquete**: la taparía.
- **Una página de la administración, una clave** (`nav.PAGES`): la misma en su sección de ajustes, su URL, su vista, su plantilla y su script. `homes` es `/admin/settings/homes`, `views/settings/homes.py` y `admin/settings/homes.html`. Las claves de zona (`access`, `security`, `system`) nunca son una página.
- **Una página de ajustes, un tema.** Un ajuste nuevo que no es del tema de ninguna página pide una página nueva; no se mete en la que haya a mano.
- **Una vista por página, un módulo por recurso de la API** (`web/api/v1/<recurso>.py`), con la lista de sus rutas al principio.
- **Las plantillas, por tema**: en la raíz, solo lo que usan todas las zonas; lo demás en `files/`, `links/`, `auth/`, `profile/` y `admin/<zona>/`. Los trozos de una página de ajustes van en `admin/settings/<página>/`, uno por pestaña y `_band.html` para su franja de estado.
- **El CSS y el JavaScript, por tema**: ver `DESIGN_SYSTEM.md` (*Variables y estilos compartidos*).
- **Las pruebas, por zona**: `tests/unit/`, `tests/integration/<zona>/` y `tests/browser/`.

## Nombres

### Personas, grupos y carpetas

| Nombre | Qué lleva |
|---|---|
| `user` | La fila entera de una cuenta |
| `username` | El nombre con el que entra |
| `user_id` | El número interno. No sale de la base de datos |
| `user_uid`, `group_uid`, `share_uid`, `location_uid` | El identificador público (UUID): URLs, formularios, API y auditoría |
| `label` | El nombre que le pone una persona a una cosa (grupo, carpeta, ubicación, token, passkey) |
| `name` | El nombre de un archivo, o el técnico de algo que no nombra una persona (una tarea) |
| `display_name` | El nombre visible de una cuenta. Para enseñarlo, `people.shown_name` |
| `external_id`, `storage_id` | El identificador que da un proveedor y el que da el almacenamiento, nunca `id` a secas. En los accesos, `ref` es un uid o un `external_id`, según el tipo |
| `<papel>_by`, `<papel>_by_id`, `<papel>_by_uid` | Quién lo hizo (`created_by`, `deleted_by`): su nombre de entonces, su cuenta en la base de datos y su uid fuera de ella |
| `address` | Lo que identifica una carpeta en las direcciones (`/f/<address>/`) |
| `root_key` | Lo que se guarda de una carpeta: `home` o su uid |
| `rel` | Una ruta dentro de una carpeta. En las URLs y el JSON, `path`. `sub` es solo la de dentro de un elemento de la papelera |
| `field`, `key` | La ruta de un ajuste (`quotas.home_quota_mb`) y la clave de algo en su catálogo (un permiso, una página) |
| `share`, `link` | Una carpeta compartida y un enlace para compartir |
| `note`, `reason`, `message`, `hint` | Texto libre de una persona, un código de una lista cerrada, un texto para la gente y la línea de ayuda de una opción |
| `notice` | Una advertencia que se enseña junto a algo |

### Fechas, tamaños y cantidades

| Nombre | Qué lleva |
|---|---|
| `at`, `<qué>_at` | Un momento, en texto ISO y UTC (`created_at`, `expires_at`) |
| `now`, `now_iso`, `now_ts`, `<qué>_mono` | La hora actual como `datetime`, en texto, en segundos y el reloj monotónico |
| `<qué>_since`, `<qué>_until` | Desde cuándo y hasta cuándo dura un estado |
| `since`, `before`, `until` | Los límites de una consulta |
| `mtime` | La fecha de un archivo, en segundos. En la API y las exportaciones, `modified_at`, en texto |
| `<qué>_seconds`, `_minutes`, `_hours`, `_days` | Una duración: siempre con su unidad (`duration_seconds`, `wait_seconds`, `days_left`). Cada cuánto, `interval_<unidad>` |
| `<qué>_text` | Lo mismo, ya escrito para enseñarlo (`size_text`, `at_text`, `duration_text`) |
| `size`, `used` | Bytes. En los ajustes, `<qué>_mb` |
| `count`, `<qué>_count` | Cuántos. El plural a secas (`files`) es la lista |
| `percent` | De 0 a 100 |
| `has_more`, `more_count`, `next_url` | Si una lista sigue, cuántos quedan y de dónde se piden |

### Estados

- `state` es un código y `state_label`, su texto. `status` es otra cosa: un código HTTP, o lo que se contesta al preguntar cómo está algo (`mfa.status`).
- Sí o no: `enabled`, `<qué>_enabled`, `is_<qué>`, `has_<qué>`, `can_<qué>`. Un sustantivo suelto (`trash`, `secret`) no dice que sea un sí o un no.
- `tone` es `ok`, `info`, `warn`, `bad` u `off`. `danger` queda para lo que destruye.
- `access_level` es `read`, `write` o `none`. `level` a secas es solo el de la auditoría (`min_level`, su filtro).
- Lo que no deja pasar tiene un nombre por cosa: `banned` (una dirección con una regla: `ip_ban_*`, `ip_rules`), `blocked` (una cuenta que alguien ha bloqueado: `users.blocked_until`), `throttled` (una dirección o una cuenta, por sus intentos fallidos: `login_failures`), `closed` (un servicio parado), `quarantined` (un archivo) y `locked` (un ajuste fijado en `config.json` o en el entorno; nunca una persona).
- Por dónde se hace algo es una de `core/vias.VIAS`: `web`, `webdav`, `vscode`, `api` o `links`. La de una petición la da `guards.request_via`; en la auditoría va al final del detalle (`via=webdav`) y la de la web no se escribe.

### Funciones y métodos: un verbo, un significado

| Verbo | Qué hace |
|---|---|
| `get`, `get_by_<clave>` | Devuelve una fila, o `None` |
| `find` | Busca en una lista ya cargada; el elemento, o `None` |
| `list_all`, `list_for_user` | Devuelve una lista |
| `page` | Un trozo de una lista larga |
| `load`, `read` | Lee del disco o de la base de datos |
| `fetch` | Sale a internet |
| `create` | Hace una entidad que no existía |
| `add`, `remove` | Mete en una lista y saca de ella (un favorito, un miembro, un filtro) |
| `put` | Crea o sustituye |
| `update` | Cambia algunos campos |
| `set_<campo>` | Cambia un campo |
| `delete`, `delete_before` | Hace que algo deje de existir; lo anterior a una fecha |
| `clear` | Vacía |
| `purge` | Elimina para siempre de la papelera |
| `discard` | A la papelera, o tira algo a medias |
| `revoke` | Un token o un enlace |
| `check` | Mira o valida, sin conectar |
| `test`, `test_draft` | Conecta de verdad; con lo escrito y sin guardar |
| `verify` | Una firma o una contraseña |
| `require_<qué>`, `ensure_<qué>` | Lanza un error, o corta la petición, si no se cumple. Lo nuevo que lanza se llama así, nunca `check` |
| `<cosa>_or_404` | En una vista: la cosa, o un 404 si no está o no se puede ver |
| `block` y `unblock` | Lo que se deshace va en pareja, con el mismo verbo. Activar y desactivar es una sola, `set_enabled` |
| `count_<qué>`, `counts` | Cuántos; cuántos de cada estado |
| `connect`, `disconnect` | La cuenta de una persona |
| `register`, `unregister` | Una aplicación en el proveedor |
| `clear_cache`, `invalidate` | Tira lo que hay en memoria; lo marca como cambiado |

```python
# Mal                                    # Bien
offense(conn, ip)                        record_offense(conn, ip)
list_rules(conn); all_links(conn)        list_all(conn)
for_user(conn, uid); rows_of(conn, uid)  list_for_user(conn, uid)
try_password(…)                          test_password(…)          # conecta de verdad
```

### Variables, clases y constantes

- Python: `snake_case` y clases en `CamelCase` con las siglas enteras (`EntraIDMethod`, `SMTPError`). JavaScript: `camelCase`.
- **El nombre solo es el objeto; su referencia lleva `_key`, `_uid` o `_id`**: `share` y `share_uid`, `location` y `location_uid`. En un ajuste, `credential` o `group` guardan la referencia.
- Una variable de una letra solo vale en su propio bucle. Lo que la vista pasa a la plantilla lleva el nombre entero (`filters`, no `f`): los ajustes de una sección, `<sección>_cfg`; las tablas de textos, en minúsculas (`state_labels`, `story_icons`); los datos de la página, `page_data` o `<página>_now`.
- **Las constantes dicen qué son y en qué unidad**: `MAX_<QUÉ>`, `MIN_<QUÉ>`, `<QUÉ>_SHOWN` (cuántos se enseñan), `<QUÉ>_KEPT` (cuántos se conservan), `_SECONDS`, `_MINUTES`, `_DAYS`, `<QUÉ>_CACHE_SECONDS`, `<QUÉ>_LABELS` (una tabla de textos), `<QUÉ>_KEY` (la clave de un estado guardado), `EXPORT_COLUMNS`. Lo mismo seguido que se junta en una línea es `RUN_GAP_MINUTES`.
- Las cifras de una página: `active_count`, nunca `active` solo; `db_size`; `oldest_at`.
- Un texto preparado para buscar en él es `<qué>_fold`. La clave de un estado interno guardado, `state:<qué>`.
- Las macros: `locked` es sí o no y `off`, el atributo ` disabled` ya escrito; `help` es el texto de un campo, `subtitle` va bajo un título, `detail` es el dato de al lado.

### Cada tema, sus palabras

| Tema | Nombres |
|---|---|
| Entrar | `login` (el acto), `auth` (los métodos y sus ajustes), `mfa` (dos pasos; `enroll`, nunca `enrol`), `entraid` (Microsoft Entra ID) |
| Un método | `method` (el método, `oidc-<uid>`), `source` (de dónde viene una cuenta o un grupo), `section` (los ajustes de un proveedor), `page_key` (la clave de una página; `page` es el número de una lista larga) |
| El buscador | `finder` (el de archivos: `finder.*`, `core/finder/`, tablas `finder_*`), `search` (Ctrl+K y el acto de buscar) |
| Avisar | `alert` (lo que enseña el Resumen; clave `<cosa>_<estado>[:<cuál>]`), `notification` (lo que se envía), `warning` (nivel de la auditoría y resultado de una tarea) |
| Trabajar por detrás | `job` (trabajo en segundo plano), `task` (tarea de mantenimiento), `run` (cada vez que se ejecuta), `round` (una vuelta entera a todo) |
| Una ubicación | `type` (su tipo), `on_conflict` (qué hacer si el nombre está cogido) |
| Un enlace | se revoca; el que recibe archivos (el buzón) lleva `mode` = `upload`; quien lo abre hace una visita |
| Reenviar la auditoría | el módulo es `siem`; los avisos, las acciones y las rutas, `audit_forward` |
| VS Code | `serverUrl` (una dirección), `serverId`, `connectionId`, `server` (solo un objeto con sus datos), `link` (con qué se sincroniza una carpeta), `rootKey` y `remotePath` (la carpeta del servidor y la ruta de dentro, lo que se guarda), `remoteFolder` (las dos juntas, como se pide al servidor); lo que dice un servidor es `proposed` o `required`. `desktop` es el protocolo de `/connect/desktop` y `windows`, lo que ve la persona |

Los nombres de otros (los claims de Entra ID, WebAuthn, SAML, la API de VS Code) se dejan como los escribe su documento.

## Base de datos

- **Una tabla se llama en plural de lo que es una fila** (`trash_items`, `recent_items`, `mfa_recovery_codes`) y un índice, `idx_<tabla>_<columnas>`.
- **Una referencia acaba en `_id` o en `_uid`**, según lo que lleve. Dentro de la base de datos se usa el id; lo que sale (URLs, API, CSV, SIEM) lleva el uid. El `uid` lo pone el repositorio: se inserta siempre por él.
- **Quién y cuándo, en todas las tablas**: `created_at` y `updated_at`. Las que cambia una persona llevan además `created_by` y `updated_by` (el nombre de entonces) con `created_by_id` y `updated_by_id` (la cuenta: `REFERENCES users(id) ON DELETE SET NULL`). Se rellenan en la misma sentencia, con `created()`, `updated_sql()` o `update_row()` de `db/connection.py`; nunca con disparadores.
- **Lo que no tiene valor es `NULL`**, nunca un texto vacío: `x or None` al guardar y `row["note"] or ""` al enseñarlo. Las excepciones están en `EMPTY_IS_A_VALUE` (`tests/unit/test_migrations.py`).
- **Las fechas, en texto ISO y UTC.** Las listas de claves cortas, separadas por comas; lo demás con forma, JSON.
- **Un repositorio son funciones sueltas** que reciben la conexión como primer argumento. Los valores van siempre como parámetros (`?`), nunca dentro del texto de la consulta.
- **Una consulta vale en cualquier motor.** Se escribe de la manera común; lo que cada uno escribe a la suya (el día en una zona, comparar sin tildes, qué índice usar) sale de `db/sql.py`. Un `INSERT` del que hace falta el id, con `insert()` ([ADR 0026](https://vsc55.github.io/StorageWeb/arquitectura/decisiones/0026-otros-motores-de-base-de-datos/)).
- **Una migración aplicada no se toca.** Se añade otra con el número siguiente en `db/migrations/`. El servidor de desarrollo las aplica al momento, así que también cuenta la que todavía no se ha publicado.
- **Una migración se escribe una vez, para SQLite,** y `db/schema.py` la pasa a los demás motores. Lo que no sepa traducir, como un disparador, va además en `db/migrations/postgresql/` y en `db/migrations/mysql/`, con el mismo número ([ADR 0026](https://vsc55.github.io/StorageWeb/arquitectura/decisiones/0026-otros-motores-de-base-de-datos/)).

| Mal | Bien |
|---|---|
| Tabla `trash`, columna `ts` | Tabla `trash_items`, columna `deleted_at` |
| `share_links.user_id` (¿quién es?) | `share_links.owner_id` |
| `shares[].location`, `groups[].group` | `location_uid`, `group_uid` |
| `metrics_reads.way`, `agent` | `access_method`, `user_agent` |
| `favorites.root` (¿una fila, una ruta, una clave?) | `favorites.root_key` |

## Rutas y parámetros

- Palabras en minúsculas con guion, y el verbo al final si hace falta: `/admin/locations/<uid>/test-draft`, `/clear-index`.
- Una persona, un grupo, una carpeta, una ubicación o una credencial va en las URLs por su **uid**, nunca por su número interno. Solo van por él los tokens, los tokens por recoger, las passkeys y las reglas de direcciones (`token_id`, `offer_id`, `passkey_id`, `rule_id`), también en la API: no tienen uid, y la vista comprueba de quién son.
- Un argumento, un significado en todas las páginas:

| Argumento | Qué es |
|---|---|
| `next` | La dirección a la que se vuelve (se valida con `safe_next`) |
| `tab`, `view`, `layout`, `period` | La pestaña, la vista, cómo se dibuja esa vista y el periodo. Con varias en una página, `<pestaña>_view`, `<qué>_period` |
| `q`, `page`, `per_page`, `sort`, `order` | Buscar, paginar y ordenar. Con dos listas en una página, `<lista>_q`, `<lista>_page`, `<lista>_per_page` |
| `state`, `enabled`, `kind`, `action`, `min_level` | Filtros |
| `fragment` | El trozo de la página que se pide (`rows`, `text`, `timeline`, `entries`, `form`) |
| `format` | `csv`, `json`… en una ruta `/export` |

| Mal | Bien |
|---|---|
| `?u=…`, `?person=…`, `?who=…` | `?user_uid=…` |
| `?mtab=`, `?ltab=`, `?aperiod=` | `?tab=`, `?period=` |
| `?rows=1`, `?partial=1`, `?modal=1` | `?fragment=rows`, `?fragment=form` |
| `/tokens/<id>/delete` | `/tokens/<id>/revoke` |

- Las cabeceras propias empiezan por `X-StorageWeb-`.

## La API

La de los programas es `/api/v1` y `/api/v1/admin` (ADR 0020). Las rutas de la web también contestan JSON, pero no son la API y pueden cambiar.

- **REST**: el recurso en la ruta y el verbo en el método (`GET`, `POST`, `PUT`, `PATCH`, `DELETE`). Lo que tarda responde `202` y se sigue en `/api/v1/jobs/<id>`.
- **Siempre JSON**, también los errores, y las claves en `snake_case`, con los nombres de esta página.
- **Un error** es `{"error": "texto para la persona"}` con su código HTTP y, si un programa tiene que distinguirlo, su motivo en `X-StorageWeb-Reason` (`guards.deny(status, reason)`; la lista, en `docs/referencia/codigos-de-error.md`).
- **Varias cosas a la vez**: lo hecho es una lista con su nombre (`saved`, `transferred`) y `errors`, una lista de objetos con `error` y de qué es (`name`, `path` o `username`).
- **Una persona** es `user_uid` o `username`, según lo que lleve. Solo un filtro admite las dos cosas, y se llama `user` (`GET /api/v1/admin/links?user=`).
- **Una lista larga** lleva `total` y `offset`. Archivo o carpeta es `type`: `file` o `dir`. «Todos» es `all`; el `*` solo existe en `config.json`.
- **No sobrescribir sin querer**: `If-Match` e `If-None-Match` con `guards.require_preconditions`.
- **La lógica no se repite**: la API llama a las mismas funciones de `core` que la web, con las mismas reglas y la misma auditoría.
- **Dentro de `v1` solo se añade.** Una ruta nueva va en el módulo de su recurso y se describe en `src/storageweb/web/api/openapi.yaml`. Un test exige que la especificación y las rutas coincidan, y `tests/api_contract.py`, que cada respuesta sea como dice.

```json
// Mal                                        // Bien
{"done": ["a.txt"],                           {"transferred": ["a.txt"],
 "errors": ["b.txt: ya existe"],               "errors": [{"path": "b.txt", "error": "Ya existe"}],
 "is_dir": true, "expires": "…"}               "type": "dir", "expires_at": "…"}
```

## Formularios y HTML

- **Un campo se llama como el dato que cambia.** El de un ajuste, `seccion_campo` (`quotas_home_quota_mb`) y su ancla, `f-seccion-campo`. El de un método de inicio de sesión empieza por su clave (`pam_service`).
- Los campos de una tabla de casillas llevan sus partes con guion bajo: `access_<uid del grupo>_<uid de la carpeta>`.
- **Lo que busca un script es un `data-*`**, nunca una clase de estilo. Acaba en `-url` si lleva una dirección (menos `data-href` y los que son también el gancho, como `data-ip-check`). Las clases `js-*` que ya hay se quedan (`OLD_HOOKS` en `tests/unit/test_code_rules.py`); no se añaden más.
- **Todo `POST` lleva su `_csrf`**; desde JavaScript, `SW.fetch` pone la cabecera.
- **Las plantillas enseñan, no calculan**: las tablas de textos, el recuento y el tono de una banda se preparan en Python (`PAGE_LABELS` de `core/blocking/page.py`, la `band` de cada vista).
- `{% from … import … %}` lleva `with context` si la macro usa `csrf_token`, `request` o una variable común. Nunca `{% set _ = … %}`: tapa la traducción.
- Una variable que la plantilla puede no recibir lo dice con `|default('')`. En las pruebas, una que falta es un error.
- Sin estilos ni scripts dentro del HTML: la CSP los bloquea.

```jinja
{# Mal: el formulario escrito a mano, un color que no es el de la pregunta y un nombre que no es el del dato #}
<form method="post" action="/tokens/{{ t.id }}/delete"><button class="btn btn-danger">X</button></form>

{# Bien: la pieza común #}
{{ revoke_token(url_for('settings.user_token_revoke', user_uid=user['uid'], token_id=t['id']),
                _('Revoke the token «%(name)s»?', name=t['label']), next_url=next_url) }}
```

## JavaScript

- **Componentes, siempre**: `SW.component(selector, init)`. Prepara lo que ya está y lo que llega después. Nunca `querySelectorAll(...).forEach(addEventListener)` al arrancar: deja sin preparar lo que llegue luego (`docs/desarrollo/extender.md`, *JavaScript de una página*).
- **Una acción nunca recarga la página**: `data-quiet` en el formulario, `data-quiet-swap="#a, #b"` para lo que cambia y `action_done(...)` en la vista.
- Las peticiones van con `SW.fetch`; una ventana, con `SW.dialog`; una pregunta, con `SW.confirm`. Nunca `confirm`, `alert` ni `prompt` del navegador.
- `render` rehace el contenido, `paint` cambia solo clases y textos, `show` y `hide` enseñan y ocultan, `ask` y `load` preguntan al servidor (`askSoon`, cuando se deja de escribir).
- Lo que se guarda en el navegador se llama `sw.<página>.<qué>`.
- Sin módulos ES, sin empaquetador y sin npm. Las bibliotecas de fuera se copian con `tools/vendor.py`, con su versión y su huella.
- Un texto que se busca va en el cuerpo de un `POST`, no en la URL: se quedaría en los registros del proxy.

## Ajustes

- **Un ajuste, un nombre en todas partes**: `seccion.campo` en `config.json`, `STORAGEWEB_<SECCION>__<CAMPO>` en el entorno, `seccion_campo` en su formulario.
- Va en la sección del tema al que pertenece: `quotas.*`, `uploads.*`, `finder.*`, `tables.*`. `storage.*` es solo de carpetas y ubicaciones.
- El nombre dice qué es y en qué se mide: `max_<qué>`, `<qué>_keep_days`, `<qué>_enabled`, `tls_verify`, `<qué>_allowed_networks`, `<qué>_file`, `password_reject_<qué>`. `encryption.key` cifra los secretos y `secret_key` solo firma las sesiones.
- Se registra **una vez** en `settings/fields/`, con su texto, su página y sus palabras para el buscador. De ahí salen la referencia, el buscador y la marca de origen.
- Un ajuste o una variable `STORAGEWEB_*` que no existe se avisa al arrancar y en `config-check` (`settings/unknown.py`), comparando con lo que hay; nunca con una lista de nombres viejos. Las demás variables nuestras van en `env.ENV_OTHERS`.

| Mal | Bien |
|---|---|
| `storage.home_quota_mb` | `quotas.home_quota_mb` |
| `sharing.links_enabled` | `links.enabled` |
| `session.lifetime_hours` (no dice de qué) | `session.idle_hours` |
| `notifications.personal_off` | `notifications.personal_not_offered` |

## Comandos, tareas y auditoría

- **Comandos**: `<cosa>-<verbo>` (`user-create`, `backup-restore`, `config-check`), con las opciones llamadas como el campo que cambian (`--display-name`, `--home-path`, `--note`). Mal: `user-add`, `user-del`, `user-passwd`.
- **Tareas**: `<cosa>_cleanup` limpia, y apunta `<cosa>_cleaned`.
- **Una acción de la auditoría dice qué pasó, en participio**: `link_revoked`, `backup_restored`. Cambiar algo es `<cosa>_updated`. Mal: `link_download`, `credential_changed`.
- **El detalle son pares `clave=valor`** de una lista cerrada (`docs/referencia/auditoria.md`, *Las claves del detalle*). Se escriben con `detail_of(...)` y se leen con `detail_pairs`, `value_of` y `number_of`; nunca a mano. `result` es `ok` o `failed`, con el texto en `error`; `fields` es lo que cambió; `size`, siempre bytes. `reason` es un código de una lista cerrada, el mismo en todas partes (`token_invalid`, `network_not_allowed`, `quota_exceeded`, `integrity_blocked`, `throttled`, `disabled`). Los textos libres (`TEXT_KEYS`) van entre comillas.
- Toda acción tiene su fila en la referencia y su frase en `core/audit/sentences.py`: un código nunca se enseña a nadie.

## Errores y excepciones

- **Lo que ve una persona hereda de `UserError`** (`settings/errors.py`), nunca un `ValueError` con texto. Se lee `exc.message`, nunca `str(exc)`; si también puede ser un error del sistema, `backends.error_text(exc)`. Si es de un campo del formulario, lo dice `form_field`.
- **`ConfigError`** tiene dos textos: `str(exc)`, con el nombre técnico del ajuste, para `config.json` y la API; `exc.message`, con el nombre que se ve, para la web (`form_message` si se dio y, si no, las rutas cambiadas por su nombre con `fields.in_words`). Con `errors.in_form(form_field, where=, label=)`, los que salgan de dentro llevan los dos.
- **`core` lanza, la web traduce.** Un formulario que no se guarda responde 400 con la misma página, lo escrito y el error (`DESIGN_SYSTEM.md`, *Formularios y validación*).
- **Un 403 o un 401 dicen por qué**: `guards.deny(status, reason)`. Lo que una persona no puede ver es un 404 sin más, exista o no.
- **Un proveedor de datos no lanza**: devuelve `{"ok": False, "error": …}` y decide quien pregunta. Un canal de envío lanza su propio error.
- Un aviso del Resumen, una tarea o la auditoría que fallan no tumban la página: se apuntan y se sigue.

```python
# Mal: el texto técnico, y en un aviso que se pierde
except ConfigError as exc:
    flash(str(exc), "error")
    return redirect(url_for("locations.new"))

# Bien: la misma página, con lo escrito y el error junto a su campo
except ConfigError as exc:
    return render_template("admin/locations/edit.html", error=exc, …), 400
```

## Validación y datos

- **Lo que llega se valida en el servidor**, con las funciones que ya hay: `settings/checks.py` (enteros, listas, fechas), `forms.choice`, `forms.query_arg`, `forms.page_of`, `forms.date_arg`.
- **Rutas y nombres de archivo**: `backends.clean_rel`, `resolve_inside`, `resolve_entry` y `safe_filename`. Sin excepción. En una vista, `guards.root_or_404` y `guards.rel_or_404`.
- **Fechas**: `storageweb/clock.py`. Se guardan en UTC y se enseñan en la zona de la instalación con los filtros de siempre. Una fecha que llega de fuera (un servicio, un formulario, la API) se lee con `clock.parse_iso`; una que ha escrito StorageWeb puede leerse con `datetime.fromisoformat`.
- **Textos**: comparar sin mayúsculas ni tildes es `text.fold`; ordenar como una persona, `text.natural_key`.
- **XML de fuera**, solo con `xmlsafe.parse`. **CSV**, con `downloads.csv_response` o `text.csv_text`, que protegen de las fórmulas.
- **Escribir un archivo entero**: `fsutil.atomic_write`; una clave, `fsutil.write_private`.

## Seguridad y permisos

- **Cada acción comprueba sus permisos en el servidor**, aunque el botón no se enseñe: `guards.require_perms`, `require_transfer_perms`, `admin_required`. La web, WebDAV, la API y los trabajos usan las mismas funciones.
- **Lo que se escribe, dentro de una reserva de la cuota** (`with quota.reserve(…)`): mira si cabe, aparta el sitio y lo apunta o lo devuelve al acabar. `quota.record` es para lo que se borra. **Antes de abrir**, la cuarentena (`guards.require_unblocked`).
- **Lo que hace alguien se audita** (`guards.audit_event`, `audit.log`), también lo que se deniega.
- **Un secreto no se enseña, no se registra y no se guarda en claro**: `secretbox` cifra los de los ajustes; de un token o un enlace se guarda su huella.
- **CSRF en todo `POST`**. Las excepciones son listas cerradas en `web/guards/`.
- **La CSP** no deja scripts ni estilos en línea, ni orígenes que no declare un método de inicio de sesión.
- **Una acción larga vuelve a mirar los permisos** mientras dura (`guards.transfer_guard`, `_still_allowed` en los trabajos).
- **Abrir una página nunca conecta** con una ubicación, un directorio ni un servicio de fuera: se enseña lo último que se supo, y conectar es un botón.
- La versión de StorageWeb no se enseña sin sesión.

## Reutilizar

**Antes de escribir algo, búscalo.** El catálogo entero está en `agents/piezas-comunes.md`; lo que más se necesita:

| Para | Se usa |
|---|---|
| Decir quién es alguien | `people.shown_name`, la macro `who()`, `person_name()` |
| Filtrar por persona | `people.filter_of`, nunca por el nombre |
| Recordar una vista o un filtro | `forms.remembered`, `forms.use_view` |
| Periodos de una página | `core/periods.py` |
| Paginar | `_pager.html` y `forms.per_page` |
| Un nombre para un clon | `named.copy_label` |
| Descargar | `downloads.attachment`, `zip_response`, `table_response` |
| Leer un trozo de un archivo | `backends.read_at` |
| Hablar por HTTP | `httpclient.fetch_json`, `fetch`, `request` |
| Un desplegable que busca | `SW.combo` |
| Ordenar arrastrando | `SW.reorder` |
| Una lista que carga más | `[data-more-list]`, `SW.nearView` |

Si lo que hay se queda corto, se amplía. No se hace otro al lado: dos piezas para lo mismo acaban siendo distintas.

**Todavía no hay ninguna instalación en producción.** Al cambiar un nombre o un formato se cambia en todas partes y se quita lo viejo: ni alias, ni conversiones, ni avisos sobre lo de antes.

## Dependencias

- Las mínimas. Lo que la biblioteca estándar resuelve se escribe aquí. Una dependencia nueva hay que justificarla y aprobarla antes.
- `pyproject.toml` lleva los rangos y `requirements/*.txt`, las versiones fijas con su huella. No se editan a mano ni se instala nada suelto en el `.venv`: se añade en `pyproject.toml` y se ejecuta `python tools/deps.py lock`.
- Una biblioteca opcional es un extra: se importa dentro de la función que la usa, y si está instalada se mira con `importlib.util.find_spec`.
- Nunca npm. La extensión de VS Code no tiene dependencias.

## Textos e idiomas

- Lo que ve la gente se escribe **en inglés** y pasa por `_()`, `ngettext` o `_l` (en constantes); en JavaScript, `SW.t` con el texto en `web/js_messages.py`. Después, `tools/i18n.py update` y se traduce al español.
- Una frase entera con parámetros (`%(name)s`), nunca trozos sumados ni f-strings.
- El mismo texto inglés con dos traducciones lleva contexto: `pgettext(contexto, texto)`, o `_lp` en una constante. Reutilizar un texto reutiliza su traducción.
- El idioma de la web es el de la persona, el de la sesión, el del navegador (`Accept-Language`) o `default_locale`, en ese orden; el de la CLI, `STORAGEWEB_LANG` o el del sistema.
- Los comentarios, los docstrings, la documentación y los commits, en español. Las guías de `agents/` van en inglés, porque son para agentes de IA; su título y su primera línea, en español. Un commit cuenta el resultado en presente («fix: Las listas se buscan al escribir»), como dice `CONTRIBUTING.md`. Los logs, en inglés y sin traducir.
- **El código se nombra en inglés**: los archivos y sus carpetas, las funciones, las clases, las variables, las claves, las clases de CSS, las tablas y las pruebas, también lo que solo se usa en desarrollo. Los archivos de `docs/` y `agents/` se llaman en español, salvo las normas (`CODING_STANDARDS.md`, `DESIGN_SYSTEM.md` y `TERMINOLOGY.md`). Los datos de muestra de una prueba (una carpeta «Informes», un grupo «ventas») pueden ir en español.
- Las palabras de la interfaz, en `docs/desarrollo/TERMINOLOGY.md`.

## Estilo

- `from __future__ import annotations`, docstring en cada módulo y en lo que no se explica solo. El código del servidor sirve en Linux y Windows, y el de los clientes, también en macOS: `pathlib`, sin rutas con `/` escritas a mano.
- **Líneas de 120 caracteres** como mucho. Las que ya pasan de ahí se parten al tocarlas; no se reformatea nada en masa. En Python hay un tope que solo baja (`LONG_LINES` en `tests/unit/test_code_rules.py`).
- `ruff check` no señala nada. Mira errores y normas, no el formato: no se usa `ruff format`. Las reglas, en `pyproject.toml`.
- Una marca `# noqa` lleva su regla y, al lado, el motivo.
- **Python 3.15** es la versión del proyecto y la mínima (`requires-python`): el `.venv`, el CI, la imagen Docker y la release. No se escribe código para las anteriores ni se prueban.
- Un comentario dice **por qué**, no qué hace la línea.
- Un import dentro de una función lleva su motivo al lado (`# noqa: PLC0415 (core depende de settings)`). No hace falta en `cli/`, donde cada orden importa lo suyo, ni en los que montan la aplicación.

## Pruebas

- **Todo cambio lleva su prueba**: en `tests/unit/` la lógica, en `tests/integration/<zona>/` el HTTP y en `tests/browser/` lo que vive en el JavaScript. Cómo están montadas, en `agents/pruebas.md`.
- Un fallo se arregla con una prueba que fallaba antes.
- Una función se sustituye en el módulo que la llama. La red, siempre falsa: `helpers.fake_http`.
- Lo que falla se arregla: no se salta la prueba ni se afloja su condición.

Estas pruebas vigilan las normas de esta página:

| Prueba | Falla cuando |
|---|---|
| `ruff check` | Hay un import o una variable sin usar, una clave repetida, un `except Exception` o un import dentro de una función sin su motivo, una fecha sin zona, o falta `from __future__ import annotations` |
| `tests/unit/test_layers.py` | Una capa importa de otra que no tiene debajo, algo fuera de `web/` importa Flask, se nombra Waitress fuera de sus archivos o `sqlite3` fuera de los suyos, o un repositorio escribe SQL que solo vale en SQLite |
| `tests/unit/test_standards.py` | Estas normas o `agents/` citan un archivo o un nombre que ya no existe |
| `tests/unit/test_code_rules.py` | Un error que ve la gente no es un `UserError` o se lee con `str(exc)`; un log está en español; un `result` no es `ok` ni `failed`; una URL lleva un número interno; una plantilla lleva `style=`, `onclick=` o `{% set _ %}`; se usa una ventana del navegador; hay una clase `js-*` nueva o más líneas largas |
| `tests/unit/test_names.py` | Vuelve un nombre descartado, o una referencia no acaba en `_id` o `_uid` |
| `tests/unit/test_english_names.py` | Un archivo o un nombre del código está en español |
| `tests/unit/test_hooks.py` | Un `data-*`, un id o una clase se escribe y no se lee, o al revés |
| `tests/unit/test_undefined_names.py` | El código usa un nombre que no existe |
| `tests/unit/test_cited_pages.py` | Un texto manda a una página o a una pestaña que no se llama así |
| `tests/unit/test_cited_names.py` | La documentación cita una orden, un ajuste, una ruta, una variable, un archivo o una métrica que no existe; una captura no se hace o no se usa |
| `tests/unit/test_words.py` | Un texto usa una palabra descartada |
| `tests/unit/test_data_doors.py` | Un repositorio se usa sin pasar por su puerta, o hay SQL fuera de `db/` |
| `tests/unit/test_network_boundary.py` | Un módulo sale a internet por su cuenta |
| `tests/unit/test_authorship.py` | Una escritura no dice quién ni cuándo |
| `tests/unit/test_migrations.py` | La numeración, los valores vacíos o los nombres de las tablas |
| `tests/unit/test_schema.py` | Una migración que no se sabe pasar a otro motor, un índice que no cabe en MySQL o un disparador que falta en alguno |
| `tests/unit/test_audit_levels.py`, `test_audit_sentences.py` | Una acción sin su nivel o sin su frase |
| `tests/unit/test_docs.py` | La documentación, la API o la auditoría no están al día |
| `tests/api_contract.py` | Una respuesta de `/api/v1` no es como la describe `openapi.yaml` |
| `tests/unit/test_i18n.py` | Falta una traducción, o una plantilla lleva un texto en español a mano |
| `tests/unit/test_deps.py` | Una dependencia no está fijada, o lo está fuera de su rango |
| `tests/unit/test_static_js.py`, `test_js_syntax.py` | Un script no se carga en ninguna página, o no se puede leer |
| `tests/integration/admin/test_form_errors.py` | Un formulario que no se guarda pierde lo escrito, o no dice por qué |
| `tests/unit/test_confirm_forms.py` | Un botón que debía preguntar antes no pregunta |
| `clients/vscode/test/names.test.js` | Lo mismo que `test_names.py`, en la extensión |

Las de lo que se ve están en `DESIGN_SYSTEM.md` (*Lo que se comprueba solo*). El CI (`.github/workflows/ci.yml`) pasa las de `pytest` en Linux y en Windows (las de navegador son obligatorias en Linux), y además `ruff check`, la extensión de VS Code, las dependencias, las traducciones, la documentación, el wheel y la imagen Docker.

**Una norma que ninguna prueba vigila se incumple sin que nadie lo note.** Si encuentras un caso así, dilo y propón la prueba.

Si descartas un nombre, añádelo a `FORBIDDEN` en `test_names.py` con el que lo sustituye. `names_pending.txt` y `hooks_pending.txt` solo encogen: nunca se les añade una línea.

## Documentación

- **Un tema, una página.** Se enlaza, no se repite. Un término nuevo va en `docs/empezar/conceptos.md`; una página que se mueve conserva su dirección en `redirect_maps` (`mkdocs.yml`); una página nueva de la administración lleva su entrada en `nav.HELP`. Cómo se escribe, en `docs/desarrollo/documentacion.md`.
- Un cambio que se nota lleva su página al día y una entrada en `CHANGELOG.md`, en *Sin publicar*. Una decisión de arquitectura, un ADR en `docs/arquitectura/decisiones/`.
- `docs/referencia/{configuracion,cli,api}.md` se generan con `python tools/gen_docs.py`: no se editan.
