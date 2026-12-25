# Los nombres del código

Una cosa se llama igual en todas partes: la tabla, el código, la URL, el formulario, el JSON, el JavaScript y la auditoría. Y un nombre dice una sola cosa. Esta página es para quien añade una columna, un ajuste, una ruta o una función y busca cómo llamarla; las palabras que ve la gente están en [Las palabras de StorageWeb](TERMINOLOGY.md).

Antes de inventar un nombre, busca si esa cosa ya tiene uno. Si lo que quieres añadir es lo mismo, usa el suyo; si es otra cosa, dale otro que lo diga.

## Personas, grupos y carpetas

| Nombre | Qué lleva |
|---|---|
| `user` | La fila entera de una cuenta |
| `username` | El nombre con el que entra |
| `user_id` | El número interno. No sale de la base de datos |
| `user_uid`, `group_uid`, `share_uid`, `location_uid` | El identificador público (UUID): URLs, formularios, API y auditoría |
| `label` | El nombre que le pone una persona a una cosa (grupo, carpeta, ubicación, token, passkey) |
| `name` | El nombre de un archivo |
| `address` | Lo que identifica una carpeta en las direcciones (`/f/<address>/`) |
| `root_key` | Lo que se guarda de una carpeta: `home` o su uid |
| `rel` | Una ruta dentro de una carpeta. En las URLs y el JSON, `path` |
| `share`, `link` | Una carpeta compartida y un enlace para compartir |
| `note`, `reason`, `message`, `hint` | Texto libre de una persona, un código de una lista cerrada, un texto para la gente y la línea de ayuda de una opción |

Una tabla se llama en plural de lo que es una fila (`trash_items`, `recent_items`) y un índice, `idx_<tabla>_<columnas>`. Lo que no tiene valor es `NULL`, nunca un texto vacío: en Python, `x or None` al guardar y `row["note"] or ""` al enseñarlo.

Una referencia a otra fila acaba en `_id` o en `_uid`, según lo que lleve. Quién hizo algo son dos columnas: `created_by` (el nombre de entonces) y `created_by_id` (la cuenta).

## Fechas, tamaños y cantidades

| Nombre | Qué lleva |
|---|---|
| `at`, `<qué>_at` | Un momento, en texto ISO y UTC (`created_at`, `expires_at`) |
| `<qué>_since`, `<qué>_until` | Desde cuándo y hasta cuándo dura un estado |
| `since`, `before`, `until` | Los límites de una consulta |
| `mtime` | La fecha de un archivo, en segundos |
| `<qué>_seconds`, `_minutes`, `_hours`, `_days` | Una duración: siempre con su unidad |
| `<qué>_text` | Lo mismo, ya escrito para enseñarlo (`size_text`) |
| `size`, `used` | Bytes. En los ajustes, `<qué>_mb` |
| `count`, `<qué>_count` | Cuántos. El plural a secas (`files`) es la lista |
| `percent` | De 0 a 100 |

## Estados

- `state` es un código y `state_label`, su texto.
- Sí o no: `enabled`, `<qué>_enabled`, `is_<qué>`, `has_<qué>`.
- `tone` es `ok`, `info`, `warn`, `bad` u `off`. `danger` queda para lo que destruye.
- `access_level` es `read`, `write` o `none`. `level` a secas es solo el de la auditoría.
- Lo que no deja pasar tiene un nombre por cosa: `banned` (una dirección con una regla), `blocked` (una cuenta que alguien ha bloqueado), `throttled` (por sus intentos fallidos), `closed` (un servicio parado), `quarantined` (un archivo) y `locked` (un ajuste fijado en `config.json` o en el entorno).

## Verbos

| Verbo | Qué hace |
|---|---|
| `get`, `get_by_<clave>` | Devuelve una fila, o `None` |
| `find` | Busca en una lista ya cargada; el elemento, o `None` |
| `list_all`, `list_for_user` | Devuelve una lista |
| `page` | Un trozo de una lista larga |
| `load`, `read` | Lee del disco o de la base de datos |
| `fetch` | Sale a internet |
| `create` | Hace una entidad que no existía |
| `add`, `remove` | Mete en una lista y saca de ella |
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
| `require_<qué>`, `ensure_<qué>` | Lanza un error, o corta la petición, si no se cumple |
| `count_<qué>`, `counts` | Cuántos; cuántos de cada estado |
| `connect`, `register` | La cuenta de una persona; una aplicación en el proveedor |
| `clear_cache`, `invalidate` | Tira lo que hay en memoria; lo marca como cambiado |

