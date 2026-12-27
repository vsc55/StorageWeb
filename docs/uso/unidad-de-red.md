# Unidad de red (WebDAV)

StorageWeb también es un servidor **WebDAV**: tus carpetas (la personal y las compartidas a las que tienes acceso) aparecen como una unidad más en el explorador de archivos, o se pueden usar con programas como rclone, Cyberduck o WinSCP. Valen los mismos permisos que en la web.

| | |
|---|---|
| **Dirección** | `https://<servidor>/dav/` (en *Mi perfil → WebDAV* está la tuya, lista para copiar) |
| **Usuario** | tu nombre de usuario de StorageWeb |
| **Contraseña** | un **token de API** (*Mi perfil → Tokens de API*). Con alcance *solo lectura* la unidad no deja cambiar nada. Si el administrador lo permite, también tu contraseña (usuarios locales y del sistema) |

```mermaid
flowchart LR
    C["Explorador de archivos,<br/>rclone, WinSCP…"] -- "Cada petición:<br/>usuario + token" --> T{"¿Token válido, tuyo<br/>y sin caducar?"}
    T -- Sí --> P["Permisos de tu rol,<br/>recortados al alcance del token"] --> F["Tus carpetas:<br/>la personal y las compartidas"]
    T -- No --> E["401: el programa vuelve a pedir<br/>usuario y contraseña"]
```

!!! tip "¿Por qué un token y no mi contraseña?"
    Los programas guardan la contraseña de la unidad. Un token se puede limitar a lectura, poner con caducidad y revocar desde *Mi perfil* sin cambiar tu contraseña. Además, los usuarios de Microsoft (Entra ID) no tienen contraseña en StorageWeb: para ellos el token es la única forma.

!!! note "Archivos que empiezan por punto"
    La unidad de red muestra siempre los archivos y carpetas que empiezan por punto (`.gitignore`, `.venv`…), aunque la web los oculte (`storage.show_dotfiles`). Un programa que sincroniza tiene que ver todo lo que hay: si no, creería que se han borrado. Lo que el administrador oculta para todos (`storage.hidden_patterns`) no aparece en ningún sitio, tampoco aquí, ni se puede crear.

## Windows

!!! warning "Si no conecta"
    Lo más habitual es usar la contraseña de la cuenta cuando el administrador no la ha admitido: usa un token. Tras varios intentos fallidos con un token erróneo, la unidad se bloquea unos minutos para ese usuario (la web sigue funcionando).

1. *Explorador de archivos → Este equipo → Conectar a unidad de red*.
2. Elige una letra y escribe la dirección: `https://files.empresa.es/dav/`.
3. Marca *Conectar con otras credenciales* e introduce el usuario y el token.

Desde la línea de comandos: `net use Z: https://files.empresa.es/dav/ /user:ana sw_xxxxxxxx /persistent:yes`.

Limitaciones del cliente WebDAV de Windows (servicio *WebClient*):

- Necesita **HTTPS** con un certificado válido: Windows no envía la contraseña por HTTP salvo cambiando el registro (`BasicAuthLevel`), lo que no se recomienda.
- De forma predeterminada no sube archivos de más de **50 MB** (`FileSizeLimitInBytes` en `HKLM\SYSTEM\CurrentControlSet\Services\WebClient\Parameters`; el máximo es 4 GB). Para archivos grandes, usa la web (subida por partes) o rclone.
- Si el servicio *WebClient* está desactivado, actívalo (`services.msc`).

## macOS

*Finder → Ir → Conectarse al servidor* (⌘K) → `https://files.empresa.es/dav/` → usuario y token.

## Linux

- **GNOME / KDE**: en el gestor de archivos, *Otras ubicaciones → Conectar al servidor* → `davs://files.empresa.es/dav/`.
- **Montaje** con `davfs2`: `sudo mount -t davfs https://files.empresa.es/dav/ /mnt/storageweb`.

## rclone (y sincronizar una carpeta del equipo)

```bash
rclone config create storageweb webdav url=https://files.empresa.es/dav/ vendor=other user=ana pass=$(rclone obscure sw_xxxxxxxx)
rclone ls storageweb:home
rclone copy ./informes storageweb:equipo/informes
```

Para **mantener sincronizada** una carpeta del equipo en los dos sentidos, `rclone bisync` (programado cada pocos minutos con el Programador de tareas de Windows, `cron` o un temporizador de systemd):

```bash
rclone bisync C:\Users\ana\StorageWeb storageweb:home --resync   # la primera vez
rclone bisync C:\Users\ana\StorageWeb storageweb:home            # las siguientes
```

Un cliente propio con sincronización al momento y archivos a petición está en la [hoja de ruta](../proyecto/hoja-de-ruta.md).

## Qué se puede hacer

| Operación | Permiso necesario |
|---|---|
| Ver y descargar | Descargar |
| Subir un archivo nuevo | Subir |
| Copiar | Descargar en el origen y subir en el destino; si sustituye algo, también borrar |
| Guardar cambios en un archivo existente (sobrescribir) | Subir **y** borrar (sobrescribir pierde la versión anterior) |
| Crear carpetas | Crear carpetas |
| Renombrar o mover dentro de la misma carpeta compartida | Renombrar |
| Mover a otra carpeta compartida | Descargar y borrar en el origen, subir en el destino |
| Borrar | Borrar |

En las carpetas de solo lectura, y con un token de solo lectura, solo se puede ver y descargar.

