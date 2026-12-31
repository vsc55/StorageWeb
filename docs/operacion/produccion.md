# Lista para producción

## Lista de comprobación

- [ ] **HTTPS** con un proxy inverso ([nginx, Apache o Caddy](../instalacion/https.md)) y `session.cookie_secure = true`.
- [ ] El proxy solo acepta TLS 1.2 y 1.3, no anuncia su versión y quita la cabecera `X-Forwarded-Prefix` que mande el cliente (las plantillas de [nginx, Apache y Caddy](../instalacion/https.md) ya lo hacen).
- [ ] `server.host = 127.0.0.1` y `server.behind_proxy = true`, de modo que la aplicación solo sea accesible a través del proxy.
- [ ] El cortafuegos solo expone 443 (y 80 para la redirección). El 8080 no debe ser accesible desde fuera. Hacia fuera, solo lo que use el servidor: la lista está en [Integraciones](../arquitectura/integraciones.md#de-un-vistazo).
- [ ] `/etc/storageweb/config.json` en `root:storageweb 0640`. Si pones secretos en él (el `client_secret`, contraseñas de ubicaciones), cífralos con `storageweb-admin secret-encrypt` o pásalos por variables de entorno.
- [ ] `<data_dir>/encryption.key` y `<data_dir>/secret_key` solo legibles por el servicio (`0600`, los crea así).
- [ ] La carpeta de datos, en un [disco del propio servidor](../referencia/rutas.md#la-base-de-datos-en-un-disco-del-servidor), no en uno de red. Si la base de datos está en [un servidor](../instalacion/base-de-datos.md), con TLS y su contraseña en una variable de entorno o cifrada.
- [ ] Al menos un admin con una contraseña larga y **verificación en dos pasos** (`security.mfa_required = admins`), o solo admins de Entra ID con el MFA de Microsoft.
- [ ] *Rechazar las contraseñas comunes* encendido (`security.password_reject_common`, de forma predeterminada).
- [ ] *Seguridad → Estado de la seguridad* sin nada «A corregir», y la comprobación automática de *Seguridad → Vulnerabilidades* encendida (de forma predeterminada, cada 24 horas) o, en un servidor sin salida a internet, *Comprobar ahora* de vez en cuando desde otro que la tenga, y actualizar lo que salga con avisos.
- [ ] Entra ID: *Assignment required* y App Roles; anota la caducidad del `client_secret`.
- [ ] [Copias programadas](../administracion/sistema/copias.md#programar-las-copias), también [fuera del servidor](../administracion/sistema/copias.md#copia-fuera-del-servidor), y la [recuperación ensayada](recuperacion.md#ensayalo).
- [ ] La auditoría se revisa periódicamente (*Seguridad → Auditoría* o `storageweb-admin audit-list`).
- [ ] Actualizaciones del sistema y de StorageWeb al día.
- [ ] *Acceso → Enlaces para compartir* con una caducidad máxima (predeterminado: 30 días) y, si lo que se comparte es delicado, contraseña obligatoria; o los enlaces apagados si no se usan.
- [ ] *Sistema → Almacenamiento → Disco del servidor → Permitidas* con las carpetas de datos, fijadas en el `config.json`: así un administrador de la web no puede publicar otras carpetas del servidor ni recorrerlas con *Examinar*.
- [ ] Límites ajustados: `uploads.max_file_size_mb`, `security.ip_max_failures` (por IP), `security.account_max_failures` (por cuenta), `client_max_body_size`.

## Qué protege StorageWeb

| Riesgo | Control |
|---|---|
| Robo de sesión | Cookie `HttpOnly`, `Secure` y `SameSite=Lax`, firmada con `secret_key`; caducidad configurable |
| CSRF | Token por sesión en todos los POST/PUT/DELETE |
| Fuerza bruta | Bloqueo temporal por IP; por cuenta, **esperas que se doblan** y bloqueo al final (ver [Intentos fallidos](../administracion/seguridad/intentos.md#intentos-fallidos)); **bloqueo automático de IPs** con muchas infracciones; comparación en tiempo constante |
| Sesiones robadas o abandonadas | Sesiones registradas en el servidor: se ven y se cierran en *Personas → Sesiones y tokens*; desactivar un usuario o cambiarle la contraseña las cierra todas |
| Scripts con la contraseña | Tokens de API personales (`sw_…`) con alcance de lectura o de lectura y escritura, caducidad y revocación; solo se guarda su hash |
| Robo de la base de datos | Contraseñas y tokens de API solo como hash; los secretos de los ajustes, **cifrados** (ver abajo) |
| Salir de la carpeta asignada | Se rechazan `..`, rutas absolutas y symlinks que salen de la raíz; se comprueba en cada petición |
| Publicar o recorrer cualquier carpeta del servidor | *Carpetas del servidor permitidas* (`storage.allowed_folders`): las carpetas en el disco y el selector *Examinar* solo dentro de ellas; el selector nunca lista rutas de red y solo contesta a la propia página (token CSRF) |
| Nombres de archivo maliciosos | Saneado, que conserva acentos, rechaza nombres reservados de Windows y limita a 255 bytes |
| XSS / clickjacking | Plantillas con escape automático, CSP sin `unsafe-inline`, `X-Frame-Options: DENY`, `nosniff` |
| Escalada en el servidor | Usuario sin privilegios, systemd con `NoNewPrivileges`, `ProtectSystem=strict`, `PrivateTmp` y `UMask=0007` |
| Tokens SSO falsificados | `state`, `nonce`, PKCE y validación de `iss`, `aud`, `exp` y `tid` |
| Suplantación entre orígenes | Una cuenta de Entra nunca se vincula a una local con el mismo nombre |

## Lo que NO hace (todavía)

Conviene saberlo para cubrirlo por otros medios:

- **Antivirus:** no analiza los archivos subidos. Usa ClamAV sobre `/srv/storageweb` si lo necesitas.
- **Cifrado en reposo de los archivos:** usa cifrado de disco (LUKS) o del sistema de archivos. (Los secretos de los ajustes sí se cifran, ver arriba.)
- **Caducidad del cambio de rol:** un usuario desactivado pierde la sesión en su siguiente petición. Un cambio de rol se aplica también en la siguiente petición.

El análisis completo está en el [modelo de seguridad](../arquitectura/seguridad.md). Para informar de una vulnerabilidad, consulta la [política de seguridad](../proyecto/seguridad.md).
