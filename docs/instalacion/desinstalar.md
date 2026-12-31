# Desinstalar

Desinstalar quita el programa y **conserva los datos**: la base de datos, las copias y los archivos de los usuarios se quedan donde están hasta que los borres tú. También la base de datos que esté en [un servidor](base-de-datos.md).

## Antes

1. Haz una [copia](../administracion/sistema/copias.md) y sácala del servidor, si puedes necesitar algo después. Los archivos de los usuarios van aparte.
2. Avisa a la gente: dejan de funcionar los enlaces para compartir, la [unidad de red](../uso/unidad-de-red.md) y la [extensión de VS Code](../uso/vscode.md), que se quitan en cada equipo.

## Quitar el programa

=== "deb / rpm"

    ```bash
    sudo systemctl disable --now storageweb-backup.timer
    sudo apt remove storageweb      # o: sudo dnf remove storageweb
    ```

    El timer de las copias va primero y a mano: el paquete para y desactiva `storageweb.service`, pero no el timer. Se borran la aplicación, su venv, las unidades de systemd, `storageweb-admin` y las plantillas.

    La configuración se queda: con `apt remove`, en `/etc/storageweb/config.json` (`apt purge` la borra); con `dnf remove`, si la habías cambiado, como `/etc/storageweb/config.json.rpmsave`.

=== "Desde el código"

    `install.sh` no tiene desinstalador. Con las rutas de serie:

    ```bash
    sudo systemctl disable --now storageweb.service storageweb-backup.timer
    sudo rm /etc/systemd/system/storageweb.service
    sudo rm /etc/systemd/system/storageweb-backup.service /etc/systemd/system/storageweb-backup.timer
    sudo systemctl daemon-reload
    sudo rm /usr/local/bin/storageweb-admin
    sudo rm -r /opt/storageweb /usr/share/storageweb
    ```

    Si lo instalaste con otras rutas (`APP_DIR`, `SHARE_DIR`…), pon las tuyas.

=== "Gentoo"

    ```bash
    sudo rc-service storageweb stop && sudo rc-update del storageweb default        # OpenRC
    sudo systemctl disable --now storageweb.service storageweb-backup.timer         # systemd
    sudo emerge --ask --depclean www-apps/storageweb
    ```

    Después puedes quitar el overlay (`/var/db/repos/storageweb-overlay` y `/etc/portage/repos.conf/storageweb.conf`), la línea de `/etc/portage/package.accept_keywords/storageweb` y, con OpenRC, la tarea de cron de las copias.

=== "Docker"

    ```bash
    docker rm -f storageweb                             # con Compose: docker compose -f compose.caddy.yaml down
    docker image rm ghcr.io/vsc55/storageweb:latest
    ```

    El volumen `storageweb-data` se queda, con la configuración, la base de datos y los archivos. **No uses `docker compose down -v`** si quieres conservarlos: borra los volúmenes.

=== "Windows"

    Desde PowerShell como administrador. Los permisos de la cuenta del servicio se quitan antes que el servicio, carpeta a carpeta (los que se dieron salieron en pantalla al instalarlo):

    ```powershell
    cd C:\StorageWeb
    venv\Scripts\storageweb --config C:\StorageWeb\config.json service stop
    icacls D:\Archivos /remove "NT SERVICE\StorageWeb"
    venv\Scripts\storageweb --config C:\StorageWeb\config.json service remove
    ```

    Caddy y el firewall, si solo los usabas para StorageWeb:

    ```powershell
    sc.exe stop caddy
    sc.exe delete caddy
    Remove-NetFirewallRule -DisplayName "Caddy (HTTP y HTTPS)"
    Remove-NetFirewallRule -DisplayName "Caddy (HTTP/3)"
    ```

    Después puedes borrar `C:\StorageWeb\venv` y `C:\Caddy`. **No borres `C:\StorageWeb` entera** sin mirar antes `C:\StorageWeb\data`: ahí están la base de datos y las copias.

El sitio del proxy (nginx, Apache o Caddy) y su certificado se quitan aparte.

## Borrar también los datos

!!! danger "No se puede deshacer"
    Estas carpetas tienen la base de datos, las copias hechas en este servidor y **todos los archivos de los usuarios**. Mira lo que hay en cada una antes de borrarla. Si alguna carpeta compartida está en otro sitio, no se borra con esto.

=== "Linux"

    ```bash
    sudo rm -r /var/lib/storageweb       # base de datos, claves y copias
    sudo rm -r /etc/storageweb           # configuración
    sudo rm -r /srv/storageweb           # archivos de los usuarios
    sudo userdel storageweb
    ```

    Con OpenRC, también `/var/log/storageweb`.

=== "Docker"

    ```bash
    docker volume rm storageweb-data
    ```

    Con Compose, el volumen lleva delante el nombre del proyecto: `docker volume ls`.

=== "Windows"

    Borra `C:\StorageWeb` y la carpeta de los archivos (`D:\Archivos` en el ejemplo de la guía).

## Fuera del servidor

Lo que StorageWeb usaba en otros servicios sigue allí:

- la **base de datos**, si estaba en [un servidor](base-de-datos.md), con su cuenta. Se borran desde él: en PostgreSQL, con `dropdb storageweb` y `dropuser storageweb`; en MySQL y MariaDB, con `DROP DATABASE storageweb;` y `DROP USER storageweb@'%';`. Tampoco se puede deshacer;
- la aplicación registrada en **Microsoft Entra ID** o en otro proveedor de inicio de sesión, con su secreto;
- las **copias enviadas** a una ubicación remota: llevan la base de datos y las claves;
- las **cuentas y claves de acceso** de las ubicaciones (S3, SMB, SFTP…), del correo y de las notificaciones: revócalas;
- el nombre en el DNS.
