# Sesiones y tokens de API

- *Personas → Sesiones y tokens* muestra quién ha iniciado sesión (navegador, IP, última actividad) y todos los tokens de API; arriba, cuántas sesiones hay, de cuántas personas y cuántas son de administradores. Puedes cerrar una sesión, todas las de un usuario o todas menos la tuya, y revocar tokens. Desde el servidor: `storageweb-admin sessions-close <usuario>` o `--all`.
- Cada usuario ve las suyas en *Mi perfil → Seguridad* y puede cerrar las demás. Cambiar la contraseña cierra las otras sesiones.
- Los tokens de API se crean en *Mi perfil → Tokens de API*. Solo sirven para listar, descargar y subir archivos; nunca para la administración ni el perfil. Se desactivan para todos con `security.api_tokens_enabled = false` (también se desactiva entonces *conectar aplicaciones desde el navegador*, `/connect`, con el que la extensión de VS Code consigue su token). Cada aplicación conectada así deja en la auditoría `app_authorized` y `api_token_created`. Con `security.api_token_max_days` (*Seguridad → [API y WebDAV](../seguridad/aplicaciones.md)*) los tokens duran como mucho esos días: no se pueden crear sin caducidad ni más largos, al rotarlos o conectar una aplicación se recortan, y los que ya existían dejan de valer al cumplir ese tiempo desde que se crearon. El *Resumen* avisa de los tokens que siguen valiendo pero nadie usa desde hace más de 90 días: es mejor revocarlos. Cada usuario puede **rotar** sus tokens (secreto nuevo, el anterior deja de valer; `api_token_rotated`); el administrador solo puede revocarlos, para no ver nunca el secreto de otro.

![Personas → Sesiones y tokens: sesiones abiertas y tokens de API](../../img/admin/sesiones.webp)

Lo que puede hacer un programa con un token, con ejemplos, en [Programas y scripts (API)](../../uso/api.md); cada operación, en la [referencia de la API](../../referencia/api.md).

```bash
TOKEN=sw_…
API=https://files.midominio.com/api/v1
curl -H "Authorization: Bearer $TOKEN" "$API/files/home/"                       # la carpeta, en JSON
curl -H "Authorization: Bearer $TOKEN" -o informe.pdf "$API/content/home/informe.pdf"
curl -H "Authorization: Bearer $TOKEN" -F files=@informe.pdf "$API/files/home/"  # alcance de escritura
```
