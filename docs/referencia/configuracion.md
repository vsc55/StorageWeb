<!-- Generado por tools/gen_docs.py: no editar a mano -->

# Referencia de configuración

Todas las opciones, con su valor por defecto y su variable de entorno. Las rutas relativas se resuelven respecto a la carpeta donde está el `config.json`.

Cada valor sale de la capa con más prioridad que lo fije, campo a campo: **predeterminado** < **ajustes web** < **`config.json`** < **variable de entorno**. Lo que fijan `config.json` o una variable queda bloqueado en la web.

- **Web**: «Sí» = se puede cambiar desde las páginas de la administración (se aplica al momento) si no lo fijan `config.json` ni el entorno. «No» = de arranque: solo `config.json` o el entorno, y requiere reiniciar el servicio.
- **Variable**: `STORAGEWEB_` + la ruta en mayúsculas con `__` entre niveles. Las listas y los objetos van en JSON (las listas de texto también separadas por comas); los booleanos, `true`/`false`.
- Los valores secretos nunca se muestran en la web.

## General

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `app_name` | texto | `"StorageWeb"` | Sí | `STORAGEWEB_APP_NAME` | Nombre que se muestra en la cabecera y en el título de las páginas. |
| `default_locale` | texto | `"es"` | Sí | `STORAGEWEB_DEFAULT_LOCALE` | Idioma por defecto de la interfaz (`es`, de serie, o `en`) cuando el usuario no ha elegido uno y el navegador no indica ninguno disponible. |
| `secret_key` | texto | `""` | No | `STORAGEWEB_SECRET_KEY` | Clave para firmar las cookies de sesión, de al menos 32 caracteres. Vacía = se genera y guarda en `<data_dir>/secret_key`. |
| `data_dir` | texto | `"data"` | No | `STORAGEWEB_DATA_DIR` | Carpeta de datos del servicio (base de datos, `secret_key`, copias de seguridad). |
| `database` | texto | `""` | No | `STORAGEWEB_DATABASE` | Ruta del fichero SQLite. Vacía = `<data_dir>/storageweb.db`. |
| `settings_profile` | texto | `"default"` | No | `STORAGEWEB_SETTINGS_PROFILE` | Perfil de ajustes web: nombre del juego de ajustes guardados en la base de datos que usa esta instancia (letras, números, `_` y `-`). Varias instancias pueden compartir base de datos con ajustes distintos. |

## default_theme

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `default_theme` | texto | `"system"` | Sí | `STORAGEWEB_DEFAULT_THEME` | Tema de la web para quien no ha elegido uno en su menú o en su perfil (también la pantalla de entrada): `system` (el del sistema operativo de quien la ve, de serie), `light` (claro) o `dark` (oscuro). |

## timezone

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `timezone` | texto | `"Europe/Madrid"` | Sí | `STORAGEWEB_TIMEZONE` | La zona horaria de StorageWeb, como nombre IANA (`Europe/Madrid`, `America/Mexico_City`, `UTC`); de serie, `Europe/Madrid`. Vacía = la del sistema (en Docker o con systemd, la variable `TZ`). En ella se enseñan las fechas de la web (se guardan en UTC; las exportaciones a CSV, en UTC) y van las tareas de mantenimiento a una hora (`maintenance.schedule_at`). |

## tables

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `tables.page_sizes` | lista | `[10, 25, 50, 100, 250, 500]` | Sí | `STORAGEWEB_TABLES__PAGE_SIZES` | Lo que se puede elegir en *Por página* de las listas que van por páginas (la auditoría, *Recientes*): de 1 a 12 números entre 1 y 1000, siempre en orden. Lo que elige cada persona se recuerda. |
| `tables.per_page` | entero | `25` | Sí | `STORAGEWEB_TABLES__PER_PAGE` | *Por página* de serie en esas listas, hasta que cada persona elige otro: una de las opciones de `tables.page_sizes`. |
| `tables.folder_page_size` | entero | `200` | Sí | `STORAGEWEB_TABLES__FOLDER_PAGE_SIZE` | Elementos de una carpeta que el explorador muestra de una vez (de 50 a 5000). Las carpetas con más se ven según `tables.listing_mode`. La API y la unidad de red siempre listan la carpeta entera. |
| `tables.listing_mode` | texto | `"scroll"` | Sí | `STORAGEWEB_TABLES__LISTING_MODE` | Cómo se ve una carpeta con más de `tables.folder_page_size` elementos: `scroll` (se cargan más al bajar), `pages` (por páginas, con *Anterior* y *Siguiente*) o `search` (solo los primeros; el resto, con el filtro). En los tres, el filtro de la carpeta busca entre todos sus elementos. |
| `tables.browse_columns` | lista | `["name", "type", "size", "mtime"]` | Sí | `STORAGEWEB_TABLES__BROWSE_COLUMNS` | Las columnas que ve en el explorador quien no las ha cambiado, **en su orden**: `name` (*Nombre*, que siempre se ve: si no está, va la primera), `type` (tipo), `size` (tamaño), `mtime` (modificado), `added_by` y `added_at` (quién lo subió y cuándo), `edited_by` y `edited_at` (quién lo editó y cuándo), `downloads`, `links` (compartido), `favorite` y `opened` (cuándo lo usó la persona). Cada persona las cambia para sí en *Columnas*; *Volver a las columnas de serie* vuelve a estas. Ej.: `["name", "type", "size", "mtime"]`. |
| `tables.browse_widths` | objeto | `{}` | Sí | `STORAGEWEB_TABLES__BROWSE_WIDTHS` | El ancho de serie de las columnas del explorador, en píxeles (de 50 a 1200), por su clave (las de `tables.browse_columns`, y `name` para *Nombre*); las que no estén, el suyo (*Nombre*, 360). Lo que sobra de la tabla queda en un hueco al final. Cada persona puede ensancharlas para sí; *Restablecer los anchos* vuelve a estos. Ej.: `{"name": 420, "mtime": 170}`. |
| `tables.browse_details` | booleano | `true` | Sí | `STORAGEWEB_TABLES__BROWSE_DETAILS` | Si el **panel de detalles** de la derecha del explorador empieza abierto para quien no lo ha plegado (cada persona lo pliega o abre para sí con su botón). |

## Servidor (`server`)

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `server.host` | texto | `"127.0.0.1"` | No | `STORAGEWEB_SERVER__HOST` | Dirección en la que escucha el servidor. Con un proxy inverso delante, `127.0.0.1`. |
| `server.port` | entero | `8080` | No | `STORAGEWEB_SERVER__PORT`<br>`STORAGEWEB_PORT` | Puerto TCP de escucha. |
| `server.threads` | entero | `8` | No | `STORAGEWEB_SERVER__THREADS` | Hilos de Waitress para atender peticiones en paralelo. |
| `server.behind_proxy` | booleano | `true` | No | `STORAGEWEB_SERVER__BEHIND_PROXY`<br>`STORAGEWEB_BEHIND_PROXY` | Confiar en las cabeceras `X-Forwarded-*` (IP real, HTTPS, host) de un proxy inverso. Actívalo solo si hay un proxy delante. |
| `server.max_upload_mb` | entero | `2048` | No | `STORAGEWEB_SERVER__MAX_UPLOAD_MB`<br>`STORAGEWEB_MAX_UPLOAD_MB` | Tamaño máximo de cada petición HTTP: cada parte de una subida y la subida clásica sin JavaScript. No limita el tamaño de los archivos (ver `uploads.max_file_size_mb`). |
| `server.instance_id` | texto | `""` | No | `STORAGEWEB_SERVER__INSTANCE_ID` | Identificador de este servidor, el mismo aunque cambien su dirección o su puerto: la extensión de VS Code lo usa para saber si una dirección nueva es el mismo servidor (y seguir donde lo dejó) o es otro (y empezar de cero preguntando antes de tocar nada). Va en cada respuesta de la unidad de red (`X-StorageWeb-Server`). Vacío = se genera uno al azar la primera vez y se guarda en la base de datos (viaja con las copias de seguridad). Si se pone: de 8 a 64 letras, números, `.`, `_` o `-`; dos servidores distintos no deben compartirlo. |

## Red (`network`)

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `network.public_url` | texto | `""` | Sí | `STORAGEWEB_NETWORK__PUBLIC_URL`<br>`STORAGEWEB_PUBLIC_URL` | Nombre público (FQDN) por el que entran los usuarios: `files.empresa.es`, con puerto o subruta si hace falta (`files.empresa.es/archivos`). Se asume HTTPS; escribe `http://` delante solo para pruebas en local. Se usa para las URLs externas: las de vuelta de los proveedores de inicio de sesión (`/auth/oidc-<uid>/callback`, que nunca se guardan: se calculan siempre de aquí) y la de salida. Vacío = la dirección con la que entra el navegador (su host y puerto). Se puede cambiar desde la web. |
| `network.proxy_hops` | entero | `1` | Sí | `STORAGEWEB_NETWORK__PROXY_HOPS`<br>`STORAGEWEB_PROXY_HOPS` | Con `server.behind_proxy`, número de proxies inversos encadenados delante del servicio (nginx = `1`; una CDN o un balanceador más nginx = `2`). Se confía en ese número de valores de `X-Forwarded-*`, incluido `X-Forwarded-Prefix` para servir bajo una subruta: decide qué valor de `X-Forwarded-For` es la dirección del usuario (*Red y HTTPS → Ahora* dice si cuadra). Se puede cambiar desde la web y vale sin reiniciar; para que no se pueda, ponlo en config.json o en el entorno. |
| `network.trusted_proxies` | lista | `["127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"]` | Sí | `STORAGEWEB_NETWORK__TRUSTED_PROXIES` | Con `server.behind_proxy`, de qué direcciones o redes se aceptan las cabeceras `X-Forwarded-*`: las del proxy inverso. A quien conecte directamente desde otra dirección se le quitan, así que no puede decir que es otra IP (pasar por el propio equipo para abrir `/metrics`, o esquivar el bloqueo de intentos). De serie, el propio equipo y las redes privadas (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `fc00::/7`), donde suele estar el proxy, también en Docker. Si el proxy está en otra red, añádela; si sabes su dirección exacta, pon solo esa. Se puede cambiar desde la web y vale sin reiniciar; para que solo quien administra el servidor pueda ampliarla, ponla en config.json o en el entorno. |

## Sesión (`session`)

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `session.lifetime_hours` | entero | `8` | No | `STORAGEWEB_SESSION__LIFETIME_HOURS` | Duración de la sesión iniciada, en horas sin actividad. |
| `session.max_hours` | entero | `24` | No | `STORAGEWEB_SESSION__MAX_HOURS` | Lo más que dura una sesión desde que se inicia, en horas, aunque se use sin parar (1–8760; `0` = sin límite). Pasado ese tiempo hay que volver a entrar. |
| `session.cookie_secure` | booleano | `true` | No | `STORAGEWEB_SESSION__COOKIE_SECURE`<br>`STORAGEWEB_COOKIE_SECURE` | Enviar la cookie de sesión solo por HTTPS. Debe ser `true` en producción; `false` solo para pruebas en `http://localhost`. |

