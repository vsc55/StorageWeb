# Códigos de error

Cuando StorageWeb deniega algo a un programa (la [unidad de red](../uso/unidad-de-red.md), la [extensión de VS Code](../uso/vscode.md), un script con un token de API), la respuesta lleva la cabecera **`X-StorageWeb-Reason`** con uno de estos códigos, para que el programa diga el motivo en vez de un error genérico. Los códigos no cambian de una versión a otra (los programas dependen de ellos); los nuevos se añaden al final. La extensión de VS Code los traduce en `clients/vscode/src/messages.js`.

| Código | Respuesta | Qué significa |
|---|---|---|
| `account_disabled` | 401 | El token o la contraseña son buenos, pero la cuenta está desactivada |
| `token_expired` | 401 | El token ha caducado (por su fecha o por `security.api_token_max_days`) |
| `token_disabled` | 401 | Un administrador dejó el token en pausa (*Personas → Sesiones y tokens → Tokens*): volverá a valer, con el mismo secreto, cuando lo active |
| `token_invalid` | 401 | El token no existe o está revocado (o se copió mal) |
| `tokens_disabled` | 401 | El servidor no admite tokens de API (`security.api_tokens_enabled`) |
| `password_not_allowed` | 401 | Se usó la contraseña de la cuenta y no se admite (`security.webdav_passwords_enabled`) |
| `mfa_requires_token` | 401 | La cuenta tiene verificación en dos pasos: solo valen tokens |
| `throttled` | 401 | Demasiados intentos fallidos: hay que esperar unos minutos |
| `signed_out` | 401 | (El JavaScript de la web) la sesión ha terminado |
| `ip_banned` | 403 | La IP está bloqueada (en todo o en ese servicio) |
| `read_only` | 403 | La carpeta es de solo lectura para esa persona, o la unidad de red es de solo lectura para todos (`security.webdav_read_only`) |
| `token_read_only` | 403 | El token solo permite leer |
| `no_permission` | 403 | Su rol no permite eso (subir, borrar…) |
| `admin_token_required` | 403 | La API de administración (`/api/v1/admin`) con un token que no es de administración, o con los tokens de administración apagados (`security.admin_tokens_enabled`) |
| `network_not_allowed` | 403 | Un token de administración desde una dirección fuera de `security.admin_token_allowed_networks`, o la unidad de red desde una fuera de `security.webdav_allowed_networks` |
| `session_required` | 403 | (API de administración) Ese ajuste no se cambia con un token, solo desde la web con la sesión: `security.admin_tokens_enabled`, `security.admin_token_allowed_networks` y `security.mfa_required` |
| `same_path` | 403 | `MOVE` o `COPY` sobre sí mismo (también con otras mayúsculas en Windows o SMB), dentro de sí mismo o encima de la carpeta que lo contiene |
| `finite_depth` | 403 | (Unidad de red) Esa carpeta no se lista entera de una vez (`PROPFIND` sin `Depth` o con `Depth: infinity`): está en una ubicación remota o tiene demasiados archivos. Hay que pedirla carpeta a carpeta, con `Depth: 1` |
| `locked` | 409 | (API de administración) Está en config.json o en el entorno: se cambia allí |
| `integrity_blocked` | 423 | El archivo cambió o apareció fuera de StorageWeb o ya no coincide con su huella ([Integridad](../administracion/seguridad/integridad.md#bloqueados)): nadie, tampoco un administrador, lo descarga, abre, cambia, mueve, copia ni borra hasta que un administrador lo libere. Un enlace para compartir no lo dice: contesta 404 con la página genérica y la referencia `Q423` |
| `in_use` | 423 | Alguien lo tiene abierto por la [unidad de red](../uso/unidad-de-red.md) (un bloqueo de WebDAV): el texto dice quién y hasta cuándo. Se puede cambiar cuando lo suelte. Un enlace para compartir no dice quién |
| `too_large` | 413 | Supera el tamaño máximo de archivo (`uploads.max_file_size_mb`) |
| `maintenance` | 503 | Se está restaurando una copia de seguridad: reintentar en un momento (`Retry-After`) |
| `service_closed` | 503 | Un administrador cerró ese servicio para todos (la unidad de red, la API o los enlaces para compartir; *Seguridad → Bloqueos*): el texto dice por qué y hasta cuándo; reintentar más tarde |
| `location_maintenance` | 503 | La ubicación donde está esa carpeta está en mantenimiento (*Sistema → Almacenamiento*): el texto dice por qué y hasta cuándo; reintentar más tarde |
| `location_unreachable` | 503 | La ubicación donde está esa carpeta [no responde](../administracion/sistema/ubicaciones.md#si-una-no-responde): las demás siguen igual. Reintentar pasados los segundos de `Retry-After` |

Una ruta a la que no se tiene acceso, o que no existe, es un 404 sin motivo (no se dice cuál de las dos). Una descarga larga que se corta a mitad (ver [Desactivar en lugar de eliminar](../administracion/personas/usuarios.md#desactivar-en-lugar-de-eliminar)) cierra la conexión antes de enviar todo el `Content-Length`.
