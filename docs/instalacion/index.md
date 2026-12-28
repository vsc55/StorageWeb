# Instalación

## Requisitos

- **Sistema:**
  - Linux (Ubuntu 22.04+, Debian 12+, RHEL/Rocky/Alma 9+, Fedora o Gentoo) para producción;
  - Windows también, como servicio y con Caddy para el HTTPS: ver la [guía de Windows](windows.md);
  - macOS no: solo para los clientes (el navegador, la [unidad de red](../uso/unidad-de-red.md) y la [extensión de VS Code](../uso/vscode.md)).
- **Python 3.9 o superior** (en Gentoo, de 3.11 a 3.15)**:** los paquetes usan el del sistema. Si lo eliges tú, la 3.15, que es con la que se desarrolla y se prueba.
- **Proxy con HTTPS:** necesario en producción ([nginx, Apache o Caddy](https.md)) y obligatorio para Entra ID.
- **Disco:** el que necesiten los archivos de los usuarios. La base de datos ocupa muy poco.

## Elegir el método

| Método | Cuándo |
|---|---|
| [Paquete `.deb` / `.rpm`](#paquetes-deb-y-rpm) | **Recomendado** en servidores Linux. Se instala sin conexión a Internet y crea el servicio systemd. |
| [Docker](docker.md) | Si ya usas contenedores o Kubernetes. |
| [Gentoo](gentoo.md) | Overlay con ebuild (OpenRC o systemd). |
| [Desde el código](#desde-el-codigo-fuente) | Rutas o usuario de servicio personalizados. El instalador usa `apt`: solo vale en Debian, Ubuntu y derivadas. |
| [Wheel (`pip`)](#windows-y-pruebas) | Windows o pruebas. |

Todos los archivos se descargan de la página de *releases* del repositorio. Comprueba su integridad con `sha256sum -c --ignore-missing SHA256SUMS` (con `--ignore-missing`, solo mira los que hayas descargado).

## Paquetes deb y rpm

=== "Ubuntu / Debian"

    ```bash
    sudo apt install ./storageweb_X.Y.Z_amd64.deb      # o _arm64.deb
    ```

=== "RHEL / Rocky / Alma / Fedora"

    ```bash
    sudo dnf install ./storageweb-X.Y.Z.x86_64.rpm     # o .aarch64.rpm
    ```

El paquete hace lo siguiente:

1. Crea el usuario y el grupo de sistema `storageweb`.
2. Instala la aplicación en un entorno virtual en `/opt/storageweb/venv`, a partir de los *wheels* incluidos. Si falta algún wheel para tu versión de Python, lo descarga de PyPI.
3. Instala `/etc/storageweb/config.json` como archivo de configuración, que no se sobrescribe al actualizar.
4. Crea la base de datos y arranca `storageweb.service` en `127.0.0.1:8080`.

Crea el primer administrador y comprueba el estado:

```bash
sudo storageweb-admin user-create admin --role admin    # pide la contraseña
sudo storageweb-admin config-check
systemctl status storageweb
```

Siguientes pasos: [HTTPS con nginx, Apache o Caddy](https.md), [configuración](configuracion.md) y [copias de seguridad](../administracion/sistema/copias.md).

## Desde el código fuente

En Ubuntu, desde una copia del repositorio o del `.tar.gz` de la release:

```bash
sudo ./packaging/install.sh --nginx        # o --apache
sudo storageweb-admin user-create admin --role admin
```

Para que entren los usuarios del sistema (PAM), añade `--pam` y mete a cada uno en el grupo `storageweb-users`, que crea el instalador: `sudo usermod -aG storageweb-users ana`. Si ya había un `config.json`, el instalador no lo cambia: enciende PAM en *Seguridad → Inicio de sesión* ([PAM](../administracion/personas/pam.md)).

Para cambiar el usuario del servicio o las rutas:

```bash
sudo APP_USER=svc-files STORAGE_DIR=/datos/files ./packaging/install.sh
```

Las variables disponibles son `APP_USER`, `APP_GROUP`, `APP_DIR`, `CONF_DIR`, `DATA_DIR`, `STORAGE_DIR` y `SHARE_DIR`. El script construye los wheels, crea el venv, instala las unidades systemd y ejecuta el mismo `postinstall` que los paquetes.

## Windows y pruebas

```bash
python -m venv venv
venv/bin/pip install storageweb-X.Y.Z-py3-none-any.whl     # Windows: venv\Scripts\pip
cp config.example.json config.json                         # y ajústalo
storageweb --config config.json user-create admin --role admin
storageweb --config config.json serve
```

En Windows, para dejarlo como servicio y con HTTPS, sigue la [guía de Windows](windows.md).

En un `config.json` para pruebas en `http://localhost`, pon `"session": {"cookie_secure": false}` y `"server": {"behind_proxy": false}`.

## Qué se instala (paquetes)

| Qué | Dónde |
|---|---|
| Aplicación | `/opt/storageweb/venv` (instalada desde `/opt/storageweb/wheels`) |
| Configuración | `/etc/storageweb/config.json` (`root:storageweb`, `0640`) |
| Base de datos, `secret_key`, copias | `/var/lib/storageweb` |
| Archivos | `/srv/storageweb/{homes,shared,public}` |
| Servicios | `storageweb.service`, `storageweb-backup.timer` (desactivado) |
| CLI | `/usr/bin/storageweb-admin` |
| Ejemplos | `/usr/share/storageweb/` (`config.example.json`, plantillas de nginx, Apache y Caddy) |

La lista completa está en [Rutas y variables de entorno](../referencia/rutas.md).

## Extras opcionales {#extras-opcionales}

Algunas funciones usan bibliotecas que no se instalan solas: las ubicaciones S3, SMB, SFTP y Azure, el inicio de sesión con SAML y LDAP, la biblioteca MSAL de Microsoft, las miniaturas y buscar dentro de los PDF. Sin la suya, cada una dice que no está disponible y lo demás funciona igual. La lista, con el nombre de cada extra, está en [Dependencias](../referencia/dependencias.md#extras-opcionales).

La **imagen Docker** ya los trae todos. En las demás instalaciones se añaden **al entorno de StorageWeb**, no al Python del sistema, y con salida a internet:

=== "deb / rpm / desde el código"

    ```bash
    sudo /opt/storageweb/venv/bin/python -m pip install 'storageweb[s3,ldap]'
    sudo systemctl restart storageweb
    ```

=== "Windows"

    ```powershell
    cd C:\StorageWeb
    venv\Scripts\python -m pip install "storageweb[s3,ldap]"
    venv\Scripts\storageweb --config C:\StorageWeb\config.json service stop
    venv\Scripts\storageweb --config C:\StorageWeb\config.json service start
    ```

=== "Gentoo"

    `msal` y `pam` son [USE flags](gentoo.md#use-flags). Para los demás, instala con Portage la biblioteca que indica [Dependencias](../referencia/dependencias.md#extras-opcionales).

Se conservan al actualizar StorageWeb, pero **se pierden si cambia la versión de Python del sistema**: el paquete vuelve a crear el entorno desde cero. Después de una actualización así de la distribución, instálalos otra vez.

## Desinstalar

Los pasos de cada plataforma, y qué se conserva, están en [Desinstalar](desinstalar.md).