En JavaScript, además: `render` rehace el contenido, `paint` cambia solo clases y textos, `show` y `hide` enseñan y ocultan, `ask` y `load` preguntan al servidor.

## En cada capa

- **Ajustes:** `seccion.campo` en `config.json`, `STORAGEWEB_<SECCION>__<CAMPO>` en el entorno, `seccion_campo` en su formulario y `f-seccion-campo` en su ancla. Un límite es `max_<qué>`; lo que se guarda un tiempo, `<qué>_keep_days`; comprobar un certificado, `tls_verify`.
- **Páginas de la administración:** la clave de la página es la de su sección de ajustes, su dirección, su módulo, su plantilla y su script (`blocking`, `apps`, `homes`).
- **URLs:** palabras con guion (`/test-draft`). En los argumentos, `next` es adónde volver, `tab` la pestaña, `period` el periodo, `view` la vista y `fragment` el trozo de la página que se pide.
- **JSON:** en `snake_case`. `errors` es una lista de objetos con `error` y de qué es; lo hecho, una lista con su nombre (`saved`, `transferred`); una lista larga lleva `total` y `offset`.
- **Auditoría:** la acción dice qué pasó, en participio (`link_revoked`, `backup_restored`). El detalle son pares de [una lista cerrada de claves](../referencia/auditoria.md#las-claves-del-detalle).
- **Constantes de un módulo:** dicen qué son y en qué unidad. El tope es `MAX_<QUÉ>` y el mínimo, `MIN_<QUÉ>`; cuántos se enseñan, `<QUÉ>_SHOWN`; cuántos se conservan, `<QUÉ>_KEPT`; un tiempo lleva `_SECONDS`, `_MINUTES` o `_DAYS`, y lo que dura algo en memoria, `<QUÉ>_CACHE_SECONDS`; una tabla de textos, `<QUÉ>_LABELS`; la clave de un estado guardado, `<QUÉ>_KEY`; las columnas de una exportación, `EXPORT_COLUMNS`. Lo mismo seguido que se junta en una línea es `RUN_GAP_MINUTES`.
- **Cifras de una página:** cuántos hay es `<qué>_count` (`active_count`, `running_count`), nunca el adjetivo solo; un tamaño, `<qué>_size`; la fecha de lo más antiguo, `oldest_at`.
- **Una clave y su objeto:** en un ajuste, `preset`, `credential` o `group` guardan la referencia (la clave o el `uid`); en el código, el nombre solo es el objeto, y la referencia, `preset_key`, `credential_uid`, `share_uid`.
- **Reenvío de la auditoría:** el módulo es `siem`; los avisos, las acciones y las rutas, `audit_forward`. Son lo mismo.
- **Comandos:** `<cosa>-<verbo>` (`user-create`), con las opciones llamadas como el campo que cambian.
- **Tareas:** `<cosa>_cleanup` limpia, y apunta `<cosa>_cleaned`.
- **CSS:** la clase dice qué es la pieza (`record-*`, `chart-*`); lo que solo sirve en una página lleva su prefijo (`blk-`, `mon-`); los estados son `is-<estado>`.
- **JavaScript y plantillas:** lo que busca un script es un `data-*`, acabado en `-url` si lleva una dirección. Lo que la vista pasa a la plantilla lleva el nombre entero del dato, nunca una letra.
- **Extensión de VS Code:** en `camelCase`. `serverUrl` es una dirección, `serverId` el identificador del servidor y `connectionId` una conexión de ese equipo.

Los nombres de otros (los claims de Entra ID, WebAuthn, SAML, la API de VS Code) se dejan como los escribe su documento.

## Lo que se comprueba

| Prueba | Falla cuando |
|---|---|
| `tests/unit/test_names.py` | Vuelve un nombre descartado, o una referencia no acaba en `_id` o `_uid` |
| `tests/unit/test_hooks.py` | Un `data-*`, un id o una clase se escribe y no se lee, o al revés |
| `tests/unit/test_undefined_names.py` | El código usa un nombre que no existe |
| `tests/unit/test_cited_pages.py` | Un texto manda a una página o a una pestaña que no se llama así |
| `tests/unit/test_words.py` | Un texto usa una palabra descartada |
| `tests/api_contract.py` | Una respuesta de `/api/v1` no es como la describe `openapi.yaml` |
| `clients/vscode/test/names.test.js` | Lo mismo que la primera, en la extensión |

Si descartas un nombre, añádelo a `FORBIDDEN` en `test_names.py` con el que lo sustituye.
