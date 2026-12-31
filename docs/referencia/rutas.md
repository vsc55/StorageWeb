# Rutas y variables de entorno

## Rutas por tipo de instalación

| | deb / rpm / `install.sh` | Gentoo | Docker | Windows² | Desarrollo |
|---|---|---|---|---|---|
| Ejecutable | `/opt/storageweb/venv/bin/storageweb` | `/usr/bin/storageweb` | `storageweb` (en el `PATH`) | `C:\StorageWeb\venv\Scripts\storageweb` | `.venv/…/storageweb` |
| CLI como servicio | `/usr/bin/storageweb-admin`¹ | `/usr/bin/storageweb-admin` | `docker exec … storageweb` | El ejecutable, con `--config` | — |
| Configuración | `/etc/storageweb/config.json` | `/etc/storageweb/config.json` | `/data/config.json` | `C:\StorageWeb\config.json` | `config/config.dev.json` |
| **Datos** (`data_dir`) | `/var/lib/storageweb/` | `/var/lib/storageweb/` | `/data/db/` | `C:\StorageWeb\data\` | `.dev/data/` |
| Archivos | `/srv/storageweb/{homes,shared,public}` | igual | `/data/files/` | Donde diga `config.json` | `.dev/` |
| Servicio | `storageweb.service`, `storageweb-backup.{service,timer}` | igual + OpenRC `storageweb` | — | `StorageWeb` | — |
| [Registro](../operacion/registros.md) | journald | journald u `/var/log/storageweb/` | `docker logs` | `C:\StorageWeb\data\logs\` | consola |
| Ejemplos | `/usr/share/storageweb/` | igual | — | — | `config/` |

¹ Con `install.sh` se instala en `/usr/local/bin/storageweb-admin`.
² Las de la [guía de Windows](../instalacion/windows.md): se eligen al instalarlo.

## Qué hay en la carpeta de datos

Dentro de `data_dir`, igual en todas las instalaciones:

| Archivo o carpeta | Qué es | Va en la [copia](../administracion/sistema/copias.md) |
|---|---|---|
| `storageweb.db` | La base de datos (se puede mover con `database`) | Sí |
| `storageweb-finder.db` | El [índice de *Buscar*](../administracion/sistema/buscador.md) y las huellas de *Integridad*. Siempre junto a la base de datos y con su nombre: si `database` es `/datos/web.db`, `/datos/web-finder.db` | Sí |
| `storageweb-shared.db` | Solo con [varios procesos](../instalacion/configuracion.md#varios-procesos): lo que se cuentan entre ellos. Se hace de nuevo en cada arranque | No |
| `secret_key` | La clave que firma las sesiones, si no se fija en `config.json` | Sí |
| `encryption.key` | La [clave que cifra los secretos](../administracion/seguridad/secretos.md), si no se fija en `STORAGEWEB_ENCRYPTION_KEY` | Sí |
| `authorities.pem` | Solo en Windows y con la base de datos en un [servidor PostgreSQL](../instalacion/base-de-datos.md): los certificados de autoridades de Windows, para comprobar el suyo. Se rehace solo | No |
| `backups/` | Las copias. Cada una lleva al lado su `<copia>.tar.gz.json`, con sus metadatos | — |
| `branding/` | El logo y las fotos de *Sistema → Apariencia* | **No** |
| `common_passwords.txt` | La lista propia de contraseñas comunes, si la hay | **No** |
| `vsix/` | La extensión de VS Code que se ofrece para descargar | **No** |
| `uploads/` | Lo que se está recibiendo, si pasa de 1 MB, y las subidas en curso a una ubicación remota | No |
| `thumbnails/` | Las miniaturas: se rehacen solas | No |
| `cache/` | Las plantillas compiladas: se rehacen solas | No |
| `logs/` | El registro, solo como servicio de Windows | No |

### La base de datos, en un disco del servidor

`storageweb.db` y `storageweb-finder.db` tienen que estar en un disco del propio equipo. SQLite reparte entre sus conexiones un trozo de memoria (`storageweb.db-shm`), y [eso no funciona en un disco de red](https://www.sqlite.org/wal.html): la base de datos se puede estropear. Vale para NFS, SMB, SSHFS y, en Docker Desktop, para una carpeta de Windows montada en el contenedor: usa un volumen.

En un disco SMB montado en Linux, StorageWeb no arranca y dice por qué. En los demás arranca igual, pero lo avisa en el Resumen y en *Sistema → Información → Base de datos*. Para cambiarla de sitio: para el servicio, mueve los dos archivos, pon la ruta nueva en `database` y arráncalo. Las carpetas personales, las compartidas y las copias sí pueden estar en la red.

Con la base de datos en [un servidor](../instalacion/base-de-datos.md) no hay `storageweb.db`, pero el índice de *Buscar* y lo que comparten los [procesos](../instalacion/configuracion.md#varios-procesos) siguen en archivos de la carpeta de datos: vale lo mismo.

## Archivos temporales

- `.sw-upload-<id>.part`: subidas por partes en curso, en la carpeta de destino. Se ocultan en el listado y se borran a las 24 h de inactividad (`uploads.keep_unused_hours`): lo hace la tarea *Subidas a medias*, cada hora, y también quien empieza otra subida.
- `storageweb.db-wal` y `storageweb.db-shm` (y los mismos de `storageweb-finder.db`): archivos de SQLite en modo WAL. No los borres con el servicio en marcha.
- `storageweb.db.before-restore-<fecha>`: copia que deja `backup-restore` antes de reemplazar la base de datos. No la borra ninguna tarea: bórrala tú cuando ya no haga falta.

## Variables de entorno

Se leen al arrancar: un cambio pide reiniciar el servicio (en Docker, volver a crear el contenedor).

### Ajustes

**Cualquier ajuste** tiene su variable: `STORAGEWEB_` y su ruta en mayúsculas, con `__` entre niveles (`auth.pam.service` → `STORAGEWEB_AUTH__PAM__SERVICE`). El nombre de cada una está en la [referencia de configuración](configuracion.md), y cómo se escriben los valores, en [Primera configuración](../instalacion/configuracion.md#variables-de-entorno). Ganan sobre `config.json` y sobre la web, donde el ajuste queda bloqueado.

Seis tienen además un nombre corto:

| Nombre corto | Ajuste |
|---|---|
| `STORAGEWEB_PORT` | `server.port` |
| `STORAGEWEB_BEHIND_PROXY` | `server.behind_proxy` |
| `STORAGEWEB_MAX_REQUEST_MB` | `server.max_request_mb` |
| `STORAGEWEB_COOKIE_SECURE` | `session.cookie_secure` |
| `STORAGEWEB_PUBLIC_URL` | `network.public_url` |
| `STORAGEWEB_PROXY_HOPS` | `network.proxy_hops` |

### Del servidor

| Variable | Uso |
|---|---|
| `STORAGEWEB_CONFIG` | Ruta de `config.json`. La definen la unidad de systemd, `storageweb-admin` y la imagen Docker |
| `STORAGEWEB_ENCRYPTION_KEY` | La [clave de cifrado](../administracion/seguridad/secretos.md), 32 bytes en base64, en lugar del archivo `encryption.key` |
| `STORAGEWEB_LANG` | Idioma de la CLI (`es` o `en`). Si no está, se usan `LC_ALL`, `LC_MESSAGES` o `LANG`, y si tampoco, `es` |
| `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` | Proxy de salida para lo que StorageWeb pide por HTTP: el inicio de sesión con un proveedor, las vulnerabilidades, las notificaciones por Teams o Telegram… El correo por SMTP, LDAP, SMB, SFTP, FTP y el SIEM [no lo usan](../arquitectura/integraciones.md#lo-comun-a-todas) |
| `TZ` | La zona horaria del sistema. Solo cuenta si `timezone` está vacío |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`… | Las de siempre de Amazon: las usa una ubicación S3 a la que no se le ponen credenciales |

