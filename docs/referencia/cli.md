<!-- Generado por tools/gen_docs.py: no editar a mano -->

# Referencia de la CLI

Comando `storageweb` (también `python -m storageweb`). En un servidor instalado con paquetes, usa `sudo storageweb-admin <comando>`, que lo ejecuta como el usuario del servicio y con `/etc/storageweb/config.json`.

```text
storageweb [--config RUTA] <comando> [opciones]
```

## Opciones globales

| Opción | Descripción |
|---|---|
| `--config` `RUTA` | Ruta a config.json (predeterminado: $STORAGEWEB_CONFIG, luego /etc/storageweb/config.json) |

## Comandos

| Comando | Descripción |
|---|---|
| [`serve`](#serve) | Arranca el servidor web |
| [`service`](#service) | Servicio de Windows: instalar, quitar, arrancar, parar o ver su estado |
| [`db-init`](#db-init) | Crea la base de datos o aplica las migraciones pendientes |
| [`db-copy`](#db-copy) | Copia la base de datos a otro sitio, también de SQLite a un servidor o al revés (con el servicio parado) |
| [`user-create`](#user-create) | Crea un usuario (local, si no se dice otro método) |
| [`user-password`](#user-password) | Cambia la contraseña de un usuario local |
| [`user-update`](#user-update) | Modifica rol, grupos, carpeta, idioma o estado de un usuario |
| [`user-delete`](#user-delete) | Elimina un usuario (no borra sus archivos) |
| [`user-list`](#user-list) | Lista usuarios |
| [`user-exists`](#user-exists) | Código de salida 0 si el usuario existe, 1 si no |
| [`audit-list`](#audit-list) | Muestra el registro de auditoría |
| [`config-check`](#config-check) | Valida la configuración y avisa si no hay ningún administrador |
| [`settings-reset`](#settings-reset) | Descartar los ajustes guardados desde la web y volver a los valores predeterminados |
| [`ip-list`](#ip-list) | Lista las direcciones IP bloqueadas y permitidas |
| [`ip-unban`](#ip-unban) | Desbloquea una IP o red (rescate si te has bloqueado) |
| [`ip-allow`](#ip-allow) | Añade una IP o red a la lista de permitidas (nunca se bloquea) |
| [`sessions-close`](#sessions-close) | Cierra las sesiones abiertas de un usuario (o de todos) |
| [`throttle-remove`](#throttle-remove) | Dejar que una dirección o una cuenta frenadas por intentos fallidos vuelvan a intentarlo (rescate) |
| [`mfa-reset`](#mfa-reset) | Quitar la verificación en dos pasos de un usuario (perdió el móvil y los códigos de recuperación) |
| [`mfa-status`](#mfa-status) | Listar qué cuentas tienen la verificación en dos pasos |
| [`common-passwords`](#common-passwords) | Ver, descargar o cambiar la lista de contraseñas comunes |
| [`backup-create`](#backup-create) | Copia de seguridad de la base de datos, config.json y secret_key |
| [`backup-list`](#backup-list) | Lista las copias de seguridad de una carpeta |
| [`backup-restore`](#backup-restore) | Restaura una copia (con el servicio parado) |
| [`secret-encrypt`](#secret-encrypt) | Cifrar un secreto para ponerlo en config.json o en una variable de entorno |
| [`encryption-key-rotate`](#encryption-key-rotate) | Crear una clave nueva para los secretos guardados y volver a cifrarlos (con el servicio parado) |

### `serve` {#serve}

Arranca el servidor web.

```text
storageweb serve [--host HOST] [--port PORT] [--dev] [--no-reload]
```

| Argumento | Descripción |
|---|---|
| `--host` `HOST` | Sobrescribe server.host |
| `--port` `PORT` | Sobrescribe server.port |
| `--dev` | Desarrollo: depurador y recarga automática |
| `--no-reload` | Con --dev, sin recarga (para depurar) |

### `service` {#service}

Servicio de Windows: instalar, quitar, arrancar, parar o ver su estado.

```text
storageweb service <action> [--name NAME] [--account ACCOUNT]
```

| Argumento | Descripción |
|---|---|
| `action` | install, remove, start, stop o status Valores: `install`, `remove`, `start`, `stop`, `status`. |
| `--name` `NAME` | Nombre del servicio (predeterminado: StorageWeb) Predeterminado: `StorageWeb`. |
| `--account` `ACCOUNT` | Cuenta que lo ejecuta: «virtual» (predeterminado: NT SERVICE\<nombre>, con acceso solo a las carpetas que necesita) o LocalSystem (acceso total al equipo) Valores: `virtual`, `LocalSystem`. Predeterminado: `virtual`. |

### `db-init` {#db-init}

Crea la base de datos o aplica las migraciones pendientes.

```text
storageweb db-init
```


### `db-copy` {#db-copy}

Copia la base de datos a otro sitio, también de SQLite a un servidor o al revés (con el servicio parado).

```text
storageweb db-copy <target> [--dry-run] [--password-stdin]
```

| Argumento | Descripción |
|---|---|
| `target` | Adónde se copia: la ruta de un archivo, postgresql://usuario@servidor/base o mysql://usuario@servidor/base |
| `--dry-run` | Solo comprueba que se puede, sin copiar nada |
| `--password-stdin` | Lee la contraseña del servidor de la entrada estándar |

### `user-create` {#user-create}

Crea un usuario (local, si no se dice otro método).

```text
storageweb user-create <username> [--source SOURCE] [--role ROLE] [--password PASSWORD] [--password-stdin] [--display-name DISPLAY_NAME] [--email EMAIL] [--groups GROUPS] [--home-path HOME_PATH]
```

| Argumento | Descripción |
|---|---|
| `username` | Nombre de usuario (para Entra ID, el UPN: juan@contoso.com) |
| `--source` `SOURCE` | Método de inicio de sesión de la cuenta (predeterminado: el primero que guarda la contraseña aquí: local). Con los demás, el usuario se da de alta antes y se vincula en su primer inicio de sesión. Valores: local, pam, service (la cuenta de un programa: sin contraseña, solo tokens de API) o la clave de un proveedor OAuth2 / OIDC (oidc-<uid>). |
| `--role` `ROLE` | Rol del usuario: admin, user o la clave de un rol (predeterminado: el de las cuentas nuevas) |
| `--password` `PASSWORD` | Contraseña (evítalo: queda en el historial; mejor que la pregunte) |
| `--password-stdin` | Lee la contraseña de la entrada estándar |
| `--display-name` `DISPLAY_NAME` | Nombre visible |
| `--email` `EMAIL` | Correo electrónico |
| `--groups` `GROUPS` | Grupos separados por comas (dan acceso a carpetas compartidas) |
| `--home-path` `HOME_PATH` | Carpeta personal propia (predeterminado: storage.home_template) |

### `user-password` {#user-password}

Cambia la contraseña de un usuario local.

```text
storageweb user-password <username> [--password PASSWORD] [--password-stdin]
```

| Argumento | Descripción |
|---|---|
| `username` | Usuario |
| `--password` `PASSWORD` | Nueva contraseña (si se omite, se pregunta) |
| `--password-stdin` | Lee la contraseña de la entrada estándar |

### `user-update` {#user-update}

Modifica rol, grupos, carpeta, idioma o estado de un usuario.

```text
storageweb user-update <username> [--role ROLE] [--groups GROUPS] [--home-path HOME_PATH] [--display-name DISPLAY_NAME] [--email EMAIL] [--locale LOCALE] [--enable] [--disable]
```

| Argumento | Descripción |
|---|---|
| `username` | Usuario |
| `--role` `ROLE` | Rol nuevo: admin, user o la clave de un rol |
| `--groups` `GROUPS` | Grupos separados por comas (sustituye los actuales) |
| `--home-path` `HOME_PATH` | Carpeta personal; '' para volver a storage.home_template |
| `--display-name` `DISPLAY_NAME` | Nombre visible |
| `--email` `EMAIL` | Correo electrónico |
| `--locale` `LOCALE` | Idioma preferido de la interfaz Valores: `en`, `es`. |
| `--enable` | Activa la cuenta |
| `--disable` | Desactiva la cuenta |

### `user-delete` {#user-delete}

Elimina un usuario (no borra sus archivos).

```text
storageweb user-delete <username>
```

| Argumento | Descripción |
|---|---|
| `username` | Usuario |

### `user-list` {#user-list}

Lista usuarios.

```text
storageweb user-list
```


### `user-exists` {#user-exists}

Código de salida 0 si el usuario existe, 1 si no.

```text
storageweb user-exists <username>
```

| Argumento | Descripción |
|---|---|
| `username` | Usuario |

### `audit-list` {#audit-list}

Muestra el registro de auditoría.

```text
storageweb audit-list [--limit LIMIT] [--username USERNAME] [--level LEVEL]
```

| Argumento | Descripción |
|---|---|
| `--limit` `LIMIT` | Número máximo de entradas Predeterminado: `50`. |
| `--username` `USERNAME` | Filtra por usuario |
| `--level` `LEVEL` | Solo desde este nivel hacia arriba Valores: `debug`, `info`, `warning`, `error`, `critical`. |

### `config-check` {#config-check}

Valida la configuración y avisa si no hay ningún administrador.

```text
storageweb config-check
```


### `settings-reset` {#settings-reset}

Descartar los ajustes guardados desde la web y volver a los valores predeterminados.

```text
storageweb settings-reset
```


### `ip-list` {#ip-list}

Lista las direcciones IP bloqueadas y permitidas.

```text
storageweb ip-list
```


### `ip-unban` {#ip-unban}

Desbloquea una IP o red (rescate si te has bloqueado).

```text
storageweb ip-unban [<network>] [--all]
```

| Argumento | Descripción |
|---|---|
| `network` | Dirección IP o red (CIDR) |
| `--all` | Quitar todos los bloqueos |

### `ip-allow` {#ip-allow}

Añade una IP o red a la lista de permitidas (nunca se bloquea).

```text
storageweb ip-allow <network> [--note NOTE]
```

| Argumento | Descripción |
|---|---|
| `network` | Dirección IP o red (CIDR) |
| `--note` `NOTE` | Nota |

### `sessions-close` {#sessions-close}

Cierra las sesiones abiertas de un usuario (o de todos).

```text
storageweb sessions-close [<username>] [--all]
```

| Argumento | Descripción |
|---|---|
| `username` | Usuario |
| `--all` | Cerrar todas las sesiones |

### `throttle-remove` {#throttle-remove}

Dejar que una dirección o una cuenta frenadas por intentos fallidos vuelvan a intentarlo (rescate).

```text
storageweb throttle-remove [<target>] [--all]
```

| Argumento | Descripción |
|---|---|
| `target` | Dirección IP o nombre de la cuenta |
| `--all` | Olvidar todos los intentos fallidos |

### `mfa-reset` {#mfa-reset}

Quitar la verificación en dos pasos de un usuario (perdió el móvil y los códigos de recuperación).

```text
storageweb mfa-reset <username>
```

| Argumento | Descripción |
|---|---|
| `username` |  |

### `mfa-status` {#mfa-status}

Listar qué cuentas tienen la verificación en dos pasos.

```text
storageweb mfa-status
```


### `common-passwords` {#common-passwords}

Ver, descargar o cambiar la lista de contraseñas comunes.

```text
storageweb common-passwords [--download] [--file FILE] [--reset] [--url URL]
```

| Argumento | Descripción |
|---|---|
| `--download` | Descargarla de security.password_common_urls (o de --url) como lista propia |
| `--file` `FILE` | Usar este archivo de texto (una contraseña por línea) como lista propia |
| `--reset` | Eliminar la lista propia: vuelve a usarse la de serie |
| `--url` `URL` | Dirección de la que descargarla (en lugar del ajuste); se puede repetir |

### `backup-create` {#backup-create}

Copia de seguridad de la base de datos, config.json y secret_key.

```text
storageweb backup-create [--folder FOLDER] [--scheduled] [--keep N] [--no-offsite]
```

| Argumento | Descripción |
|---|---|
| `--folder` `FOLDER` | Carpeta de destino (predeterminado: <data_dir>/backups) |
| `--scheduled` | Para cron o un temporizador: cuenta como copia automática y elimina las que la retención de los ajustes ya no guarda |
| `--keep` `N` | Como --scheduled, pero guarda solo las N más recientes en vez de seguir los ajustes |
| `--no-offsite` | No enviarla fuera del servidor aunque maintenance.offsite_location esté configurado |

### `backup-list` {#backup-list}

Lista las copias de seguridad de una carpeta.

```text
storageweb backup-list [--folder FOLDER]
```

| Argumento | Descripción |
|---|---|
| `--folder` `FOLDER` | Carpeta de copias (predeterminado: <data_dir>/backups) |

### `backup-restore` {#backup-restore}

Restaura una copia (con el servicio parado).

```text
storageweb backup-restore <archive> [--force] [--config-to CONFIG_TO]
```

| Argumento | Descripción |
|---|---|
| `archive` | Archivo storageweb-backup-*.tar.gz |
| `--force` | Reemplaza la base de datos existente (antes guarda una copia .before-restore-*) |
| `--config-to` `CONFIG_TO` | Escribe el config.json de la copia en esta ruta |

### `secret-encrypt` {#secret-encrypt}

Cifrar un secreto para ponerlo en config.json o en una variable de entorno.

```text
storageweb secret-encrypt [--value VALUE]
```

| Argumento | Descripción |
|---|---|
| `--value` `VALUE` | El secreto (si falta, se pide sin mostrarlo) |

### `encryption-key-rotate` {#encryption-key-rotate}

Crear una clave nueva para los secretos guardados y volver a cifrarlos (con el servicio parado).

```text
storageweb encryption-key-rotate
```

