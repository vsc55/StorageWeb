# Rutas y variables de entorno

## Rutas por tipo de instalación

| | deb / rpm / `install.sh` | Gentoo | Docker | Desarrollo |
|---|---|---|---|---|
| Ejecutable | `/opt/storageweb/venv/bin/storageweb` | `/usr/bin/storageweb` | `storageweb` (en el `PATH`) | `.venv/…/storageweb` |
| CLI como servicio | `/usr/bin/storageweb-admin`¹ | `/usr/bin/storageweb-admin` | `docker exec … storageweb` | — |
| Configuración | `/etc/storageweb/config.json` | `/etc/storageweb/config.json` | `/data/config.json` | `config/config.dev.json` |
| Base de datos | `/var/lib/storageweb/storageweb.db` | igual | `/data/db/storageweb.db` | `.dev/data/` |
| `secret_key` | `/var/lib/storageweb/secret_key` | igual | `/data/db/secret_key` | `.dev/data/` |
| Copias | `/var/lib/storageweb/backups/` | igual | `/data/db/backups/` | `.dev/data/backups/` |
| Subidas a S3/SMB en curso | `/var/lib/storageweb/uploads/` | igual | `/data/db/uploads/` | `.dev/data/uploads/` |
| Archivos | `/srv/storageweb/{homes,shared,public}` | igual | `/data/files/` | `.dev/` |
| Servicio | `storageweb.service`, `storageweb-backup.{service,timer}` | igual + OpenRC `storageweb` | — | — |
| Log | journald | journald u `/var/log/storageweb/` | `docker logs` | consola |
| Ejemplos | `/usr/share/storageweb/` | igual | — | `config/` |

¹ Con `install.sh` se instala en `/usr/local/bin/storageweb-admin`.

## Archivos temporales

- `.sw-upload-<id>.part`: subidas por partes en curso, en la carpeta de destino. Se ocultan en el listado y se borran a las 24 h de inactividad (`uploads.keep_unused_hours`): lo hace la tarea *Subidas a medias*, cada hora, y también quien empieza otra subida.
- `storageweb.db-wal` y `storageweb.db-shm`: archivos de SQLite en modo WAL. No los borres con el servicio en marcha.
- `storageweb.db.before-restore-<fecha>`: copia que deja `backup-restore` antes de reemplazar la base de datos.

## Variables de entorno

| Variable | Uso |
|---|---|
| `STORAGEWEB_CONFIG` | Ruta de `config.json` (la definen la unidad systemd y el wrapper `storageweb-admin`) |
| `STORAGEWEB_LANG` | Idioma de la CLI (`es` o `en`). Si no está, se usan `LC_ALL`, `LC_MESSAGES` o `LANG`, y si tampoco, `es` |
| `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` | Proxy de salida para todo lo que StorageWeb pide a internet: el inicio de sesión con un proveedor, las vulnerabilidades, las notificaciones… |
| `STORAGEWEB_ADMIN_USER`, `STORAGEWEB_ADMIN_PASSWORD`, `STORAGEWEB_ADMIN_PASSWORD_FILE` | Solo Docker: admin inicial |
| `STORAGEWEB_PORT`, `STORAGEWEB_BEHIND_PROXY`, `STORAGEWEB_COOKIE_SECURE`, `STORAGEWEB_MAX_REQUEST_MB`, `STORAGEWEB_APP_NAME`, `STORAGEWEB_PUBLIC_URL`, `STORAGEWEB_PROXY_HOPS` | Nombres cortos de algunos ajustes, en cualquier instalación. Se leen en cada arranque, ganan sobre `config.json` y sobre la web, y el ajuste queda bloqueado en la web ([las de Docker](../instalacion/docker.md#variables-de-entorno)) |
| `APP_USER`, `APP_GROUP`, `APP_DIR`, `CONF_DIR`, `DATA_DIR`, `STORAGE_DIR`, `SHARE_DIR` | Solo `packaging/install.sh`: usuario y rutas de la instalación |
