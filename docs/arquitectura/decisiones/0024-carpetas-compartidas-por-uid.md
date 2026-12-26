# 0024. Las carpetas compartidas se identifican por su uid; su address es su dirección

- **Estado:** Aceptada
- **Fecha:** 2026-12-21

## Contexto

Una carpeta compartida se identificaba por su **nombre** (`proyectos`, `rrhh`…): era la clave de la tabla `shares` y la referencia de todo lo que se guardaba de ella. Ese nombre lo usaban `share_access`, los favoritos, *Recientes*, los enlaces para compartir y su historial, la papelera, las subidas a medias, los casos de *Integridad* y lo que cada persona ya había visto en *Inicio*. Las personas que entraban en ella se escribían también por su nombre de cuenta.

Era el problema que ya tenían las ubicaciones ([0022](0022-ubicaciones-con-uid.md)) y los grupos ([0023](0023-grupos-por-uid.md)):

- **Cambiar el nombre** obligaba a reescribir cada tabla que lo guardaba. Si faltaba una, sus filas quedaban huérfanas.
- **Borrar `rrhh` y crear otro `rrhh`** daba al nuevo los enlaces, favoritos y papelera del viejo.
- **Cambiar el nombre de una cuenta** obligaba a reescribir el acceso de todas las carpetas (`rename_in_shares` al iniciar sesión).

## Decisión

- **Cada carpeta compartida tiene un `uid`** (UUID v4). La web lo pone al crearla; en `config.json` o en el entorno se escribe uno. Es su identidad y no cambia nunca.
- **Su `address` es su dirección:** `/f/<address>/`, WebDAV y `/api/v1/files/<address>/…`. Es legible, única (sin distinguir mayúsculas) y nunca `home` ni con forma de uid, pero **se puede cambiar**. Las direcciones guardadas fuera (marcadores, unidades de red) dejan de funcionar al cambiarla; lo que guarda StorageWeb y lo que se vincula por el uid, no. Se llamaba `name`, y junto al `label` (el nombre visible) confundía: el campo dice ya lo que es.
- **La dirección sale del nombre visible al crearla** (la web y la API de administración: «RR. HH.» → `rr-hh`, con `-2`, `-3`… si ya existe; `core/shares.address_for`), y en la web el campo la va rellenando mientras se escribe el nombre, hasta que se cambia a mano. Al editar una que ya existe nunca cambia sola. En `config.json` es obligatoria: sin un momento de «crear», sacarla del label en cada arranque la cambiaría sin avisar al cambiar el label.
- **Cada raíz lleva las dos cosas:** `address` (la dirección: URL y textos) y `key` (`home` o el uid de la carpeta: lo que se guarda). `GET /api/v1/roots` da las dos.
  - `storage.root_at` busca por la dirección (lo que llega en una URL).
  - `storage.root_by_key` busca por la clave (lo que se lee de la base de datos).
  - `storage.address_of`/`target_of` convierten una clave guardada en la dirección de ahora, para enseñarla o para la auditoría.
- **La dirección es para las personas; un programa que recuerda una carpeta guarda su clave.** WebDAV admite las dos en el mismo sitio (`/dav/<address>/…` y `/dav/<uid>/…`, con los mismos permisos) y dice la clave de cada carpeta en su listado (`root-key`, de `urn:storageweb`). La extensión de VS Code se vincula así desde la 0.8.17 (`storageweb.rootKey` y `storageweb.remotePath`): cambiar la dirección no para sus sincronizaciones, y otra carpeta que tome la de antes no se confunde con la suya.
- **Las tablas guardan la clave:** `favorites`, `recent_items`, `share_links`, `trash_items`, `trash_favorites`, `trash_usage`, `uploads`, `integrity_events` y el `target_key` de `share_link_events` (en las tablas se llama `root_key`). `share_access.share_uid` es el uid de la carpeta, con clave foránea a `shares(profile, uid)`.
- **Las personas de una carpeta van por su uid,** como los grupos: en `users`/`read_only_users`, en `share_access.ref` y en `config.json` (`*` = todas). Cambiar el nombre de una cuenta ya no toca las carpetas. Borrarla quita sus filas de `share_access`.
- **La auditoría sigue siendo texto:** su `target` es `<dirección>:/<ruta>` con la dirección de entonces, como el nombre de la persona. No se le añade una columna con el uid de la carpeta. Lo que busca por destino (el historial de una carpeta, los datos de las columnas del explorador) lo hace con la dirección de ahora. **Lo de antes de un cambio de dirección no se encuentra:** se prefirió perder ese rastro a guardar dos identidades en cada fila.
- El esquema (`001_initial.sql`) es ya así. La conversión de las bases de desarrollo (un uid aleatorio por carpeta, de nombres de carpeta a uid y de nombres de cuenta a su uid) fue una migración aparte que se fundió en la 001 antes de la primera instalación ([0007](0007-migraciones.md)): no hay instalaciones que convertir.

## Alternativas consideradas

- **Mantener el nombre como clave y renombrar en cascada:** era lo que había, y cada tabla nueva era un sitio más que olvidar.
- **El uid en todas las URL:** direcciones ilegibles en el navegador y en las unidades de red. Se dejó una dirección legible, que se puede cambiar. En WebDAV el uid vale también, para los programas; en la web y en la API de archivos, no.
- **La dirección guardada en el vínculo de VS Code:** era lo que había hasta la 0.8.16. Cambiarla en el servidor paraba la sincronización y, si otra carpeta tomaba la de antes, se sincronizaba con ella y podía borrar lo de aquí.
- **Sin dirección propia, sacada siempre del label:** un campo menos, pero cambiar el nombre visible cambiaría la dirección sin avisar (y rompería las unidades de red), y dos labels parecidos chocarían.
- **Una columna con el uid de la carpeta en la auditoría:** el historial sobreviviría a un cambio de dirección, pero a cambio de dos identidades por fila y de convertir lo que ya hay.

## Consecuencias

- Una carpeta nueva nunca hereda lo de una borrada con su mismo nombre. Cambiar su dirección no deja nada huérfano.
- Escribir una carpeta en `config.json` pide su `uid` y su `address`, y las personas de su acceso, su uid (se copia de su ficha).
- La API de administración nombra las carpetas por su uid (`/api/v1/admin/shares/{uid}`; el acceso de un grupo, `{"shares": {"<uid>": "read"}}`). La API de archivos sigue con la dirección.
- No hay conversión de `config.json` antiguos: no hay instalaciones en producción.
