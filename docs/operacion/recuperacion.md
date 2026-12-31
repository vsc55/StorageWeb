# Recuperar el servidor

Volver a levantar StorageWeb en un equipo nuevo, o en el mismo reinstalado, a partir de una copia de seguridad. Para volver atrás en un servidor que funciona, no hace falta esto: basta con [restaurar una copia desde la web](../administracion/sistema/copias.md#restaurar-desde-la-web).

## Qué necesitas

| Qué | De dónde sale | Sin ello |
|---|---|---|
| **Una copia de StorageWeb** (`storageweb-backup-….tar.gz`) | Una [copia fuera del servidor](../administracion/sistema/copias.md#copia-fuera-del-servidor), o la que hayas guardado tú | Hay que volver a crear cuentas, grupos, carpetas, enlaces y ajustes ([Sin copia](#sin-copia)) |
| **Los archivos de los usuarios** | Tu copia de `/srv/storageweb` y de las demás carpetas compartidas. La de StorageWeb **no los lleva** | Se pierden. Lo que esté en una ubicación remota (S3, NAS…) sigue allí |
| **La misma versión de StorageWeb, o una más nueva** | La página de *releases*. La versión de la copia sale en el `manifest.json` de dentro | Una copia de una versión más nueva que la instalada se rechaza |
| **La clave de cifrado**, solo si la pones en `STORAGEWEB_ENCRYPTION_KEY` | Tu gestor de secretos. La copia también la lleva | — |
| **El certificado y la configuración del proxy** | Tu copia, o se piden otra vez | Sin HTTPS no se puede entrar |

Se pierde lo que haya cambiado desde esa copia: cuentas, enlaces, ajustes y auditoría posteriores. Lo que la copia no lleva nunca, en [*Qué no lleva*](../administracion/sistema/copias.md#que-no-lleva).

Para ver qué versión hizo la copia y qué configuración tenía, sin restaurarla:

```bash
tar -xzOf storageweb-backup-AAAAMMDD-HHMMSS.tar.gz manifest.json
tar -xzOf storageweb-backup-AAAAMMDD-HHMMSS.tar.gz config.json
```

## Pasos

```mermaid
flowchart LR
    I["1. Instalar<br/>y dejarlo parado"] --> R["2. Restaurar<br/>la copia"] --> C["3. Revisar<br/>config.json"] --> F["4. Archivos<br/>y permisos"] --> A["5. Arrancar<br/>y comprobar"]
```

!!! warning "La clave de cifrado del servidor nuevo"
    Al arrancar por primera vez, StorageWeb crea su propia clave (`encryption.key`). Los secretos de la base de datos se vuelven a cifrar solos con ella, pero **los del `config.json` de la copia (`enc:v1:…`) no**, y con ellos el servicio no arranca: *Un secreto no se puede descifrar con esta clave de cifrado*. Por eso, en un servidor **recién instalado, sin nada guardado**, se borra esa clave antes de restaurar: entonces se queda con la de la copia. No la borres nunca en un servidor que ya se usa.

=== "deb / rpm"

    1. Instala el paquete ([cómo](../instalacion/index.md#paquetes-deb-y-rpm)). Arranca solo al instalarse: páralo y quita la clave que acaba de crear.

        ```bash
        sudo systemctl stop storageweb
        sudo rm /var/lib/storageweb/encryption.key
        ```

    2. Pon la copia donde el usuario del servicio pueda leerla y restáurala. `--force` hace falta porque la instalación ya ha creado una base de datos vacía.

        ```bash
        sudo install -d -o storageweb -g storageweb -m 0750 /var/lib/storageweb/backups
        sudo install -o storageweb -g storageweb -m 0600 storageweb-backup-AAAAMMDD-HHMMSS.tar.gz /var/lib/storageweb/backups/
        sudo storageweb-admin backup-restore /var/lib/storageweb/backups/storageweb-backup-AAAAMMDD-HHMMSS.tar.gz \
          --force --config-to /var/lib/storageweb/config.restaurado.json
        ```

    3. Revisa el `config.json` de la copia, ponlo en su sitio y borra el otro:

        ```bash
        sudo less /var/lib/storageweb/config.restaurado.json
        sudo install -o root -g storageweb -m 0640 /var/lib/storageweb/config.restaurado.json /etc/storageweb/config.json
        sudo rm /var/lib/storageweb/config.restaurado.json
        sudo storageweb-admin config-check
        ```

    4. Devuelve los archivos a la misma ruta que tenían y deja que el servicio los pueda leer y escribir:

        ```bash
        sudo chown -R storageweb:storageweb /srv/storageweb
        ```

    5. Arranca: `sudo systemctl start storageweb`. Si usabas el timer de copias, vuelve a activarlo: `sudo systemctl enable --now storageweb-backup.timer`.

=== "Gentoo"

    Los mismos pasos que en *deb / rpm*, con dos diferencias: al instalarlo no arranca solo, así que no hay clave que borrar ni hace falta `--force`; y con OpenRC el servicio se maneja con `rc-service storageweb start` y `rc-service storageweb stop`.

=== "Docker"

    1. Crea el volumen y mete la copia en él, sin arrancar todavía el servicio. Cambia `X.Y.Z` por la versión:

        ```bash
        IMAGEN=ghcr.io/vsc55/storageweb:X.Y.Z
        docker run --rm -i -v storageweb-data:/data --entrypoint sh $IMAGEN \
          -c 'umask 077; mkdir -p /data/db/backups; cat > /data/db/backups/copia.tar.gz' \
          < storageweb-backup-AAAAMMDD-HHMMSS.tar.gz
        ```

    2. Restáurala. El volumen está vacío: no hay clave que borrar ni hace falta `--force`.

        ```bash
        docker run --rm -v storageweb-data:/data $IMAGEN \
          backup-restore /data/db/backups/copia.tar.gz --config-to /data/config.restaurado.json
        ```

    3. Revisa el `config.json` de la copia y ponlo en su sitio:

        ```bash
        docker run --rm -v storageweb-data:/data --entrypoint cat $IMAGEN /data/config.restaurado.json
        docker run --rm -v storageweb-data:/data --entrypoint mv $IMAGEN /data/config.restaurado.json /data/config.json
        ```

    4. Si los archivos estaban en una carpeta del equipo, devuélvela a su sitio con `sudo chown -R 10001:10001 /srv/archivos`. Si estaban en el volumen, van en `/data/files`.

    5. Arranca el contenedor con las mismas variables que tenía: el mismo `docker run -d …` o `docker compose … up -d`. Con Compose, el volumen se llama `<proyecto>_storageweb-data` (míralo con `docker volume ls`): usa ese nombre en los pasos 1 a 3. Si pones la clave en `STORAGEWEB_ENCRYPTION_KEY`, pásala también al paso 2 con `-e`.

=== "Windows"

    1. Sigue la [guía de Windows](../instalacion/windows.md) hasta tener el venv y un `config.json` con su `data_dir`. No crees el administrador ni registres todavía el servicio: así no hay clave que borrar.

    2. Restaura, desde PowerShell como administrador:

        ```powershell
        cd C:\StorageWeb
        venv\Scripts\storageweb --config C:\StorageWeb\config.json backup-restore C:\ruta\storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --config-to C:\StorageWeb\config.restaurado.json
        ```

    3. Compara `config.restaurado.json` con el tuyo, déjalo como `config.json` y borra el otro.

    4. Devuelve los archivos a la misma ruta que tenían.

    5. Registra y arranca el servicio, que da a su cuenta acceso a esas carpetas: `service install` y `service start` ([cómo](../instalacion/windows.md#2-storageweb-como-servicio)). Después, Caddy.

### Si cambian las rutas

La copia se restaura en el `data_dir` del `config.json` que haya **al restaurar**. Si el de la copia tenía otro `data_dir` o `database`, escribe los suyos en el `config.json` nuevo antes del paso 2.

**Si la base de datos estaba en [un servidor](../instalacion/base-de-datos.md)** y se ha perdido con él, antes del paso 2 crea allí la cuenta y la base de datos, instala el extra y pon `database` y `database_password` en el `config.json`. La contraseña, sin cifrar: la clave que abre la de la copia llega al restaurar. También puedes dejar `database` vacío y seguir con SQLite: una copia vale para todos.

Las carpetas compartidas guardan su ruta en el servidor. Si los archivos van ahora a otro sitio, cámbiala en *Acceso → Carpetas compartidas* o en `config.json`: su identificador no cambia, así que los enlaces y los favoritos siguen valiendo.

## Comprobar

- [ ] `config-check` acaba en «Configuración válida» (mira `config.json` y el entorno; lo guardado desde la web, dos puntos más abajo).
- [ ] `/healthz` responde `{"status": "ok"}` y se entra con una cuenta de la copia.
- [ ] *Sistema → Información*: las carpetas existen y se puede escribir en ellas.
- [ ] El **Resumen** no tiene avisos nuevos.
- [ ] *Sistema → Almacenamiento*: **Probar** cada ubicación remota.
- [ ] Un archivo se abre, se sube y se borra en una carpeta personal y en una compartida.
- [ ] Hay copias programadas otra vez, y la primera se ha hecho.

## Lo que hay que rehacer a mano

- **El logo y las fotos**: se vuelven a subir en *Sistema → Apariencia*.
- **La lista propia de contraseñas comunes**, si usabas una: se vuelve a descargar o a subir en [*Seguridad → Contraseñas*](../administracion/seguridad/contrasenas.md#la-lista-de-contrasenas-comunes).
- **Los extras** (S3, SMB, SFTP, Azure, SAML, LDAP, miniaturas…): se vuelven a instalar en el venv ([cómo](../instalacion/index.md#extras-opcionales)). La imagen Docker ya los trae.
- **El proxy y el certificado**. Conserva la misma dirección pública: las passkeys solo valen para ella, y las direcciones de vuelta de Entra ID, OpenID Connect y SAML la llevan.
- **PAM**: las cuentas del sistema, sus grupos y el permiso para leer `/etc/shadow` ([PAM](../administracion/personas/pam.md)).
- **Cambios en la unidad de systemd** hechos con `systemctl edit` (rutas en `ReadWritePaths`…).

Las miniaturas se rehacen solas. El índice de *Buscar* viene en la copia, y su tarea lo pone al día.

!!! note "Las sesiones de antes"
    Restaurar desde la línea de comandos no cierra las sesiones de la copia. Si recuperas el servidor porque alguien entró en él, ciérralas todas (`storageweb-admin sessions-close --all`, o en *Personas → Sesiones y tokens*), cambia las contraseñas y los tokens, y [cambia la clave de cifrado](../administracion/seguridad/secretos.md).

## Sin copia

Los archivos de los usuarios son archivos normales en el disco, con sus nombres: se recuperan aunque se pierda la base de datos.

1. Instala StorageWeb y crea el administrador.
2. Vuelve a dar de alta las carpetas compartidas con las mismas rutas.
3. Crea las cuentas con el **mismo nombre de usuario**: la carpeta personal sale de `storage.home_template`, que lo lleva.

No vuelven los enlaces para compartir, los favoritos, las cuotas, la auditoría, los tokens ni la verificación en dos pasos. Lo que estuviera en la papelera sigue en el disco, pero StorageWeb ya no sabe de dónde salió.

## Ensáyalo

Una copia que no se ha restaurado nunca no se sabe si vale. Una vez al año, y después de cambiar algo importante, sigue esta página en un equipo de pruebas **sin conexión con los servicios de verdad**: la copia lleva las credenciales de las ubicaciones remotas, del correo y de las notificaciones, y el servidor de pruebas las usaría.