## Almacenamiento (`storage`)

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `storage.home_template` | texto | `"data/homes/{username}"` | Sí | `STORAGEWEB_STORAGE__HOME_TEMPLATE` | Ruta de la carpeta personal en el disco del servidor (sin `storage.home_location`). Debe contener `{username}`, que se sustituye por el nombre de usuario saneado. |
| `storage.create_home` | booleano | `true` | Sí | `STORAGEWEB_STORAGE__CREATE_HOME` | Crear la carpeta personal en el primer acceso del usuario. |
| `storage.allowed_folders` | lista | `[]` | Sí | `STORAGEWEB_STORAGE__ALLOWED_FOLDERS` | Carpetas del disco del servidor que se pueden usar: las carpetas compartidas y personales que están en el disco (sin ubicación de almacenamiento) tienen que estar dentro de alguna, y el botón *Examinar* de la administración solo enseña lo que hay en ellas. Rutas absolutas (las relativas, respecto al config.json). Se compara la ruta real: un enlace simbólico que sale de ellas está fuera. Una carpeta que ya existía fuera deja de abrirse («no disponible») hasta que se mueva o se añada su carpeta. Vacío = cualquiera, salvo las rutas de red (`\\equipo\recurso`), que solo valen dentro de una de ellas. Para que solo lo cambie quien administra el servidor, póngase en el config.json o en una variable de entorno: así la web no lo puede ampliar. |
| `storage.create_shares` | booleano | `false` | Sí | `STORAGEWEB_STORAGE__CREATE_SHARES` | Crear las carpetas compartidas si no existen (útil en desarrollo y Docker). |
| `storage.show_hidden` | booleano | `false` | Sí | `STORAGEWEB_STORAGE__SHOW_HIDDEN` | Mostrar en la web los archivos y carpetas que empiezan por punto. La unidad de red (WebDAV) los muestra siempre. |
| `storage.recent_hours` | entero | `24` | Sí | `STORAGEWEB_STORAGE__RECENT_HOURS` | Los archivos modificados en las últimas tantas horas (de 1 a 720) llevan la marca **Reciente** en el explorador y en *Recientes*. En *Recientes*, los que alguien cambió **después** de que la persona los usara (abrir, descargar, subir o editar) llevan **Modificado después**, sea cuando sea. 0 = sin marcas. |
| `storage.hidden` | lista | `[]` | Sí | `STORAGEWEB_STORAGE__HIDDEN` | Archivos y carpetas **ocultos para todos**: no se listan ni se pueden abrir ni crear, ni en la web ni por WebDAV ni por la API (la extensión de VS Code tampoco los sincroniza). Patrones como los de `.gitignore`, sobre la ruta dentro de cada carpeta: `Thumbs.db`, `*.tmp` (en cualquier sitio), `.git/` (solo carpetas), `/privado` (desde la raíz). Los archivos siguen en el disco. Es para no mostrar cosas (basura del sistema, carpetas técnicas), no un control de acceso: para eso, los permisos de las carpetas. La lista no se envía a los clientes. |
| `storage.recent_keep_days` | entero | `365` | Sí | `STORAGEWEB_STORAGE__RECENT_KEEP_DAYS` | Cuántos días se guarda lo que cada persona abrió, descargó, subió o editó desde la web (*Recientes*): la tarea diaria *Recientes antiguos* borra lo anterior de la lista (los archivos no se tocan). De serie `365`; `0` = siempre. |
| `storage.live_seconds` | entero | `5` | Sí | `STORAGEWEB_STORAGE__LIVE_SECONDS` | Cada cuántos segundos (de 1 a 600) las páginas abiertas del explorador, *Recientes*, la papelera y la *Auditoría* preguntan si algo ha cambiado —por la web, la unidad de red (la extensión de VS Code), la API o un trabajo— y se ponen al día solas, sin recargar. Solo con la pestaña a la vista; si la persona está a medias de algo (elegidos, renombrando, un diálogo abierto), le avisa en vez de cambiarle la lista. La pregunta es mínima: no recorre carpetas. 0 = nunca. |
| `storage.live_scan_seconds` | entero | `30` | Sí | `STORAGEWEB_STORAGE__LIVE_SCAN_SECONDS` | Lo que se cambia **fuera** de StorageWeb (directamente en el disco del servidor) no pasa por él: en las carpetas de disco local que alguien tiene abiertas, se comparan cada tantos segundos (de 1 a 3600) sus nombres, tamaños y fechas con los de la vez anterior. En las ubicaciones remotas (S3, SMB, SFTP…) no se hace: recorrerlas cada poco sale caro. 0 = nunca. |
| `storage.shares` | lista | `[]` | Sí | `STORAGEWEB_STORAGE__SHARES` | Lista de carpetas compartidas (ver los campos de cada elemento abajo). Las de config.json o del entorno se ven en la web de solo lectura, junto a las creadas desde la web (que se guardan en su propia tabla); si un `uid` o una `address` está en los dos sitios, manda config.json. |
| `storage.shares[].uid` | | | Sí | | Su identidad: un UUID (por ejemplo `3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19`), único. Es lo que guarda todo lo que la nombra (favoritos, recientes, enlaces, papelera…), así que nunca cambia; la web le da uno aleatorio al crearla. |
| `storage.shares[].address` | | | Sí | | Su dirección (`/f/<address>/`, la unidad de red, la API, la carpeta remota de VS Code): letras, números, `_` y `-`, única; `home` está reservado. Obligatoria en config.json; la web la saca del `label` al crearla («RR. HH.» → `rr-hh`). Cambiarla no rompe nada guardado, pero sí las direcciones apuntadas fuera (marcadores, unidades de red, proyectos de VS Code). |
| `storage.shares[].label` | | | Sí | | Nombre visible. Por defecto, `address`. |
| `storage.shares[].location_uid` | | | Sí | | Ubicación de `storage.locations` (su `uid`) donde está la carpeta (S3, SMB). Vacía = el disco del servidor (también lo montado en él: NFS, SMB/CIFS…). |
| `storage.shares[].path` | | | Sí | | En el disco: ruta en el servidor (relativa = respecto a la carpeta del `config.json`). En una ubicación: ruta dentro de ella (vacía = su raíz). |
| `storage.shares[].read_only` | | | Sí | | Solo lectura: únicamente se permite descargar, también a los administradores. |
| `storage.shares[].quota_mb` | | | Sí | | Cuota de la carpeta compartida en MB; `0` o ausente = sin cuota. Solo avisa. |
| `storage.shares[].trash_enabled` | | | Sí | | Papelera en esta carpeta (con `trash.enabled`): lo borrado se puede restaurar. `false` = lo que se borra aquí se elimina para siempre al momento. Por defecto, `true`. |
| `storage.shares[].users` | | | Sí | | Personas con acceso: el uid de cada una (el de su ficha en *Personas → Usuarios*), nunca su nombre; `["*"]` = todas. |
| `storage.shares[].read_only_users` | | | Sí | | Personas de `users` (su uid) que solo pueden leer; `"*"` = todas las que entran por `["*"]`. Quien entra también por un grupo con escritura puede escribir. |
| `storage.shares[].groups` | | | Sí | | Grupos con acceso: identificador (uid) de un grupo de *Personas → Grupos* —el de su ficha; el de *Administradores* es siempre `00000000-0000-5000-8000-000000000001`—, o el identificador externo de uno que llega de un proveedor aunque no esté dado de alta (grupo del sistema con PAM, Object ID o App Role de Entra ID). Un uid del rango reservado `00000000-0000-…` que no sea de serie es un error. |
| `storage.shares[].read_only_groups` | | | Sí | | Grupos de `groups` que solo pueden leer (los edita la matriz de accesos). Quien entra también por otro grupo o por `users` con escritura puede escribir. |
| `storage.locations` | lista | `[]` | Sí | `STORAGEWEB_STORAGE__LOCATIONS` | Almacenamientos externos, que eligen las carpetas por su `uid` (ver *Tipos de ubicación*, abajo). Los de config.json o del entorno se ven en la web de solo lectura, junto a los creados desde la web (que se guardan en su propia tabla). |
| `storage.locations[].uid` | | | Sí | | Identificador: un UUID (p. ej. `3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19`; en la web se crea solo, y la ⓘ de cualquier campo de una ubicación nueva trae uno de ejemplo). Las carpetas, las carpetas personales y la copia fuera se refieren a ella por él; no cambia nunca, y una ubicación nueva nunca hereda nada de una borrada (su última prueba, su espacio, su estado). |
| `storage.locations[].label` | | | Sí | | Nombre visible (obligatorio): lo que ve la gente. Se puede cambiar. |
| `storage.locations[].description` | | | Sí | | Descripción opcional, para quien administra: para qué es, quién la gestiona… (hasta 300 caracteres). Se ve en la lista de ubicaciones. |
| `storage.locations[].type` | | | Sí | | Tipo de almacenamiento; sus opciones, en la tabla de su tipo (abajo). |
| `storage.locations[].quota_exempt` | | | Sí | | Sus carpetas no tienen cuota ni se mide su uso (un bucket que ya limita el proveedor, un NAS con sus cuotas). Por defecto, `false`. |
| `storage.locations[].search` | | | Sí | | Qué busca en esta ubicación la página Buscar (y el índice): `off` = nada (sus carpetas no salen en las búsquedas); `names` (de serie) = el nombre, el tamaño y la fecha, que es solo listar; `content` = también lo de dentro de los archivos, que es descargarlos (tráfico y, en S3 o Azure, coste); `hash` = lo mismo y, además, la huella de los que comparten tamaño con otro, para encontrar duplicados (`search.hashes`). |
| `storage.locations[].windows_server` | | | Sí | | El servidor es Windows (SFTP, FTP, WebDAV): se rechazan los nombres que Windows no acepta tal cual. Por defecto, `false`. |
| `storage.locations[].low_space_percent` | | | Sí | | Con menos de este % libre, el *Resumen* (y las notificaciones) avisan de que queda poco espacio, si el tipo lo dice (SMB, SFTP, WebDAV). De `0` (nunca) a `99`; por defecto, `10`. |
| `storage.locations[].credential` | | | Sí | | El `uid` de una credencial guardada (`security.credentials`) con la que entrar, en vez de escribir aquí el usuario y la contraseña o la clave: de uno de los tipos que admite el de la ubicación. |
| `storage.home_location` | texto | `""` | Sí | `STORAGEWEB_STORAGE__HOME_LOCATION` | Ubicación de `storage.locations` (su `uid`) donde están las carpetas personales. Vacía = el disco del servidor (con `home_template`); con una ubicación, la ruta dentro de ella es `home_location_template`. |
| `storage.home_location_template` | texto | `"homes/{username}"` | Sí | `STORAGEWEB_STORAGE__HOME_LOCATION_TEMPLATE` | Ruta de la carpeta personal dentro de la ubicación de `storage.home_location` (relativa a ella). Debe contener `{username}`. Solo se usa con una ubicación; en el disco del servidor manda `home_template`. |

## quotas

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `quotas.home_quota_mb` | entero | `0` | Sí | `STORAGEWEB_QUOTAS__HOME_QUOTA_MB` | Cuota por defecto de las **carpetas personales**, en MB; `0` = sin cuota. Cada usuario puede tener otra en su ficha, y cada grupo una para sus miembros (`quotas.group_quotas`). |
| `quotas.group_quotas` | objeto | `{}` | Sí | `STORAGEWEB_QUOTAS__GROUP_QUOTAS` | Cuota de la carpeta personal de los miembros de cada grupo, en MB, por el **identificador del grupo** (su uid, el que se copia en su ficha): `{"3f2c9a8e-…": 5120}`. Si alguien está en varios, la mayor (`0` = sin cuota gana). La del propio usuario manda sobre la de sus grupos. Se edita en la ficha de cada grupo (se guarda en el grupo); la de un grupo puesta aquí en config.json no se puede cambiar desde la web. |
| `quotas.enforce` | booleano | `true` | Sí | `STORAGEWEB_QUOTAS__ENFORCE` | Si las cuotas **impiden escribir**: lo que no quepa no se puede subir, copiar ni mover (web, API y unidad de red responden 507). `false` = solo avisan (a partir del 90 % y al superarla). |
| `quotas.warn_percent` | entero | `90` | Sí | `STORAGEWEB_QUOTAS__WARN_PERCENT` | Desde qué porcentaje de la cuota se avisa: la barra pasa a ámbar y el Resumen lo dice (de 50 a 99). |

## uploads

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `uploads.max_file_size_mb` | entero | `0` | Sí | `STORAGEWEB_UPLOADS__MAX_FILE_SIZE_MB` | Tamaño máximo por archivo en MB; `0` = sin límite. |
| `uploads.keep_unused_hours` | entero | `24` | Sí | `STORAGEWEB_UPLOADS__KEEP_UNUSED_HOURS` | Horas sin actividad tras las que se descarta una subida por partes a medias (de 1 a 720): hasta entonces se puede reanudar; después se borra su `.part`. |

## search

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `search.max_results` | entero | `200` | Sí | `STORAGEWEB_SEARCH__MAX_RESULTS` | La búsqueda por nombre (web y API) para al llegar a tantos resultados (de 10 a 5000) y lo dice. |
| `search.max_seconds` | entero | `8` | Sí | `STORAGEWEB_SEARCH__MAX_SECONDS` | Segundos como mucho que dura una búsqueda por nombre (de 1 a 120); al cumplirlos para y enseña lo que lleva. En almacenamiento remoto recorrer carpetas es lento: súbelo si hace falta. |
| `search.max_folders` | entero | `20000` | Sí | `STORAGEWEB_SEARCH__MAX_FOLDERS` | Carpetas como mucho que recorre una búsqueda por nombre (de 100 a 1 000 000). |
| `search.content` | booleano | `true` | Sí | `STORAGEWEB_SEARCH__CONTENT` | La página Buscar puede buscar también dentro de los archivos: texto, código, Word, Excel, PowerPoint, OpenDocument y, con el extra `[search]` (`pypdf`), PDF. Se lee en el momento, sin índice. En el disco del servidor, siempre; en una ubicación externa, solo si su ficha lo permite (*Buscar dentro de sus archivos*), porque leer un archivo es descargarlo. |
| `search.content_max_mb` | entero | `20` | Sí | `STORAGEWEB_SEARCH__CONTENT_MAX_MB` | Los archivos más grandes que esto (en MB, de 1 a 200) se buscan solo por el nombre. |
| `search.moves_keep_days` | entero | `90` | Sí | `STORAGEWEB_SEARCH__MOVES_KEEP_DAYS` | Cuántos días recuerda el índice del buscador las **mudanzas** que reconoce (un archivo movido o renombrado: su historia, en el panel del buscador); de serie `90`, `0` = siempre. |
| `search.gone_keep_hours` | entero | `48` | Sí | `STORAGEWEB_SEARCH__GONE_KEEP_HOURS` | Cuántas horas guarda el índice del buscador lo que deja de estar (de 1 a 720; de serie `48`): si en ese tiempo aparece en otro sitio, lo reconoce como **movido o renombrado** y conserva su historia; después se olvida. |
| `search.max_history` | entero | `20` | Sí | `STORAGEWEB_SEARCH__MAX_HISTORY` | Cuántas búsquedas recuerda el **historial** de cada persona (*Buscar*), sin contar las fijadas, que son aparte (20 como mucho); de serie `20`, de `1` a `500`. |
| `search.engine` | texto | `"live"` | Sí | `STORAGEWEB_SEARCH__ENGINE` | Cómo busca la página Buscar: `live` (de serie) = en el momento, recorriendo las carpetas (siempre al día, más lento en carpetas grandes o remotas); `index` = en un índice de la base de datos, mucho más rápido. El índice lo rellena la tarea de mantenimiento *Índice de búsqueda* poco a poco, y lo que cambia por StorageWeb se repasa enseguida; lo cambiado directamente en el disco se ve en la vuelta siguiente. Lo que aún no está indexado se busca en el momento. |
| `search.index_content` | booleano | `true` | Sí | `STORAGEWEB_SEARCH__INDEX_CONTENT` | El índice guarda también el texto de dentro de los archivos (donde se busca por contenido): buscar por contenido es inmediato, pero la base de datos crece. Apagado, el contenido se lee en el momento. |
| `search.hashes` | booleano | `true` | Sí | `STORAGEWEB_SEARCH__HASHES` | Con el índice, calcular la huella (SHA-256 del contenido) de cada archivo y guardarla: encuentra **duplicados** (*Buscar → Duplicados*) y el panel de detalles del explorador la enseña para comprobar una descarga. Se vuelve a calcular cuando el archivo cambia. Primero lo que podría estar repetido (lo que comparte tamaño con otro: el principio y, si coincide, entero) y después lo demás. En el disco del servidor, todos; en una ubicación externa, solo si su ficha dice *Dentro y huella* y solo lo que podría estar repetido, porque calcularla es descargar el archivo (en el panel, *Calcular la huella* lo hace con uno). |
| `search.service_hashes` | booleano | `true` | Sí | `STORAGEWEB_SEARCH__SERVICE_HASHES` | Aprovechar la huella que da el propio servicio al listar, sin descargar nada: el MD5 de S3 (su ETag, si se subió de una vez) o de Azure, y la que guarda Nextcloud u ownCloud. Solo se compara con otras de su mismo tipo. |
| `search.hash_min_mb` | entero | `0` | Sí | `STORAGEWEB_SEARCH__HASH_MIN_MB` | Los archivos más pequeños que esto (en MB, de 0 a 10240; de serie 0, todos) no se miran para los duplicados. Los vacíos no cuentan nunca. |

