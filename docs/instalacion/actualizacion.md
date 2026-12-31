# Actualizar y volver atrás

## Antes de actualizar

1. Lee el [registro de cambios](../proyecto/changelog.md), sobre todo los apartados **Cambios incompatibles** y **Notas de actualización**.
2. Haz una copia: `sudo storageweb-admin backup-create` ([en Docker](docker.md#operacion), `docker exec storageweb storageweb backup-create`). Es lo que permite [volver atrás](#volver-a-la-version-anterior).
3. Apunta la versión que tienes (*Sistema → Información*) y guarda su paquete.

Con la base de datos en [un servidor](base-de-datos.md) se hace igual: la copia lleva también sus datos. Si al actualizar cambia el Python de StorageWeb, instala otra vez el extra `postgresql` o `mysql`: sin él no arranca.

## Cómo actualizar

=== "deb / rpm"

    ```bash
    sudo apt install ./storageweb_X.Y.Z_amd64.deb      # o: sudo dnf upgrade ./storageweb-X.Y.Z.x86_64.rpm
    ```

    El paquete reinstala la aplicación en el venv. Si StorageWeb cambia de Python (por ejemplo, porque el sistema ya tiene la 3.15), recrea el venv, y los [extras](index.md#extras-opcionales) que hubieras añadido hay que instalarlos otra vez. Después aplica las migraciones y reinicia el servicio. `/etc/storageweb/config.json` no se sobrescribe: si el paquete trae uno nuevo, se instala aparte como `.dpkg-dist` o `.rpmnew`.

=== "Docker"

    ```bash
    docker pull ghcr.io/vsc55/storageweb:X.Y.Z
    docker rm -f storageweb && docker run ... ghcr.io/vsc55/storageweb:X.Y.Z
    ```

    El `docker run` es el mismo de siempre, con el mismo volumen y las mismas variables. Con Compose:

    ```bash
    docker compose -f compose.caddy.yaml pull
    docker compose -f compose.caddy.yaml up -d
    ```

    La etiqueta `latest` cambia de versión cada vez que se descarga. Para decidir tú cuándo se actualiza, pon en el archivo la versión exacta (`storageweb:X.Y.Z`).

=== "Windows"

    Desde PowerShell como administrador, con el wheel nuevo en `C:\StorageWeb`:

    ```powershell
    cd C:\StorageWeb
    venv\Scripts\storageweb --config C:\StorageWeb\config.json service stop
    venv\Scripts\pip install storageweb-X.Y.Z-py3-none-any.whl
    venv\Scripts\storageweb --config C:\StorageWeb\config.json service start
    ```

    Si cambias de versión de Python, vuelve a crear el venv y el servicio (`service remove` y `service install`), e instala otra vez los [extras](index.md#extras-opcionales).

=== "Gentoo"

    Descomprime el overlay nuevo sobre el anterior y ejecuta `emerge -u www-apps/storageweb`.

=== "Desde el código"

    ```bash
    git pull     # o descomprime el nuevo .tar.gz
    sudo ./packaging/install.sh
    ```

Después, comprueba que ha arrancado (`/healthz` y el **Resumen**). Si no, mira el [registro](../operacion/registros.md).

## Migraciones de la base de datos

Se aplican solas al arrancar, o con `storageweb-admin db-init`, en orden y cada una en una transacción: si una se corta, se deshace entera. En [MySQL y MariaDB](base-de-datos.md) no se puede deshacer, y al volver a arrancar sigue por donde iba. El log muestra `Applied migrations: 002, …`.

Con una base de datos que esta versión no puede usar, StorageWeb **no arranca** y dice por qué, sin cambiarla: la de la **0.9.0 o anterior**, que no se puede actualizar, o la de una versión **más nueva** que la instalada. Qué hacer en cada caso, en [Solución de problemas](../operacion/solucion-problemas.md#servicio).

## Volver a la versión anterior

Instalar una versión anterior **no deshace las migraciones**: si la nueva cambió la base de datos, la anterior no arranca con ella. Hacen falta dos cosas: la versión anterior y la copia que hiciste antes de actualizar. Se pierde lo que haya cambiado desde esa copia; los archivos de los usuarios no se tocan.

=== "deb"

    ```bash
    sudo systemctl stop storageweb
    sudo apt install --allow-downgrades ./storageweb_ANTERIOR_amd64.deb
    sudo systemctl stop storageweb
    sudo storageweb-admin backup-restore /var/lib/storageweb/backups/storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
    sudo systemctl start storageweb
    ```

    Al instalarse, el paquete avisa de que no ha podido preparar la base de datos: es lo esperado, porque todavía es la de la versión nueva.

=== "rpm"

    ```bash
    sudo systemctl stop storageweb
    sudo dnf downgrade ./storageweb-ANTERIOR.x86_64.rpm
    sudo dnf reinstall ./storageweb-ANTERIOR.x86_64.rpm
    sudo systemctl stop storageweb
    /opt/storageweb/venv/bin/python -m pip show storageweb | grep Version
    sudo storageweb-admin backup-restore /var/lib/storageweb/backups/storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
    sudo systemctl start storageweb
    ```

    El `reinstall` hace falta: `rpm` instala el paquete anterior antes de quitar los archivos del nuevo, y en ese momento el instalador encuentra los dos y se queda con el más nuevo. Comprueba la versión antes de restaurar.

=== "Docker"

    Para el contenedor, restaura con la imagen **anterior** y créalo otra vez con ella:

    ```bash
    docker stop storageweb
    docker run --rm --volumes-from storageweb ghcr.io/vsc55/storageweb:ANTERIOR \
      backup-restore /data/db/backups/storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
    docker rm storageweb && docker run ... ghcr.io/vsc55/storageweb:ANTERIOR
    ```

    Con Compose, pon la etiqueta anterior en el archivo y sigue [los mismos pasos de restaurar](../administracion/sistema/copias.md#restaurar-desde-la-linea-de-comandos).

=== "Gentoo"

    ```bash
    sudo rc-service storageweb stop                                # o: systemctl stop storageweb
    sudo emerge --ask "=www-apps/storageweb-ANTERIOR"              # con el overlay de esa versión
    sudo storageweb-admin backup-restore /var/lib/storageweb/backups/storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
    sudo rc-service storageweb start
    ```

=== "Windows"

    ```powershell
    cd C:\StorageWeb
    venv\Scripts\storageweb --config C:\StorageWeb\config.json service stop
    venv\Scripts\pip install storageweb-ANTERIOR-py3-none-any.whl
    venv\Scripts\storageweb --config C:\StorageWeb\config.json backup-restore C:\StorageWeb\data\backups\storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
    venv\Scripts\storageweb --config C:\StorageWeb\config.json service start
    ```

=== "Desde el código"

    Vuelve a la versión anterior (`git checkout vANTERIOR`), ejecuta `sudo ./packaging/install.sh` y restaura como en *deb*.

Si `config.json` tiene ajustes que solo existen en la versión nueva, la anterior los ignora y lo avisa en el registro al arrancar.

## Versionado

StorageWeb sigue [versionado semántico](https://semver.org/lang/es/):

- **parche** (`1.2.3` → `1.2.4`): correcciones;
- **menor** (`1.2` → `1.3`): funcionalidades compatibles;
- **mayor** (`1.x` → `2.0`): puede haber cambios incompatibles en la configuración, la CLI o la API, siempre documentados en el changelog.
