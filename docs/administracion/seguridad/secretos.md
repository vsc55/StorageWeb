# Secretos guardados

| Qué | Cómo se guarda |
|---|---|
| Contraseñas de los usuarios locales | Solo su hash (`scrypt`/`pbkdf2` de Werkzeug): no se pueden recuperar. |
| Tokens de API (extensión de VS Code, unidad de red, scripts) | Solo su hash SHA-256: el token completo solo lo ve quien lo crea, una vez. |
| Secretos de los ajustes guardados desde la web (lista de abajo) | **Cifrados** con AES-256-GCM en la base de datos (`enc:v1:…`). |
| La semilla de la aplicación de códigos de cada persona ([verificación en dos pasos](verificacion.md)) | Cifrada igual. |
| La dirección de cada [enlace para compartir](../acceso/enlaces.md) | Cifrada igual, para que su dueño la pueda volver a copiar, y aparte su hash, con el que se busca. |
| El token de la cuenta de Microsoft 365 que envía el correo ([Notificaciones](../sistema/notificaciones.md)) | Cifrado igual. |

Los secretos de los ajustes que se cifran son:

- los de los métodos de inicio de sesión: el `client_secret` de Entra ID y de los proveedores OpenID Connect, la contraseña de la cuenta de servicio de LDAP y, en SAML, la clave privada con la que StorageWeb se identifica;
- las contraseñas y claves de las ubicaciones remotas (S3, SMB, SFTP, FTP, Azure, WebDAV);
- las [credenciales guardadas](credenciales.md);
- los de las notificaciones: la contraseña del servidor de correo, el secreto de su aplicación de Entra ID, la dirección de Teams, el token de Telegram y la dirección y el secreto de firma del webhook;
- el token de las métricas.

La clave de cifrado es, por orden, la variable de entorno `STORAGEWEB_ENCRYPTION_KEY` (32 bytes en base64) o el archivo `<data_dir>/encryption.key` (`0600`), que se crea solo la primera vez. Es independiente de la `secret_key` de las sesiones. Quien se lleve solo la base de datos no puede leer los secretos; quien tenga además la clave, sí: es lo máximo que permite un servicio que tiene que usarlos. Un secreto se cifra al guardarlo en la web o con la API.

- **En `config.json`** o en una variable de entorno, un secreto se puede poner cifrado: `storageweb-admin secret-encrypt` pide el valor sin mostrarlo y escribe `enc:v1:…`, que se pone en su lugar. Lo que no empiece por `enc:v1:` se usa tal cual.
- **Copias de seguridad:** incluyen la clave, así que siguen siendo un archivo sensible (`0600`; guárdalas cifradas). Al restaurar una copia en otro servidor, sus secretos se vuelven a cifrar con la clave de ese servidor, menos la dirección de los enlaces para compartir: siguen funcionando, pero ya no se puede volver a copiar.
- **Si la clave se ha podido filtrar:** con el servicio parado, `storageweb-admin encryption-key-rotate` crea una nueva y vuelve a cifrar los secretos (`encryption_key_rotated` en la auditoría), también menos la dirección de los enlaces. Si la clave viene de `STORAGEWEB_ENCRYPTION_KEY`, el comando escribe la nueva para que la pongas en la variable. Los secretos cifrados de `config.json` hay que volver a cifrarlos con `secret-encrypt`.
- Si la clave no es la que cifró un secreto (por ejemplo, se borró `encryption.key`), ese secreto se ignora y queda en el registro del servicio. Los de los ajustes se vuelven a escribir en la web. Los demás no se pueden escribir: quien tenía la verificación en dos pasos con la aplicación la configura otra vez (un administrador se la [restablece](verificacion.md)), los enlaces siguen funcionando pero ya no se puede copiar su dirección y la cuenta de Microsoft 365 hay que conectarla de nuevo.
