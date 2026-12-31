<!-- Generado por tools/gen_docs.py: no editar a mano -->

# Referencia de la API

La API REST de StorageWeb, versionada en **`/api/v1`**: lo que hacen los programas y los scripts con los
archivos (consultar, descargar, subir, crear carpetas, renombrar, mover, copiar, eliminar, ZIP, buscar y subidas
grandes por partes), con lo de cada persona (su papelera, sus enlaces para compartir y sus trabajos en segundo plano)
y, en **`/api/v1/admin`**, la administración (personas, grupos, roles, carpetas compartidas, sesiones, tokens,
bloqueos de IP, auditoría, mantenimiento, copias y ajustes). Cómo empezar, con ejemplos en `curl`, PowerShell y
Python, en la guía [Programas y scripts](../uso/api.md).

**Autenticación:** un **token de API** personal (`sw_…`, *Mi perfil → Tokens de API*) en la cabecera
`Authorization: Bearer sw_…`. Sin cookies ni CSRF. Un token de **lectura** solo consulta, descarga y busca; uno de
**lectura y escritura** también cambia cosas. En todo caso, con los permisos de su dueño **ahora** (su rol, sus
grupos y cada carpeta). También vale la sesión de la web con la cabecera `X-CSRF-Token`.

**Administración** (`/api/v1/admin/…`): solo para administradores, con la sesión de la web o con un token de
alcance **administración**. Esos tokens están **apagados de forma predeterminada** (`security.admin_tokens_enabled`); solo los crea un
administrador, confirmando su verificación en dos pasos si la tiene; duran como mucho 30 días; pueden limitarse a
unas redes (`security.admin_token_allowed_networks`, si no `403` `network_not_allowed`); y el Resumen avisa mientras haya
alguno. Un token de lectura o escritura nunca entra aquí (`403` `admin_token_required`), aunque sea de un
administrador. Cada operación hace las mismas comprobaciones que su página y queda en la auditoría con el nombre del
token. Restaurar o descargar copias de seguridad y las ubicaciones (con sus credenciales) solo se hacen desde la
web. El perfil (contraseña propia, verificación en dos pasos, tokens) nunca se usa con un token.

**Rutas:** `{address}` es una carpeta de StorageWeb (`home`, la personal, o la dirección de una compartida; las tuyas
en `GET /api/v1/roots`) y `{path}`, la ruta dentro de ella, que puede tener barras (`Proyectos/2026/informe.pdf`),
con cada trozo codificado en la URL (`%20` para un espacio). Hay dos recursos por ruta: **`/files/…`**, el
elemento (sus datos, el contenido de una carpeta, crear, renombrar, mover, eliminar), y **`/content/…`**, los bytes
de un archivo (descargar y escribir).

**Cuerpos:** JSON (`Content-Type: application/json`), salvo subir archivos (`multipart/form-data`) y escribir un
archivo o una parte (los bytes tal cual). **Respuestas:** JSON, salvo las descargas. **Errores:** su código HTTP y
`{"error": "mensaje"}`; si el motivo es de los conocidos, también la cabecera `X-StorageWeb-Reason` (ver
[Códigos de error](codigos-de-error.md)). Cualquier operación puede
responder además `400` (con la sesión de la web y sin `X-CSRF-Token`), `403` (los tokens de API apagados, o la
dirección bloqueada) y `503` (la API cerrada un rato, la ubicación en mantenimiento o una restauración en marcha).

**Versiones:** lo que cambie de forma incompatible irá a `/api/v2`, y `/api/v1` seguirá funcionando. Lo que se
añada (un campo, un parámetro opcional) llega a `/api/v1` sin romper nada: un cliente debe ignorar los campos que no
conozca. Las direcciones de la web (`/f/…`, `/download/…`) también aceptan un token, pero son de la web y pueden
cambiar: un programa debe usar `/api/v1`.

Para explorarla con ejemplos en varios lenguajes, el [explorador de la API](explorador.html); para **probar** las operaciones contra tu servidor, el de tu servidor: `https://tu-servidor/api/v1/docs`.

La especificación completa está en [`openapi.yaml`](openapi.yaml) (OpenAPI 3.1): se abre en cualquier herramienta de OpenAPI (Swagger UI, Postman, Insomnia…) y sirve para generar un cliente.

## Todas las operaciones

*Token*: el alcance que necesita el token (uno de **escritura** también lee; uno de **administración**, además, administra). *Permiso*: el del rol y la carpeta de su dueño, ver [Qué permiso pide cada acción](permisos.md); «—», basta con entrar en la carpeta.

