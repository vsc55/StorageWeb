# Qué permiso pide cada acción

Qué necesita una persona para hacer cada cosa. Vale igual en la web, la [API](api.md), la unidad de red (WebDAV) y la extensión de VS Code: lo comprueba el servidor en cada petición, no la interfaz. Qué lleva cada rol y cómo se crean los propios está en [Roles y permisos](../administracion/personas/roles.md).

## Los permisos

| Clave | Permiso | `admin` | `user` (predeterminado) | Queda en una carpeta de solo lectura | Queda con un token de solo lectura |
|---|---|---|---|---|---|
| `download` | Descargar | ✔ | ✔ | ✔ | ✔ |
| `upload` | Subir archivos | ✔ | ✔ | ✘ | ✘ |
| `mkdir` | Crear carpetas | ✔ | ✔ | ✘ | ✘ |
| `rename` | Renombrar | ✔ | ✘ | ✘ | ✘ |
| `delete` | Eliminar | ✔ | ✘ | ✘ | ✘ |
| `edit` | Editar archivos de texto | ✔ | ✘ | ✘ | ✘ |
| `share_links` | Compartir con enlaces | ✔ | ✘ | ✔ | ✘ |
| `view_trash` | Ver la papelera | ✔ | ✘ | ✘ | ✘ |
| `download_quarantined` | Descargar lo que está en cuarentena | ✘ | ✘ | ✔ | ✘ |

El rol `none` (*Sin permisos*) no lleva ninguno.

## Cómo se calcula lo que puede hacer alguien

1. **Se suman** los permisos de su rol y los de los roles de sus grupos.
2. **Se quitan** los que la carpeta no admite: en una de solo lectura quedan los de la tabla, también para un administrador.
3. **Se quitan** los que no admite el token, si la petición lleva uno. Uno de *Lectura* deja solo `download`; los de *Lectura y escritura* y *Administración*, todos los de su dueño.

Antes de todo eso hace falta **tener acceso a la carpeta**: sin él, para esa persona no existe. Un token de un administrador que no sea de *Administración* actúa con sus permisos sobre los archivos, pero sin sus poderes de administrador.

## Archivos y carpetas

| Acción | Permiso |
|---|---|
| Ver qué hay en una carpeta, buscar por el nombre, *Recientes* y favoritos | Ninguno: basta con tener acceso a la carpeta |
| Buscar **dentro** de los archivos | `download` |
| Abrir en el visor, ver la miniatura, descargar, descargar varios en un ZIP | `download` |
| Editar un archivo de texto en la web | `download` y `edit` |
| Subir un archivo | `upload` |
| Subir una carpeta con subcarpetas que aún no existen | `upload` y `mkdir` |
| Sustituir un archivo al subirlo por la API o la unidad de red | `upload` y `delete` |
| Crear una carpeta | `mkdir` |
| Renombrar, o mover dentro de la misma carpeta de StorageWeb | `rename` |
| Mover a otra carpeta de StorageWeb | `download` y `delete` en la de origen, `upload` en la de destino |
| Copiar | `download` en la de origen, `upload` en la de destino |
| Reemplazar lo que ya hay al mover o copiar | Lo anterior y, además, `delete` en la de destino |
| Eliminar, o quitar duplicados | `delete` en cada carpeta de la que se elimina algo |
| Descargar algo que está [en cuarentena](../administracion/seguridad/integridad.md) | Ser administrador **y** tener `download_quarantined`. Solo desde la web y archivo a archivo: ni ZIP, ni visor, ni token |

## Papelera

| Acción | Permiso |
|---|---|
| Ver lo eliminado | `view_trash`: lo de la carpeta personal propia y lo que uno mismo eliminó en las compartidas. Un administrador, todo |
| Descargar algo de la papelera | `view_trash` y `download` |
| Restaurar | `view_trash` y `upload`; además `mkdir` si hay que volver a crear su carpeta, y `delete` si sustituye a algo |
| Eliminar para siempre desde la papelera, o vaciarla | `view_trash` |
| Eliminar para siempre **sin pasar** por la papelera | `delete` y `view_trash` (o ser administrador) |

En una carpeta de solo lectura no se restaura.

## Enlaces para compartir

| Acción | Permiso |
|---|---|
| Crear un enlace para ver y descargar | `share_links` y `download` |
| Crear un buzón (solo subir) | `share_links` y `upload`, y que los buzones estén encendidos (`links.drop_boxes_enabled`) |
| Cambiar o revocar un enlace | Ser quien lo creó, o administrador |
| Usar un enlace | Ninguno, pero **en cada uso** se mira si quien lo creó sigue pudiendo: si pierde el permiso o el acceso, el enlace deja de funcionar |

## Administración

No hay administración parcial: se tiene toda o ninguna.

| Acción | Qué hace falta |
|---|---|
| Entrar en *Resumen*, *Personas*, *Acceso*, *Seguridad* y *Sistema* | Rol `admin` |
| Lanzar tareas de mantenimiento o vaciar el índice de búsqueda | Rol `admin` |
| Usar la API de administración (`/api/v1/admin/…`) | La sesión de un administrador, o un token suyo de *Administración*: tienen que estar permitidos (`security.admin_tokens_enabled`) y llegar desde una de sus redes (`security.admin_token_allowed_networks`) |
| Leer `/metrics` | Ningún rol: su token o una red permitida; sin configurar ninguno, solo desde el propio servidor ([Monitorización](../administracion/sistema/monitorizacion.md)) |

Una [cuenta de servicio](../administracion/personas/sesiones.md#para-una-cuenta-de-servicio) nunca puede ser administradora.

## Cuando falta un permiso

La web no enseña los botones de lo que no se puede hacer. La API responde `403` con el motivo en la cabecera `X-StorageWeb-Reason` ([Códigos de error](codigos-de-error.md)): la carpeta es de solo lectura, el token no llega o a la persona le falta el permiso.