## Permisos (`permissions`)

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `permissions.user.upload` | booleano | `true` | Sí | `STORAGEWEB_PERMISSIONS__USER__UPLOAD` | El rol `user` puede subir archivos. |
| `permissions.user.download` | booleano | `true` | Sí | `STORAGEWEB_PERMISSIONS__USER__DOWNLOAD` | El rol `user` puede descargar archivos. |
| `permissions.user.mkdir` | booleano | `true` | Sí | `STORAGEWEB_PERMISSIONS__USER__MKDIR` | El rol `user` puede crear carpetas. |
| `permissions.user.rename` | booleano | `false` | Sí | `STORAGEWEB_PERMISSIONS__USER__RENAME` | El rol `user` puede renombrar archivos y carpetas. |
| `permissions.user.delete` | booleano | `false` | Sí | `STORAGEWEB_PERMISSIONS__USER__DELETE` | El rol `user` puede eliminar archivos y carpetas. |
| `permissions.user.edit` | booleano | `false` | Sí | `STORAGEWEB_PERMISSIONS__USER__EDIT` | El rol `user` puede editar archivos de texto en el navegador (desde el visor). |
| `permissions.user.share_links` | booleano | `false` | Sí | `STORAGEWEB_PERMISSIONS__USER__SHARE_LINKS` | El rol `user` puede crear **enlaces para compartir** con gente de fuera (ver `links.*`). Apagado de serie. |
| `permissions.user.trash` | booleano | `false` | Sí | `STORAGEWEB_PERMISSIONS__USER__TRASH` | El rol `user` puede ver la **papelera**: lo borrado en su carpeta personal y lo que borró él mismo en las compartidas, con restaurar y eliminar para siempre. Apagado de serie: sin él, solo los administradores ven y restauran (la papelera funciona igual: todo borrado se puede recuperar). |
| `permissions.user.quarantine` | booleano | `false` | Sí | `STORAGEWEB_PERMISSIONS__USER__QUARANTINE` | Descargar lo que *Seguridad → Integridad* tiene **en cuarentena**, para analizarlo. Solo cuenta para administradores, y un administrador no lo tiene por serlo: se le da con un rol que lo lleve (el de serie *Analista de cuarentena*) en uno de sus grupos. En el rol `user` no sirve de nada. |
| `permissions.default_role` | texto | `"none"` | Sí | `STORAGEWEB_PERMISSIONS__DEFAULT_ROLE` | El rol de las **cuentas nuevas**: las que se dan de alta desde la web o con `storageweb-admin user-add` sin `--role`, las importadas y las que crea un método de inicio de sesión al entrar si el suyo (Entra ID: *Rol de los usuarios nuevos*) está vacío. `user`, `admin` o la clave de un rol propio (*Acceso → Roles*). Las cuentas que ya existen no cambian. |

## vulnerabilities

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `vulnerabilities.min_days` | entero | `7` | Sí | `STORAGEWEB_VULNERABILITIES__MIN_DAYS` | Cuántos días (de 0 a 365) tiene que llevar publicada una versión para recomendarla. En *Vulnerabilidades*, una versión nueva más reciente va a *Esperando*, con su barra de madurez y el día en que estará lista; si entre la instalada y ella hay otra que ya los cumple, va a *Listas para actualizar* con esa. Una versión maliciosa suele detectarse y retirarse en los primeros días. 0 = cualquiera. Se aplica desde la siguiente comprobación. Es el mismo plazo que usan `tools/deps.py` y `tools/vendor.py` (`--min-days`). |
| `vulnerabilities.history_keep_days` | entero | `365` | Sí | `STORAGEWEB_VULNERABILITIES__HISTORY_KEEP_DAYS` | Cuántos días (de 0 a 3650) se guarda el historial de las comprobaciones de vulnerabilidades: lo que dibuja la pestaña *Estado* (las cifras, los gráficos y lo que ha pasado). Por cada comprobación, sus cifras y qué bibliotecas estaban instaladas en qué versión, listas, esperando o con vulnerabilidades (unos pocos KB). 0 = siempre. |

## integrity

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `integrity.watch_outside_enabled` | booleano | `true` | Sí | `STORAGEWEB_INTEGRITY__WATCH_OUTSIDE_ENABLED` | Avisar de lo que cambia **fuera de StorageWeb**: un archivo que el índice de búsqueda ve cambiado (otro tamaño, fecha o marca) sin que pasara por la web, la unidad de red, la API o la sincronización. Sale en *Seguridad → Integridad* para revisarlo, en la auditoría (`integrity_changed`) y en las notificaciones. Necesita el índice (`search.engine = index`). |
| `integrity.verify_enabled` | booleano | `true` | Sí | `STORAGEWEB_INTEGRITY__VERIFY_ENABLED` | Verificar la integridad: la tarea *Verificar integridad* vuelve a leer cada archivo y lo compara con su huella guardada. Si el contenido cambió pero el tamaño y la fecha no, es corrupción del disco o una manipulación que ocultó la fecha (`integrity_mismatch`). En el disco del servidor y en las ubicaciones con *Dentro y huella*. |
| `integrity.block_enabled` | booleano | `true` | Sí | `STORAGEWEB_INTEGRITY__BLOCK_ENABLED` | Poner en cuarentena lo cambiado o aparecido fuera de StorageWeb, o con la integridad dañada, hasta que un administrador lo libere (*Es correcto*): nadie, tampoco un administrador, lo puede abrir, descargar, editar, mover, copiar, renombrar ni borrar, ni por la web, ni por la unidad de red, la API, VS Code o un enlace para compartir. |
| `integrity.mass_alert_enabled` | booleano | `true` | Sí | `STORAGEWEB_INTEGRITY__MASS_ALERT_ENABLED` | Avisar de un **cambio masivo**: muchos archivos de una carpeta cambiados, creados o borrados fuera de StorageWeb en poco tiempo (`integrity.mass_files` en `integrity.mass_minutes`), como hace un ransomware al cifrar. Aviso crítico en el Resumen y en *Integridad* (`integrity_mass_change`). |
| `integrity.mass_files` | entero | `200` | Sí | `STORAGEWEB_INTEGRITY__MASS_FILES` | Cambio masivo: cuántos archivos cambiados fuera de StorageWeb (de 10 a 1 000 000)… |
| `integrity.mass_minutes` | entero | `10` | Sí | `STORAGEWEB_INTEGRITY__MASS_MINUTES` | … en cuántos minutos (de 10 a 1440; se cuenta por trozos de 10 minutos). |
| `integrity.cycle_days` | entero | `30` | Sí | `STORAGEWEB_INTEGRITY__CYCLE_DAYS` | Cada cuántos días (de 1 a 3650) se vuelve a comprobar cada archivo: la tarea comprueba en cada ejecución los que hace más que no se comprueban, hasta dar la vuelta completa en este tiempo. |
| `integrity.run_minutes` | entero | `20` | Sí | `STORAGEWEB_INTEGRITY__RUN_MINUTES` | Lo que dura como mucho cada ejecución de *Verificar integridad* (de 1 a 600 minutos); sigue en la siguiente. |
| `integrity.activity_keep_days` | entero | `90` | Sí | `STORAGEWEB_INTEGRITY__ACTIVITY_KEEP_DAYS` | Cuántos días se guarda lo **contado** por intervalos de diez minutos (lo cambiado, creado, borrado y verificado: la pestaña *Vigilancia*); de serie `90`, `0` = siempre. |
| `integrity.closed_keep_days` | entero | `365` | Sí | `STORAGEWEB_INTEGRITY__CLOSED_KEEP_DAYS` | Cuántos días se guardan los **casos ya aceptados** («Es correcto»); los abiertos no se borran nunca; de serie `365`, `0` = siempre. |
| `integrity.exclude` | lista | `[]` | Sí | `STORAGEWEB_INTEGRITY__EXCLUDE` | Lo que no se vigila: rutas o patrones que cambian otros programas a propósito (una sincronización, un cálculo que deja sus resultados en una carpeta, una copia que se restaura cada noche), con la sintaxis de `.gitignore` como *Ocultos para todos*. Valen dentro de cada carpeta (`*.tmp`, `build/`) o con la carpeta de StorageWeb delante, por su nombre o su nombre visible (`Proyectos/resultados/`). |

## trash

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `trash.enabled` | booleano | `true` | Sí | `STORAGEWEB_TRASH__ENABLED` | **Papelera**: borrar (web, unidad de red, VS Code) mueve el archivo o la carpeta a la papelera de esa carpeta de StorageWeb (`.sw-trash/`, en el mismo almacenamiento, invisible) y se puede restaurar. Apagado, borrar elimina para siempre al momento (lo que ya estaba en la papelera se queda y caduca). Quién la ve: el permiso *Ver la papelera* del rol; los administradores, todas. |
| `trash.home_enabled` | booleano | `true` | Sí | `STORAGEWEB_TRASH__HOME_ENABLED` | Papelera en las carpetas personales. Cada carpeta compartida tiene la suya en su ficha (`storage.shares[].trash_enabled`). |
| `trash.counts_quota` | booleano | `false` | Sí | `STORAGEWEB_TRASH__COUNTS_QUOTA` | Lo que está en la papelera cuenta para la cuota de la carpeta. Apagado de serie: borrar libera la cuota al momento y restaurar necesita que quepa. |
| `trash.replaced_folders` | booleano | `true` | Sí | `STORAGEWEB_TRASH__REPLACED_FOLDERS` | Una **carpeta sustituida** al mover o copiar encima de ella por la unidad de red o VS Code (*Reemplazar*, `Overwrite: T`) va a la papelera, con todo lo que tenía dentro. Apagado, se elimina para siempre. Los archivos que se sobrescriben (subir o guardar encima, mover o copiar un archivo encima de otro) no van nunca. Encendido de serie. |
| `trash.keep_days` | entero | `30` | Sí | `STORAGEWEB_TRASH__KEEP_DAYS` | Días que se conserva lo borrado antes de que la limpieza (cada hora) lo elimine para siempre; `0` = sin límite de días. |
| `trash.max_percent` | entero | `0` | Sí | `STORAGEWEB_TRASH__MAX_PERCENT` | Tamaño máximo de la papelera de cada carpeta, en % de su cuota (sin cuota, del tamaño de su almacenamiento si se sabe: no en S3 ni Azure). Al pasarse, la limpieza elimina lo más antiguo. `0` = sin este límite. |
| `trash.max_mb` | entero | `0` | Sí | `STORAGEWEB_TRASH__MAX_MB` | Tamaño máximo de la papelera de cada carpeta en MB; al pasarse, la limpieza elimina lo más antiguo. `0` = sin este límite. Con los tres límites a `0`, no se elimina nada solo. |

## links

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `links.enabled` | booleano | `true` | Sí | `STORAGEWEB_LINKS__ENABLED` | Enlaces para compartir un archivo o una carpeta con gente sin cuenta (`/s/<token>`): con caducidad, contraseña opcional y límite de descargas, o un **buzón** para que suban archivos. Los crea quien tenga el permiso *Compartir con enlaces* (los administradores siempre). Apagado, ninguno funciona (ni los ya creados) y no se pueden crear. |
| `links.default_days` | entero | `7` | Sí | `STORAGEWEB_LINKS__DEFAULT_DAYS` | Cuántos días dura un enlace si quien lo crea no elige otra cosa (de `1` a `3650`). |
| `links.max_days` | entero | `30` | Sí | `STORAGEWEB_LINKS__MAX_DAYS` | Lo máximo que puede durar un enlace, en días (de `0` a `3650`); `0` = sin máximo, y entonces se pueden crear enlaces que no caducan. |
| `links.require_password` | booleano | `false` | Sí | `STORAGEWEB_LINKS__REQUIRE_PASSWORD` | Exigir contraseña a todos los enlaces nuevos (los ya creados no cambian). |
| `links.drop_boxes_enabled` | booleano | `true` | Sí | `STORAGEWEB_LINKS__DROP_BOXES_ENABLED` | Permitir **buzones**: enlaces a una carpeta para que alguien de fuera suba archivos sin ver lo que hay (necesitan además poder subir a esa carpeta). |
| `links.keep_days` | entero | `30` | Sí | `STORAGEWEB_LINKS__KEEP_DAYS` | Días que se conservan los enlaces **revocados o caducados** (siguen en la lista, con los filtros *Revocados* y *Caducados*) antes de que la limpieza diaria borre su fila; `0` = nunca se borran. Su historial no se borra con ellos: sigue `links.history_keep_days` y se ve en el filtro *Borrados*. |
| `links.history_keep_days` | entero | `0` | Sí | `STORAGEWEB_LINKS__HISTORY_KEEP_DAYS` | Días que se conserva el **historial** de los enlaces (cada visita, descarga, subida, contraseña equivocada… con su IP y navegador); `0` = siempre. Con un número, no puede ser menor que `links.keep_days`: un enlace no se queda sin su historial. |