### De la instalación

| Variable | Dónde | Uso |
|---|---|---|
| `STORAGEWEB_ADMIN_USER`, `STORAGEWEB_ADMIN_PASSWORD`, `STORAGEWEB_ADMIN_PASSWORD_FILE` | Imagen Docker | El primer administrador ([cómo](../instalacion/docker.md#variables-de-entorno)) |
| `STORAGEWEB_DOMAIN`, `ACME_EMAIL` | `.env` de los archivos de Compose | La dirección pública y, con Traefik, el correo para Let's Encrypt |
| `STORAGEWEB_USER`, `STORAGEWEB_GROUP`, `STORAGEWEB_LOG`, `STORAGEWEB_OPTS` | `/etc/conf.d/storageweb` (OpenRC) | Usuario, grupo, archivo del registro y opciones de `storageweb serve` |
| `APP_USER`, `APP_GROUP`, `APP_DIR`, `CONF_DIR`, `DATA_DIR`, `STORAGE_DIR`, `SHARE_DIR` | `packaging/install.sh` | Usuario y rutas de la instalación |

### De otros programas y de las pruebas

| Variable | Uso |
|---|---|
| `STORAGEWEB_METRICS_TOKEN` | En **Grafana**, no en StorageWeb: el token de las métricas, en la receta de [Monitorización](../administracion/sistema/monitorizacion.md) |
| `STORAGEWEB_NODE`, `STORAGEWEB_BROWSER`, `STORAGEWEB_REQUIRE_BROWSER` | Las [pruebas](../desarrollo/index.md): dónde están Node y el navegador, y fallar en vez de saltarlas si faltan |
| `STORAGEWEB_TEST_DATABASE`, `STORAGEWEB_TEST_POSTGRESQL`, `STORAGEWEB_TEST_MYSQL`, `STORAGEWEB_TEST_MARIADB` | Las [pruebas con otro motor de base de datos](../desarrollo/index.md#con-otro-motor-de-base-de-datos): la dirección de un servidor de pruebas |

Una variable `STORAGEWEB_…` que no existe no hace nada: `config-check` y el registro lo avisan al arrancar.
