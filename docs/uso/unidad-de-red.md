# Unidad de red (WebDAV)

StorageWeb también es un servidor **WebDAV**: tus carpetas (la personal y las compartidas a las que tienes acceso) aparecen como una unidad más en el explorador de archivos, o se pueden usar con programas como rclone, Cyberduck o WinSCP. Valen los mismos permisos que en la web.

| | |
|---|---|
| **Dirección** | `https://<servidor>/dav/` (en *Mi perfil → WebDAV* está la tuya, lista para copiar) |
| **Usuario** | tu nombre de usuario de StorageWeb |
| **Contraseña** | un **token de API** (*Mi perfil → Tokens de API*). Con alcance *solo lectura* la unidad no deja cambiar nada. Si el administrador lo permite, también tu contraseña (usuarios locales, del sistema y de LDAP) |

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

### Word, Excel o PowerPoint no abren desde la unidad

El Explorador entra bien en la unidad, pero al abrir un documento Office dice que no puede acceder a él o que el comando
falló. Office no usa la contraseña de la unidad: se conecta por su cuenta y tiene que pedirla. Microsoft 365
[no la pide a ningún servidor](https://learn.microsoft.com/DeployOffice/security/basic-authentication-prompts-blocked)
que no esté permitido.

Quien administra los equipos lo permite con la directiva de Office *Allow specified hosts to show Basic Authentication
prompts to Office apps* y el nombre del servidor (`files.empresa.es`). Desde entonces Office pide el usuario y el token la
primera vez. Con una dirección `http://` no basta con eso, y no se recomienda: usa HTTPS.

Sin la directiva, copia el documento a tu equipo, edítalo y vuelve a copiarlo a la unidad.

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

- **Lo que abres queda en uso.** Word, Excel y otros programas reservan el documento mientras lo tienes abierto, y nadie más puede cambiarlo: ni por la unidad de red, ni en la web, ni con la API. Los demás pueden abrirlo y descargarlo. Se suelta al cerrarlo.
- **Guardar con Word, Excel o PowerPoint** deja el documento con sus enlaces para compartir y sus favoritos. La versión anterior se pierde, como al sobrescribir.
- **Si algo sigue en uso y ya nadie lo tiene abierto** (el programa se colgó, el equipo se apagó), se suelta solo al caducar, en una hora como mucho si el administrador no lo ha cambiado. Para no esperar, elígelo en la web y pulsa *Liberar* en el panel de detalles: puedes con lo tuyo, y un administrador, con lo de cualquiera.
- Por WebDAV, cada archivo puede tener como mucho `server.max_request_mb` (y `uploads.max_file_size_mb`, si está puesto). La web no tiene el primer límite porque sube por partes.
- **Cuotas:** el Explorador de Windows muestra el espacio usado y libre de la unidad según la cuota de tu carpeta (o, sin cuota, el disco del servidor). Lo que no quepa se rechaza con `507 Insufficient Storage` y el motivo; Windows lo muestra como «no hay espacio suficiente».
- Todo queda en la [auditoría](../referencia/auditoria.md) como desde la web (con `via=webdav` en el detalle).

## Para programas

Lo que necesita saber un cliente que habla con la unidad de red (una sincronización, la extensión de VS Code):

- **Bloqueos** (`LOCK` y `UNLOCK`, clase 2 del [RFC 4918](https://www.rfc-editor.org/rfc/rfc4918)): exclusivos y compartidos, de un archivo o de una carpeta entera (`Depth: infinity`). Lo que no trae su token en la cabecera `If` recibe `423`, con el motivo `in_use`. `Timeout` se respeta hasta `security.webdav_lock_minutes`; la respuesta dice cuánto dura. Al mover o borrar algo, sus bloqueos se acaban. No hace falta bloquear para escribir en algo libre.

- **Guardar apartando el archivo:** si un programa mueve el documento a un `.tmp` de la misma carpeta, pone otro en su sitio y borra el `.tmp` antes de 10 minutos, StorageWeb lo toma por un guardado: los enlaces, los favoritos y *Recientes* se quedan en el documento y el `.tmp` no va a la papelera. Con otro nombre que no acabe en `.tmp`, es un cambio de nombre y un borrado.
- **Propiedades** (`PROPPATCH`): el servidor guarda las que le pongas a un archivo o a una carpeta y las devuelve en `PROPFIND`. Lo siguen al moverlo, al copiarlo y al restaurarlo de la papelera. Caben 50 por archivo, y 8.000 caracteres entre todas; si no, `507`. Las de WebDAV (`DAV:`) y las de StorageWeb (`urn:storageweb`) no se cambian: `403`. Si una falla, no se guarda ninguna, y las demás dicen `424`. Windows guarda así sus fechas: si el archivo cambia después, dejan de salir.
- **Qué servidor es:** cada respuesta lleva la cabecera `X-StorageWeb-Server` con el identificador de este StorageWeb ([`server.id`](../referencia/configuracion.md), o uno al azar guardado en la base de datos). No cambia aunque cambien la dirección o el puerto: un cliente que sincroniza (la extensión de VS Code) sabe así si una dirección nueva es el mismo servidor.
- **Una carpeta entera:** `PROPFIND` con `Depth: infinity` da de una vez todo lo que hay dentro, también en sus subcarpetas. Lleva un `ETag`: si lo mandas en `If-None-Match` y nada ha cambiado, la respuesta es un `412` vacío. Solo en carpetas del disco del servidor y hasta 50.000 archivos y carpetas; si no, es un `403` con `propfind-finite-depth` y hay que pedirla carpeta a carpeta (`Depth: 1`).
- **Una carpeta con miles de archivos:** con `Depth: 1` no hay un máximo. A partir de 5.000, el servidor solo lista unas pocas a la vez ([`server.listing_threads`](../referencia/configuracion.md)); con todas en marcha contesta `503` con `Retry-After`: espera esos segundos y vuelve a pedirla. La respuesta llega siempre entera o es un error, nunca a medias.
- **Qué carpeta es:** una carpeta se puede pedir por su dirección (`/dav/compartido/`) o por su identificador (`/dav/3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19/`), que no cambia aunque el administrador cambie la dirección. Los permisos son los mismos. El listado de `/dav/` da el de cada una en la propiedad `root-key` (espacio de nombres `urn:storageweb`), y `GET /api/v1/roots`, en `key`. Para una unidad de red usa la dirección, que se lee; el identificador es para programas que guardan la carpeta.
- **Por qué se deniega algo:** las respuestas de error llevan la cabecera `X-StorageWeb-Reason` con un código fijo, para que un programa (la extensión de VS Code, un script) diga el motivo en vez de un error genérico. También en la API con token (`Authorization: Bearer`). Ver la lista en [Códigos de error](../referencia/codigos-de-error.md).

## Para quien administra

Encenderla, admitir o no la contraseña de la cuenta, dejarla de solo lectura y desde qué redes vale:
[API y WebDAV](../administracion/seguridad/aplicaciones.md#webdav). Detrás de un proxy hay que subir su tamaño máximo de
petición: [HTTPS con nginx, Apache o Caddy](../instalacion/https.md).