## Autenticación (`auth`)

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `auth.local.enabled` | booleano | `true` | Sí | `STORAGEWEB_AUTH__LOCAL__ENABLED` | Permitir el inicio de sesión de usuarios locales (guardados en SQLite). |
| `auth.pam.enabled` | booleano | `false` | Sí | `STORAGEWEB_AUTH__PAM__ENABLED` | Permitir el inicio de sesión de usuarios del sistema operativo mediante PAM (Linux/macOS). |
| `auth.pam.service` | texto | `"login"` | Sí | `STORAGEWEB_AUTH__PAM__SERVICE` | Servicio PAM que se usa para autenticar. |
| `auth.pam.allowed_groups` | lista | `[]` | Sí | `STORAGEWEB_AUTH__PAM__ALLOWED_GROUPS` | Si no está vacío, solo entran los miembros de estos grupos del sistema. |
| `auth.pam.role_mappings` | objeto | `{}` | Sí | `STORAGEWEB_AUTH__PAM__ROLE_MAPPINGS` | Grupo del sistema → rol, p. ej. `{"wheel": "admin", "contabilidad": "contabilidad"}`: `admin`, `user`, `none` o la clave de un rol propio. Los nombres de grupo, sin mirar mayúsculas. Si una persona está en varios, gana `admin`, luego un rol propio, luego `user` y, solo si es lo único, `none` (como en Entra ID). Con mapeos y `sync_role_on_login`, el rol se recalcula en cada inicio de sesión. |
| `auth.pam.default_role` | texto | `""` | Sí | `STORAGEWEB_AUTH__PAM__DEFAULT_ROLE` | Rol de quien no está en ningún grupo con rol (`role_mappings`): a las cuentas nuevas y, con `sync_role_on_login`, en cada inicio de sesión. `user`, `admin`, `none` o la clave de un rol propio; vacío = el general de StorageWeb (`permissions.default_role`). |
| `auth.pam.sync_role_on_login` | booleano | `true` | Sí | `STORAGEWEB_AUTH__PAM__SYNC_ROLE_ON_LOGIN` | Con `role_mappings`, recalcular el rol en cada inicio de sesión según los grupos del sistema. Desactivado, el rol se decide al crear la cuenta y luego se respeta el que se ponga a mano. |
| `auth.pam.use_system_home` | booleano | `false` | Sí | `STORAGEWEB_AUTH__PAM__USE_SYSTEM_HOME` | Usar el home real del usuario (`/home/<usuario>`) en vez de `storage.home_template`. |
| `auth.ldap.providers` | lista | `[]` | Sí | `STORAGEWEB_AUTH__LDAP__PROVIDERS` | Directorios LDAP y Active Directory, cada uno una forma de entrar con usuario y contraseña. Una lista de objetos: `uid` (su UUID: la crea la web al darlo de alta; en config.json o el entorno se escribe uno; el origen de sus cuentas es `ldap-<uid>`), `label`, `preset` (`ad`, `openldap`, `freeipa`, `generic`), `enabled`, `server`, `security` (`ldaps`, `starttls`, `none`), `port`, `verify_cert`, `ca_cert`, `timeout`, `bind_dn` y `bind_password` (secreto: la cuenta de servicio) o `user_bind`, `base_dn`, `user_filter` (con `{username}`), `username_attribute`, `name_attribute`, `email_attribute`, `id_attribute`, `strip_domain`, `groups` (`memberof` o `search`), `group_base_dn`, `group_filter`, `group_name_attribute`, `nested_groups`, `allowed_groups`, `auto_provision`, `default_role`, `role_mappings` ({grupo: rol}, los grupos por su nombre), `sync_role_on_login` y `diagnostics`. Necesita el extra `ldap` (ldap3). En config.json o el entorno, cada campo de cada directorio por su `uid` (`STORAGEWEB_AUTH__LDAP__PROVIDERS__<UID>__<CAMPO>`; los guiones del uid, `_`): ver *Instalación → Configuración*. |
| `auth.oidc.providers` | lista | `[]` | Sí | `STORAGEWEB_AUTH__OIDC__PROVIDERS` | Proveedores OAuth2 / OpenID Connect (Google, Keycloak, authentik, Okta, Auth0, GitLab o cualquiera con descubrimiento), cada uno una forma de entrar con su botón y sus cuentas. Una lista de objetos: `uid` (su UUID: la crea la web al darlo de alta; en config.json o el entorno se escribe uno; la dirección de vuelta es `/auth/oidc-<uid>/callback` y el origen de sus cuentas `oidc-<uid>`), `label`, `enabled`, `issuer` (el emisor, `https://`), `client_id`, `client_secret` (secreto; vacío = cliente público con PKCE), `scopes` (además de `openid profile email`), `username_claim` (de serie `preferred_username`), `email_claim`, `name_claim`, `groups_claim` (vacío = sin grupos), `strip_domain`, `allowed_groups`, `auto_provision`, `default_role`, `role_mappings` ({grupo: rol}), `sync_role_on_login`, `auto_login`, `single_logout`, `prompt`, `button_label`, `timeout_seconds` y, si el proveedor no tiene descubrimiento, `authorize_url`, `token_url`, `userinfo_url`, `jwks_url`, `logout_url`. Con `openid` `false`, uno que solo es OAuth2 (GitHub): sin descubrimiento ni id_token, con sus `authorize_url`, `token_url` y `userinfo_url` (obligatorias) y la persona de userinfo (su `sub` o su `id`). Con `"preset": "entraid"`, un Microsoft Entra ID (uno por tenant; sin emisor): `tenant_id`, `provider` (`oauth2` o `msal`), `secret_expires_at`, `secret_months`, `secret_warn_days`, `desktop_sign_in` (entrar desde VS Code con la cuenta de Windows) y los de cualquier proveedor; los que falten, los de serie de Entra ID (`scopes` `User.Read`, `role_mappings` con sus App Roles). La lista se guarda entera desde la web. Cada uno lleva su `uid` (un UUID: la web le da uno al añadirlo; su clave es `oidc-<uid>`). En config.json o el entorno, cada campo de cada proveedor por su `uid`, que se combina con los de la web (`STORAGEWEB_AUTH__OIDC__PROVIDERS__<UID>__<CAMPO>`; los guiones del uid, `_`): ver *Instalación → Configuración*. |
| `auth.saml.providers` | lista | `[]` | Sí | `STORAGEWEB_AUTH__SAML__PROVIDERS` | Proveedores SAML 2.0 (AD FS, Entra ID, Okta, Google Workspace, Keycloak, authentik o cualquiera con metadatos), cada uno una forma de entrar con su botón y sus cuentas. Una lista de objetos: `uid` (su UUID: la crea la web al darlo de alta; en config.json o el entorno se escribe uno; su Entity ID es `/auth/saml-<uid>/metadata` y su dirección de vuelta (ACS, HTTP-POST) `/auth/saml-<uid>/callback`; el origen de sus cuentas, `saml-<uid>`), `label`, `enabled`, `metadata_url` (de dónde se releen sus metadatos) y `metadata_xml` (los metadatos del proveedor), `username_attribute` (vacío = el NameID), `email_attribute`, `name_attribute`, `groups_attribute` (vacío = sin grupos), `roles_attribute` (vacío = ninguno; sus valores cuentan como grupos: los App Roles de Entra ID), `strip_domain`, `allowed_groups`, `auto_provision`, `default_role`, `role_mappings` ({grupo: rol}), `sync_role_on_login`, `auto_login`, `sign_requests` (firmar las peticiones con `sp_key`, secreto, y `sp_cert`, que StorageWeb crea al darlo de alta), `force_authn`, `name_id_format`, `button_label` y, con Entra ID, `entra_tenant_id` y `entra_app_id` (sus metadatos salen de ahí), `entra_cert_thumbprint` (la huella del certificado en uso, que anota StorageWeb) y `cert_months` (los meses de un certificado de firma nuevo, de 1 a 36; 36 de serie) y `cert_warn_days` (cuántos días antes de que caduque su certificado avisa; 30) y `desktop_sign_in` (entrar desde VS Code con la cuenta de Windows: un token de la API de su aplicación). Necesita el extra `saml` (signxml). La lista se guarda entera desde la web. Cada uno lleva su `uid` (un UUID: la web le da uno al añadirlo; su clave es `saml-<uid>`). En config.json o el entorno, cada campo de cada proveedor por su `uid`, que se combina con los de la web (`STORAGEWEB_AUTH__SAML__PROVIDERS__<UID>__<CAMPO>`; los guiones del uid, `_`): ver *Instalación → Configuración*. |