**Consultar**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [Mis carpetas de StorageWeb](#roots) | `GET /api/v1/roots` | lectura | — |
| [Un archivo, o una carpeta con su contenido](#getItem) | `GET /api/v1/files/{address}/{path}` | lectura | — |
| [Descargar un archivo](#download) | `GET /api/v1/content/{address}/{path}` | lectura | `download` |
| [Una carpeta en ZIP](#zipFolder) | `GET /api/v1/zip/{address}/{path}` | lectura | `download` |
| [Varios en un ZIP](#zipItems) | `POST /api/v1/zip` | lectura | `download` |
| [Buscar por nombre, tipo, tamaño, fecha o contenido](#search) | `GET /api/v1/search` | lectura | — |

**Cambiar**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [Crear una carpeta o subir archivos en una carpeta](#createInFolder) | `POST /api/v1/files/{address}/{path}` | escritura | mkdir (carpeta) · upload (archivos) |
| [Renombrar o mover](#updateItem) | `PATCH /api/v1/files/{address}/{path}` | escritura | rename · mover: rename (misma carpeta) o download + delete + upload |
| [Eliminar](#deleteItem) | `DELETE /api/v1/files/{address}/{path}` | escritura | `delete` |
| [Escribir un archivo en una ruta](#writeFile) | `PUT /api/v1/content/{address}/{path}` | escritura | upload (y delete, si sustituye) |
| [Liberar lo que está en uso](#releaseLock) | `DELETE /api/v1/locks/{address}/{path}` | escritura | — |
| [Mover o copiar varios](#transfer) | `POST /api/v1/transfers` | escritura | copiar: download + upload · mover: rename (misma carpeta) o download + delete + upload |

**Subidas por partes**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [Empezar una subida por partes](#uploadStart) | `POST /api/v1/uploads` | escritura | `upload` |
| [Estado de una subida](#uploadStatus) | `GET /api/v1/uploads/{upload_id}` | escritura | `upload` |
| [Enviar una parte](#uploadChunk) | `PUT /api/v1/uploads/{upload_id}` | escritura | `upload` |
| [Cancelar una subida](#uploadCancel) | `DELETE /api/v1/uploads/{upload_id}` | escritura | `upload` |
| [Terminar una subida](#uploadComplete) | `POST /api/v1/uploads/{upload_id}/complete` | escritura | `upload` |

**Papelera**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [Lo que hay en mi papelera](#trashList) | `GET /api/v1/trash` | lectura | `view_trash` |
| [Un elemento de la papelera](#trashGet) | `GET /api/v1/trash/{uid}` | lectura | `view_trash` |
| [Eliminar de la papelera para siempre](#trashPurge) | `DELETE /api/v1/trash/{uid}` | escritura | `view_trash` |
| [Descargar algo de la papelera sin restaurarlo](#trashDownload) | `GET /api/v1/trash/{uid}/content` | lectura | view_trash + download |
| [Restaurar](#trashRestore) | `POST /api/v1/trash/{uid}/restore` | escritura | view_trash + upload |
| [Vaciar la papelera](#trashEmpty) | `POST /api/v1/trash/empty` | escritura | `view_trash` |

**Enlaces**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [Mis enlaces para compartir](#linksList) | `GET /api/v1/links` | lectura | — |
| [Crear un enlace para compartir](#linksCreate) | `POST /api/v1/links` | escritura | share_links + download (descarga) · share_links + upload (buzón) |
| [Un enlace](#linksGet) | `GET /api/v1/links/{uid}` | lectura | — |
| [Revocar un enlace](#linksRevoke) | `DELETE /api/v1/links/{uid}` | escritura | — |
| [Lo que ha pasado con un enlace](#linksActivity) | `GET /api/v1/links/{uid}/activity` | lectura | — |

**Tareas**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [Mis trabajos en segundo plano](#jobsList) | `GET /api/v1/jobs` | lectura | — |
| [Cómo va un trabajo](#jobsGet) | `GET /api/v1/jobs/{job_id}` | lectura | — |
| [Cancelar un trabajo](#jobsCancel) | `POST /api/v1/jobs/{job_id}/cancel` | escritura | — |

**Personas**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [Las cuentas](#adminUsersList) | `GET /api/v1/admin/users` | administración | — |
| [Crear una cuenta](#adminUsersCreate) | `POST /api/v1/admin/users` | administración | — |
| [Una cuenta](#adminUsersGet) | `GET /api/v1/admin/users/{uid}` | administración | — |
| [Cambiar una cuenta](#adminUsersUpdate) | `PATCH /api/v1/admin/users/{uid}` | administración | — |
| [Eliminar una cuenta](#adminUsersDelete) | `DELETE /api/v1/admin/users/{uid}` | administración | — |
| [Bloquear una cuenta un tiempo](#adminUsersBlock) | `PUT /api/v1/admin/users/{uid}/blocked` | administración | — |
| [Desbloquear una cuenta](#adminUsersUnblock) | `DELETE /api/v1/admin/users/{uid}/blocked` | administración | — |
| [Poner una contraseña nueva](#adminUsersPassword) | `PUT /api/v1/admin/users/{uid}/password` | administración | — |
| [Quitar la verificación en dos pasos](#adminUsersMfaReset) | `DELETE /api/v1/admin/users/{uid}/mfa` | administración | — |
| [Los grupos](#adminGroupsList) | `GET /api/v1/admin/groups` | administración | — |
| [Crear un grupo](#adminGroupsCreate) | `POST /api/v1/admin/groups` | administración | — |
| [Un grupo](#adminGroupsGet) | `GET /api/v1/admin/groups/{uid}` | administración | — |
| [Cambiar un grupo](#adminGroupsUpdate) | `PATCH /api/v1/admin/groups/{uid}` | administración | — |
| [Eliminar un grupo](#adminGroupsDelete) | `DELETE /api/v1/admin/groups/{uid}` | administración | — |
| [Los miembros de un grupo](#adminGroupsMembers) | `GET /api/v1/admin/groups/{uid}/members` | administración | — |
| [Añadir a alguien a un grupo](#adminGroupsMemberAdd) | `POST /api/v1/admin/groups/{uid}/members` | administración | — |
| [Dejar exactamente estos miembros](#adminGroupsMembersReplace) | `PUT /api/v1/admin/groups/{uid}/members` | administración | — |
| [Quitar a alguien de un grupo](#adminGroupsMemberRemove) | `DELETE /api/v1/admin/groups/{uid}/members/{user_uid}` | administración | — |

**Acceso**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [El acceso de un grupo a las carpetas compartidas](#adminGroupsAccess) | `PUT /api/v1/admin/groups/{uid}/access` | administración | — |
| [Los roles](#adminRolesList) | `GET /api/v1/admin/roles` | administración | — |
| [Crear un rol](#adminRolesCreate) | `POST /api/v1/admin/roles` | administración | — |
| [Un rol](#adminRolesGet) | `GET /api/v1/admin/roles/{key}` | administración | — |
| [Cambiar un rol](#adminRolesUpdate) | `PATCH /api/v1/admin/roles/{key}` | administración | — |
| [Eliminar un rol propio](#adminRolesDelete) | `DELETE /api/v1/admin/roles/{key}` | administración | — |
| [El rol de las cuentas nuevas](#adminRolesDefault) | `PUT /api/v1/admin/roles/default` | administración | — |
| [Las carpetas compartidas](#adminSharesList) | `GET /api/v1/admin/shares` | administración | — |
| [Crear una carpeta compartida](#adminSharesCreate) | `POST /api/v1/admin/shares` | administración | — |
| [Una carpeta compartida](#adminSharesGet) | `GET /api/v1/admin/shares/{uid}` | administración | — |
| [Cambiar una carpeta compartida](#adminSharesUpdate) | `PATCH /api/v1/admin/shares/{uid}` | administración | — |
| [Dejar de compartir una carpeta](#adminSharesDelete) | `DELETE /api/v1/admin/shares/{uid}` | administración | — |
| [Los enlaces para compartir de todos](#adminLinksList) | `GET /api/v1/admin/links` | administración | — |
| [Un enlace de quien sea](#adminLinksGet) | `GET /api/v1/admin/links/{uid}` | administración | — |
| [Revocar el enlace de otra persona](#adminLinksRevoke) | `DELETE /api/v1/admin/links/{uid}` | administración | — |
| [Lo que ha pasado con un enlace de quien sea](#adminLinksActivity) | `GET /api/v1/admin/links/{uid}/activity` | administración | — |

**Seguridad**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [Las sesiones abiertas de una cuenta](#adminUsersSessions) | `GET /api/v1/admin/users/{uid}/sessions` | administración | — |
| [Cerrar las sesiones de una cuenta](#adminUsersSessionsClose) | `DELETE /api/v1/admin/users/{uid}/sessions` | administración | — |
| [Los tokens de API de una cuenta](#adminUsersTokens) | `GET /api/v1/admin/users/{uid}/tokens` | administración | — |
| [Las sesiones abiertas](#adminSessionsList) | `GET /api/v1/admin/sessions` | administración | — |
| [Cerrar una sesión](#adminSessionsClose) | `DELETE /api/v1/admin/sessions/{session_id}` | administración | — |
| [Los tokens de API](#adminTokensList) | `GET /api/v1/admin/tokens` | administración | — |
| [Dar un token de API a una cuenta](#adminTokensCreate) | `POST /api/v1/admin/tokens` | administración | — |
| [Los tokens por recoger](#adminTokenOffersList) | `GET /api/v1/admin/tokens/offers` | administración | — |
| [Retirar un token por recoger](#adminTokenOffersWithdraw) | `DELETE /api/v1/admin/tokens/offers/{offer_id}` | administración | — |
| [Cambiar cuándo caduca un token o dejarlo en pausa](#adminTokensUpdate) | `PATCH /api/v1/admin/tokens/{token_id}` | administración | — |
| [Revocar un token](#adminTokensRevoke) | `DELETE /api/v1/admin/tokens/{token_id}` | administración | — |
| [Las IP bloqueadas y las permitidas](#adminIpRulesList) | `GET /api/v1/admin/ip-rules` | administración | — |
| [Bloquear o permitir una IP o red](#adminIpRulesAdd) | `POST /api/v1/admin/ip-rules` | administración | — |
| [Los servicios que se pueden cerrar y si lo están](#adminServicesList) | `GET /api/v1/admin/services` | administración | — |
| [Cerrar un servicio para todos](#adminServicesClose) | `PUT /api/v1/admin/services/{service}/closed` | administración | — |
| [Abrir un servicio cerrado](#adminServicesOpen) | `DELETE /api/v1/admin/services/{service}/closed` | administración | — |
| [Quitar un bloqueo o un permiso](#adminIpRulesRemove) | `DELETE /api/v1/admin/ip-rules/{rule_id}` | administración | — |
| [El registro de auditoría](#adminAuditList) | `GET /api/v1/admin/audit` | administración | — |
| [Exportar la auditoría en CSV o JSON](#adminAuditExport) | `GET /api/v1/admin/audit/export` | administración | — |
| [Borrar lo más antiguo de la auditoría](#adminAuditCleanup) | `POST /api/v1/admin/audit/cleanup` | administración | — |

**Sistema**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [Las tareas de mantenimiento](#adminMaintenanceTasks) | `GET /api/v1/admin/maintenance/tasks` | administración | — |
| [Las últimas ejecuciones de una tarea](#adminMaintenanceHistory) | `GET /api/v1/admin/maintenance/tasks/{task}/history` | administración | — |
| [Ejecutar tareas de mantenimiento ahora](#adminMaintenanceRun) | `POST /api/v1/admin/maintenance/runs` | administración | — |
| [Compactar la base de datos](#adminMaintenanceVacuum) | `POST /api/v1/admin/maintenance/vacuum` | administración | — |
| [Las copias de seguridad](#adminBackupsList) | `GET /api/v1/admin/backups` | administración | — |
| [Hacer una copia de seguridad ahora](#adminBackupsCreate) | `POST /api/v1/admin/backups` | administración | — |
| [Eliminar una copia de seguridad](#adminBackupsDelete) | `DELETE /api/v1/admin/backups/{filename}` | administración | — |
| [Los ajustes](#adminSettingsGet) | `GET /api/v1/admin/settings` | administración | — |
| [Cambiar ajustes](#adminSettingsUpdate) | `PATCH /api/v1/admin/settings` | administración | — |

**Servicio**

| Operación | Método y ruta | Token | Permiso |
|---|---|---|---|
| [Lo que el servidor propone y obliga a una aplicación](#clientSettings) | `GET /api/v1/clients/{client}/settings` | lectura | — |
| [Estado del servicio](#health) | `GET /healthz` | no hace falta |  |
| [Canjear la autorización de una aplicación](#connectToken) | `POST /connect/token` | no hace falta |  |


## Consultar

Carpetas, archivos, descargas, ZIP y búsqueda (basta un token de lectura).

### Mis carpetas de StorageWeb {#roots}

`GET /api/v1/roots`

La personal (`home`) y las compartidas a las que entras, con lo que puedes hacer en cada una. Es por donde empieza un programa.

Token: **lectura**

| Respuesta | Descripción |
|---|---|
| `200` | Las carpetas — `roots` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "roots": [
        {
          "key": "9d02d69a-fbda-5bbd-b721-f712aff09dd4",
          "address": "equipo",
          "label": "Equipo",
          "read_only": false,
          "permissions": [
            "download",
            "mkdir",
            "upload"
          ]
        }
      ]
    }
    ```

### Un archivo, o una carpeta con su contenido {#getItem}

`GET /api/v1/files/{address}/{path}`

Los datos de un archivo (`Entry`, con su `etag`) o de una carpeta y lo que tiene dentro, las carpetas primero.
`/api/v1/files/{address}/` es la raíz. Una carpeta con muchos elementos se pide por trozos con `limit` y
`offset` (`total` dice cuántos hay). No salen los archivos ocultos para todos (`storage.hidden_patterns`) ni las
carpetas internas de StorageWeb (la papelera, las subidas a medias).

Token: **lectura**

| Parámetro | En | Descripción |
|---|---|---|
| `address` * | ruta | `home` o la dirección (`address`) de una carpeta compartida (`GET /api/v1/roots`) |
| `path` * | ruta | Ruta dentro de la carpeta, con barras; cada trozo codificado en la URL (vacío = la raíz) |
| `sort` | consulta | Orden: nombre (predeterminado), tamaño o fecha; las carpetas, siempre primero |
| `order` | consulta | `desc` = al revés |
| `limit` | consulta | Cuántos elementos como mucho (de forma predeterminada y como máximo, 10000) |
| `offset` | consulta | Desde cuál (0 = el primero) |

| Respuesta | Descripción |
|---|---|
| `200` | El archivo (`Entry`) o la carpeta (`Entry` y además `permissions`, `space`, `quota`, `total`, `offset` y `entries`) |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `502` | El almacenamiento (disco, S3, SMB…) falló — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "name": "Proyectos",
      "type": "dir",
      "size": 0,
      "modified_at": "2027-03-15T09:30:00+00:00",
      "address": "home",
      "path": "Proyectos",
      "permissions": [
        "download",
        "mkdir",
        "upload"
      ],
      "space": {
        "free": 678159179776,
        "total": 4000655978496
      },
      "quota": {
        "used": 52428800,
        "limit": 1073741824,
        "size_complete": true
      },
      "total": 1,
      "offset": 0,
      "entries": [
        {
          "name": "informe.pdf",
          "type": "file",
          "size": 48213,
          "modified_at": "2027-03-15T09:30:00+00:00",
          "address": "home",
          "path": "Proyectos/informe.pdf",
          "etag": "1805103000000-48213"
        }
      ]
    }
    ```

### Descargar un archivo {#download}

`GET /api/v1/content/{address}/{path}`

Los bytes del archivo, como adjunto. Admite **`Range`** para reanudar una descarga cortada (`206`) y lleva
`ETag` y `Last-Modified`: con `If-None-Match` (el `etag`), `304` si no ha cambiado. Una carpeta se descarga
con `/api/v1/zip`. Si su dueño pierde el acceso o se desactiva su cuenta durante una descarga larga, se corta.

Token: **lectura** · permiso: `download`

| Parámetro | En | Descripción |
|---|---|---|
| `address` * | ruta | `home` o la dirección (`address`) de una carpeta compartida (`GET /api/v1/roots`) |
| `path` * | ruta | Ruta dentro de la carpeta, con barras; cada trozo codificado en la URL (vacío = la raíz) |
| `Range` | cabecera | `bytes=1048576-` para seguir desde el primer MB |
| `If-None-Match` | cabecera | El `etag` que ya tienes: `304` si no ha cambiado |

| Respuesta | Descripción |
|---|---|
| `200` | El archivo entero |
| `206` | El trozo pedido con `Range` |
| `304` | No ha cambiado desde ese `etag` |
| `400` | Es una carpeta |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `416` | El `Range` está fuera del archivo |
| `503` | El servidor está recibiendo o enviando demasiado a la vez y no le queda sitio para esto. `Retry-After` dice
cuántos segundos esperar.
 — `error`, `field`, `name` |

### Una carpeta en ZIP {#zipFolder}

`GET /api/v1/zip/{address}/{path}`

La carpeta (o el archivo) y todo lo que tiene dentro, en un ZIP que se genera mientras se descarga (sin
límite de tamaño, ZIP64; sin `Content-Length` ni `Range`). `/api/v1/zip/{address}/` comprime la carpeta entera.
Sin lo oculto para todos.

Token: **lectura** · permiso: `download`

| Parámetro | En | Descripción |
|---|---|---|
| `address` * | ruta | `home` o la dirección (`address`) de una carpeta compartida (`GET /api/v1/roots`) |
| `path` * | ruta | Ruta dentro de la carpeta, con barras; cada trozo codificado en la URL (vacío = la raíz) |

| Respuesta | Descripción |
|---|---|
| `200` | El ZIP |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `503` | El servidor está recibiendo o enviando demasiado a la vez y no le queda sitio para esto. `Retry-After` dice
cuántos segundos esperar.
 — `error`, `field`, `name` |

### Varios en un ZIP {#zipItems}

`POST /api/v1/zip`

Los elementos elegidos (pueden ser de carpetas de StorageWeb distintas) en un solo ZIP.

Token: **lectura** · permiso: `download`

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `items` * | lista de objetos | Lo que va en el ZIP |

??? example "Ejemplo de petición"

    ```json
    {
      "items": [
        {
          "address": "home",
          "path": "Proyectos"
        },
        {
          "address": "equipo",
          "path": "notas.txt"
        }
      ]
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | El ZIP |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | Alguno de los elementos no existe |
| `503` | El servidor está recibiendo o enviando demasiado a la vez y no le queda sitio para esto. `Retry-After` dice
cuántos segundos esperar.
 — `error`, `field`, `name` |

### Buscar por nombre, tipo, tamaño, fecha o contenido {#search}

`GET /api/v1/search`

Lo que cumple la consulta `q`, escrita como en la página *Buscar*: las palabras van en el nombre (todas, sin
distinguir mayúsculas ni tildes; con `-` delante, sin ella) y los filtros `ext:pdf,docx`, `tipo:imagen`,
`tamaño:>10MB`, `modificado:<7d`, `en:"Carpeta/subcarpeta"` y `contenido:"una frase"` (texto, Office,
OpenDocument y PDF con el extra `[search]`, si `finder.content` lo permite; solo en las carpetas
donde puedes descargar). En todas tus carpetas o
solo bajo una (`address` y `path`); nunca en la papelera. Se para al llegar a `finder.max_results`
resultados (200 de forma predeterminada), a `finder.max_seconds` segundos o a `finder.max_folders` carpetas:
entonces `truncated` es `true`.

Token: **lectura**

| Parámetro | En | Descripción |
|---|---|---|
| `q` * | consulta | La consulta |
| `match` | consulta | `any`: basta con que se cumpla un filtro |
| `search_content` | consulta | Las palabras |
| `address` | consulta | Solo en esta carpeta de StorageWeb |
| `path` | consulta | Y solo bajo esta ruta (con `address`) |

| Respuesta | Descripción |
|---|---|
| `200` | Lo encontrado — `query`, `truncated`, `items` |
| `400` | Falta `q` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "query": "informe",
      "truncated": false,
      "items": [
        {
          "name": "informe.pdf",
          "type": "file",
          "size": 48213,
          "modified_at": "2027-03-15T09:30:00+00:00",
          "address": "home",
          "path": "Proyectos/informe.pdf",
          "etag": "1805103000000-48213",
          "in_use": null
        }
      ]
    }
    ```

## Cambiar

Subir, escribir, crear carpetas, renombrar, mover, copiar y eliminar (token de lectura y escritura).

### Crear una carpeta o subir archivos en una carpeta {#createInFolder}

`POST /api/v1/files/{address}/{path}`

En la carpeta `{path}` (`/api/v1/files/{address}/` = la raíz), según lo que se mande:

- **JSON `{"folder": "Nombre"}`**: crea una subcarpeta. `201` con sus datos y `Location`; `409` si ya existe.
- **`multipart/form-data`** con uno o varios archivos en campos `files`: los sube. **Nunca sobrescribe**: si
  ya hay uno con ese nombre, se guarda como `nombre (1).ext`. `201` si se subió alguno (`saved`, con sus datos
  y su nombre final) y `400` si ninguno; lo que no se pudo va en `errors`, uno por archivo. Para escribir en una
  ruta exacta (y sustituir), `PUT /api/v1/content/…`; para archivos grandes, las subidas por partes.

Cada petición está limitada por `server.max_request_mb`; cada archivo, por `uploads.max_file_size_mb` y por la
cuota.

Token: **escritura** · permiso: mkdir (carpeta) · upload (archivos)

| Parámetro | En | Descripción |
|---|---|---|
| `address` * | ruta | `home` o la dirección (`address`) de una carpeta compartida (`GET /api/v1/roots`) |
| `path` * | ruta | Ruta dentro de la carpeta, con barras; cada trozo codificado en la URL (vacío = la raíz) |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `folder` * | string | El nombre de la carpeta nueva (se sanea: sin barras ni caracteres no válidos) |

??? example "Ejemplo de petición"

    ```json
    {
      "folder": "2027"
    }
    ```

Cuerpo (`multipart/form-data`):

| Campo | Tipo | Descripción |
|---|---|---|
| `files` * | lista de string | Los archivos, cada uno en un campo `files` |

| Respuesta | Descripción |
|---|---|
| `201` | La carpeta creada (`Entry`, con `Location`), o lo subido: `saved` (lista de `Entry`) y `errors` (lista de `{name, error}`) |
| `400` | Petición no válida (`error`) o, al subir, ningún archivo se guardó: `saved` vacía y `errors` con el motivo de cada uno |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | Ya hay algo con ese nombre, o falta la carpeta donde iría — `error`, `field`, `name` |
| `413` | La petición supera `server.max_request_mb` |
| `423` | Ahora no se puede cambiar: alguien lo tiene en uso desde la unidad de red (`in_use`; el texto dice quién y hasta cuándo) o está en cuarentena por Integridad (`integrity_blocked`) — `error`, `field`, `name` |
| `502` | El almacenamiento (disco, S3, SMB…) falló — `error`, `field`, `name` |
| `503` | El servidor está recibiendo o enviando demasiado a la vez y no le queda sitio para esto. `Retry-After` dice
cuántos segundos esperar.
 — `error`, `field`, `name` |
| `507` | No cabe en la cuota de la carpeta o en el almacenamiento — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "name": "2027",
      "type": "dir",
      "size": 0,
      "modified_at": "2027-03-15T09:30:00+00:00",
      "address": "home",
      "path": "Proyectos/2027"
    }
    ```

### Renombrar o mover {#updateItem}

`PATCH /api/v1/files/{address}/{path}`

Una de las dos cosas:

- **`{"name": "nuevo.pdf"}`**: cambia el nombre, en la misma carpeta.
- **`{"destination": {"address": "equipo", "path": "Archivo"}}`**: lo mueve a esa carpeta (de la misma carpeta de
  StorageWeb o de otra), con todo lo de dentro si es una carpeta. Nunca sobrescribe (`409` si ya hay algo con
  ese nombre en el destino). Cuenta la cuota del destino.

Devuelve sus datos en el sitio nuevo. Sus favoritos y enlaces para compartir lo siguen.

Token: **escritura** · permiso: rename · mover: rename (misma carpeta) o download + delete + upload

| Parámetro | En | Descripción |
|---|---|---|
| `address` * | ruta | `home` o la dirección (`address`) de una carpeta compartida (`GET /api/v1/roots`) |
| `path` * | ruta | Ruta dentro de la carpeta, con barras; cada trozo codificado en la URL (vacío = la raíz) |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `name` | string | El nombre nuevo (solo el nombre, sin carpeta) |
| `destination` | object |  |

??? example "Ejemplo de petición"

    ```json
    {
      "name": "informe-final.pdf"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | Hecho — `name`, `type`, `size`, `modified_at`, `address`, `path`, `etag`, `in_use` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | Ya hay algo con ese nombre, o falta la carpeta donde iría — `error`, `field`, `name` |
| `423` | Ahora no se puede cambiar: alguien lo tiene en uso desde la unidad de red (`in_use`; el texto dice quién y hasta cuándo) o está en cuarentena por Integridad (`integrity_blocked`) — `error`, `field`, `name` |
| `502` | El almacenamiento (disco, S3, SMB…) falló — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "name": "informe.pdf",
      "type": "file",
      "size": 48213,
      "modified_at": "2027-03-15T09:30:00+00:00",
      "address": "home",
      "path": "Proyectos/informe.pdf",
      "etag": "1805103000000-48213",
      "in_use": null
    }
    ```

### Eliminar {#deleteItem}

`DELETE /api/v1/files/{address}/{path}`

El archivo o la carpeta (con todo lo de dentro) va a la **papelera** de su carpeta de StorageWeb, si la tiene
(`"trashed": true`, se puede restaurar desde la web); si no, se elimina para siempre. Con `?forever=true`, para
siempre aunque haya papelera: solo si puedes ver la papelera de esa carpeta (permiso `view_trash`) o eres
administrador.

Token: **escritura** · permiso: `delete`

| Parámetro | En | Descripción |
|---|---|---|
| `address` * | ruta | `home` o la dirección (`address`) de una carpeta compartida (`GET /api/v1/roots`) |
| `path` * | ruta | Ruta dentro de la carpeta, con barras; cada trozo codificado en la URL (vacío = la raíz) |
| `forever` | consulta | Eliminar para siempre, sin pasar por la papelera |

| Respuesta | Descripción |
|---|---|
| `200` | Eliminado — `address`, `path`, `trashed` |
| `400` | Una carpeta de StorageWeb entera no se elimina |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `423` | Ahora no se puede cambiar: alguien lo tiene en uso desde la unidad de red (`in_use`; el texto dice quién y hasta cuándo) o está en cuarentena por Integridad (`integrity_blocked`) — `error`, `field`, `name` |
| `502` | El almacenamiento (disco, S3, SMB…) falló — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "address": "home",
      "path": "Docs/borrar.txt",
      "trashed": true
    }
    ```

### Escribir un archivo en una ruta {#writeFile}

`PUT /api/v1/content/{address}/{path}`

El cuerpo de la petición (los bytes tal cual) pasa a ser el archivo `{path}`: lo **crea** (`201`, con
`Location`) o lo **sustituye** si ya existe (`200`; sustituir pide además el permiso de eliminar). La carpeta
donde va tiene que existir (`409` si no). Para no pisar el cambio de otro:

- **`If-Match: "<etag>"`**: solo si el archivo sigue siendo esa versión (`412` si cambió).
- **`If-None-Match: *`**: solo si no existe todavía (`412` si ya existe).

El archivo aparece de una vez, nunca a medias. Se comprueban el tamaño máximo (`413`) y la cuota, antes y al
acabar (`507`). Para archivos de varios GB o conexiones que se cortan, mejor las subidas por partes.

Token: **escritura** · permiso: upload (y delete, si sustituye)

| Parámetro | En | Descripción |
|---|---|---|
| `address` * | ruta | `home` o la dirección (`address`) de una carpeta compartida (`GET /api/v1/roots`) |
| `path` * | ruta | Ruta dentro de la carpeta, con barras; cada trozo codificado en la URL (vacío = la raíz) |
| `If-Match` | cabecera | El `etag` que conoces: solo se escribe si sigue siendo ese |
| `If-None-Match` | cabecera | `*` = solo si no existe |

Cuerpo (`application/octet-stream`): datos binarios.

| Respuesta | Descripción |
|---|---|
| `200` | Sustituido (cabecera `ETag`) — `name`, `type`, `size`, `modified_at`, `address`, `path`, `etag`, `in_use` |
| `201` | Creado (cabeceras `ETag` y `Location`) — `name`, `type`, `size`, `modified_at`, `address`, `path`, `etag`, `in_use` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | Ya hay algo con ese nombre, o falta la carpeta donde iría — `error`, `field`, `name` |
| `412` | No se cumple `If-Match` o `If-None-Match` |
| `413` | Supera `uploads.max_file_size_mb` o `server.max_request_mb` |
| `423` | Ahora no se puede cambiar: alguien lo tiene en uso desde la unidad de red (`in_use`; el texto dice quién y hasta cuándo) o está en cuarentena por Integridad (`integrity_blocked`) — `error`, `field`, `name` |
| `502` | El almacenamiento (disco, S3, SMB…) falló — `error`, `field`, `name` |
| `507` | No cabe en la cuota de la carpeta o en el almacenamiento — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "name": "informe.pdf",
      "type": "file",
      "size": 48213,
      "modified_at": "2027-03-15T09:30:00+00:00",
      "address": "home",
      "path": "Proyectos/informe.pdf",
      "etag": "1805103000000-48213",
      "in_use": null
    }
    ```

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "name": "informe.pdf",
      "type": "file",
      "size": 48213,
      "modified_at": "2027-03-15T09:30:00+00:00",
      "address": "home",
      "path": "Proyectos/informe.pdf",
      "etag": "1805103000000-48213",
      "in_use": null
    }
    ```

### Liberar lo que está en uso {#releaseLock}

`DELETE /api/v1/locks/{address}/{path}`

Lo que un programa tiene abierto por la unidad de red (Word, Excel…) está **en uso** y nadie más lo cambia
(`in_use` en sus datos). Aquí se libera sin esperar a que caduque: lo tuyo; un administrador, con un token de
administración, lo de cualquiera. Quien lo tenía abierto puede no poder guardar lo que estaba haciendo. Queda en
la auditoría.

Token: **escritura**

| Parámetro | En | Descripción |
|---|---|---|
| `address` * | ruta | `home` o la dirección (`address`) de una carpeta compartida (`GET /api/v1/roots`) |
| `path` * | ruta | Ruta dentro de la carpeta, con barras; cada trozo codificado en la URL (vacío = la raíz) |

| Respuesta | Descripción |
|---|---|
| `200` | Liberado — `address`, `path`, `released` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Lo tiene otra persona (`no_permission`), o el token solo lee — `error`, `field`, `name` |
| `404` | No existe, no la ves o no está en uso — `error`, `field`, `name` |
| `502` | El almacenamiento (disco, S3, SMB…) falló — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "address": "equipo",
      "path": "Proyectos/informe.docx",
      "released": 1
    }
    ```

### Mover o copiar varios {#transfer}

`POST /api/v1/transfers`

Varios elementos (pueden ser de carpetas de StorageWeb distintas) a una carpeta. **Nunca sobrescribe**: lo que
ya existe en el destino se queda como está y va en `errors`, igual que lo que no se pudo por otro motivo; lo
demás se hace. Cuenta la cuota del destino. Las carpetas se mueven o copian enteras.

Token: **escritura** · permiso: copiar: download + upload · mover: rename (misma carpeta) o download + delete + upload

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `action` * | string (move, copy) | `move` (mover) o `copy` (copiar) |
| `items` * | lista de objetos | Lo que se mueve o copia: `[{"address": "home", "path": "a.txt"}, …]` |
| `destination` * | object |  |

??? example "Ejemplo de petición"

    ```json
    {
      "action": "copy",
      "items": [
        {
          "address": "equipo",
          "path": "notas.txt"
        }
      ],
      "destination": {
        "address": "home",
        "path": "Proyectos"
      }
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | Lo hecho (`done`, con sus datos en el destino) y lo que no (`errors`, con `address`, `path` y `error`), si se hizo alguno o no hubo errores — `transferred`, `errors` |
| `400` | El cuerpo no vale, o no se pudo ninguno (`errors` dice por qué) |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "transferred": [
        {
          "name": "informe.pdf",
          "type": "file",
          "size": 48213,
          "modified_at": "2027-03-15T09:30:00+00:00",
          "address": "home",
          "path": "Proyectos/informe.pdf",
          "etag": "1805103000000-48213",
          "in_use": null
        }
      ],
      "errors": [
        {
          "address": "equipo",
          "path": "no-esta.txt",
          "error": "«no-esta.txt» ya no existe."
        }
      ]
    }
    ```

## Subidas por partes

Archivos grandes en trozos, que se pueden reanudar si se corta la conexión.

### Empezar una subida por partes {#uploadStart}

`POST /api/v1/uploads`

Para archivos grandes o conexiones inestables: se declara el archivo, se envía en trozos (`PUT`) y se
termina (`complete`). Si se corta, `GET` dice cuánto llegó y se sigue desde ahí. Aquí se comprueban el
permiso, el nombre, el tamaño máximo, la cuota (contando lo que ya tienes a medias en esa carpeta) y el
espacio libre. Como mucho 20 subidas a medias por persona; las que llevan `uploads.keep_unused_hours` sin
moverse (24 de forma predeterminada) se borran solas. Al terminar, nunca sobrescribe (` (1)`, ` (2)`…).

Token: **escritura** · permiso: `upload`

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `address` * | string | `home` o la dirección (`address`) de una carpeta compartida |
| `path` | string | Subcarpeta relativa dentro de `address` (vacío = raíz) |
| `name` * | string | Nombre del archivo |
| `size` * | integer | Tamaño total en bytes |
| `subpath` | string | Subcarpetas a crear si faltan (al subir una carpeta entera: `Viaje/Fotos`) |

??? example "Ejemplo de petición"

    ```json
    {
      "address": "home",
      "path": "",
      "name": "grande.iso",
      "size": 10485760
    }
    ```

| Respuesta | Descripción |
|---|---|
| `201` | Subida creada — `upload_id`, `name`, `size`, `received`, `chunk_size` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `413` | El archivo supera `uploads.max_file_size_mb` — `error`, `field`, `name` |
| `423` | Ahora no se puede cambiar: alguien lo tiene en uso desde la unidad de red (`in_use`; el texto dice quién y hasta cuándo) o está en cuarentena por Integridad (`integrity_blocked`) — `error`, `field`, `name` |
| `429` | Ya tienes 20 subidas a medias; termina o cancela alguna — `error`, `field`, `name` |
| `507` | No cabe en la cuota de la carpeta o en el almacenamiento — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "upload_id": "fa0f052b564df2855ae4c18e13d3fa8d",
      "name": "grande.iso",
      "size": 10485760,
      "received": 0,
      "chunk_size": 4194304
    }
    ```

### Estado de una subida {#uploadStatus}

`GET /api/v1/uploads/{upload_id}`

Para reanudar una subida interrumpida desde `received`.

Token: **escritura** · permiso: `upload`

| Parámetro | En | Descripción |
|---|---|---|
| `upload_id` * | ruta | Identificador devuelto al empezar la subida |

| Respuesta | Descripción |
|---|---|
| `200` | Estado actual — `upload_id`, `name`, `size`, `received`, `chunk_size` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "upload_id": "fa0f052b564df2855ae4c18e13d3fa8d",
      "name": "grande.iso",
      "size": 10485760,
      "received": 0,
      "chunk_size": 4194304
    }
    ```

### Enviar una parte {#uploadChunk}

`PUT /api/v1/uploads/{upload_id}`

Añade el cuerpo de la petición (binario) al final de lo recibido. `offset` debe ser igual a los bytes ya
recibidos; si no, responde 409 con el valor correcto (`received`) para seguir desde ahí. Cada parte, como
mucho `chunk_size` (lo dice el servidor al empezar; lo limita `server.max_request_mb`).

Token: **escritura** · permiso: `upload`

| Parámetro | En | Descripción |
|---|---|---|
| `upload_id` * | ruta | Identificador devuelto al empezar la subida |
| `offset` * | consulta | Posición en bytes donde empieza esta parte |

Cuerpo (`application/octet-stream`): datos binarios.

| Respuesta | Descripción |
|---|---|
| `200` | Parte guardada — `received` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | El offset no coincide con lo recibido — `error`, `received` |
| `413` | La parte supera `server.max_request_mb` — `error`, `field`, `name` |
| `503` | El servidor está recibiendo o enviando demasiado a la vez y no le queda sitio para esto. `Retry-After` dice
cuántos segundos esperar.
 — `error`, `field`, `name` |
| `507` | No cabe en la cuota de la carpeta o en el almacenamiento — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "received": 4194304
    }
    ```

### Cancelar una subida {#uploadCancel}

`DELETE /api/v1/uploads/{upload_id}`

Borra lo recibido.

Token: **escritura** · permiso: `upload`

| Parámetro | En | Descripción |
|---|---|---|
| `upload_id` * | ruta | Identificador devuelto al empezar la subida |

| Respuesta | Descripción |
|---|---|
| `204` | Subida cancelada |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

### Terminar una subida {#uploadComplete}

`POST /api/v1/uploads/{upload_id}/complete`

Con todos los bytes recibidos, el archivo pasa a su sitio de una vez (nadie lo ve a medias). Se vuelve a
comprobar la cuota (mientras subía, otras subidas pudieron llenarla: entonces 507 y la subida se descarta).
Nunca sobrescribe: si el nombre existe, añade ` (1)`, ` (2)`…

Token: **escritura** · permiso: `upload`

| Parámetro | En | Descripción |
|---|---|---|
| `upload_id` * | ruta | Identificador devuelto al empezar la subida |

| Respuesta | Descripción |
|---|---|
| `200` | Archivo guardado — `name`, `size` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | Faltan bytes por recibir — `error`, `received` |
| `423` | Ahora no se puede cambiar: alguien lo tiene en uso desde la unidad de red (`in_use`; el texto dice quién y hasta cuándo) o está en cuarentena por Integridad (`integrity_blocked`) — `error`, `field`, `name` |
| `507` | No cabe en la cuota de la carpeta o en el almacenamiento — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "name": "grande.iso",
      "size": 10485760
    }
    ```

## Papelera

Lo borrado: verlo, descargarlo, restaurarlo o eliminarlo para siempre (permiso `view_trash`).

### Lo que hay en mi papelera {#trashList}

`GET /api/v1/trash`

Lo borrado que puedes ver: lo de tu carpeta personal y lo que borraste tú en las compartidas (un administrador,
todo). `folders` dice de qué carpetas de StorageWeb hay algo (con `root_key` para filtrar); `items`, una página
(`has_more` = hay más: pide la siguiente con `offset`).

Token: **lectura** · permiso: `view_trash`

| Parámetro | En | Descripción |
|---|---|---|
| `root_key` | consulta | Solo lo de esa carpeta (el `root_key` de `folders`) |
| `q` | consulta | Buscar por nombre (sin distinguir mayúsculas ni acentos) |
| `sort` | consulta | Orden: nombre (predeterminado), fecha de borrado, tamaño, tipo, dónde estaba o quién lo borró; las carpetas, primero |
| `order` | consulta | `desc` = al revés |
| `limit` | consulta | Cuántos como mucho (predeterminado: 100) |
| `offset` | consulta | Desde cuál |

| Respuesta | Descripción |
|---|---|
| `200` | Las carpetas con algo borrado y una página de elementos — `folders`, `offset`, `has_more`, `items` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "folders": [
        {
          "root_key": "home:1",
          "label": "Mi carpeta",
          "count": 1,
          "size": 2048
        }
      ],
      "offset": 0,
      "has_more": false,
      "items": [
        {
          "uid": "6f0cfff5d54847ceba850e54d9f61c56",
          "name": "nomina.txt",
          "type": "file",
          "size": 2048,
          "size_complete": true,
          "address": "home",
          "path": "Docs/nomina.txt",
          "root_label": "Mi carpeta",
          "owner": "ana",
          "deleted_at": "2027-03-15T09:30:00+00:00",
          "deleted_by": "ana",
          "expires_at": "2027-04-14T09:30:00+00:00"
        }
      ]
    }
    ```

### Un elemento de la papelera {#trashGet}

`GET /api/v1/trash/{uid}`

Sus datos y, si es una carpeta, lo que tiene dentro (`entries`; `path` para entrar en una subcarpeta).

Token: **lectura** · permiso: `view_trash`

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del elemento borrado |
| `path` | consulta | Una subcarpeta de la carpeta borrada (vacío = ella) |

| Respuesta | Descripción |
|---|---|
| `200` | El elemento (`TrashItem`) y, en las carpetas, `subpath` y `entries` (`name`, `type`, `size`, `path`) — `uid`, `name`, `type`, `size`, `size_complete`, `address`, `path`, `root_label`, `owner`, `deleted_at`, `deleted_by`, `expires_at`, `subpath`, `entries` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "uid": "6f0cfff5d54847ceba850e54d9f61c56",
      "name": "Vieja",
      "type": "dir",
      "size": 2048,
      "size_complete": true,
      "address": "home",
      "path": "Docs/Vieja",
      "root_label": "Mi carpeta",
      "owner": "ana",
      "deleted_at": "2027-03-15T09:30:00+00:00",
      "deleted_by": "ana",
      "expires_at": "2027-04-14T09:30:00+00:00",
      "subpath": "",
      "entries": [
        {
          "name": "a.txt",
          "type": "file",
          "size": 2048,
          "path": "a.txt"
        }
      ]
    }
    ```

### Eliminar de la papelera para siempre {#trashPurge}

`DELETE /api/v1/trash/{uid}`

El elemento entero o, con `path`, solo algo de dentro de una carpeta borrada. No se puede deshacer.

Token: **escritura** · permiso: `view_trash`

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del elemento borrado |
| `path` | consulta | Algo de dentro de la carpeta borrada |

| Respuesta | Descripción |
|---|---|
| `204` | Eliminado para siempre |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `502` | El almacenamiento (disco, S3, SMB…) falló — `error`, `field`, `name` |

### Descargar algo de la papelera sin restaurarlo {#trashDownload}

`GET /api/v1/trash/{uid}/content`

Un archivo tal cual; una carpeta, en ZIP. Con `path`, algo de dentro de una carpeta borrada.

Token: **lectura** · permiso: view_trash + download

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del elemento borrado |
| `path` | consulta | Algo de dentro de la carpeta borrada |

| Respuesta | Descripción |
|---|---|
| `200` | El archivo, o un ZIP |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `503` | El servidor está recibiendo o enviando demasiado a la vez y no le queda sitio para esto. `Retry-After` dice
cuántos segundos esperar.
 — `error`, `field`, `name` |

### Restaurar {#trashRestore}

`POST /api/v1/trash/{uid}/restore`

A su sitio o a otra carpeta:

- **`{}`**: a donde estaba. Si ya hay algo con ese nombre, `409` con `name`: repite con **`on_conflict`**: `keep`
  (se restaura con otro nombre, «x (restaurado).txt») o `replace` (lo que hay ahora va a la papelera; si esa carpeta ya no la tiene, se elimina para siempre).
- **`{"destination": {"address": …, "path": …}}`**: a esa carpeta (necesitas `upload` en ella). Nunca reemplaza.

Con `path`, solo algo de dentro de una carpeta borrada (el resto se queda en la papelera).

Token: **escritura** · permiso: view_trash + upload

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del elemento borrado |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `on_conflict` | string (keep, replace) | Qué hacer si ya hay algo con ese nombre |
| `destination` | object |  |
| `path` | string | Algo de dentro de la carpeta borrada |

??? example "Ejemplo de petición"

    ```json
    {
      "on_conflict": "keep"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | Dónde quedó — `address`, `path`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | Ya hay algo con ese nombre (`error` y `name`): repite con `on_conflict` — `error`, `field`, `name` |
| `423` | Ahora no se puede cambiar: alguien lo tiene en uso desde la unidad de red (`in_use`; el texto dice quién y hasta cuándo) o está en cuarentena por Integridad (`integrity_blocked`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "address": "home",
      "path": "Docs/nomina (restaurado).txt",
      "name": "nomina (restaurado).txt"
    }
    ```

### Vaciar la papelera {#trashEmpty}

`POST /api/v1/trash/empty`

Elimina para siempre lo que ves en la papelera (o solo lo de una carpeta, `root_key`). Puede ser mucho: es un
**trabajo en segundo plano**, `202` con él; se sigue en `GET /api/v1/jobs/{job_id}`.

Token: **escritura** · permiso: `view_trash`

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `root_key` | string | Solo lo de esa carpeta (el `root_key` de `GET /api/v1/trash`) |

??? example "Ejemplo de petición"

    ```json
    {
      "root_key": "home:1"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `202` | El trabajo, empezado — `id`, `action`, `state`, `waiting`, `total`, `done`, `percent`, `current_item`, `failed`, `errors`, `reason`, `trashed`, `skipped`, `source_label`, `destination_label`, `cancellable`, `summary`, `tasks`, `plan`, `result`, `started_at`, `finished_at`, `duration_seconds` |
| `400` | No hay nada que vaciar |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `429` | Ya tienes demasiados trabajos en marcha |
| `503` | Ya hay demasiados esperando su turno: vuelve a intentarlo en un momento |

??? example "Ejemplo de respuesta (`202`)"

    ```json
    {
      "id": "bbe21247e74046deb4cd51788ab5cece",
      "action": "empty",
      "state": "done",
      "waiting": false,
      "total": 1,
      "done": 1,
      "percent": 100,
      "current_item": "",
      "failed": 0,
      "errors": [],
      "reason": "",
      "trashed": 0,
      "skipped": 0,
      "source_label": "Papelera",
      "destination_label": "",
      "cancellable": true,
      "summary": "",
      "tasks": [],
      "plan": [],
      "result": null,
      "started_at": "2027-03-15T09:30:00+00:00",
      "finished_at": "2027-03-15T09:30:00+00:00",
      "duration_seconds": 0
    }
    ```

## Enlaces

Enlaces para compartir un archivo o una carpeta con quien no tiene cuenta.

### Mis enlaces para compartir {#linksList}

`GET /api/v1/links`

Los que has creado, con su estado. Los de todos, un administrador en `GET /api/v1/admin/links`.

Token: **lectura**

| Parámetro | En | Descripción |
|---|---|---|
| `state` | consulta | Solo los de ese estado |

| Respuesta | Descripción |
|---|---|
| `200` | Los enlaces — `links` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "links": [
        {
          "uid": "35a92b11-3ece-4794-ba4c-3a6dc77be83c",
          "address": "home",
          "path": "Proyectos/informe.pdf",
          "type": "file",
          "mode": "download",
          "state": "ok",
          "created_at": "2027-03-15T09:30:00+00:00",
          "expires_at": "2027-03-22T09:30:00+00:00",
          "max_downloads": 10,
          "downloads": 2,
          "uploads": 0,
          "has_password": true,
          "note": "Para el cliente",
          "last_used_at": "2027-03-15T10:05:12+00:00",
          "owner": "ana"
        }
      ]
    }
    ```

### Crear un enlace para compartir {#linksCreate}

`POST /api/v1/links`

Un enlace para compartir un archivo o una carpeta: para **descargar** (`mode: download`) o, en una carpeta, un
**buzón** donde otros suben sin ver lo que hay (`mode: upload`). La dirección, con su secreto, va en `url`
(también se ve luego con `GET /api/v1/links/{uid}`). Los límites (días, contraseña obligatoria…) son los de
*Acceso → Enlaces para compartir* (`links.*`).

Token: **escritura** · permiso: share_links + download (descarga) · share_links + upload (buzón)

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `address` * | string | La carpeta de StorageWeb |
| `path` * | string | El archivo o la carpeta dentro de ella |
| `mode` | string (download, upload) | Predeterminado: `download` |
| `days` | integer | Días hasta que caduca (dentro de lo que permite `links.max_days`) |
| `password` | string | Contraseña para abrirlo (vacío = sin contraseña) |
| `max_downloads` | integer | Descargas como mucho |
| `note` | string | Una nota para ti |

??? example "Ejemplo de petición"

    ```json
    {
      "address": "home",
      "path": "Proyectos/informe.pdf",
      "days": 7,
      "max_downloads": 10,
      "note": "Para el cliente"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `201` | El enlace (`Link`) con su `url` — `uid`, `address`, `path`, `type`, `mode`, `state`, `created_at`, `expires_at`, `max_downloads`, `downloads`, `uploads`, `has_password`, `note`, `last_used_at`, `owner`, `url` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Sin permiso: el rol, una carpeta de solo lectura o un token de lectura (`read_only`, `token_read_only`, `no_permission`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "uid": "35a92b11-3ece-4794-ba4c-3a6dc77be83c",
      "address": "home",
      "path": "Proyectos/informe.pdf",
      "type": "file",
      "mode": "download",
      "state": "ok",
      "created_at": "2027-03-15T09:30:00+00:00",
      "expires_at": "2027-03-22T09:30:00+00:00",
      "max_downloads": 10,
      "downloads": 0,
      "uploads": 0,
      "has_password": false,
      "note": "Para el cliente",
      "last_used_at": null,
      "owner": "ana",
      "url": "https://archivos.example.com/s/sLZKr11xO25xM8hueaBt5U94DHe6tuyb"
    }
    ```

### Un enlace {#linksGet}

`GET /api/v1/links/{uid}`

Uno tuyo, con su dirección (`url`) si no está revocado. El de otra persona es `404` (un administrador lo ve en `/api/v1/admin/links/{uid}`).

Token: **lectura**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del enlace |

| Respuesta | Descripción |
|---|---|
| `200` | El enlace — `uid`, `address`, `path`, `type`, `mode`, `state`, `created_at`, `expires_at`, `max_downloads`, `downloads`, `uploads`, `has_password`, `note`, `last_used_at`, `owner`, `url` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "uid": "35a92b11-3ece-4794-ba4c-3a6dc77be83c",
      "address": "home",
      "path": "Proyectos/informe.pdf",
      "type": "file",
      "mode": "download",
      "state": "ok",
      "created_at": "2027-03-15T09:30:00+00:00",
      "expires_at": "2027-03-22T09:30:00+00:00",
      "max_downloads": 10,
      "downloads": 2,
      "uploads": 0,
      "has_password": true,
      "note": "Para el cliente",
      "last_used_at": "2027-03-15T10:05:12+00:00",
      "owner": "ana",
      "url": "https://archivos.example.com/s/sLZKr11xO25xM8hueaBt5U94DHe6tuyb"
    }
    ```

### Revocar un enlace {#linksRevoke}

`DELETE /api/v1/links/{uid}`

El enlace deja de funcionar al momento; él y su historial se quedan (estado `revoked`).

Token: **escritura**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del enlace |

| Respuesta | Descripción |
|---|---|
| `204` | Revocado |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | Ya estaba revocado |

### Lo que ha pasado con un enlace {#linksActivity}

`GET /api/v1/links/{uid}/activity`

Cada vez que alguien lo abrió, falló la contraseña, descargó o subió algo, o se rechazó, con la IP y el navegador.

Token: **lectura**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del enlace |

| Respuesta | Descripción |
|---|---|
| `200` | Resumen y sucesos — `summary`, `events` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "summary": {
        "visits": 3,
        "downloads": 2,
        "uploads": 0,
        "refused": 1,
        "last_at": "2027-03-15T10:05:12+00:00"
      },
      "events": [
        {
          "at": "2027-03-15T10:05:12+00:00",
          "event": "download",
          "path": "Proyectos/informe.pdf",
          "ip": "203.0.113.7",
          "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
          "detail": null
        }
      ]
    }
    ```

## Tareas

Lo que tarda (vaciar la papelera, mantenimiento) va en segundo plano: aquí se sigue y se cancela.

### Mis trabajos en segundo plano {#jobsList}

`GET /api/v1/jobs`

Las que están en marcha y las que acabaron hace poco (vaciar la papelera, tareas de mantenimiento…). Viven en la memoria del servidor: un reinicio las borra.

Token: **lectura**

| Respuesta | Descripción |
|---|---|
| `200` | Los trabajos — `jobs` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "jobs": [
        {
          "id": "bbe21247e74046deb4cd51788ab5cece",
          "action": "copy",
          "state": "running",
          "waiting": false,
          "total": 40,
          "done": 12,
          "percent": 30,
          "current_item": "Fotos/IMG_0012.jpg",
          "failed": 0,
          "errors": [],
          "reason": "",
          "trashed": 0,
          "skipped": 0,
          "source_label": "Mi carpeta",
          "destination_label": "Equipo",
          "cancellable": true,
          "summary": "",
          "tasks": [],
          "plan": [],
          "result": null,
          "started_at": "2027-03-15T09:30:00+00:00",
          "finished_at": null,
          "duration_seconds": 8
        }
      ]
    }
    ```

### Cómo va un trabajo {#jobsGet}

`GET /api/v1/jobs/{job_id}`

Pregunta cada pocos segundos hasta que `state` deje de ser `running`; entonces `result` dice lo que hizo.

Token: **lectura**

| Parámetro | En | Descripción |
|---|---|---|
| `job_id` * | ruta | El `id` del trabajo |

| Respuesta | Descripción |
|---|---|
| `200` | El trabajo — `id`, `action`, `state`, `waiting`, `total`, `done`, `percent`, `current_item`, `failed`, `errors`, `reason`, `trashed`, `skipped`, `source_label`, `destination_label`, `cancellable`, `summary`, `tasks`, `plan`, `result`, `started_at`, `finished_at`, `duration_seconds` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "id": "bbe21247e74046deb4cd51788ab5cece",
      "action": "copy",
      "state": "running",
      "waiting": false,
      "total": 40,
      "done": 12,
      "percent": 30,
      "current_item": "Fotos/IMG_0012.jpg",
      "failed": 0,
      "errors": [],
      "reason": "",
      "trashed": 0,
      "skipped": 0,
      "source_label": "Mi carpeta",
      "destination_label": "Equipo",
      "cancellable": true,
      "summary": "",
      "tasks": [],
      "plan": [],
      "result": null,
      "started_at": "2027-03-15T09:30:00+00:00",
      "finished_at": null,
      "duration_seconds": 8
    }
    ```

### Cancelar un trabajo {#jobsCancel}

`POST /api/v1/jobs/{job_id}/cancel`

Para antes del siguiente elemento (lo ya hecho, hecho está).

Token: **escritura**

| Parámetro | En | Descripción |
|---|---|---|
| `job_id` * | ruta | El `id` del trabajo |

| Respuesta | Descripción |
|---|---|
| `200` | El trabajo (acabará como `cancelled`) — `id`, `action`, `state`, `waiting`, `total`, `done`, `percent`, `current_item`, `failed`, `errors`, `reason`, `trashed`, `skipped`, `source_label`, `destination_label`, `cancellable`, `summary`, `tasks`, `plan`, `result`, `started_at`, `finished_at`, `duration_seconds` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "id": "bbe21247e74046deb4cd51788ab5cece",
      "action": "copy",
      "state": "cancelled",
      "waiting": false,
      "total": 40,
      "done": 12,
      "percent": 30,
      "current_item": "",
      "failed": 0,
      "errors": [],
      "reason": "",
      "trashed": 0,
      "skipped": 0,
      "source_label": "Mi carpeta",
      "destination_label": "Equipo",
      "cancellable": true,
      "summary": "",
      "tasks": [],
      "plan": [],
      "result": null,
      "started_at": "2027-03-15T09:30:00+00:00",
      "finished_at": "2027-03-15T09:30:00+00:00",
      "duration_seconds": 8
    }
    ```

## Personas

Administración: cuentas y grupos (token de administración).

### Las cuentas {#adminUsersList}

`GET /api/v1/admin/users`

Todas las cuentas, por nombre, con filtros como la lista de *Personas → Usuarios*.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `q` | consulta | Buscar en el nombre de usuario, el nombre o el correo |
| `enabled` | consulta | Solo las activas (1) o las desactivadas (0) |
| `source` | consulta | Solo las de ese origen (`local`, `pam`, `entra`…) |
| `role` | consulta | Solo las de ese rol |
| `group_uid` | consulta | Solo las de ese grupo (su `uid`) |
| `limit` | consulta | Cuántas como mucho (predeterminado: 100) |
| `offset` | consulta | Desde cuál |

| Respuesta | Descripción |
|---|---|
| `200` | `total`, `offset` y `users` — `total`, `offset`, `users` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "total": 1,
      "offset": 0,
      "users": [
        {
          "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
          "username": "ana",
          "display_name": "Ana García",
          "email": "ana@example.com",
          "source": "local",
          "role": "user",
          "enabled": true,
          "disabled_reason": null,
          "blocked_until": null,
          "blocked_note": null,
          "groups": [
            "237d8652-b0a6-4b51-82ec-04a45ae673c0"
          ],
          "home_quota_mb": null,
          "home_path": null,
          "created_at": "2027-03-15T09:30:00+00:00",
          "last_login_at": "2027-03-15T10:05:12+00:00",
          "has_mfa": true
        }
      ]
    }
    ```

### Crear una cuenta {#adminUsersCreate}

`POST /api/v1/admin/users`

Como *Nuevo usuario*: las reglas de contraseña (*Seguridad → Contraseñas*) se aplican a las cuentas locales. `201` con la cuenta y `Location`.

Token: **administración**

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `username` * | string | Letras, cifras y `. _ @ + -` |
| `password` | string | Solo en las cuentas que guardan contraseña (locales) |
| `source` | string | De dónde es (de forma predeterminada, el primer método de entrada: `local`) |
| `role` | string | Su rol (predeterminado: `permissions.default_role`) |
| `display_name` | string | Nombre visible |
| `email` | string | Dirección de correo |
| `groups` | lista de string | Sus grupos a mano, por su uid o su nombre (los que no existan se crean como grupos locales con ese nombre) |
| `home_path` | string | Carpeta personal propia (dentro de las carpetas permitidas) |
| `enabled` | boolean | Predeterminado: `true` |

??? example "Ejemplo de petición"

    ```json
    {
      "username": "ana",
      "password": "Una-clave-larga-9",
      "role": "user",
      "display_name": "Ana García",
      "email": "ana@example.com",
      "groups": [
        "Obra"
      ]
    }
    ```

| Respuesta | Descripción |
|---|---|
| `201` | La cuenta — `uid`, `username`, `display_name`, `email`, `source`, `role`, `enabled`, `disabled_reason`, `blocked_until`, `blocked_note`, `groups`, `home_quota_mb`, `home_path`, `created_at`, `last_login_at`, `has_mfa`, `memberships` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
      "username": "ana",
      "display_name": "Ana García",
      "email": "ana@example.com",
      "source": "local",
      "role": "user",
      "enabled": true,
      "disabled_reason": null,
      "blocked_until": null,
      "blocked_note": null,
      "groups": [
        "237d8652-b0a6-4b51-82ec-04a45ae673c0"
      ],
      "home_quota_mb": null,
      "home_path": null,
      "created_at": "2027-03-15T09:30:00+00:00",
      "last_login_at": "2027-03-15T10:05:12+00:00",
      "has_mfa": true
    }
    ```

### Una cuenta {#adminUsersGet}

`GET /api/v1/admin/users/{uid}`

Sus datos y sus grupos (`memberships`, cada uno con `origin`: `manual` o `sync`, del proveedor).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la cuenta |

| Respuesta | Descripción |
|---|---|
| `200` | La cuenta — `uid`, `username`, `display_name`, `email`, `source`, `role`, `enabled`, `disabled_reason`, `blocked_until`, `blocked_note`, `groups`, `home_quota_mb`, `home_path`, `created_at`, `last_login_at`, `has_mfa`, `memberships` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
      "username": "ana",
      "display_name": "Ana García",
      "email": "ana@example.com",
      "source": "local",
      "role": "user",
      "enabled": true,
      "disabled_reason": null,
      "blocked_until": null,
      "blocked_note": null,
      "groups": [
        "237d8652-b0a6-4b51-82ec-04a45ae673c0"
      ],
      "home_quota_mb": null,
      "home_path": null,
      "created_at": "2027-03-15T09:30:00+00:00",
      "last_login_at": "2027-03-15T10:05:12+00:00",
      "has_mfa": true,
      "memberships": [
        {
          "uid": "237d8652-b0a6-4b51-82ec-04a45ae673c0",
          "label": "Obra",
          "origin": "manual"
        }
      ]
    }
    ```

### Cambiar una cuenta {#adminUsersUpdate}

`PATCH /api/v1/admin/users/{uid}`

Cambia lo que se mande; lo demás se queda. `enabled: false` cierra sus sesiones. `groups` sustituye sus grupos
a mano (los que vienen del proveedor no se tocan). Las mismas reglas que la web: nadie se quita a sí mismo la
administración ni se desactiva, y siempre queda un administrador activo (`400`). El nombre y el correo de las
cuentas que los toman del proveedor (Entra ID) no cambian.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la cuenta |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `display_name` | string | Nombre visible |
| `email` | string | Dirección de correo |
| `role` | string | La clave de su rol |
| `enabled` | boolean | `false` = desactivarla: no puede entrar |
| `home_path` | string o null | Carpeta personal propia (dentro de las carpetas permitidas); `null` = la que le toca |
| `home_quota_mb` | integer o null | Su cuota en MB; 0 = sin cuota; `null` = la de sus grupos o la predeterminada |
| `groups` | lista de string | Por su uid o su nombre |

??? example "Ejemplo de petición"

    ```json
    {
      "display_name": "Ana G.",
      "home_quota_mb": 2048
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | La cuenta, cambiada — `uid`, `username`, `display_name`, `email`, `source`, `role`, `enabled`, `disabled_reason`, `blocked_until`, `blocked_note`, `groups`, `home_quota_mb`, `home_path`, `created_at`, `last_login_at`, `has_mfa`, `memberships` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
      "username": "ana",
      "display_name": "Ana García",
      "email": "ana@example.com",
      "source": "local",
      "role": "user",
      "enabled": true,
      "disabled_reason": null,
      "blocked_until": null,
      "blocked_note": null,
      "groups": [
        "237d8652-b0a6-4b51-82ec-04a45ae673c0"
      ],
      "home_quota_mb": null,
      "home_path": null,
      "created_at": "2027-03-15T09:30:00+00:00",
      "last_login_at": "2027-03-15T10:05:12+00:00",
      "has_mfa": true
    }
    ```

### Eliminar una cuenta {#adminUsersDelete}

`DELETE /api/v1/admin/users/{uid}`

La cuenta, sus sesiones y sus tokens. Sus archivos se quedan. No la propia ni el último administrador (`400`). Para cortar el paso a alguien de Entra ID, mejor desactivarla: si no, la vuelve a crear al entrar.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la cuenta |

| Respuesta | Descripción |
|---|---|
| `204` | Eliminada |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

### Bloquear una cuenta un tiempo {#adminUsersBlock}

`PUT /api/v1/admin/users/{uid}/blocked`

Desactivada con su motivo y su hora de vuelta (`minutes`; 0 o sin él = hasta desbloquearla): no entra por ningún sitio, se cierran sus sesiones y sus tokens contestan `401` `account_disabled` mientras dure. Llegada su hora, se activa sola. Ya bloqueada, cambia su hora y su motivo. No a la propia ni al último administrador (`400`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la cuenta |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `minutes` | integer | Cuánto (0 o sin él = hasta desbloquearla) |
| `note` | string | Lo que lee al intentar entrar |

??? example "Ejemplo de petición"

    ```json
    {
      "minutes": 60,
      "note": "Revisión de la cuenta"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | La cuenta — `uid`, `username`, `display_name`, `email`, `source`, `role`, `enabled`, `disabled_reason`, `blocked_until`, `blocked_note`, `groups`, `home_quota_mb`, `home_path`, `created_at`, `last_login_at`, `has_mfa`, `memberships` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
      "username": "ana",
      "display_name": "Ana García",
      "email": "ana@example.com",
      "source": "local",
      "role": "user",
      "enabled": false,
      "disabled_reason": "blocked",
      "blocked_until": "2027-03-15T10:30:00+00:00",
      "blocked_note": "Revisión de la cuenta",
      "groups": [
        "237d8652-b0a6-4b51-82ec-04a45ae673c0"
      ],
      "home_quota_mb": null,
      "home_path": null,
      "created_at": "2027-03-15T09:30:00+00:00",
      "last_login_at": "2027-03-15T10:05:12+00:00",
      "has_mfa": true
    }
    ```

### Desbloquear una cuenta {#adminUsersUnblock}

`DELETE /api/v1/admin/users/{uid}/blocked`

Solo una bloqueada (una desactivada por otra cosa se activa con `PATCH`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la cuenta |

| Respuesta | Descripción |
|---|---|
| `204` | Desbloqueada (o no lo estaba) |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

### Poner una contraseña nueva {#adminUsersPassword}

`PUT /api/v1/admin/users/{uid}/password`

Solo a otra cuenta local (la propia, en *Mi perfil*, con la actual). Cumple las reglas de contraseña y cierra sus sesiones; sus tokens siguen valiendo.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la cuenta |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `password` * | string | La contraseña nueva, que cumpla las reglas del servidor |

??? example "Ejemplo de petición"

    ```json
    {
      "password": "Otra-clave-larga-7"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | `sessions_closed`: cuántas sesiones se cerraron — `sessions_closed` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "sessions_closed": 2
    }
    ```

### Quitar la verificación en dos pasos {#adminUsersMfaReset}

`DELETE /api/v1/admin/users/{uid}/mfa`

La aplicación, las passkeys y los códigos de recuperación de otra cuenta (perdió el móvil). No existe lo contrario: nadie activa la de otro.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la cuenta |

| Respuesta | Descripción |
|---|---|
| `200` | `removed`: si tenía algo — `removed` |
| `400` | La propia se quita en Mi perfil |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "removed": true
    }
    ```

### Los grupos {#adminGroupsList}

`GET /api/v1/admin/groups`

El de serie (`admins`) primero y luego por nombre, con cuántos miembros tiene cada uno.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `q` | consulta | Buscar en el nombre |
| `source` | consulta | Solo los de ese origen (`local`, `entra`…) |
| `enabled` | consulta | Solo los activos (1) o los desactivados (0) |
| `limit` | consulta | Cuántos como mucho (de forma predeterminada, 100) |
| `offset` | consulta | Desde cuál (0 = el primero) |

| Respuesta | Descripción |
|---|---|
| `200` | `total`, `offset` y `groups` — `total`, `offset`, `groups` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "total": 1,
      "offset": 0,
      "groups": [
        {
          "uid": "237d8652-b0a6-4b51-82ec-04a45ae673c0",
          "label": "Obra",
          "description": "Equipo de obra",
          "source": "local",
          "external_id": null,
          "builtin": false,
          "enabled": true,
          "role": "editores",
          "home_quota_mb": 2048,
          "member_count": 1
        }
      ]
    }
    ```

### Crear un grupo {#adminGroupsCreate}

`POST /api/v1/admin/groups`

Un grupo local (miembros a mano) o el de un proveedor (`source` + `external_id`, sus miembros llegan al entrar). Con `role` y `home_quota_mb` si se quiere.

Token: **administración**

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `label` * | string | Su nombre visible (el uid lo pone StorageWeb) |
| `description` | string | Descripción |
| `source` | string | Predeterminado: `local` |
| `external_id` | string | El id del grupo en el proveedor (Entra ID: su object id) |
| `role` | string | El rol que da a sus miembros (nunca `admin`) |
| `home_quota_mb` | integer o null | La cuota de la carpeta personal de sus miembros |

??? example "Ejemplo de petición"

    ```json
    {
      "label": "Obra",
      "description": "Equipo de obra",
      "role": "editores",
      "home_quota_mb": 2048
    }
    ```

| Respuesta | Descripción |
|---|---|
| `201` | El grupo — `uid`, `label`, `description`, `source`, `external_id`, `builtin`, `enabled`, `role`, `home_quota_mb`, `member_count`, `members`, `shares` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "uid": "237d8652-b0a6-4b51-82ec-04a45ae673c0",
      "label": "Obra",
      "description": "Equipo de obra",
      "source": "local",
      "external_id": null,
      "builtin": false,
      "enabled": true,
      "role": "editores",
      "home_quota_mb": 2048,
      "members": [
        {
          "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
          "username": "ana",
          "display_name": "Ana García",
          "origin": "manual"
        }
      ],
      "shares": [
        {
          "uid": "9d02d69a-fbda-5bbd-b721-f712aff09dd4",
          "address": "equipo",
          "label": "Equipo",
          "access_level": "read"
        }
      ]
    }
    ```

### Un grupo {#adminGroupsGet}

`GET /api/v1/admin/groups/{uid}`

Sus datos, sus miembros y las carpetas compartidas a las que da acceso (`shares`, con `access_level`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del grupo |

| Respuesta | Descripción |
|---|---|
| `200` | El grupo — `uid`, `label`, `description`, `source`, `external_id`, `builtin`, `enabled`, `role`, `home_quota_mb`, `member_count`, `members`, `shares` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "uid": "237d8652-b0a6-4b51-82ec-04a45ae673c0",
      "label": "Obra",
      "description": "Equipo de obra",
      "source": "local",
      "external_id": null,
      "builtin": false,
      "enabled": true,
      "role": "editores",
      "home_quota_mb": 2048,
      "members": [
        {
          "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
          "username": "ana",
          "display_name": "Ana García",
          "origin": "manual"
        }
      ],
      "shares": [
        {
          "uid": "9d02d69a-fbda-5bbd-b721-f712aff09dd4",
          "address": "equipo",
          "label": "Equipo",
          "access_level": "read"
        }
      ]
    }
    ```

### Cambiar un grupo {#adminGroupsUpdate}

`PATCH /api/v1/admin/groups/{uid}`

Lo que se mande. `enabled: false` lo conserva entero pero deja de dar carpetas, rol y cuota. El de serie (`admins`) no cambia.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del grupo |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `label` | string | Nombre visible |
| `description` | string | Descripción |
| `source` | string | De dónde es: `local` o un método de inicio de sesión |
| `external_id` | string o null | Su identificador en el proveedor |
| `enabled` | boolean | `false` = desactivarlo: no da nada a sus miembros |
| `role` | string o null | `null` o vacío = no da rol |
| `home_quota_mb` | integer o null | La cuota de la carpeta personal de sus miembros, en MB; `null` = ninguna |

??? example "Ejemplo de petición"

    ```json
    {
      "label": "Obra 2027",
      "home_quota_mb": null
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | El grupo, cambiado — `uid`, `label`, `description`, `source`, `external_id`, `builtin`, `enabled`, `role`, `home_quota_mb`, `member_count`, `members`, `shares` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "uid": "237d8652-b0a6-4b51-82ec-04a45ae673c0",
      "label": "Obra",
      "description": "Equipo de obra",
      "source": "local",
      "external_id": null,
      "builtin": false,
      "enabled": true,
      "role": "editores",
      "home_quota_mb": 2048,
      "members": [
        {
          "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
          "username": "ana",
          "display_name": "Ana García",
          "origin": "manual"
        }
      ],
      "shares": [
        {
          "uid": "9d02d69a-fbda-5bbd-b721-f712aff09dd4",
          "address": "equipo",
          "label": "Equipo",
          "access_level": "read"
        }
      ]
    }
    ```

### Eliminar un grupo {#adminGroupsDelete}

`DELETE /api/v1/admin/groups/{uid}`

Las personas y los archivos no se tocan. El de serie no se elimina.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del grupo |

| Respuesta | Descripción |
|---|---|
| `204` | Eliminado |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

### Los miembros de un grupo {#adminGroupsMembers}

`GET /api/v1/admin/groups/{uid}/members`

Cada uno con `origin`: `manual` (puesto a mano) o `sync` (del proveedor).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del grupo |

| Respuesta | Descripción |
|---|---|
| `200` | Los miembros — `members` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "members": [
        {
          "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
          "username": "ana",
          "display_name": "Ana García",
          "origin": "manual"
        }
      ]
    }
    ```

### Añadir a alguien a un grupo {#adminGroupsMemberAdd}

`POST /api/v1/admin/groups/{uid}/members`

Queda como miembro puesto a mano (`manual`). En *Administradores* le da el rol `admin`; una cuenta de servicio no puede entrar ahí (`400`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del grupo |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `user` * | string | Su `uid` o su nombre de usuario |

??? example "Ejemplo de petición"

    ```json
    {
      "user": "ana"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `201` | Los miembros — `members` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "members": [
        {
          "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
          "username": "ana",
          "display_name": "Ana García",
          "origin": "manual"
        }
      ]
    }
    ```

### Dejar exactamente estos miembros {#adminGroupsMembersReplace}

`PUT /api/v1/admin/groups/{uid}/members`

Añade los que faltan y quita los que sobran, cada cambio auditado. Lo que no se puede (un miembro que viene del
proveedor, quitarte a ti mismo de un grupo que te hace administrador) va en `errors` sin parar lo demás.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del grupo |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `users` * | lista de string | Sus `uid` o nombres de usuario |

??? example "Ejemplo de petición"

    ```json
    {
      "users": [
        "beto"
      ]
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | Lo que cambió — `added`, `removed`, `errors` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "added": [
        "beto"
      ],
      "removed": [
        "ana"
      ],
      "errors": [
        {
          "username": "beto",
          "error": "La persona no existe."
        }
      ]
    }
    ```

### Quitar a alguien de un grupo {#adminGroupsMemberRemove}

`DELETE /api/v1/admin/groups/{uid}/members/{user_uid}`

Solo a quien se puso a mano: una pertenencia que viene de su proveedor se cambia allí (`400`). En *Administradores* le quita el rol `admin`, que pasa a `user`; no se le puede quitar al último administrador activo.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del grupo |
| `user_uid` * | ruta | El `uid` de la persona |

| Respuesta | Descripción |
|---|---|
| `204` | Quitado |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

## Acceso

Administración: roles, carpetas compartidas y quién entra en ellas, y los enlaces para compartir de todos.

### El acceso de un grupo a las carpetas compartidas {#adminGroupsAccess}

`PUT /api/v1/admin/groups/{uid}/access`

Como la matriz de accesos: `{"shares": {"<uid de la carpeta>": "read", "<otro uid>": "none"}}` (`none`,
`read` o `write`); las carpetas que no se nombran no cambian. Una carpeta de config.json no se cambia aquí (`409`,
`locked`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del grupo |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `shares` * | object | El uid de cada carpeta y su acceso: `none`, `read` o `write` |

??? example "Ejemplo de petición"

    ```json
    {
      "shares": {
        "9d02d69a-fbda-5bbd-b721-f712aff09dd4": "read"
      }
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | Las carpetas a las que da acceso ahora (`shares`, con `access_level`) — `shares` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | Está en config.json o en el entorno: se cambia allí (`locked`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "shares": [
        {
          "uid": "9d02d69a-fbda-5bbd-b721-f712aff09dd4",
          "address": "equipo",
          "label": "Equipo",
          "access_level": "read"
        }
      ]
    }
    ```

### Los roles {#adminRolesList}

`GET /api/v1/admin/roles`

Los de serie (`admin`, `user`, `none`) y los propios, con sus permisos y cuántas personas y grupos los tienen; `default_role`, el de las cuentas nuevas.

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `200` | `default_role` y `roles` — `default_role`, `roles` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "default_role": "none",
      "roles": [
        {
          "key": "editores",
          "label": "Editores",
          "description": "Suben y editan textos",
          "builtin": false,
          "permissions": [
            "download",
            "edit",
            "mkdir",
            "rename",
            "upload"
          ],
          "user_count": 4,
          "group_count": 1,
          "created_at": "2027-03-15T09:30:00+00:00",
          "updated_at": "2027-03-15T09:30:00+00:00"
        }
      ]
    }
    ```

### Crear un rol {#adminRolesCreate}

`POST /api/v1/admin/roles`

Un rol propio, con los permisos que se le digan. No da la administración: eso solo lo hace `admin`.

Token: **administración**

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `label` * | string | Nombre visible |
| `description` | string | Descripción |
| `key` | string | Su clave (de forma predeterminada, sale de la etiqueta) |
| `permissions` | lista de string | `upload`, `download`, `mkdir`, `rename`, `delete`, `edit`, `share_links`, `view_trash` y `download_quarantined` |

??? example "Ejemplo de petición"

    ```json
    {
      "label": "Editores",
      "description": "Suben y editan textos",
      "permissions": [
        "download",
        "edit",
        "mkdir",
        "rename",
        "upload"
      ]
    }
    ```

| Respuesta | Descripción |
|---|---|
| `201` | El rol — `key`, `label`, `description`, `builtin`, `permissions`, `user_count`, `group_count`, `created_at`, `updated_at` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "key": "editores",
      "label": "Editores",
      "description": "Suben y editan textos",
      "builtin": false,
      "permissions": [
        "download",
        "edit",
        "mkdir",
        "rename",
        "upload"
      ],
      "user_count": 4,
      "group_count": 1,
      "created_at": "2027-03-15T09:30:00+00:00",
      "updated_at": "2027-03-15T09:30:00+00:00"
    }
    ```

### Un rol {#adminRolesGet}

`GET /api/v1/admin/roles/{key}`

Un rol propio o uno de serie (`admin`, `user`, `none`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `key` * | ruta | La clave del rol |

| Respuesta | Descripción |
|---|---|
| `200` | El rol — `key`, `label`, `description`, `builtin`, `permissions`, `user_count`, `group_count`, `created_at`, `updated_at` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "key": "editores",
      "label": "Editores",
      "description": "Suben y editan textos",
      "builtin": false,
      "permissions": [
        "download",
        "edit",
        "mkdir",
        "rename",
        "upload"
      ],
      "user_count": 4,
      "group_count": 1,
      "created_at": "2027-03-15T09:30:00+00:00",
      "updated_at": "2027-03-15T09:30:00+00:00"
    }
    ```

### Cambiar un rol {#adminRolesUpdate}

`PATCH /api/v1/admin/roles/{key}`

Uno propio (`label`, `description`, `permissions`) o los permisos del de serie `user` (el ajuste `permissions.user`). `admin` y `none` no cambian.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `key` * | ruta | La clave del rol |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `label` | string | Nombre visible |
| `description` | string | Descripción |
| `permissions` | lista de string | Sus permisos: todos los que queda teniendo |

??? example "Ejemplo de petición"

    ```json
    {
      "permissions": [
        "download",
        "upload"
      ]
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | El rol, cambiado — `key`, `label`, `description`, `builtin`, `permissions`, `user_count`, `group_count`, `created_at`, `updated_at` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "key": "editores",
      "label": "Editores",
      "description": "Suben y editan textos",
      "builtin": false,
      "permissions": [
        "download",
        "upload"
      ],
      "user_count": 4,
      "group_count": 1,
      "created_at": "2027-03-15T09:30:00+00:00",
      "updated_at": "2027-03-15T09:30:00+00:00"
    }
    ```

### Eliminar un rol propio {#adminRolesDelete}

`DELETE /api/v1/admin/roles/{key}`

Sus personas pasan a «Sin permisos» (`none`) y sus grupos dejan de dar rol: nadie gana permisos por borrar un rol.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `key` * | ruta | La clave del rol |

| Respuesta | Descripción |
|---|---|
| `200` | `moved`: cuántas personas y grupos lo tenían — `moved` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "moved": {
        "user_count": 4,
        "group_count": 1
      }
    }
    ```

### El rol de las cuentas nuevas {#adminRolesDefault}

`PUT /api/v1/admin/roles/default`

El que recibe una cuenta nueva si al crearla no se dice otro. No cambia las cuentas que ya hay.

Token: **administración**

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `key` * | string | La clave del rol |

??? example "Ejemplo de petición"

    ```json
    {
      "key": "editores"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | `default_role` — `default_role` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "default_role": "editores"
    }
    ```

### Las carpetas compartidas {#adminSharesList}

`GET /api/v1/admin/shares`

Todas, con quién entra (`access`) y de dónde vienen (`origin`: `web`, o `file`/`env` = de config.json o del entorno, `locked`).

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `200` | `shares` — `shares` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "shares": [
        {
          "uid": "9d02d69a-fbda-5bbd-b721-f712aff09dd4",
          "address": "equipo",
          "label": "Equipo",
          "location_uid": "",
          "path": "/srv/storageweb/shares/equipo",
          "read_only": false,
          "trash_enabled": true,
          "quota_mb": 10240,
          "access": [
            {
              "kind": "group",
              "ref": "237d8652-b0a6-4b51-82ec-04a45ae673c0",
              "access_level": "write"
            }
          ],
          "origin": "web",
          "locked": false
        }
      ]
    }
    ```

### Crear una carpeta compartida {#adminSharesCreate}

`POST /api/v1/admin/shares`

Una carpeta del disco del servidor (`path` absoluto, dentro de las carpetas permitidas) o de una ubicación
(`location_uid` + `path` relativo a ella). `access`: quién entra, `[{kind: all|user|group, ref, access_level:
write|read}]` (`ref` de una persona o un grupo, su uid; vacío = nadie salvo los administradores). Su `uid`, el
que se mande o uno nuevo; su `address`, la que se mande o la de su `label` («RR. HH.» → `rr-hh`). Se valida
como en la web: `400` con `field`.

Token: **administración**

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `uid` | string | Opcional: un UUID; sin él, uno nuevo |
| `address` | string | Opcional: su dirección en las rutas; sin ella, la de su `label` |
| `label` | string | Nombre visible |
| `location_uid` | string | El uid de una ubicación (*Sistema → Almacenamiento*); vacío = el disco del servidor |
| `path` * | string | Su ruta: absoluta en el disco del servidor, o dentro de la ubicación |
| `read_only` | boolean | `true` = nadie puede escribir en ella |
| `trash_enabled` | boolean | Con papelera (de forma predeterminada, sí) |
| `quota_mb` | integer | 0 = sin cuota |
| `access` | lista de object | Quién entra: `{kind: all|user|group, ref, access_level: write|read}`; `ref` es el uid de la persona o del grupo, o `*` con `all` |

??? example "Ejemplo de petición"

    ```json
    {
      "label": "Equipo",
      "path": "/srv/storageweb/shares/equipo",
      "quota_mb": 10240,
      "access": [
        {
          "kind": "group",
          "ref": "237d8652-b0a6-4b51-82ec-04a45ae673c0",
          "access_level": "write"
        }
      ]
    }
    ```

| Respuesta | Descripción |
|---|---|
| `201` | La carpeta — `uid`, `address`, `label`, `location_uid`, `path`, `read_only`, `trash_enabled`, `quota_mb`, `access`, `origin`, `locked` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `409` | Ya hay una con esa dirección o ese uid |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "uid": "9d02d69a-fbda-5bbd-b721-f712aff09dd4",
      "address": "equipo",
      "label": "Equipo",
      "location_uid": "",
      "path": "/srv/storageweb/shares/equipo",
      "read_only": false,
      "trash_enabled": true,
      "quota_mb": 10240,
      "access": [
        {
          "kind": "group",
          "ref": "237d8652-b0a6-4b51-82ec-04a45ae673c0",
          "access_level": "write"
        }
      ],
      "origin": "web",
      "locked": false
    }
    ```

### Una carpeta compartida {#adminSharesGet}

`GET /api/v1/admin/shares/{uid}`

También las de `config.json` o el entorno (`locked`), que solo se pueden mirar.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la carpeta compartida |

| Respuesta | Descripción |
|---|---|
| `200` | La carpeta — `uid`, `address`, `label`, `location_uid`, `path`, `read_only`, `trash_enabled`, `quota_mb`, `access`, `origin`, `locked` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "uid": "9d02d69a-fbda-5bbd-b721-f712aff09dd4",
      "address": "equipo",
      "label": "Equipo",
      "location_uid": "",
      "path": "/srv/storageweb/shares/equipo",
      "read_only": false,
      "trash_enabled": true,
      "quota_mb": 10240,
      "access": [
        {
          "kind": "group",
          "ref": "237d8652-b0a6-4b51-82ec-04a45ae673c0",
          "access_level": "write"
        }
      ],
      "origin": "web",
      "locked": false
    }
    ```

### Cambiar una carpeta compartida {#adminSharesUpdate}

`PATCH /api/v1/admin/shares/{uid}`

Lo que se mande (los mismos campos que al crearla; `address` cambia su dirección, el `uid` no cambia). `access`, si va, sustituye la lista entera. Las de config.json, no (`409`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la carpeta compartida |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `label` | string | Cómo se llama |
| `address` | string | Su dirección (en `/f/…` y en la unidad de red) |
| `location_uid` | string | El `uid` de su ubicación; vacío, el disco del servidor |
| `path` | string | Su ruta en el servidor o dentro de la ubicación |
| `read_only` | boolean | Nadie puede cambiar nada |
| `trash_enabled` | boolean | Lo borrado va a la papelera |
| `quota_mb` | integer | 0 = sin cuota |
| `access` | lista de object | Quién entra, la lista entera: `{kind: all|user|group, ref, access_level: write|read}` |

??? example "Ejemplo de petición"

    ```json
    {
      "address": "equipo-2027",
      "read_only": true
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | La carpeta, cambiada — `uid`, `address`, `label`, `location_uid`, `path`, `read_only`, `trash_enabled`, `quota_mb`, `access`, `origin`, `locked` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | Está en config.json o en el entorno: se cambia allí (`locked`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "uid": "9d02d69a-fbda-5bbd-b721-f712aff09dd4",
      "address": "equipo-2027",
      "label": "Equipo",
      "location_uid": "",
      "path": "/srv/storageweb/shares/equipo",
      "read_only": true,
      "trash_enabled": true,
      "quota_mb": 10240,
      "access": [
        {
          "kind": "group",
          "ref": "237d8652-b0a6-4b51-82ec-04a45ae673c0",
          "access_level": "write"
        }
      ],
      "origin": "web",
      "locked": false
    }
    ```

### Dejar de compartir una carpeta {#adminSharesDelete}

`DELETE /api/v1/admin/shares/{uid}`

Sus archivos se quedan en el servidor. Las de config.json, no (`409`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la carpeta compartida |

| Respuesta | Descripción |
|---|---|
| `204` | Quitada |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | Está en config.json o en el entorno: se cambia allí (`locked`) — `error`, `field`, `name` |

### Los enlaces para compartir de todos {#adminLinksList}

`GET /api/v1/admin/links`

Con su dueño (`owner`) y su estado; nunca la dirección (la tiene su dueño, como en la web).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `state` | consulta | Solo los de ese estado |
| `user` | consulta | Solo los de esa persona (su `uid` o su nombre de usuario) |

| Respuesta | Descripción |
|---|---|
| `200` | `links` — `links` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "links": [
        {
          "uid": "35a92b11-3ece-4794-ba4c-3a6dc77be83c",
          "address": "home",
          "path": "Proyectos/informe.pdf",
          "type": "file",
          "mode": "download",
          "state": "ok",
          "created_at": "2027-03-15T09:30:00+00:00",
          "expires_at": "2027-03-22T09:30:00+00:00",
          "max_downloads": 10,
          "downloads": 2,
          "uploads": 0,
          "has_password": true,
          "note": "Para el cliente",
          "last_used_at": "2027-03-15T10:05:12+00:00",
          "owner": "ana"
        }
      ]
    }
    ```

### Un enlace de quien sea {#adminLinksGet}

`GET /api/v1/admin/links/{uid}`

Un enlace de cualquier persona. Su dirección pública (`url`) no viene: solo la ve su dueño.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del enlace |

| Respuesta | Descripción |
|---|---|
| `200` | El enlace (sin la dirección) — `uid`, `address`, `path`, `type`, `mode`, `state`, `created_at`, `expires_at`, `max_downloads`, `downloads`, `uploads`, `has_password`, `note`, `last_used_at`, `owner`, `url` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "uid": "35a92b11-3ece-4794-ba4c-3a6dc77be83c",
      "address": "home",
      "path": "Proyectos/informe.pdf",
      "type": "file",
      "mode": "download",
      "state": "ok",
      "created_at": "2027-03-15T09:30:00+00:00",
      "expires_at": "2027-03-22T09:30:00+00:00",
      "max_downloads": 10,
      "downloads": 2,
      "uploads": 0,
      "has_password": true,
      "note": "Para el cliente",
      "last_used_at": "2027-03-15T10:05:12+00:00",
      "owner": "ana"
    }
    ```

### Revocar el enlace de otra persona {#adminLinksRevoke}

`DELETE /api/v1/admin/links/{uid}`

Deja de funcionar al momento; él y su historial se quedan (estado `revoked`, con quién lo quitó).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del enlace |

| Respuesta | Descripción |
|---|---|
| `204` | Revocado |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |
| `409` | Ya estaba revocado |

### Lo que ha pasado con un enlace de quien sea {#adminLinksActivity}

`GET /api/v1/admin/links/{uid}/activity`

Como `GET /api/v1/links/{uid}/activity`: aperturas, contraseñas fallidas, descargas, subidas y rechazos, con IP y navegador.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` del enlace |

| Respuesta | Descripción |
|---|---|
| `200` | `summary` y `events` — `summary`, `events` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "summary": {
        "visits": 3,
        "downloads": 2,
        "uploads": 0,
        "refused": 1,
        "last_at": "2027-03-15T10:05:12+00:00"
      },
      "events": [
        {
          "at": "2027-03-15T10:05:12+00:00",
          "event": "download",
          "path": "Proyectos/informe.pdf",
          "ip": "203.0.113.7",
          "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
          "detail": null
        }
      ]
    }
    ```

## Seguridad

Administración: sesiones, tokens de API, bloqueos de IP y auditoría.

### Las sesiones abiertas de una cuenta {#adminUsersSessions}

`GET /api/v1/admin/users/{uid}/sessions`

Las sesiones abiertas en la web de esa persona. Los tokens de API van aparte (`GET …/tokens`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la cuenta |

| Respuesta | Descripción |
|---|---|
| `200` | Sus sesiones — `sessions` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "sessions": [
        {
          "id": "ye2YLwQkDJH3DZ5gqD2wOMP0cvZGmx7h",
          "username": "ana",
          "created_at": "2027-03-15T09:30:00+00:00",
          "last_seen_at": "2027-03-15T10:05:12+00:00",
          "ip": "203.0.113.7",
          "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
          "is_current": false
        }
      ]
    }
    ```

### Cerrar las sesiones de una cuenta {#adminUsersSessionsClose}

`DELETE /api/v1/admin/users/{uid}/sessions`

Todas (si es la tuya, menos la que usas). Sus tokens siguen valiendo: para cortarle el paso, desactívala o revoca sus tokens.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la cuenta |

| Respuesta | Descripción |
|---|---|
| `200` | `sessions_closed`: cuántas — `sessions_closed` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "sessions_closed": 2
    }
    ```

### Los tokens de API de una cuenta {#adminUsersTokens}

`GET /api/v1/admin/users/{uid}/tokens`

Los que valen, sin el secreto (nunca se guarda): nombre, prefijo, alcance, fechas.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `uid` * | ruta | El `uid` de la cuenta |
| `history` | consulta | Con `1`, también el histórico: los revocados y los caducados |

| Respuesta | Descripción |
|---|---|
| `200` | Sus tokens — `tokens` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "tokens": [
        {
          "id": 7,
          "label": "copias",
          "prefix": "sw_LIOCsS",
          "scope": "read",
          "username": "ana",
          "created_at": "2027-03-15T09:30:00+00:00",
          "last_used_at": "2027-03-15T10:05:12+00:00",
          "expires_at": "2027-06-13T09:30:00+00:00",
          "expiry_locked": false,
          "enabled": true,
          "state": "ok",
          "ended_at": null,
          "ended_by": null,
          "end_reason": null,
          "note": null,
          "is_current": false
        }
      ]
    }
    ```

### Las sesiones abiertas {#adminSessionsList}

`GET /api/v1/admin/sessions`

De todos, la más reciente primero.

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `200` | `sessions` — `sessions` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "sessions": [
        {
          "id": "ye2YLwQkDJH3DZ5gqD2wOMP0cvZGmx7h",
          "username": "ana",
          "created_at": "2027-03-15T09:30:00+00:00",
          "last_seen_at": "2027-03-15T10:05:12+00:00",
          "ip": "203.0.113.7",
          "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
          "is_current": false
        }
      ]
    }
    ```

### Cerrar una sesión {#adminSessionsClose}

`DELETE /api/v1/admin/sessions/{session_id}`

Su siguiente petición vuelve a la entrada. La que estás usando, no (`400`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `session_id` * | ruta | El `id` de la sesión |

| Respuesta | Descripción |
|---|---|
| `204` | Cerrada |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

### Los tokens de API {#adminTokensList}

`GET /api/v1/admin/tokens`

Los que valen de todos, sin el secreto. `is_current`: el que usa esta petición.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `history` | consulta | Con `1`, también el histórico: los revocados y los caducados |

| Respuesta | Descripción |
|---|---|
| `200` | `tokens` — `tokens` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "tokens": [
        {
          "id": 7,
          "label": "copias",
          "prefix": "sw_LIOCsS",
          "scope": "read",
          "username": "ana",
          "created_at": "2027-03-15T09:30:00+00:00",
          "last_used_at": "2027-03-15T10:05:12+00:00",
          "expires_at": "2027-06-13T09:30:00+00:00",
          "expiry_locked": false,
          "enabled": true,
          "state": "ok",
          "ended_at": null,
          "ended_by": null,
          "end_reason": null,
          "note": null,
          "is_current": false
        }
      ]
    }
    ```

### Dar un token de API a una cuenta {#adminTokensCreate}

`POST /api/v1/admin/tokens`

A una persona se le deja por recoger (`offer`): lo recoge en *Mi perfil → Tokens de API* y solo ella ve el secreto. A una cuenta de servicio se le crea ya, y la respuesta trae `token` y su `secret`, que no se vuelve a poder ver. Nunca de administración.

Token: **administración**

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `user` * | string | La cuenta: su `uid` o su nombre de usuario |
| `label` * | string | El nombre del token |
| `scope` | string (read, write) | Su alcance: lectura (`read`) o lectura y escritura (`write`) |
| `days` | integer | Dentro de cuántos días caduca: 30, 90, 365 o 0 (nunca), sin pasar de `security.api_token_max_days` |
| `expires_on` | string | El último día que vale (`2027-03-31`), en vez de `days` |
| `expiry_locked` | boolean | Que su dueño no pueda cambiar la caducidad al renovarlo (de una persona) |
| `note` | string | Un mensaje para su dueño, hasta 500 caracteres (de una persona) |

??? example "Ejemplo de petición"

    ```json
    {
      "user": "ana",
      "label": "Informes",
      "scope": "read",
      "days": 90,
      "note": "Para el informe de los lunes"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `201` | `offer`, de una persona; `token` y `secret`, de una cuenta de servicio — `offer`, `token`, `secret` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe la cuenta |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "offer": {
        "id": 3,
        "username": "ana",
        "label": "Informes",
        "scope": "read",
        "expires_at": "2027-06-13T09:30:00+00:00",
        "expiry_locked": false,
        "note": "Para el informe de los lunes",
        "collect_until": "2027-03-22T09:30:00+00:00",
        "created_at": "2027-03-15T09:30:00+00:00",
        "created_by": "root"
      }
    }
    ```

### Los tokens por recoger {#adminTokenOffersList}

`GET /api/v1/admin/tokens/offers`

Los que un administrador preparó para una persona y todavía no ha recogido. No tienen secreto: se genera al recogerlos.

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `200` | `offers` — `offers` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "offers": [
        {
          "id": 3,
          "username": "ana",
          "label": "Informes",
          "scope": "read",
          "expires_at": "2027-06-13T09:30:00+00:00",
          "expiry_locked": false,
          "note": "Para el informe de los lunes",
          "collect_until": "2027-03-22T09:30:00+00:00",
          "created_at": "2027-03-15T09:30:00+00:00",
          "created_by": "root"
        }
      ]
    }
    ```

### Retirar un token por recoger {#adminTokenOffersWithdraw}

`DELETE /api/v1/admin/tokens/offers/{offer_id}`

Su dueño ya no puede recogerlo. Uno ya recogido se revoca (`DELETE /api/v1/admin/tokens/{token_id}`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `offer_id` * | ruta | El `id` del token por recoger |

| Respuesta | Descripción |
|---|---|
| `204` | Retirado |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe o ya se recogió |

### Cambiar cuándo caduca un token o dejarlo en pausa {#adminTokensUpdate}

`PATCH /api/v1/admin/tokens/{token_id}`

Solo uno que no ha terminado, y sin pasar de `security.api_token_max_days` desde que se creó (los de administración, 30 días). Con `enabled: false` deja de valer (el programa que lo use recibe `401`, `token_disabled`) hasta que se active, con el mismo secreto. Lo que no se manda se queda como está.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `token_id` * | ruta | El `id` del token |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `enabled` | boolean | `false` lo deja en pausa; `true` lo activa otra vez |
| `days` | integer (0, 30, 90, 365) | Dentro de cuántos días, desde hoy (0 = nunca) |
| `expires_on` | string | El último día que vale (`2027-03-31`), en vez de `days` |
| `expiry_locked` | boolean | Que su dueño no pueda cambiarla: al renovarlo conserva la fecha |
| `note` | string | El motivo (hasta 500 caracteres): se guarda en la auditoría |

??? example "Ejemplo de petición"

    ```json
    {
      "enabled": false,
      "note": "Revisión"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | El token — `id`, `label`, `prefix`, `scope`, `username`, `created_at`, `last_used_at`, `expires_at`, `expiry_locked`, `enabled`, `state`, `ended_at`, `ended_by`, `end_reason`, `note`, `is_current` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "id": 7,
      "label": "copias",
      "prefix": "sw_LIOCsS",
      "scope": "read",
      "username": "ana",
      "created_at": "2027-03-15T09:30:00+00:00",
      "last_used_at": "2027-03-15T10:05:12+00:00",
      "expires_at": "2027-06-13T09:30:00+00:00",
      "expiry_locked": false,
      "enabled": false,
      "state": "disabled",
      "ended_at": null,
      "ended_by": null,
      "end_reason": null,
      "note": "Revisión",
      "is_current": false
    }
    ```

### Revocar un token {#adminTokensRevoke}

`DELETE /api/v1/admin/tokens/{token_id}`

Deja de valer al momento (el programa que lo use recibe `401`, `token_invalid`) y queda en el histórico con quién lo revocó y el motivo.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `token_id` * | ruta | El `id` del token |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `note` | string | El motivo (hasta 500 caracteres): se guarda con el token y en la auditoría |

??? example "Ejemplo de petición"

    ```json
    {
      "note": "Portátil perdido"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `204` | Revocado |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe o ya había terminado |

### Las IP bloqueadas y las permitidas {#adminIpRulesList}

`GET /api/v1/admin/ip-rules`

Las bloqueadas (`ban`) y las permitidas siempre (`allow`), puestas a mano o por el bloqueo automático.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `kind` | consulta | Solo las bloqueadas o las permitidas |

| Respuesta | Descripción |
|---|---|
| `200` | `rules` — `rules` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "rules": [
        {
          "id": 12,
          "kind": "ban",
          "network": "203.0.113.0/24",
          "note": "Escaneos",
          "automatic": false,
          "created_by": "root",
          "created_at": "2027-03-15T09:30:00+00:00",
          "expires_at": "2027-03-15T10:30:00+00:00",
          "services": []
        }
      ]
    }
    ```

### Bloquear o permitir una IP o red {#adminIpRulesAdd}

`POST /api/v1/admin/ip-rules`

`ban` (con `minutes`; 0 = hasta quitarlo) o `allow` (nunca se bloquea automáticamente). No te bloqueas a ti mismo (`400`).

Token: **administración**

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `kind` * | string (ban, allow) | `ban` (bloquear) o `allow` (permitir siempre) |
| `network` * | string | Una IP o una red CIDR (`203.0.113.0/24`) |
| `note` | string | Nota o motivo |
| `minutes` | integer | Solo `ban`: cuánto dura (0 = hasta quitarlo) |
| `services` | lista de string | Solo `ban`: en qué servicios (sin ella, en todos). Tu propia dirección puedes bloquearla en los que no son la web |

??? example "Ejemplo de petición"

    ```json
    {
      "kind": "ban",
      "network": "203.0.113.0/24",
      "note": "Escaneos",
      "minutes": 60
    }
    ```

| Respuesta | Descripción |
|---|---|
| `201` | La regla — `id`, `kind`, `network`, `note`, `automatic`, `created_by`, `created_at`, `expires_at`, `services` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "id": 12,
      "kind": "ban",
      "network": "203.0.113.0/24",
      "note": "Escaneos",
      "automatic": false,
      "created_by": "root",
      "created_at": "2027-03-15T09:30:00+00:00",
      "expires_at": "2027-03-15T10:30:00+00:00",
      "services": []
    }
    ```

### Los servicios que se pueden cerrar y si lo están {#adminServicesList}

`GET /api/v1/admin/services`

WebDAV (`webdav`), la API (`api`: `/api/v1`, el canje de `/connect`, cualquier petición con un token) y los enlaces para compartir (`links`). La web y esta API de administración no se cierran nunca.

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `200` | `services` — `services` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "services": [
        {
          "service": "api",
          "label": "API",
          "closed": true,
          "note": "Mantenimiento",
          "until": "2027-03-15T10:30:00+00:00",
          "closed_by": "root",
          "closed_at": "2027-03-15T09:30:00+00:00"
        }
      ]
    }
    ```

### Cerrar un servicio para todos {#adminServicesClose}

`PUT /api/v1/admin/services/{service}/closed`

Desde ese momento contesta `503` (`service_closed`) con el motivo y la hora de vuelta, a todos y desde cualquier dirección. Ya cerrado, cambia su motivo y su hora.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `service` * | ruta | La unidad de red (`webdav`), la API (`api`) o los enlaces para compartir (`links`) |

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `minutes` | integer | Cuánto (0 o sin él = hasta abrirlo) |
| `note` | string | Lo que lee quien llega |

??? example "Ejemplo de petición"

    ```json
    {
      "minutes": 60,
      "note": "Mantenimiento"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | El servicio — `service`, `label`, `closed`, `note`, `until`, `closed_by`, `closed_at` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "service": "api",
      "label": "API",
      "closed": true,
      "note": "Mantenimiento",
      "until": "2027-03-15T10:30:00+00:00",
      "closed_by": "root",
      "closed_at": "2027-03-15T09:30:00+00:00"
    }
    ```

### Abrir un servicio cerrado {#adminServicesOpen}

`DELETE /api/v1/admin/services/{service}/closed`

Lo abre para todos. Si ya estaba abierto, no hace nada.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `service` * | ruta | La unidad de red (`webdav`), la API (`api`) o los enlaces para compartir (`links`) |

| Respuesta | Descripción |
|---|---|
| `204` | Abierto (o ya lo estaba) |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

### Quitar un bloqueo o un permiso {#adminIpRulesRemove}

`DELETE /api/v1/admin/ip-rules/{rule_id}`

Quita un bloqueo o una dirección permitida; al quitar un bloqueo, esa dirección vuelve a poder entrar al momento.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `rule_id` * | ruta | El `id` de la regla |

| Respuesta | Descripción |
|---|---|
| `204` | Quitado |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

### El registro de auditoría {#adminAuditList}

`GET /api/v1/admin/audit`

Lo más reciente primero (o por `sort`), por páginas. Las acciones, en [Auditoría](auditoria.md).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `user` | consulta | Solo las de esa persona: si es el nombre de una cuenta, todo lo de esa cuenta (también con el nombre de antes); si no, ese nombre tal cual (`cli`, un usuario que no existe) |
| `user_uid` | consulta | Solo las de esa cuenta, por su uid (manda sobre `user`) |
| `action` | consulta | Solo esa acción (`login_failed`, `user_created`…) |
| `min_level` | consulta | Ese nivel o más grave |
| `sort` | consulta | Por qué se ordena (de forma predeterminada, por la fecha, `at`) |
| `order` | consulta | De forma predeterminada, `desc`: lo último primero |
| `limit` | consulta | Cuántos como mucho (de forma predeterminada, 100) |
| `offset` | consulta | Desde cuál (0 = el primero) |

| Respuesta | Descripción |
|---|---|
| `200` | `total`, `offset` y `events` — `total`, `offset`, `events` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "total": 1,
      "offset": 0,
      "events": [
        {
          "id": 5012,
          "at": "2027-03-15T09:30:00+00:00",
          "level": "info",
          "username": "root",
          "user_uid": "287ecb2e-b881-441e-baf6-261b16a6145b",
          "action": "user_created",
          "target": "ana",
          "target_uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
          "ip": "203.0.113.7",
          "detail": "source=local role=user"
        }
      ]
    }
    ```

### Exportar la auditoría en CSV o JSON {#adminAuditExport}

`GET /api/v1/admin/audit/export`

Con los mismos filtros (`user`, `user_uid`, `action`, `min_level`); las fechas en UTC. Columnas: las de `AuditEvent` sin `id`. Queda apuntado (`audit_exported`).

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `format` | consulta | `csv`, si no se dice, o `json`: una lista de objetos con esas columnas. |
| `user` | consulta | Solo las de esa persona |
| `user_uid` | consulta | Solo las de esa cuenta, por su uid (manda sobre `user`) |
| `action` | consulta | Solo esa acción |
| `min_level` | consulta | Ese nivel o más grave |

| Respuesta | Descripción |
|---|---|
| `200` | La tabla entera, para descargar |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    [
      {
        "id": 5012,
        "at": "2027-03-15T09:30:00+00:00",
        "level": "info",
        "username": "root",
        "user_uid": "287ecb2e-b881-441e-baf6-261b16a6145b",
        "action": "user_created",
        "target": "ana",
        "target_uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
        "ip": "203.0.113.7",
        "detail": "source=local role=user"
      }
    ]
    ```

### Borrar lo más antiguo de la auditoría {#adminAuditCleanup}

`POST /api/v1/admin/audit/cleanup`

Lo más viejo que la retención (`maintenance.audit_keep_days`). Sin retención (0), `400`.

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `200` | `removed_count`: cuántos sucesos — `removed_count` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "removed_count": 1250
    }
    ```

## Sistema

Administración: mantenimiento, copias de seguridad y ajustes.

### Las tareas de mantenimiento {#adminMaintenanceTasks}

`GET /api/v1/admin/maintenance/tasks`

Cada una con si está activa, cada cuántas horas, cuándo fue la última, si está en marcha y lo último que encontró (`result`).

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `200` | `tasks` — `tasks` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "tasks": [
        {
          "name": "session_cleanup",
          "label": "Cerrar las sesiones caducadas",
          "available": true,
          "interval_hours": 1.0,
          "last_run_at": "2027-03-15T09:30:00+00:00",
          "running": false,
          "result": {
            "headline": "1 cambio hecho",
            "tone": "ok",
            "figures": [
              {
                "key": "closed",
                "label": "Sesiones caducadas cerradas",
                "value": 1,
                "text": "1",
                "kind": "fixed"
              }
            ],
            "notes": [],
            "details": {
              "label": "Sesiones y tokens",
              "url": "/admin/settings/sessions"
            },
            "tasks": [
              {
                "details": {
                  "label": "Sesiones y tokens",
                  "url": "/admin/settings/sessions"
                }
              }
            ]
          }
        }
      ]
    }
    ```

### Las últimas ejecuciones de una tarea {#adminMaintenanceHistory}

`GET /api/v1/admin/maintenance/tasks/{task}/history`

Las últimas ejecuciones que se guardan de esa tarea (`maintenance.max_history_runs`), la más reciente primero.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `task` * | ruta | El nombre de la tarea (`session_cleanup`, `backup`…) |
| `limit` | consulta | Cuántas como mucho (de forma predeterminada, 50) |

| Respuesta | Descripción |
|---|---|
| `200` | `runs`: cuándo, quién, si fue a mano, cuánto tardó y lo que encontró — `task`, `runs` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "task": "session_cleanup",
      "runs": [
        {
          "started_at": "2027-03-15T09:30:00+00:00",
          "finished_at": "2027-03-15T09:30:00+00:00",
          "duration_seconds": 0.004,
          "created_by": "ana",
          "created_by_uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
          "by_hand": true,
          "result": {
            "headline": "1 cambio hecho",
            "tone": "ok",
            "figures": [
              {
                "key": "closed",
                "label": "Sesiones caducadas cerradas",
                "value": 1,
                "text": "1",
                "kind": "fixed"
              }
            ],
            "notes": [],
            "details": {
              "label": "Sesiones y tokens",
              "url": "/admin/settings/sessions"
            },
            "tasks": [
              {
                "details": {
                  "label": "Sesiones y tokens",
                  "url": "/admin/settings/sessions"
                }
              }
            ]
          }
        }
      ]
    }
    ```

### Ejecutar tareas de mantenimiento ahora {#adminMaintenanceRun}

`POST /api/v1/admin/maintenance/runs`

`{"tasks": ["session_cleanup", "quota_measure"]}` o `{"all": true}` (las activas), una detrás de otra en segundo plano: `202` con la tarea, que se sigue en `GET /api/v1/jobs/{job_id}`.

Token: **administración**

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `tasks` | lista de string | Los nombres de las tareas |
| `all` | boolean | `true` = todas las que están activas |

??? example "Ejemplo de petición"

    ```json
    {
      "tasks": [
        "session_cleanup"
      ]
    }
    ```

| Respuesta | Descripción |
|---|---|
| `202` | El trabajo en segundo plano — `id`, `action`, `state`, `waiting`, `total`, `done`, `percent`, `current_item`, `failed`, `errors`, `reason`, `trashed`, `skipped`, `source_label`, `destination_label`, `cancellable`, `summary`, `tasks`, `plan`, `result`, `started_at`, `finished_at`, `duration_seconds` |
| `400` | Petición no válida (el cuerpo, un nombre, un parámetro) — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | Alguna tarea no existe |
| `409` | Alguna ya está en marcha |
| `429` | Ya tienes demasiados trabajos en marcha |
| `503` | Ya hay demasiados esperando su turno: vuelve a intentarlo en un momento |

??? example "Ejemplo de respuesta (`202`)"

    ```json
    {
      "id": "bbe21247e74046deb4cd51788ab5cece",
      "action": "maintenance",
      "state": "done",
      "waiting": false,
      "total": 0,
      "done": 0,
      "percent": 100,
      "current_item": "",
      "failed": 0,
      "errors": [],
      "reason": "",
      "trashed": 0,
      "skipped": 0,
      "source_label": "Cerrar las sesiones caducadas",
      "destination_label": "",
      "cancellable": false,
      "summary": "1 cambio hecho. Sesiones caducadas cerradas: 1",
      "tasks": [
        "session_cleanup"
      ],
      "plan": [],
      "result": {
        "headline": "1 cambio hecho",
        "tone": "ok",
        "figures": [
          {
            "key": "closed",
            "label": "Sesiones caducadas cerradas",
            "value": 1,
            "text": "1",
            "kind": "fixed"
          }
        ],
        "notes": [],
        "details": {
          "label": "Sesiones y tokens",
          "url": "/admin/settings/sessions"
        },
        "tasks": [
          {
            "details": {
              "label": "Sesiones y tokens",
              "url": "/admin/settings/sessions"
            }
          }
        ]
      },
      "started_at": "2027-03-15T09:30:00+00:00",
      "finished_at": "2027-03-15T09:30:00+00:00",
      "duration_seconds": 0
    }
    ```

### Compactar la base de datos {#adminMaintenanceVacuum}

`POST /api/v1/admin/maintenance/vacuum`

`VACUUM` de SQLite: recupera el espacio de lo borrado. Bloquea la base de datos mientras dura. Con la base de datos en un servidor, compacta solo el índice de *Buscar*.

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `200` | `before` y `after`, en bytes — `before`, `after` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "before": 52428800,
      "after": 41943040
    }
    ```

### Las copias de seguridad {#adminBackupsList}

`GET /api/v1/admin/backups`

Las del servidor, la más nueva primero (`name`, `size`, `created_at`). Descargarlas y restaurarlas, solo desde la web.

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `200` | `backups` — `backups` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "backups": [
        {
          "name": "storageweb-backup-20270315-030000.tar.gz",
          "size": 1948672,
          "created_at": "2027-03-15T03:00:00+00:00"
        }
      ]
    }
    ```

### Hacer una copia de seguridad ahora {#adminBackupsCreate}

`POST /api/v1/admin/backups`

Y enviarla fuera del servidor si está configurado (`offsite_error`, si falló el envío).

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `201` | `name`, `size` y `offsite_error` — `name`, `size`, `offsite_error` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `502` | No se pudo hacer la copia |

??? example "Ejemplo de respuesta (`201`)"

    ```json
    {
      "name": "storageweb-backup-manual-20270315-093000.tar.gz",
      "size": 1948672,
      "offsite_error": null
    }
    ```

### Eliminar una copia de seguridad {#adminBackupsDelete}

`DELETE /api/v1/admin/backups/{filename}`

Elimina el archivo de este servidor, sin vuelta atrás. La copia que se enviara fuera no se toca. Sus metadatos (el `.json` de al lado) se quedan, y en la web sale como *Falta el archivo*.

Token: **administración**

| Parámetro | En | Descripción |
|---|---|---|
| `filename` * | ruta | El nombre de la copia |

| Respuesta | Descripción |
|---|---|
| `204` | Eliminada |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

### Los ajustes {#adminSettingsGet}

`GET /api/v1/admin/settings`

Los que se cambian desde la web (las secciones de [Configuración](configuracion.md)), con los secretos
tapados (`********`); `locked_by`, los fijados en config.json o el entorno (y por cuál); `origins`, de dónde
sale cada uno que no es el predeterminado (`web`, `file`, `env`).

Token: **administración**

| Respuesta | Descripción |
|---|---|
| `200` | `settings`, `locked_by` y `origins` — `settings`, `locked_by`, `origins` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | No eres administrador (`no_permission`), o el token no es de administración o están apagados (`admin_token_required`), o no vale desde esta dirección (`network_not_allowed`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "settings": {
        "app_name": "StorageWeb",
        "metrics": {
          "enabled": true,
          "token": "********"
        }
      },
      "locked_by": {
        "app_name": "file"
      },
      "origins": {
        "app_name": "file",
        "metrics.enabled": "web",
        "metrics.token": "web"
      }
    }
    ```

### Cambiar ajustes {#adminSettingsUpdate}

`PATCH /api/v1/admin/settings`

Un trozo con la misma forma que `GET` (`{"security": {"ip_max_failures": 10}}`): cambia solo esos campos.
Un secreto con `********` se queda como estaba, también el de un proveedor de inicio de sesión o una credencial
(sus listas se mandan enteras). Un valor que no vale, o un ajuste fijado en config.json o en el
entorno: `400` con el ajuste en `field`. Las carpetas compartidas van por `/api/v1/admin/shares`; las
ubicaciones (con sus credenciales), solo en la web. Con un token no se cambian `security.admin_tokens_enabled`,
`security.admin_token_allowed_networks` ni `security.mfa_required` (`403` `session_required`): un token no puede
quitarse sus propios límites; esos, desde la web con la sesión.

Token: **administración**

Cuerpo (`application/json`): datos binarios.

??? example "Ejemplo de petición"

    ```json
    {
      "app_name": "Archivo",
      "trash": {
        "keep_days": 60
      }
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | Los ajustes, como en `GET` — `settings`, `locked_by`, `origins` |
| `400` | No vale o está fijado: `error` y `field` — `error`, `field`, `name` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `403` | Como en el resto de la API de administración (`no_permission`, `admin_token_required`, `network_not_allowed`), o un ajuste que con un token no se cambia (`session_required`) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "settings": {
        "app_name": "Archivo",
        "trash": {
          "keep_days": 60
        }
      },
      "locked_by": {},
      "origins": {
        "app_name": "web",
        "trash.keep_days": "web"
      }
    }
    ```

## Servicio

Estado del servicio y conexión de aplicaciones.

### Lo que el servidor propone y obliga a una aplicación {#clientSettings}

`GET /api/v1/clients/{client}/settings`

Lo que el administrador pone en *Seguridad → VS Code* para las carpetas que sincronizan con este
servidor, ya resuelto para quien pregunta: lo de todo el mundo (`vscode.proposed`, `vscode.required`) y, por
encima, lo de sus grupos (`vscode.groups`, el primero de la lista que diga algo de cada ajuste). `proposed` es
lo que propone (el valor predeterminado: el de la persona manda sobre él) y `required` lo que obliga. Solo los ajustes
de cada carpeta de la extensión, con su forma. La extensión los pide al arrancar una carpeta y cada 10
minutos; `revision` cambia cuando cambian.

Token: **lectura**

| Parámetro | En | Descripción |
|---|---|---|
| `client` * | ruta | La aplicación: `vscode` (la extensión de Visual Studio Code). |

| Respuesta | Descripción |
|---|---|
| `200` | Lo que propone y obliga (vacíos = nada) — `client`, `server_id`, `user`, `servers`, `proposed`, `required`, `revision` |
| `401` | Sin token o no vale (revocado, caducado, cuenta desactivada: `X-StorageWeb-Reason`) — `error`, `field`, `name` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) — `error`, `field`, `name` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "client": "vscode",
      "server_id": "9f2c41d0a7b84e3c",
      "user": {
        "uid": "3f0b8a62-1c4d-4e8b-9a71-2d5c6e7f8a90",
        "username": "ana"
      },
      "servers": {
        "exclusive": false,
        "allowed_ids": []
      },
      "proposed": {
        "pollSeconds": 120
      },
      "required": {
        "exclude": [
          "*.tmp"
        ]
      },
      "revision": "3f2a9c0d1e4b5a67"
    }
    ```

### Estado del servicio {#health}

`GET /healthz`

Sin autenticación. Comprueba que la base de datos responde. Lo usa el healthcheck de Docker. No da la versión (sin sesión no se enseña). Mientras se restaura una copia de seguridad contesta `restoring` con un 200 (el resto de la web, 503): el proceso está vivo y un orquestador no debe reiniciarlo a mitad.

Token: **no hace falta**

| Respuesta | Descripción |
|---|---|
| `200` | Servicio operativo (`ok`), o restaurando una copia (`restoring`) — `status` |
| `503` | La base de datos no responde — `status`, `detail` |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "status": "ok"
    }
    ```

### Canjear la autorización de una aplicación {#connectToken}

`POST /connect/token`

Segundo paso de *conectar una aplicación iniciando sesión en el navegador* (OAuth con PKCE, la
extensión de VS Code): la aplicación abrió `/connect/<aplicación>?redirect_uri=…&challenge=…&state=…`
en el navegador, el usuario aceptó y volvió a la aplicación con `code`. Aquí lo canjea con el
`verifier` cuyo SHA-256 (base64url) era `challenge`, y recibe un token de API para ese equipo.
El código es de un solo uso (también si el canje falla) y caduca a los 5 minutos. Sin cookies ni CSRF:
el secreto es el verifier. Un canje fallido cuenta como infracción para el bloqueo de IPs. Solo para las
aplicaciones registradas en el servidor (`core/connect.py`).

Token: **no hace falta**

Cuerpo (`application/json`):

| Campo | Tipo | Descripción |
|---|---|---|
| `code` * | string | El `code` de la vuelta a la aplicación |
| `verifier` * | string | El secreto de la aplicación (43-128 caracteres, RFC 7636) |

??? example "Ejemplo de petición"

    ```json
    {
      "code": "Zk3uQm9vT1hWb2c",
      "verifier": "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    }
    ```

| Respuesta | Descripción |
|---|---|
| `200` | Token creado (cabecera `Cache-Control: no-store`) — `username`, `token`, `name`, `days` |
| `400` | Código no válido, caducado, ya usado o con otro verifier (`{"error": "invalid_grant"}`) |
| `403` | Los tokens de API están apagados (`security.api_tokens_enabled`) |

??? example "Ejemplo de respuesta (`200`)"

    ```json
    {
      "username": "ana",
      "token": "sw_LIOCsS7mQ2vXw9rT4yB8nKpZ",
      "name": "Visual Studio Code (PORTATIL-01)",
      "days": 90
    }
    ```

`*` = obligatorio.