!!! warning "*Reemplazar* una carpeta elimina la que había, entera"
    Mover o copiar una carpeta **encima de otra con el mismo nombre** y elegir **Reemplazar** (sobrescribir) **no
    mezcla** las dos: la carpeta que había **desaparece con todo lo que tenía dentro** y queda solo la nueva. Si en la
    de destino había un archivo que la nueva no trae, **se pierde con ella**. Así lo define WebDAV y así lo hacen VS Code,
    rclone, Cyberduck y los demás clientes.

    - De forma predeterminada, la carpeta sustituida va a la **papelera** y un administrador (o quien vea la papelera) puede
      restaurarla entera. Se puede apagar (`trash.keep_replaced_folders`, *Seguridad → API y WebDAV*): entonces **se elimina para
      siempre**. En una carpeta compartida sin papelera, también.
    - Los **archivos** sustituidos no van nunca a la papelera: la versión anterior se pierde.
    - Para **juntar** carpetas sin perder nada, usa *Combinar* en el Explorador de Windows (copia archivo por archivo y
      solo sustituye los que coinciden) o copia el contenido, no la carpeta.

    Ver [Papelera](../administracion/sistema/papelera.md).

- **Bloqueos simulados:** Windows, macOS y Office piden «bloquear» un archivo antes de editarlo. StorageWeb dice que sí, pero no impide que otra persona lo edite a la vez: el último en guardar gana.
- Por WebDAV, cada archivo puede tener como mucho `server.max_request_mb` (y `uploads.max_file_size_mb`, si está puesto). La web no tiene el primer límite porque sube por partes.
- **Cuotas:** el Explorador de Windows muestra el espacio usado y libre de la unidad según la cuota de tu carpeta (o, sin cuota, el disco del servidor). Lo que no quepa se rechaza con `507 Insufficient Storage` y el motivo; Windows lo muestra como «no hay espacio suficiente».
- Todo queda en la [auditoría](../referencia/auditoria.md) como desde la web (con `via=webdav` en el detalle).

## Para el administrador

- *Seguridad → [API y WebDAV](../administracion/seguridad/aplicaciones.md)* activa o desactiva el servidor (`security.webdav_enabled`), si se admite la contraseña de la cuenta (`security.webdav_passwords_enabled`, apagado de forma predeterminada), si es de **solo lectura para todos** (`security.webdav_read_only`) y desde qué **redes** se puede usar (`security.webdav_allowed_networks`); y tiene **Probar la conexión**. Con `security.api_tokens_enabled` apagado y sin contraseñas, nadie puede entrar.
- El **explorador de la API** (`/api/v1/docs`, `security.api_explorer_enabled`, encendido de forma predeterminada) enseña a quien ha iniciado sesión cada operación con ejemplos y un botón para probarla contra este servidor, siempre con sus propios permisos. No llama a nada fuera del servidor (Scalar viaja con StorageWeb y la página solo puede conectar con él). Apagado, la dirección da 404.
- La pestaña **API de administración** de esa página activa los tokens de alcance *Administración* (`security.admin_tokens_enabled`, **apagado de forma predeterminada**), con los que un programa usa la [API de administración](api.md#administracion), y limita desde qué redes valen (`security.admin_token_allowed_networks`). Solo los crean administradores (confirmando su verificación en dos pasos si la tienen), duran como mucho 30 días y el *Resumen* avisa mientras haya alguno. Si no se va a automatizar la administración, déjalo apagado.
- Los tokens o contraseñas erróneos cuentan para el bloqueo por intentos (con su **propio contador**: una unidad mal configurada, que reintenta sola, no bloquea el inicio de sesión en la web) y para el bloqueo automático de IPs. Usar la contraseña de la cuenta sin estar admitida no cuenta: queda en la auditoría como `login_failed` con `reason=password_not_allowed via=webdav`, que es lo primero que hay que mirar si alguien no consigue conectar.
- **Qué servidor es:** cada respuesta lleva la cabecera `X-StorageWeb-Server` con el identificador de este StorageWeb ([`server.id`](../referencia/configuracion.md), o uno al azar guardado en la base de datos). No cambia aunque cambien la dirección o el puerto: un cliente que sincroniza (la extensión de VS Code) sabe así si una dirección nueva es el mismo servidor.
- **Qué carpeta es:** una carpeta se puede pedir por su dirección (`/dav/compartido/`) o por su identificador (`/dav/3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19/`), que no cambia aunque el administrador cambie la dirección. Los permisos son los mismos. El listado de `/dav/` da el de cada una en la propiedad `root-key` (espacio de nombres `urn:storageweb`), y `GET /api/v1/roots`, en `key`. Para una unidad de red usa la dirección, que se lee; el identificador es para programas que guardan la carpeta.
- **Por qué se deniega algo:** las respuestas de error llevan la cabecera `X-StorageWeb-Reason` con un código fijo, para que un programa (la extensión de VS Code, un script) diga el motivo en vez de un error genérico. También en la API con token (`Authorization: Bearer`). Ver la lista en [Códigos de error](../referencia/codigos-de-error.md).
- Detrás de un proxy, el tamaño máximo de petición tiene que ser al menos `server.max_request_mb`: en nginx, `client_max_body_size`; en Apache, `LimitRequestBody` (desde la 2.4.54 limita a 1 GB de forma predeterminada); en Caddy, `request_body { max_size … }`. Ver [HTTPS con nginx, Apache o Caddy](../instalacion/https.md). Los tres dejan pasar los métodos de WebDAV (`PROPFIND`, `MOVE`…) sin configurar nada más.