## Seguridad (`security`)

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `security.credentials` | lista | `[]` | Sí | `STORAGEWEB_SECURITY__CREDENTIALS` | Las credenciales guardadas: usuarios, contraseñas, claves y secretos con los que StorageWeb entra en otros sistemas, escritos una vez y usados en varios sitios (una ubicación externa la elige por su `uid`: `storage.locations[].credential`). Cada una es un objeto con su `uid`, `label`, `kind` y los campos de su tipo; se combinan credencial a credencial por su `uid` y campo a campo (web < config.json < entorno), así que su secreto puede venir solo de una variable de entorno: `STORAGEWEB_SECURITY__CREDENTIALS__<UID>__PASSWORD` (los guiones del uid, como `_`). |
| `security.ip_max_failures` | entero | `5` | Sí | `STORAGEWEB_SECURITY__IP_MAX_FAILURES` | Intentos fallidos desde una misma **IP** (contraseñas, códigos de la verificación en dos pasos, contraseñas de enlaces) antes de bloquearla `security.block_minutes`. |
| `security.account_max_failures` | entero | `20` | Sí | `STORAGEWEB_SECURITY__ACCOUNT_MAX_FAILURES` | Intentos fallidos contra una misma **cuenta** (desde cualquier IP) antes de bloquearla `security.block_minutes`. Antes de llegar, los dos primeros no cuentan y desde el tercero cada uno obliga a esperar el doble que el anterior (1 s, 2 s, 4 s… hasta 1 minuto) antes de poder intentarlo otra vez: quien prueba contraseñas desde muchas IPs va a un intento por minuto, y nadie deja fuera a una persona con unas pocas contraseñas malas. |
| `security.account_free_failures` | entero | `2` | Sí | `STORAGEWEB_SECURITY__ACCOUNT_FREE_FAILURES` | Fallos contra una cuenta que **no hacen esperar** (de 0 a 100): desde el siguiente, cada uno obliga a esperar el doble que el anterior antes de otro intento, empezando por 1 segundo. `0` = desde el primero. 2 de serie: equivocarse un par de veces escribiendo no hace esperar a nadie. |
| `security.account_max_wait_seconds` | entero | `60` | Sí | `STORAGEWEB_SECURITY__ACCOUNT_MAX_WAIT_SECONDS` | La **espera más larga** entre intentos contra una cuenta, en segundos (de 1 a 3600): las esperas se doblan (1 s, 2 s, 4 s…) hasta llegar a ella y siguen así hasta el bloqueo (`security.account_max_failures`). Es el ritmo máximo de quien prueba contraseñas de una cuenta desde muchas IPs: con 60 (de serie), un intento por minuto. |
| `security.block_minutes` | entero | `15` | Sí | `STORAGEWEB_SECURITY__BLOCK_MINUTES` | Duración del bloqueo tras demasiados intentos fallidos, en minutos. |
| `security.ip_ban_enabled` | booleano | `true` | Sí | `STORAGEWEB_SECURITY__IP_BAN_ENABLED` | Bloquear automáticamente las IPs con muchas infracciones (contraseñas erróneas, CSRF no válido, tokens de API no válidos). Las direcciones de loopback y las de la lista de permitidas nunca se bloquean. |
| `security.ip_ban_threshold` | entero | `20` | Sí | `STORAGEWEB_SECURITY__IP_BAN_THRESHOLD` | Infracciones que bloquean una IP. |
| `security.ip_ban_window_minutes` | entero | `10` | Sí | `STORAGEWEB_SECURITY__IP_BAN_WINDOW_MINUTES` | Ventana en la que se cuentan las infracciones, en minutos. |
| `security.ip_ban_minutes` | entero | `60` | Sí | `STORAGEWEB_SECURITY__IP_BAN_MINUTES` | Duración del bloqueo automático, en minutos; `0` = hasta que un admin lo quite. |
| `security.ip_ban_escalate` | booleano | `true` | Sí | `STORAGEWEB_SECURITY__IP_BAN_ESCALATE` | Reincidentes: cada bloqueo automático de la misma dirección en 30 días dura más que el anterior: la duración de serie, luego 1 día, 1 semana y para siempre. Nunca con una dirección compartida (`security.ip_ban_shared_accounts`): una oficina detrás de una sola dirección no acaba bloqueada para siempre por los despistes de unos pocos. |
| `security.ip_ban_names_threshold` | entero | `10` | Sí | `STORAGEWEB_SECURITY__IP_BAN_NAMES_THRESHOLD` | Probar muchos nombres: con tantos nombres **que no existen** desde una misma dirección en `security.ip_ban_names_window_minutes`, se bloquea (adivinar cuentas, o probar una contraseña en muchas). Solo cuentan los que no existen, y nunca con una dirección compartida. `0` = no. |
| `security.ip_ban_names_window_minutes` | entero | `60` | Sí | `STORAGEWEB_SECURITY__IP_BAN_NAMES_WINDOW_MINUTES` | La ventana, en minutos, de `security.ip_ban_names_threshold`. |
| `security.ip_ban_trap_names` | lista | `["admin", "administrator", "administrador", "root", "test", "guest", "oracle", "postgres", "ubuntu", "user"]` | Sí | `STORAGEWEB_SECURITY__IP_BAN_TRAP_NAMES` | Nombres trampa: nombres que nadie usa aquí (`admin`, `root`, `test`…). Si no existe una cuenta con ese nombre, la dirección que lo intente queda bloqueada al momento; desde una dirección compartida, cuenta como una infracción más. Uno por línea, sin distinguir mayúsculas. |
| `security.ip_ban_shared_accounts` | entero | `3` | Sí | `STORAGEWEB_SECURITY__IP_BAN_SHARED_ACCOUNTS` | Una dirección desde la que entraron bien al menos tantas personas distintas en los últimos 7 días es compartida (una oficina, una VPN): no se le aplican los reincidentes, probar muchos nombres ni los nombres trampa, solo el bloqueo normal. `0` = ninguna es compartida. |
| `security.api_tokens_enabled` | booleano | `true` | Sí | `STORAGEWEB_SECURITY__API_TOKENS_ENABLED` | Permitir tokens de API personales (`Authorization: Bearer sw_…`) para scripts. |
| `security.api_explorer_enabled` | booleano | `true` | Sí | `STORAGEWEB_SECURITY__API_EXPLORER_ENABLED` | El **explorador de la API** en `/api/v1/docs`: cada operación con sus parámetros, sus respuestas, ejemplos para copiar (curl, Python, JavaScript, PHP…) y un botón para **probarla** contra este servidor con un token o con la propia sesión. Solo para quien ha iniciado sesión; lo que se prueba tiene los permisos de quien lo prueba. Apagado, la dirección da 404. |
| `security.admin_tokens_enabled` | booleano | `false` | Sí | `STORAGEWEB_SECURITY__ADMIN_TOKENS_ENABLED` | Tokens de API de alcance **administración**: con uno, un programa usa la API de administración (`/api/v1/admin`: usuarios, grupos, roles, carpetas compartidas, sesiones, bloqueos de IP, auditoría, mantenimiento, copias y ajustes). **Apagado de serie.** Solo los crean administradores, duran como mucho 30 días, piden confirmar la verificación en dos pasos si la tienen, valen solo desde `security.admin_token_networks` si se ponen redes, y el Resumen avisa mientras haya alguno. Apagarlo deja sin valor los que existan para la administración (siguen valiendo para los archivos). |
| `security.admin_token_networks` | lista | `[]` | Sí | `STORAGEWEB_SECURITY__ADMIN_TOKEN_NETWORKS` | Desde qué direcciones o redes (CIDR) valen los tokens de administración; vacío = desde cualquiera. Desde otra, `403` con el motivo `network_not_allowed`. Pon aquí el servidor o la red desde la que se automatiza. |
| `security.api_token_max_days` | entero | `0` | Sí | `STORAGEWEB_SECURITY__API_TOKEN_MAX_DAYS` | Días como mucho que puede durar un token de API; `0` = sin límite (se pueden crear sin caducidad). Con un límite no se pueden crear sin caducidad ni más largos, al rotarlos o conectar una aplicación se recortan, y los que ya existen dejan de valer al cumplir ese tiempo desde que se crearon. |
| `security.api_token_unused_days` | entero | `90` | Sí | `STORAGEWEB_SECURITY__API_TOKEN_UNUSED_DAYS` | Días sin usarse tras los que el Resumen avisa de los tokens de API que siguen valiendo (mejor revocarlos: si uno se filtra, sigue funcionando). `0` = sin aviso; de 0 a 3650. |
| `security.api_token_max_scope` | texto | `"write"` | Sí | `STORAGEWEB_SECURITY__API_TOKEN_MAX_SCOPE` | Lo más que puede pedir un token personal o el de una aplicación conectada (VS Code): `write` (lectura y escritura, de serie) o `read` (solo listar y descargar: nadie crea uno que suba, mueva o borre; una aplicación que pide escribir recibe uno de lectura). Los que ya existen no cambian; los de administración, aparte. |
| `security.api_token_max_per_user` | entero | `0` | Sí | `STORAGEWEB_SECURITY__API_TOKEN_MAX_PER_USER` | Cuántos tokens vigentes puede tener cada persona a la vez (los personales y los de las aplicaciones conectadas; los de administración, aparte). Al llegar, tiene que revocar uno para crear otro. `0` = sin límite. |
| `security.api_token_mfa` | booleano | `false` | Sí | `STORAGEWEB_SECURITY__API_TOKEN_MFA` | Pedir la **verificación en dos pasos** para crear o rotar un token personal, a quien la tiene (como ya se pide para los de administración): una sesión abierta en un equipo ajeno no basta para sacar un token. |
| `security.app_connect_enabled` | booleano | `true` | Sí | `STORAGEWEB_SECURITY__APP_CONNECT_ENABLED` | Conectar una aplicación **desde el navegador** (`/connect/<aplicación>`: la extensión de VS Code abre esta web, la persona inicia sesión y vuelve con un token de lectura y escritura). Apagado, la página da 404 y la aplicación se conecta con un token hecho a mano. Entrar con la cuenta de Windows es aparte (`desktop_sign_in` de un Entra ID en `auth.oidc.providers`). |
| `security.webdav_enabled` | booleano | `true` | Sí | `STORAGEWEB_SECURITY__WEBDAV_ENABLED` | Unidad de red: servidor WebDAV en `/dav/` (Windows, macOS, Linux, rclone…). Se entra con el nombre de usuario y un token de API como contraseña. Necesita `api_tokens` salvo que se admita la contraseña de la cuenta. |
| `security.webdav_passwords_enabled` | booleano | `false` | Sí | `STORAGEWEB_SECURITY__WEBDAV_PASSWORDS_ENABLED` | Admitir también la contraseña de la cuenta (usuarios locales y PAM) en WebDAV. Desactivado: solo tokens, que se pueden revocar y limitar a lectura. |
| `security.webdav_read_only` | booleano | `false` | Sí | `STORAGEWEB_SECURITY__WEBDAV_READ_ONLY` | La unidad de red **solo para ver y descargar**: subir, crear carpetas, renombrar, mover, copiar y borrar se rechazan (`403`, motivo `read_only`) para todos. La web sigue igual. |
| `security.webdav_networks` | lista | `[]` | Sí | `STORAGEWEB_SECURITY__WEBDAV_NETWORKS` | Desde qué direcciones o redes (CIDR) se puede usar la unidad de red; vacío = desde cualquiera. Desde otra, `403` con el motivo `network_not_allowed` (no cuenta como intento fallido). Para dejarla solo en la oficina o la VPN. |
| `security.mfa_required` | texto | `"off"` | Sí | `STORAGEWEB_SECURITY__MFA_REQUIRED` | Quién debe tener la **verificación en dos pasos** (TOTP): `off` (nadie, quien quiera la activa en *Mi perfil*), `admins` (los administradores) o `all` (todas las cuentas). Solo las cuentas con contraseña (locales y PAM): quien entra con Microsoft Entra ID usa el segundo factor de Microsoft. Quien la debe y no la tiene la configura al iniciar sesión; quien la tiene la usa siempre, diga lo que diga esto. |
| `security.passkeys_enabled` | booleano | `true` | Sí | `STORAGEWEB_SECURITY__PASSKEYS_ENABLED` | Permitir **passkeys** (WebAuthn: Windows Hello, Touch ID, el móvil o una llave de seguridad) como segundo paso, además de la app de códigos; cada cuenta puede tener varias. Necesitan que `network.public_url` tenga un nombre (no una IP) y HTTPS, salvo `localhost`: la passkey queda atada a ese nombre y no se puede mover a otro. Desactivado, no se ofrecen ni se aceptan (las cuentas que solo tengan passkeys entran con sus códigos de recuperación). |
| `security.passkey_login_enabled` | booleano | `false` | Sí | `STORAGEWEB_SECURITY__PASSKEY_LOGIN_ENABLED` | **Entrar solo con una passkey**, sin escribir el usuario ni la contraseña: un botón *Entrar con una passkey* en la página de inicio de sesión. La passkey tiene que verificar a la persona (PIN, huella o cara), así que vale por los dos pasos. Solo para las cuentas que guardan aquí su contraseña (las locales): en las de PAM decide el sistema si la cuenta sigue valiendo, y eso solo se sabe con su contraseña. Necesita `security.passkeys_enabled`. Las passkeys añadidas con esto encendido se guardan en el dispositivo (*credencial residente*), que es lo que permite elegirlas sin escribir el usuario. |
| `security.login_order` | lista | `[]` | Sí | `STORAGEWEB_SECURITY__LOGIN_ORDER` | El **orden de las formas de entrar**: una lista de claves de método (`entra`, `local`, `pam`…). Ordena los botones de los proveedores (SSO) en la página de inicio de sesión y las filas de *Seguridad → Inicio de sesión → Formas de entrar*, donde se cambia arrastrándolas. Las que no están van detrás, en su orden de serie; vacía, todas en el de serie. Puede nombrar un método que aún no existe: ocupa su sitio cuando llegue. |
| `security.password_check` | booleano | `true` | Sí | `STORAGEWEB_SECURITY__PASSWORD_CHECK` | Al poner una contraseña (crear una cuenta, cambiarla en *Mi perfil* o un administrador a otra persona), rechazar las **más comunes**: la lista de unas 19 000 que viaja con StorageWeb o, si se ha descargado o subido una en *Seguridad → Contraseñas* (o con `storageweb-admin password-list`), la propia del servidor (`<data_dir>/common_passwords.txt`). No se consulta nada fuera. Las contraseñas que ya existen no se tocan. |
| `security.password_min_length` | entero | `10` | Sí | `STORAGEWEB_SECURITY__PASSWORD_MIN_LENGTH` | Longitud mínima de una contraseña nueva de las cuentas locales, de `10` (nunca menos) a `128`. Se aplica al ponerla (alta, *Mi perfil*, un administrador o la CLI); las que ya existen no se tocan. |
| `security.password_min_distinct` | entero | `4` | Sí | `STORAGEWEB_SECURITY__PASSWORD_MIN_DISTINCT` | Caracteres distintos que tiene que tener como mínimo una contraseña nueva, de `1` (sin comprobar) a `20`: `aaaaaaaaaa` o `abababababab` son largas, pero se adivinan enseguida. |
| `security.password_require` | lista | `[]` | Sí | `STORAGEWEB_SECURITY__PASSWORD_REQUIRE` | Tipos de caracteres que tiene que tener una contraseña nueva: `lower` (minúscula), `upper` (mayúscula), `digit` (número) y `symbol` (cualquier otro). De serie, ninguno: la longitud protege más y obligar a mezclar las hace difíciles de recordar más que de adivinar (NIST SP 800-63B). |
| `security.password_reject_username` | booleano | `true` | Sí | `STORAGEWEB_SECURITY__PASSWORD_REJECT_USERNAME` | Rechazar las contraseñas que contienen el nombre de usuario (sin distinguir mayúsculas). |
| `security.password_blocklist` | lista | `[]` | Sí | `STORAGEWEB_SECURITY__PASSWORD_BLOCKLIST` | Palabras propias que una contraseña nueva no puede **contener**, sin distinguir mayúsculas: el nombre de la empresa, del servicio, la ciudad… De 4 caracteres o más. Se aplica aunque las comunes estén apagadas. |
| `security.password_breach_check` | booleano | `false` | Sí | `STORAGEWEB_SECURITY__PASSWORD_BREACH_CHECK` | Rechazar las contraseñas que aparecen en **filtraciones conocidas**, preguntando a Pwned Passwords de Have I Been Pwned (`api.pwnedpasswords.com`) al ponerlas. Solo se envían los 5 primeros caracteres de su SHA-1 (k-anonimato): ni la contraseña ni su hash completo salen del servidor. **Sale a internet**; si el servicio no contesta, la contraseña se acepta. |
| `security.password_list_urls` | lista | `["https://raw.githubusercontent.com/danielmiessler/SecLists/master/Passwords/Common-Credentials/Pwdb_top-1000000.txt", "https://raw.githubusercontent.com/danielmiessler/SecLists/master/Passwords/Common-Credentials/Language-Specific/Spanish_Pwdb_common-password-list-top-150.txt"]` | Sí | `STORAGEWEB_SECURITY__PASSWORD_LIST_URLS` | De dónde se descarga la lista propia de contraseñas comunes (*Descargar ahora* en *Seguridad → Contraseñas* o `storageweb-admin password-list --download`): direcciones `https://` de ficheros de texto con una por línea, que se juntan. De serie, las de SecLists de las que sale la lista de serie, en su versión actual. Solo se guardan las de 10 caracteres o más, en minúsculas, con un tope de 64 MB. |

