# Secretos guardados

| Qué | Cómo se guarda |
|---|---|
| Contraseñas de los usuarios locales | Solo su hash (`scrypt`/`pbkdf2` de Werkzeug): no se pueden recuperar. |
| Tokens de API (extensión de VS Code, unidad de red, scripts) | Solo su hash SHA-256: el token completo solo lo ve quien lo crea, una vez. |
| Secretos de los ajustes guardados desde la web: el `client_secret` de Entra ID, las contraseñas y claves de las ubicaciones remotas (S3, SMB, SFTP, FTP, Azure, WebDAV), las [credenciales guardadas](credenciales.md) y el token de las métricas | **Cifrados** con AES-256-GCM en la base de datos (`enc:v1:…`). |

La clave de cifrado es, por orden, la variable de entorno `STORAGEWEB_ENCRYPTION_KEY` (32 bytes en base64) o el archivo `<data_dir>/encryption.key` (`0600`), que se crea solo la primera vez. Es independiente de la `secret_key` de las sesiones. Quien se lleve solo la base de datos no puede leer los secretos; quien tenga además la clave, sí: es lo máximo que permite un servicio que tiene que usarlos. Los secretos que ya hubiera guardados en claro se cifran solos al arrancar.

- **En `config.json`** o en una variable de entorno, un secreto se puede poner cifrado: `storageweb-admin secret-encrypt` pide el valor sin mostrarlo y escribe `enc:v1:…`, que se pone en su lugar. Lo que no empiece por `enc:v1:` se usa tal cual.
- **Copias de seguridad:** incluyen la clave, así que siguen siendo un archivo sensible (`0600`; guárdalas cifradas). Al restaurar una copia en otro servidor, sus secretos se vuelven a cifrar con la clave de ese servidor.
- **Si la clave se ha podido filtrar:** con el servicio parado, `storageweb-admin encryption-key-rotate` crea una nueva y vuelve a cifrar todo (`encryption_key_rotated` en la auditoría). Si la clave viene de `STORAGEWEB_ENCRYPTION_KEY`, el comando escribe la nueva para que la pongas en la variable. Los secretos cifrados de `config.json` hay que volver a cifrarlos con `secret-encrypt`.
- Si la clave no es la que cifró un secreto (por ejemplo, se borró `encryption.key`), ese secreto se ignora y queda en el registro del servicio: vuelve a escribirlo en la web.