## preview

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `preview.enabled` | booleano | `true` | Sí | `STORAGEWEB_PREVIEW__ENABLED` | Abrir en el navegador, sin descargarlos, los archivos de texto y Markdown, las imágenes, los PDF, los vídeos y el audio (doble clic en el explorador; cada tipo multimedia se puede apagar aparte). Desactivado, todos se descargan como cualquier otro archivo. |
| `preview.diagrams` | booleano | `true` | Sí | `STORAGEWEB_PREVIEW__DIAGRAMS` | Dibujar los diagramas `mermaid` de los `.md` (con Mermaid, en un marco aislado del resto de la página). Desactivado, se ve su código y Mermaid no se descarga. |
| `preview.highlight` | booleano | `true` | Sí | `STORAGEWEB_PREVIEW__HIGHLIGHT` | Colorear el código (Python, PHP, JavaScript, SQL, YAML, PowerShell… y los bloques de código de los `.md`) con highlight.js. Desactivado, se ve sin colores y highlight.js no se descarga. Los archivos de más de 1 MB se ven siempre sin colores. |
| `preview.images` | booleano | `true` | Sí | `STORAGEWEB_PREVIEW__IMAGES` | Ver las imágenes en el visor: `png`, `jpg`, `gif`, `webp`, `bmp`, `ico` y `avif`. El SVG no: puede llevar código, así que se ve como texto (si `svg` está en las extensiones). Desactivado, se descargan. |
| `preview.pdf` | booleano | `true` | Sí | `STORAGEWEB_PREVIEW__PDF` | Ver los PDF en el visor, con el visor de PDF del propio navegador (aislado de la página). Desactivado, o en un navegador sin visor de PDF, se descargan. |
| `preview.video` | booleano | `true` | Sí | `STORAGEWEB_PREVIEW__VIDEO` | Reproducir los vídeos en el visor: `mp4`, `m4v`, `webm` y `ogv`, con lo que sepa reproducir el navegador; se piden por partes, así que se puede saltar a cualquier punto. Desactivado, se descargan. |
| `preview.audio` | booleano | `true` | Sí | `STORAGEWEB_PREVIEW__AUDIO` | Reproducir el audio en el visor: `mp3`, `wav`, `ogg`, `oga`, `opus`, `m4a`, `aac`, `flac` y `weba`. Desactivado, se descargan. |
| `preview.thumbnails` | booleano | `true` | Sí | `STORAGEWEB_PREVIEW__THUMBNAILS` | Miniaturas de las imágenes en el explorador (en la lista y, más grande, en el panel de detalle). Las genera el servidor con **Pillow**, que es opcional (`pip install storageweb[thumbnails]`; sin él se ven iconos), y las guarda en `<data_dir>/thumbnails`, nunca en la carpeta de nadie. Solo de las imágenes que abre el visor (`preview.images`), con el decodificador de su formato y nada más. Ver una miniatura no cuenta en la auditoría. |
| `preview.thumbnail_max_mb` | entero | `30` | Sí | `STORAGEWEB_PREVIEW__THUMBNAIL_MAX_MB` | La imagen más grande de la que se hace miniatura, en MB (de `1` a `500`): el servidor la lee entera para reducirla. Más grande, se ve el icono. |
| `preview.thumbnail_cache_mb` | entero | `500` | Sí | `STORAGEWEB_PREVIEW__THUMBNAIL_CACHE_MB` | Lo que pueden ocupar las miniaturas guardadas, en MB (de `10` a `100000`). Una vez al día se borran las que nadie ha pedido en 60 días y, si aun así ocupan más, las menos usadas. Cada una ocupa unos 10 KB. |
| `preview.thumbnail_keep_unused_days` | entero | `60` | Sí | `STORAGEWEB_PREVIEW__THUMBNAIL_KEEP_UNUSED_DAYS` | Una **miniatura** que nadie ha pedido en tantos días se borra (la tarea *Miniaturas*); de serie `60`, `0` = solo se borran por el tamaño de la caché (`preview.thumbnail_cache_mb`). |
| `preview.max_mb` | entero | `2` | Sí | `STORAGEWEB_PREVIEW__MAX_MB` | Tamaño máximo, en MB, de un archivo de texto para verse entero en el navegador (de 1 a 20); más grande, se lee por partes de ese tamaño, que el visor añade solas al bajar o al subir: un registro (`.log`, `.out`, `.err`) empieza por el final y lo demás por el principio. El Markdown más grande se descarga. No se aplica a imágenes, PDF, vídeo ni audio. |
| `preview.extensions` | lista | `["adoc", "asm", "bash", "bat", "c", "cc", "cfg", "cjs", "cmake", "cmd", "conf", "config", "cpp", "cs", "css", "csv", "dart", "diff", "dockerfile", "editorconfig", "fish", "gitattributes", "gitignore", "go", "gradle", "graphql", "groovy", "h", "hcl", "hpp", "htm", "html", "ini", "java", "js", "json", "jsonl", "jsx", "kt", "kts", "less", "lock", "log", "lua", "m", "markdown", "md", "mdown", "mjs", "mk", "mkd", "mkdn", "ndjson", "nfo", "nix", "patch", "php", "pl", "pm", "properties", "proto", "ps1", "psd1", "psm1", "py", "pyw", "r", "rb", "reg", "rs", "rst", "s", "sass", "scala", "scss", "sh", "sql", "srt", "svelte", "svg", "swift", "tex", "text", "tf", "toml", "ts", "tsv", "tsx", "txt", "vb", "vbs", "vtt", "vue", "xhtml", "xml", "yaml", "yml", "zsh"]` | Sí | `STORAGEWEB_PREVIEW__EXTENSIONS` | Extensiones (sin el punto) que se abren en el visor: la lista entera. De serie, Markdown (`md`…, con formato), HTML y SVG (`html`, `svg`…, siempre como código), texto y datos (`txt`, `log`, `csv`, `json`, `yml`…) y código (`py`, `js`, `ps1`, `sh`, `sql`…). Si la cambias, se guarda la tuya entera; *Restablecer* vuelve a la de serie. Archivos como `README` o `Dockerfile` se abren siempre. |
| `preview.blocked_extensions` | lista | `["asc", "env", "key", "pem", "ppk"]` | Sí | `STORAGEWEB_PREVIEW__BLOCKED_EXTENSIONS` | Extensiones que nunca se abren en el visor, aunque estén en la lista anterior: se descargan. De serie, archivos de texto que suelen guardar secretos o claves: `asc`, `env`, `key`, `pem` y `ppk`. Un archivo sin extensión que empieza por punto cuenta como si lo fuera: `.env` se bloquea con `env`. |

## Mantenimiento (`maintenance`)

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `maintenance.audit_keep_days` | entero | `0` | Sí | `STORAGEWEB_MAINTENANCE__AUDIT_KEEP_DAYS` | Días que se conserva la auditoría; `0` = siempre. La limpieza se hace una vez al día. |
| `maintenance.backup_keep_count` | entero | `7` | Sí | `STORAGEWEB_MAINTENANCE__BACKUP_KEEP_COUNT` | Copias que se conservan en `<data_dir>/backups`; las más antiguas se borran. |
| `maintenance.offsite_location` | texto | `""` | Sí | `STORAGEWEB_MAINTENANCE__OFFSITE_LOCATION` | Copia **fuera del servidor**: cada copia de seguridad (automática o desde la web) se envía también a esta [ubicación de almacenamiento](../administracion/sistema/ubicaciones.md) (su `uid`; S3, SMB, SFTP…); vacío = no. Si el servidor se pierde, desde *Copias de seguridad* de uno nuevo con la misma ubicación se traen y se restauran. |
| `maintenance.offsite_path` | texto | `"storageweb-backups"` | Sí | `STORAGEWEB_MAINTENANCE__OFFSITE_PATH` | Carpeta dentro de la ubicación donde se guardan las copias (se crea si no existe). |
| `maintenance.offsite_keep_count` | entero | `14` | Sí | `STORAGEWEB_MAINTENANCE__OFFSITE_KEEP_COUNT` | Copias que se conservan en la ubicación; las más antiguas se borran (las de `antes-de-restaurar` y las subidas a mano, no). |
| `maintenance.schedule` | objeto | `{}` | Sí | `STORAGEWEB_MAINTENANCE__SCHEDULE` | Cada cuánto se ejecuta cada tarea de mantenimiento, en minutos, por su nombre (`cleanup`, `trash_check`, `link_cleanup`…); `0` = nunca (solo con *Ejecutar ahora*). Solo las que se cambian: el resto va cada cuánto de serie. De 5 a 43200 minutos. Ej.: `{"trash_check": 360, "link_cleanup": 0}`. |
| `maintenance.scheduler_seconds` | entero | `60` | Sí | `STORAGEWEB_MAINTENANCE__SCHEDULER_SECONDS` | Cada cuántos segundos mira el **programador** del servicio qué tareas de mantenimiento tocan, de `10` a `300`; de serie `60`. Una tarea se ejecuta en la primera vuelta tras cumplirse su intervalo, así que puede retrasarse hasta este tiempo. Se aplica desde la vuelta siguiente, sin reiniciar. |
| `maintenance.max_history_runs` | entero | `200` | Sí | `STORAGEWEB_MAINTENANCE__MAX_HISTORY_RUNS` | Cuántas **ejecuciones enteras** (con lo que encontró cada una) se guardan de cada tarea de mantenimiento, para su historial; de serie `200`, `0` = todas. Al apuntar una nueva se borran las que sobran de esa tarea. Las que van cada pocos minutos llenan 200 en unas horas: si se quiere su historial de días, hay que subirlo (cada una ocupa poco, pero son muchas). La pestaña *Ahora* no depende de esto: cuenta con `maintenance.summary_keep_days`. |
| `maintenance.summary_keep_days` | entero | `90` | Sí | `STORAGEWEB_MAINTENANCE__SUMMARY_KEEP_DAYS` | Cuántos días se guarda el **resumen por tarea y hora** de la pestaña *Ahora* (cuántas veces se ejecutó cada tarea y cómo fue); de serie `90`, `0` = siempre. *Todo*, en *Ahora*, es lo que se guarda. |
| `maintenance.db_size_keep_days` | entero | `90` | Sí | `STORAGEWEB_MAINTENANCE__DB_SIZE_KEEP_DAYS` | Cuántos días de **tamaño de la base de datos** se guardan (uno por día, de la tarea *Espacio de almacenamiento*: *Base de datos → Cómo ha crecido*); de serie `90`, `0` = siempre. |
| `maintenance.space_history_keep_days` | entero | `120` | Sí | `STORAGEWEB_MAINTENANCE__SPACE_HISTORY_KEEP_DAYS` | Cuántos días de **espacio** de los discos del servidor y de cada ubicación de almacenamiento se guardan (uno por día, de la tarea *Espacio de almacenamiento*: el *Resumen* y *Almacenamiento*, con el ritmo y «se llenaría en»); de serie `120`, `0` = siempre. |
| `maintenance.location_max_sizes` | entero | `500` | Sí | `STORAGEWEB_MAINTENANCE__LOCATION_MAX_SIZES` | Cuántas **medidas de carpetas** guarda el explorador de cada ubicación de almacenamiento (las más recientes); de serie `500`, de `10` a `100000`. |
| `maintenance.schedule_at` | objeto | `{}` | Sí | `STORAGEWEB_MAINTENANCE__SCHEDULE_AT` | Las tareas que van a una hora en lugar de cada cierto tiempo, por su nombre: `"03:00"` (todos los días), `"1,3,5 03:00"` (esos días de la semana, 1 = lunes, 7 = domingo), `"m1,15 04:30"` (esos días del mes; si el mes no llega, el último); una o varias horas (`"03:00,15:00"`). Si el servicio estaba parado a esa hora, la hace al arrancar; si nunca se hizo, espera a su hora. En la zona horaria `timezone` (*Sistema → General*). Una tarea en *Nunca* (`maintenance.schedule` a `0`) no va ni a su hora. Ej.: `{"backup": "03:00", "vulnerability_check": "7 04:30"}`. |

## audit

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `audit.min_level` | texto | `"debug"` | Sí | `STORAGEWEB_AUDIT__MIN_LEVEL` | Desde qué nivel se guarda cada evento en la auditoría: `debug` (todo: también listar carpetas, buscar, abrir en el visor, favoritos, tema e idioma), `info` (lo normal: entrar, subir, descargar, cambios), `warning` (intentos rechazados), `error` (fallos) o `critical` (incidentes de seguridad y cambios que no se deshacen). Ver los niveles de cada acción en la [referencia de la auditoría](auditoria.md). |
| `audit.forward_min_level` | texto | `"info"` | Sí | `STORAGEWEB_AUDIT__FORWARD_MIN_LEVEL` | Desde qué nivel se reenvía cada evento al syslog o al fichero JSON (`audit.syslog`, `audit.file`); por defecto, desde `info`: lo de `debug` se guarda aquí pero no llena el SIEM. |
| `audit.syslog` | texto | `""` | Sí | `STORAGEWEB_AUDIT__SYSLOG` | Reenviar cada evento de la auditoría a un **syslog o SIEM**: `udp://host:514`, `tcp://host:514` o `tls://host:6514` (RFC 5425); vacío = no. Se envía desde una cola en segundo plano: un colector lento o caído nunca frena el servicio (la auditoría sigue completa en la base de datos). |
| `audit.syslog_format` | texto | `"rfc5424"` | Sí | `STORAGEWEB_AUDIT__SYSLOG_FORMAT` | Formato del mensaje (siempre con cabecera RFC 5424): `rfc5424` (datos estructurados), `json` (el evento en JSON) o `cef` (Common Event Format: ArcSight, QRadar, Microsoft Sentinel). |
| `audit.syslog_facility` | texto | `"local0"` | Sí | `STORAGEWEB_AUDIT__SYSLOG_FACILITY` | Facilidad syslog: `local0` … `local7`, `auth`, `authpriv` o `user`. |
| `audit.syslog_ca` | texto | `""` | Sí | `STORAGEWEB_AUDIT__SYSLOG_CA` | Con `tls://`: fichero PEM con la CA del colector, si no la firma una de las del sistema. |
| `audit.tls_verify` | booleano | `true` | Sí | `STORAGEWEB_AUDIT__TLS_VERIFY` | Con `tls://`: comprobar el certificado del colector. Desactivarlo solo para pruebas. |
| `audit.file` | texto | `""` | Sí | `STORAGEWEB_AUDIT__FILE` | Escribir también cada evento en este fichero, uno en JSON por línea, para que lo lea un agente (Filebeat, Fluent Bit, Wazuh…); vacío = no. Se abre en cada escritura, así que se puede rotar con logrotate. Como el servidor añade líneas a ese fichero: fuera de la carpeta de datos (y nunca el config.json), dentro de `storage.allowed_folders` si las hay, y una ruta de red solo si está en ellas. |
| `audit.own_activity_enabled` | booleano | `true` | Sí | `STORAGEWEB_AUDIT__OWN_ACTIVITY_ENABLED` | Cada persona ve lo suyo de la auditoría en *Mi perfil → Mi actividad*: lo que hizo con archivos, enlaces y su cuenta, lo que otros hicieron con sus enlaces y lo que un administrador hizo sobre su cuenta (sin decir quién), y puede exportarlo. Desactivado, la sección no sale; la auditoría lo sigue guardando todo. |
| `audit.own_activity_level` | texto | `"debug"` | Sí | `STORAGEWEB_AUDIT__OWN_ACTIVITY_LEVEL` | Desde qué nivel ve cada persona su actividad en *Mi perfil → Mi actividad* (`debug`, `info`, `warning`, `error` o `critical`): con `info`, por ejemplo, no ve lo de depuración (listar carpetas, buscar, abrir en el visor, favoritos). La auditoría lo sigue guardando según `audit.min_level`. |

## notifications

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `notifications.language` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__LANGUAGE` | Idioma de los avisos para la administración (`en` o `es`); vacío = el idioma por defecto (`default_locale`). Los avisos personales van en el idioma que cada persona eligió en su perfil. |
| `notifications.remind_hours` | entero | `24` | Sí | `STORAGEWEB_NOTIFICATIONS__REMIND_HOURS` | Cada cuántas horas se recuerda un aviso del Resumen que sigue pendiente (de 0 a 720; 0 = nunca). De serie, una vez al día. |
| `notifications.email.enabled` | booleano | `false` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__ENABLED` | Enviar avisos por **correo**, por un servidor SMTP o por Microsoft 365 (`notifications.email.method`). También lleva los avisos personales, a la dirección de cada cuenta. |
| `notifications.email.method` | texto | `"smtp"` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__METHOD` | Cómo se envía el correo: `smtp` (de serie: un servidor de correo saliente) o `graph` (**Microsoft 365** con Microsoft Graph, sin SMTP: lo que Microsoft recomienda ahora que retira la autenticación básica de SMTP). |
| `notifications.email.graph_auth` | texto | `"app"` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_AUTH` | Con Microsoft 365, con qué se entra: `app` (una aplicación de Entra ID con el permiso `Mail.Send` de aplicación y su secreto; envía como el buzón de `notifications.email.sender`) o `user` (alguien inicia sesión con la cuenta que envía, desde la página; StorageWeb guarda su token cifrado y envía como ella). |
| `notifications.email.graph_tenant` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_TENANT` | Con Microsoft 365: el tenant de Entra ID (su GUID o su dominio, `empresa.onmicrosoft.com`). Lo rellena *Registrar la aplicación en Entra ID*. |
| `notifications.email.graph_client_id` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_CLIENT_ID` | Con Microsoft 365 y `app`: el *Application (client) ID* de la aplicación de Entra ID que envía. Lo rellena *Registrar la aplicación en Entra ID*. |
| `notifications.email.graph_user_tenant` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_USER_TENANT` | Con Microsoft 365 y `user`: el tenant de la aplicación propia con que se inicia sesión con la cuenta (su GUID o su dominio). Lo rellena *Registrarla en Entra ID* del modo cuenta; aparte de `graph_tenant`. |
| `notifications.email.graph_user_client_id` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_USER_CLIENT_ID` | Con Microsoft 365 y `user`: el *Application (client) ID* de la aplicación propia con que se inicia sesión con la cuenta (solo `Mail.Send` y `offline_access` delegados, sin secreto). Vacío = el cliente público de Microsoft («Microsoft Graph Command Line Tools»). Aparte de `graph_client_id` (la del modo `app`): cada modo conserva la suya. |
| `notifications.email.graph_user_app_name` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_USER_APP_NAME` | El nombre en Entra ID de esa aplicación propia, para enseñarlo junto a su identificador. No se escribe en la web: lo guarda *Registrarla en Entra ID* (una registrada a mano no lo tiene). |
| `notifications.email.graph_client_secret` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_CLIENT_SECRET` | Con Microsoft 365 y `app`: el secreto de esa aplicación. Nunca se muestra en la web. |
| `notifications.email.graph_credential` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_CREDENTIAL` | O una credencial guardada de aplicación (`app_secret`, su `uid`): su secreto sustituye a `graph_client_secret`. Tiene que ser de esa aplicación (su ID de cliente, el de `graph_client_id`). Renovar el secreto desde aquí lo cambia en la credencial. |
| `notifications.email.graph_secret_expires_at` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_SECRET_EXPIRES_AT` | Con Microsoft 365 y una aplicación: cuándo caduca su secreto (ISO 8601). No se escribe en la web: la guardan *Registrar la aplicación en Entra ID* y *Renovar el secreto*, y *Reparar la aplicación* la lee de Entra ID (el secreto pegado a mano se reconoce por sus tres primeros caracteres). Con ella se avisa en el Resumen 30 días antes. |
| `notifications.email.graph_secret_months` | entero | `24` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_SECRET_MONTHS` | Meses que vale un secreto que crea StorageWeb para la aplicación de correo (registrar, renovar, reparar); 24 de serie. El portal de Entra ofrece hasta 24, pero por la API pueden durar más (hasta 1200 aquí); si las directivas del tenant piden menos, pon ese número. El asistente de registro lo pregunta y lo guarda. |
| `notifications.email.graph_secret_warn_days` | entero | `30` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__GRAPH_SECRET_WARN_DAYS` | Con Microsoft 365 y `app`: cuántos días antes de que caduque el secreto empieza el aviso del Resumen (y la barra del secreto se pone en ámbar), de 1 a 365. Como `secret_warn_days` de un Entra ID del inicio de sesión. |
| `notifications.email.host` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__HOST` | El servidor de correo saliente (SMTP): `smtp.office365.com`, `smtp.gmail.com`, el relé de la empresa… |
| `notifications.email.port` | entero | `587` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__PORT` | Puerto del servidor SMTP: 587 con STARTTLS, 465 con TLS directo, 25 sin cifrar. |
| `notifications.email.security` | texto | `"starttls"` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__SECURITY` | Cómo se protege la conexión: `starttls` (de serie: se cifra tras conectar, puerto 587), `tls` (cifrada desde el principio, puerto 465) o `none` (sin cifrar: solo a un relé de la red interna). |
| `notifications.email.username` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__USERNAME` | Usuario del servidor SMTP; vacío = sin autenticación (un relé que acepta por IP). |
| `notifications.email.password` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__PASSWORD` | Contraseña (o contraseña de aplicación) del usuario SMTP. Nunca se muestra en la web. |
| `notifications.email.credential` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__CREDENTIAL` | O una credencial guardada de usuario y contraseña (su `uid`, de `security.credentials`): sustituye a `username` y `password`. Cambiarla en *Seguridad → Credenciales* la cambia aquí. |
| `notifications.email.sender` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__SENDER` | La dirección del remitente (`storageweb@empresa.es`): con SMTP, una que el servidor deje usar a ese usuario; con Microsoft 365 y una aplicación, el buzón como el que se envía. Con la cuenta conectada se envía como ella. Como nombre se pone el de la aplicación (`app_name`). |
| `notifications.email.to` | lista | `[]` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__TO` | A quién van los avisos para la administración: una lista de direcciones (un buzón compartido, una lista de distribución…). Si son varias, cada una en copia oculta. |
| `notifications.email.to_admins` | booleano | `true` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__TO_ADMINS` | Enviar también los avisos para la administración a cada administrador (rol `admin`, cuenta habilitada) que tenga un correo en su cuenta. |
| `notifications.email.tls_verify` | booleano | `true` | Sí | `STORAGEWEB_NOTIFICATIONS__EMAIL__TLS_VERIFY` | Comprobar el certificado del servidor SMTP. Desactivarlo solo con un servidor interno con certificado propio. |
| `notifications.teams.enabled` | booleano | `false` | Sí | `STORAGEWEB_NOTIFICATIONS__TEAMS__ENABLED` | Publicar los avisos en un canal de **Microsoft Teams**, como tarjetas, con un flujo de *Workflows* (`notifications.teams.url`). |
| `notifications.teams.url` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__TEAMS__URL` | La dirección del flujo *Publicar en un canal cuando se recibe una solicitud de webhook* de Workflows (en el canal: *⋯ → Workflows*). Empieza por `https://` y lleva su firma: nunca se muestra en la web. |
| `notifications.telegram.enabled` | booleano | `false` | Sí | `STORAGEWEB_NOTIFICATIONS__TELEGRAM__ENABLED` | Enviar los avisos por **Telegram** con un bot (`notifications.telegram.token`) a los chats de `notifications.telegram.chats`. |
| `notifications.telegram.token` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__TELEGRAM__TOKEN` | El token del bot que da @BotFather al crearlo (`123456789:AA…`). Nunca se muestra en la web. |
| `notifications.telegram.chats` | lista | `[]` | Sí | `STORAGEWEB_NOTIFICATIONS__TELEGRAM__CHATS` | A qué chats escribe el bot: el número de una persona o de un grupo (los grupos empiezan por `-`, los supergrupos por `-100`) o `@nombre` de un canal público. El bot tiene que estar en el grupo o el canal, y una persona tiene que haberle escrito antes. *Buscar chats* en la página enseña los que le han escrito. |
| `notifications.telegram.quiet` | booleano | `true` | Sí | `STORAGEWEB_NOTIFICATIONS__TELEGRAM__QUIET` | Los avisos que no son urgentes llegan sin sonido (``disable_notification``): solo suenan los que piden atención ya (una IP bloqueada, una copia que falla…). Activado de serie. |
| `notifications.telegram.topics` | objeto | `{}` | Sí | `STORAGEWEB_NOTIFICATIONS__TELEGRAM__TOPICS` | En un grupo de Telegram con temas, a qué tema va cada tipo de aviso de la administración: `{"security": 12, "system": 15}` (`security`, `accounts`, `system`, `overview`). El número del tema es el que se ve en el enlace de un mensaje suyo (`t.me/c/…/<tema>/…`). Lo que no tiene tema va al general; se aplica a los chats que son grupos con temas (con varios, los mismos números). |
| `notifications.telegram.personal_enabled` | booleano | `true` | Sí | `STORAGEWEB_NOTIFICATIONS__TELEGRAM__PERSONAL_ENABLED` | También los avisos personales por Telegram, a quien vincule su Telegram en *Mi perfil → Notificaciones* (con el bot de `token`). Activado de serie. |
| `notifications.webhook.enabled` | booleano | `false` | Sí | `STORAGEWEB_NOTIFICATIONS__WEBHOOK__ENABLED` | Enviar los avisos como JSON por POST a una dirección propia (un programa, n8n, Home Assistant, Slack o Discord con un adaptador…). El formato, en la guía de Notificaciones. |
| `notifications.webhook.url` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__WEBHOOK__URL` | La dirección del webhook (`https://…`; `http://` solo en la red interna). Nunca se muestra en la web: suele llevar un token. |
| `notifications.webhook.secret` | texto | `""` | Sí | `STORAGEWEB_NOTIFICATIONS__WEBHOOK__SECRET` | Si se rellena, cada envío va firmado: `X-StorageWeb-Signature: sha256=<HMAC-SHA256 de «<marca>.<cuerpo>» con este secreto>` y `X-StorageWeb-Timestamp: <marca>` (segundos Unix), para que quien lo recibe compruebe que viene de aquí. Nunca se muestra en la web. |
| `notifications.webhook.tls_verify` | booleano | `true` | Sí | `STORAGEWEB_NOTIFICATIONS__WEBHOOK__TLS_VERIFY` | Comprobar el certificado del webhook (`https://`). Desactivarlo solo con un servidor interno con certificado propio. |
| `notifications.events` | objeto | `{}` | Sí | `STORAGEWEB_NOTIFICATIONS__EVENTS` | Qué canales reciben cada aviso para la administración, solo los que cambian respecto a lo de serie: `{"ip_banned": ["email", "teams"], "user_created": []}`. Los avisos y a dónde van de serie, en la guía de Notificaciones. |
| `notifications.personal_enabled` | booleano | `true` | Sí | `STORAGEWEB_NOTIFICATIONS__PERSONAL_ENABLED` | Avisar a cada persona de lo suyo (archivos recibidos en sus buzones, enlaces que caducan, inicios de sesión desde una dirección nueva, cambios en su seguridad, cuota casi llena), por correo a la dirección de su cuenta o por Telegram si lo vinculó (`notifications.telegram.personal_enabled`). Cada una elige en *Mi perfil → Notificaciones* cuáles y por qué canal. Necesita el correo o Telegram encendidos. |
| `notifications.personal_off` | lista | `[]` | Sí | `STORAGEWEB_NOTIFICATIONS__PERSONAL_OFF` | Los avisos personales que no se ofrecen (sus nombres, como `link_download`): nadie los recibe ni los ve en su perfil. |
| `notifications.history_keep_days` | entero | `30` | Sí | `STORAGEWEB_NOTIFICATIONS__HISTORY_KEEP_DAYS` | Cuántos días se guarda el **historial de envíos** de las notificaciones (la pestaña *Avisos*; lo borra la tarea *Notificaciones*); de serie `30`, `0` = siempre. |

## metrics

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `metrics.enabled` | booleano | `false` | Sí | `STORAGEWEB_METRICS__ENABLED` | Publicar métricas para Prometheus en `/metrics` (peticiones, subidas y descargas, inicios de sesión, IPs bloqueadas, espacio de las carpetas, ubicaciones remotas…). |
| `metrics.token` | texto | `""` | Sí | `STORAGEWEB_METRICS__TOKEN` | Token que tiene que enviar Prometheus (`Authorization: Bearer <token>`, `bearer_token` en su configuración); al menos 16 caracteres. Generado desde la página, se muestra una sola vez; nunca se vuelve a mostrar. |
| `metrics.allowed_networks` | lista | `[]` | Sí | `STORAGEWEB_METRICS__ALLOWED_NETWORKS` | IPs o redes (CIDR) desde las que se puede leer `/metrics` sin token. Sin token ni redes, solo desde el propio servidor. |
| `metrics.reads_keep_days` | entero | `30` | Sí | `STORAGEWEB_METRICS__READS_KEEP_DAYS` | Cuántos días se guardan las lecturas de `/metrics` (cuándo, desde qué dirección, cómo entró, lo que tardó), sumadas por hora: la pestaña *Ahora* de Monitorización. Lo anterior se borra al empezar cada hora. De serie `30`; `0` = siempre. |

## vscode

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `vscode.defaults` | objeto | `{}` | Sí | `STORAGEWEB_VSCODE__DEFAULTS` | Lo que el servidor **propone** a la extensión de Visual Studio Code de quien sincroniza con él, para esas carpetas: un objeto *ajuste → valor* (`pollSeconds`, `exclude`, `conflictWinner`…, los de cada carpeta de la extensión; la lista, con su forma, en la página). Es su valor de serie: quien lo cambie en su VS Code usa el suyo. Vacío: el de serie de la extensión. |
| `vscode.locked` | objeto | `{}` | Sí | `STORAGEWEB_VSCODE__LOCKED` | Lo que el servidor **obliga** a la extensión de Visual Studio Code de quien sincroniza con él, para esas carpetas: un objeto *ajuste → valor*, como `vscode.defaults`, pero el de cada persona no se usa (una directiva de su organización manda sobre él; las listas, como `exclude`, se suman). Un ajuste no puede estar en los dos. |
| `vscode.groups` | lista | `[]` | Sí | `STORAGEWEB_VSCODE__GROUPS` | Lo que se propone u obliga a **algunos grupos**, por encima de lo de todo el mundo: una lista por prioridad (si alguien está en varios, manda el de más arriba que diga algo de ese ajuste), cada uno `{"group_uid": "<uid del grupo>", "defaults": {…}, "locked": {…}, "free": ["<ajuste>"…]}` (`free`: lo deja a cada persona aunque a todo el mundo se le proponga u obligue). Lo que un grupo no dice, como para todo el mundo; con `"inherit": false`, lo decide cada persona (y, por prioridad, ese grupo gana en todo a los de debajo). |
| `vscode.exclusive` | booleano | `false` | Sí | `STORAGEWEB_VSCODE__EXCLUSIVE` | **Solo este servidor**: la extensión de VS Code no deja usarlo junto a otros servidores, salvo los de `vscode.allowed_servers`. No deja añadirlo si ya hay otros, ni añadir otros después; si llegan de otra forma (los ajustes de un proyecto), este servidor queda desactivado en esa extensión hasta que se quede solo o solo con los permitidos. Si dos lo piden, los dos quedan desactivados hasta que quede uno. Una directiva de la organización que diga qué servidores se usan (`Servers`, `AllowedServers`) manda sobre esto. |
| `vscode.allowed_servers` | lista | `[]` | Sí | `STORAGEWEB_VSCODE__ALLOWED_SERVERS` | Con `vscode.exclusive`, los servidores que sí se pueden usar junto a este, por su **identificador** (`X-StorageWeb-Server`, el `server.instance_id` de cada uno: el de este sale en la página), nunca por su dirección o su IP. |

## Marca (`branding`)

| Clave | Tipo | Por defecto | Web | Variable | Descripción |
|---|---|---|---|---|---|
| `branding.primary_color` | texto | `""` | Sí | `STORAGEWEB_BRANDING__PRIMARY_COLOR` | Color principal de la interfaz (`#rrggbb`). Vacío = el de serie. |
| `branding.logo` | texto | `""` | Sí | `STORAGEWEB_BRANDING__LOGO` | Logo propio: lo rellena la subida desde *Sistema → Apariencia* (`logo.png`, `logo.svg`…). |
| `branding.login_art` | texto | `"classic"` | Sí | `STORAGEWEB_BRANDING__LOGIN_ART` | Ilustración de serie del lateral del inicio de sesión: `classic`, `sync` (sincronización), `waves` (ondas), `mosaic` (mosaico de archivos), `layers` (capas) o `random` (una distinta en cada carga). Toma el color principal. Una imagen propia (`branding.login_image`) manda sobre ella. |
| `branding.login_image` | texto | `""` | Sí | `STORAGEWEB_BRANDING__LOGIN_IMAGE` | Imagen del lateral del inicio de sesión: la rellena la subida desde *Sistema → Apariencia* (`login.jpg`, `login.webp`…). Vacío = la ilustración de serie elegida (`branding.login_art`). |
| `branding.link_art` | lista | `[]` | Sí | `STORAGEWEB_BRANDING__LINK_ART` | Fondo de la página que ve quien abre un **enlace para compartir**: una lista de `classic`, `sync`, `waves`, `mosaic`, `layers` (las ilustraciones del inicio de sesión) y `photo` (su foto propia, `branding.link_image`, si la hay): con una, siempre esa; con varias, una distinta en cada visita. Vacía = el mismo fondo que el inicio de sesión; `["random"]` = uno al azar de todos en cada visita. |
| `branding.link_layout` | texto | `"brand"` | Sí | `STORAGEWEB_BRANDING__LINK_LAYOUT` | El texto a la izquierda de la tarjeta en la página de un **enlace para compartir**: `brand` (el nombre del servidor y por qué el enlace es de fiar: privado, con caducidad, comprobable con su huella), `who` (quién lo comparte y el nombre de lo compartido, en grande) o `none` (sin texto: la tarjeta en el centro y el aviso de privacidad debajo). |
| `branding.link_panel` | texto | `"card"` | Sí | `STORAGEWEB_BRANDING__LINK_PANEL` | Cómo se separa del fondo el texto de la página de un **enlace para compartir** (con `branding.link_layout` `brand` o `who`), para que se lea sobre cualquier imagen: `card` (un panel gemelo de la tarjeta: mismo fondo, borde y sombra), `band` (una franja oscura a toda la altura, a la izquierda), `fade` (un velo que oscurece la imagen hacia la izquierda, sin panel), `veil` (un velo más fuerte en toda la imagen, sin panel) o `blur` (desenfoca lo de detrás, con borde y sombra). |
| `branding.unsaved_mark` | texto | `"label"` | Sí | `STORAGEWEB_BRANDING__UNSAVED_MARK` | Cómo se marca en los formularios de la administración un campo **cambiado y sin guardar**. Siempre con el contorno ámbar y, además: `label` (la etiqueta «sin guardar» encima), `dot` (un punto en la esquina), `pencil` (un lápiz en la esquina), `name` (un punto junto a su nombre), `corner` (la esquina doblada) o `undo` (un botón ↶ en la esquina que devuelve ese campo a lo guardado). |
| `branding.link_image` | texto | `""` | Sí | `STORAGEWEB_BRANDING__LINK_IMAGE` | Foto propia del fondo de la página de un enlace para compartir: la rellena la subida desde *Sistema → Apariencia* (`share.jpg`, `share.webp`…). Sale si `branding.link_art` incluye `photo`. |

## Tipos de ubicación (`storage.locations[].type`)

Cada tipo lo declara su backend en `src/storageweb/core/backends/<tipo>.py`. Además de `uid`, `label` y `type`, cada ubicación lleva las opciones de su tipo. Los secretos nunca se muestran en la web.

### `azure`: Azure

Contenedor de Azure Blob Storage. Requiere `pip install 'storageweb[azure]'`.

| Opción | Tipo | Por defecto | Obligatoria | Descripción |
|---|---|---|---|---|
| `account` | texto |  | Sí | Nombre de la cuenta de almacenamiento. |
| `container` | texto |  | Sí | Contenedor. |
| `prefix` | ruta relativa |  |  | Carpeta dentro del contenedor donde va todo (vacío = el contenedor). |
| `endpoint` | URL |  |  | Dirección del servicio si no es la pública de Azure (Azurite, nubes soberanas). |
| `account_key` | texto (secreto) |  |  | Clave de la cuenta (secreto). |
| `sas_token` | texto (secreto) |  |  | Token SAS del contenedor, en lugar de la clave (secreto). |

### `ftp`: FTP

Servidor FTP o FTPS (FTP con TLS). Sin dependencias.

| Opción | Tipo | Por defecto | Obligatoria | Descripción |
|---|---|---|---|---|
| `host` | texto |  | Sí | Nombre o IP del servidor. |
| `port` | puerto | `21` |  | Puerto (`21`). |
| `timeout` | segundos (1-600) | `30` |  | Segundos que se espera al servidor (conectar y cada respuesta) antes de dar la operación por fallida (de 1 a 600). Súbelo para un servidor lento o lejano. |
| `path` | ruta en el servidor |  |  | Carpeta del servidor donde va todo: absoluta (`/datos`) o relativa a la del usuario. |
| `tls` | booleano | `true` |  | Usar FTPS explícito (`AUTH TLS`): sesión y datos cifrados. |
| `verify_tls` | booleano | `true` |  | Comprobar el certificado TLS del servidor. Desactívalo solo con certificados propios. |
| `username` | texto |  |  | Usuario (vacío = anónimo). |
| `password` | texto (secreto) |  |  | Contraseña (secreto). |

### `s3`: S3

Amazon S3 o compatible (MinIO, Wasabi, Backblaze B2, Cloudflare R2…). Requiere `pip install 'storageweb[s3]'`.

| Opción | Tipo | Por defecto | Obligatoria | Descripción |
|---|---|---|---|---|
| `bucket` | texto |  | Sí | Nombre del bucket. |
| `prefix` | ruta relativa |  |  | Prefijo dentro del bucket donde va todo (vacío = todo el bucket). |
| `region` | texto |  |  | Región (`eu-west-1`…). Vacía = la del entorno. |
| `endpoint_url` | URL |  |  | URL del servicio si no es AWS (MinIO, Wasabi, R2…): `https://s3.ejemplo.com`. |
| `path_style` | booleano |  |  | Direcciones `https://servidor/bucket` en vez de `https://bucket.servidor` (MinIO). |
| `access_key` | texto |  |  | Access Key ID. Vacía = credenciales del entorno. |
| `secret_key` | texto (secreto) |  |  | Secret Access Key (secreto: nunca se muestra en la web). |

### `sftp`: SFTP

Servidor SFTP (SSH): Linux, NAS, hostings. Requiere `pip install 'storageweb[sftp]'`.

| Opción | Tipo | Por defecto | Obligatoria | Descripción |
|---|---|---|---|---|
| `host` | texto |  | Sí | Nombre o IP del servidor. |
| `port` | puerto | `22` |  | Puerto SSH (`22`). |
| `timeout` | segundos (1-600) | `20` |  | Segundos que se espera al servidor (conectar y cada respuesta) antes de dar la operación por fallida (de 1 a 600). Súbelo para un servidor lento o lejano. |
| `path` | ruta en el servidor |  |  | Carpeta del servidor donde va todo: absoluta (`/srv/datos`) o relativa a la del usuario. |
| `host_key` | texto |  |  | Clave pública del servidor (línea de `ssh-keyscan`) o su huella `SHA256:…`. Vacía = se acepta cualquiera (no recomendado). |
| `username` | texto |  | Sí | Usuario. |
| `password` | texto (secreto) |  |  | Contraseña, o la frase de la clave privada (secreto). |
| `private_key` | texto de varias líneas (secreto) |  |  | Clave privada (OpenSSH o PEM). Secreta. |

### `smb`: SMB

Recurso compartido de Windows, Samba o un NAS, sin montarlo en el sistema. Requiere `pip install 'storageweb[smb]'`.

| Opción | Tipo | Por defecto | Obligatoria | Descripción |
|---|---|---|---|---|
| `server` | texto |  | Sí | Nombre o IP del servidor. |
| `port` | puerto | `445` |  | Puerto (`445`). |
| `share` | texto |  | Sí | Recurso compartido (`datos` en `\\nas\datos`). |
| `path` | ruta relativa |  |  | Carpeta dentro del recurso donde va todo (vacía = su raíz). |
| `encrypt` | booleano | `true` |  | Exigir cifrado SMB 3. |
| `username` | texto |  |  | Usuario (`DOMINIO\usuario` o `usuario@dominio`). |
| `password` | texto (secreto) |  |  | Contraseña (secreto: nunca se muestra en la web). |

### `webdav`: WebDAV

Servidor WebDAV (Nextcloud, ownCloud, SharePoint, NAS). Sin dependencias.

| Opción | Tipo | Por defecto | Obligatoria | Descripción |
|---|---|---|---|---|
| `url` | URL |  | Sí | Dirección WebDAV. Nextcloud: `https://servidor/remote.php/dav/files/<usuario>/`. |
| `path` | ruta relativa |  |  | Carpeta dentro de esa dirección donde va todo (vacía = su raíz). |
| `verify_tls` | booleano | `true` |  | Comprobar el certificado TLS del servidor. Desactívalo solo con certificados propios. |
| `timeout` | segundos (1-600) | `30` |  | Segundos que se espera al servidor (conectar y cada respuesta) antes de dar la operación por fallida (de 1 a 600). Súbelo para un servidor lento o lejano. |
| `username` | texto |  |  | Usuario. |
| `password` | texto (secreto) |  |  | Contraseña o contraseña de aplicación (secreto). |

## Ejemplo

El fichero `config/config.example.json` del repositorio (instalado en `/etc/storageweb/config.json` por los paquetes) solo trae lo de arranque y la plantilla de las carpetas personales: así lo demás se puede cambiar desde la web.
