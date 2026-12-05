# Almacenamiento: disco, montajes y ubicaciones externas

Cada carpeta (las personales y cada carpeta compartida) guarda sus archivos en un sitio:

| Dónde | Cómo se configura | Cuándo usarlo |
|---|---|---|
| **Disco del servidor** | Una ruta (`/srv/storageweb/shared/contabilidad`) | Lo normal |
| **Montaje** (NFS, SMB/CIFS, rclone, SSHFS…) | El sistema monta el recurso y StorageWeb usa su ruta, como si fuera el disco | Cuando ya hay un NAS o un servidor de ficheros y se puede montar en el servidor |
| **S3** (Amazon S3, MinIO, Wasabi, Backblaze B2, Cloudflare R2…) | Una **ubicación** de tipo S3 | Almacenamiento de objetos, sin montar nada |
| **SMB** (Windows, Samba, NAS) | Una **ubicación** de tipo SMB | Un recurso compartido de red sin montarlo (contenedores sin privilegios, Windows) |
| **SFTP** (SSH) | Una **ubicación** de tipo SFTP | Un servidor Linux, un NAS o un hosting con acceso SSH |
| **WebDAV** (Nextcloud, ownCloud, SharePoint, NAS) | Una **ubicación** de tipo WebDAV | Una nube privada o un NAS que ya publica WebDAV |
| **FTP / FTPS** | Una **ubicación** de tipo FTP | Equipos y hostings que solo ofrecen FTP (mejor con TLS) |
| **Azure Blob Storage** | Una **ubicación** de tipo Azure | Organizaciones en Azure (encaja con Entra ID) |

Se pueden mezclar: unas carpetas en el disco, otras en un bucket y las personales en el NAS.

!!! tip "¿Y Google Drive, OneDrive o Dropbox?"
    Móntalos con [rclone](https://rclone.org/) (ver más abajo). Google Cloud Storage funciona como **S3** en su modo compatible (claves HMAC, `endpoint_url` `https://storage.googleapis.com`).

## Montajes

Es la opción más sencilla y la que mejor rinde: StorageWeb no sabe que la carpeta es remota. El usuario del servicio (`storageweb`) debe poder leer y escribir en el punto de montaje.

=== "NFS"

    ```bash
    # /etc/fstab
    nas.empresa.local:/export/ficheros  /srv/storageweb/shared/nas  nfs  defaults,_netdev  0 0
    ```

=== "SMB / CIFS"

    ```bash
    # /etc/fstab (credenciales en un fichero con permisos 600)
    //nas.empresa.local/ficheros  /srv/storageweb/shared/nas  cifs  credentials=/etc/storageweb/nas.cred,uid=storageweb,gid=storageweb,file_mode=0660,dir_mode=0770,_netdev  0 0
    ```

=== "rclone"

    ```bash
    rclone mount drive:StorageWeb /srv/storageweb/shared/drive \
      --vfs-cache-mode writes --uid $(id -u storageweb) --gid $(id -g storageweb) --allow-other --daemon
    ```

=== "Docker"

    ```yaml
    # compose.yaml: un volumen NFS como carpeta compartida
    services:
      storageweb:
        volumes:
          - storageweb-data:/data
          - nas:/data/files/shared/nas
    volumes:
      nas:
        driver: local
        driver_opts: {type: nfs, o: "addr=nas.empresa.local,rw,nfsvers=4", device: ":/export/ficheros"}
    ```

Después, en *Acceso → Carpetas compartidas*, crea la carpeta con la ruta del montaje. Si el montaje falla, la carpeta aparece como que no existe (aviso en el Resumen) o, con `storage.create_shares`, se crearía vacía en el disco local: **monta antes de arrancar el servicio** (`_netdev`, `x-systemd.automount` o `After=remote-fs.target`).

## Ubicaciones externas

Una **ubicación** es una conexión a un almacenamiento externo (`storage.locations`), con su **etiqueta** (lo que se ve; se puede cambiar cuando quieras) y su **`uid`**, un UUID que la identifica y no cambia nunca:

- En la web se crea solo al guardarla: solo hay que poner la etiqueta.
- En `config.json` (o en `STORAGEWEB_STORAGE__LOCATIONS`) se escribe uno. Para sacar uno nuevo: `python -c "import uuid; print(uuid.uuid4())"`, o cópialo del ejemplo de la ⓘ de cualquier campo de una ubicación nueva.
- Las carpetas compartidas (`location`), las carpetas personales (`storage.home_location`) y la copia fuera (`maintenance.offsite_location`) se refieren a ella por ese `uid`.
- Una ubicación nueva nunca hereda nada de una borrada (su última prueba, su espacio, su estado, sus avisos), aunque tenga la misma etiqueta.

Se gestionan en *Sistema → Almacenamiento externo*:

```mermaid
flowchart LR
    subgraph SW [StorageWeb]
        H["Carpetas personales<br/>homes/{username}"]
        P[Proyectos]
        C[Contabilidad]
        M[Marketing]
    end
    H --> NAS[("Ubicación «nas»<br/>SMB")]
    P --> DISCO[("Disco del servidor<br/>o un montaje")]
    C --> S3[("Ubicación «s3»<br/>S3, MinIO…")]
    M --> DISCO
```

1. **Nueva ubicación**: primero se elige el tipo en una rejilla (SMB, SFTP, S3, Azure, WebDAV, FTP, cada uno con para qué sirve y, si lo necesita, el paquete opcional que hay que instalar) y luego se rellenan sus datos y credenciales.
2. **Guardar y probar** (en la caja *Última prueba* de la derecha; la ficha no tiene otra barra de guardar): guarda y comprueba que se puede listar la raíz. Después, *Probar ahora* vuelve a probar lo guardado; si cambias algo, en su lugar aparecen *Guardar y probar* y *Descartar*. Lo que escribes aquí no queda como borrador de ajustes: si sales con cambios sin guardar, se pregunta antes.
3. En *Acceso → Carpetas compartidas*, elige la ubicación en **Dónde están los archivos** y pon la **ruta dentro de ella** (`contabilidad`, `proyectos/2026`; vacía = su raíz).
4. Para las carpetas personales: *Acceso → Carpetas personales → Dónde están las carpetas personales* y, debajo, la **plantilla dentro de la ubicación** (`storage.home_location_template`, por defecto `homes/{username}`). Es distinta de la del disco del servidor (`storage.home_template`): las dos se guardan, así una puede estar fijada en `config.json` y cambiar de sitio desde la web sigue funcionando.

La **lista** enseña de cada ubicación su tipo, la dirección completa, qué carpetas la usan (con su enlace), su **estado**, la **última prueba** (conecta o falla, hace cuánto, lo que tardó y el motivo) y el **espacio**, en una de tres vistas que se eligen encima y se recuerdan: **Tarjetas** (arriba el nombre con el estado y los botones; abajo dirección, última prueba y espacio), **Filas** (una línea por ubicación, con la prueba, el espacio y su %, el estado y «⋯» —*Probar*, *Explorar*, *Editar*— en columnas alineadas: para muchas ubicaciones) y **Rejilla** (tarjetas de arriba abajo, varias por fila, con los botones al pie). Arriba, cuántas hay, cuántas se usan, cuántas tienen problemas, cuántas están sin probar, cuántas tienen poco espacio y lo libre en total de las que lo dicen. *Probar* lo hace en el momento, sin recargar, y **Probar todas** (arriba) prueba todas a la vez y renueva su espacio (salvo las que están en mantenimiento). La **ficha** de una ubicación tiene el formulario y, al lado, un resumen: la dirección completa, la última prueba con *Probar ahora*, quién la usa y el espacio.

En la ficha, además de los datos de conexión, tres opciones comunes a todos los tipos: **No cuenta para la cuota** (`quota_exempt`, ver [Cuotas](../acceso/cuotas.md)), el aviso de poco espacio y **Qué mira la búsqueda** (`search`): *Nada* (sus carpetas no salen en la página [Buscar](../../uso/buscar.md)), *Solo nombres* (de serie: nombre, tamaño y fecha), *También lo de dentro* (lee los archivos para encontrar texto en ellos, que es descargarlos: tráfico y, en S3 o Azure, coste) o *Dentro y huella* (además, la huella de lo que comparte tamaño con otro, para encontrar duplicados). Vale igual para la búsqueda en el momento y para el índice ([Buscador](buscador.md#huellas-y-duplicados)).

Debajo, **Lo que da** su tipo al listar: si da una marca de cambio (un archivo solo se vuelve a leer si cambió), un id al mover (se sigue sin leerlo otra vez) y una huella propia, con lo que significa en ese tipo. Y, si el índice ya la conoce, **Lo que costará** calcular sus huellas: sus archivos, cuántos comparten tamaño con otro, cuántos traen ya su huella y cuántos (y cuánto) se descargarían; una vez, y después solo lo nuevo o cambiado.

Nada de eso conecta al abrir la página: la última prueba la apuntan el botón *Probar* y las tareas de mantenimiento que ya prueban las ubicaciones (*Monitorización*, *Espacio del almacenamiento*), y el espacio, *Probar* y la tarea diaria *Espacio del almacenamiento*.

### Espacio

Cada ubicación dice cuánto espacio tiene si su protocolo lo permite:

| Tipo | Qué se sabe |
|---|---|
| SMB | Total y libre del recurso para esa cuenta (con sus cuotas). |
| SFTP | Total y libre, si el servidor tiene la extensión `statvfs@openssh.com` (OpenSSH y la mayoría de los NAS); si no, «este servidor no informa del espacio». |
| WebDAV | Lo libre y lo usado de las propiedades de cuota (RFC 4331: Nextcloud, ownCloud, Apache, IIS); sin cuota, no se sabe. |
| S3, Azure | Sin límite de espacio: el proveedor cobra por lo que se guarda. |
| FTP | Nada: no hay un comando estándar. |

La barra tiene tres partes: lo que ocupan ahí las **carpetas de StorageWeb**, lo de **otros** (otros programas, otras personas) y lo **libre**; en ámbar desde el 80 % usado y en rojo con **poco espacio**. La caja *Espacio* de la ficha añade el **ritmo** de los últimos 7 días («+4 GB al día · se llenaría en unos 10 meses») y **lo que ocupa cada carpeta** que la usa (las compartidas con su cuota, las personales con cuántas personas, la copia de seguridad fuera del servidor). Lo de StorageWeb lo mide la tarea diaria (lo que ya midieron las cuotas, o recorriendo cada carpeta con un tiempo acotado: si no le da tiempo, «al menos …»). Si una medida falla, se ve el error y la última medida buena.

**Avisar cuando el espacio libre baje del …%** (en la caja *Espacio*, `low_space_percent`, 10 por defecto, 0 = no avisar): por debajo, la ubicación sale en rojo y el *Resumen* avisa con «Queda poco espacio en …» (y, con las [notificaciones](notificaciones.md) encendidas, se envía como los demás avisos).

### Explorar

**Explorar** (en la lista y arriba en la ficha) enseña lo que hay en la ubicación y **para qué es cada carpeta**. En la raíz, agrupado: carpetas compartidas, las que contienen carpetas de StorageWeb, carpetas personales, copias fuera del servidor, **sin usar** (ninguna carpeta de StorageWeb las usa: restos de una ruta cambiada, de una prueba…) y archivos sueltos. Dentro de una carpeta, una tabla con su tamaño y fecha.

- **Solo para ver**: los archivos no se abren ni se descargan desde aquí; para eso está su carpeta compartida, con sus permisos.
- **Las carpetas personales** enseñan solo el nombre y lo que ocupan: nunca se entra en ellas. Las que no son de ninguna cuenta (una cuenta borrada) salen como *carpeta personal de una cuenta que ya no existe*.
- **Tamaños**: los que ya midieron las cuotas o el botón **Medir** (una carpeta, como mucho 20 segundos; *Medir todo*, las de la carpeta abierta, como mucho un minuto entre todas; lo que no dé tiempo sale como «al menos …»). Nada se recorre sin pedirlo.
- **Borrar…** solo aparece en las carpetas que no usa nadie: pide **escribir su nombre**, no pasa por la papelera (no es de ninguna carpeta de StorageWeb) y se hace en segundo plano, con su barra; justo antes de borrar se vuelve a comprobar que sigue sin usarla nadie.
- Cada carpeta que se abre queda en la auditoría (`location_browsed`), y cada borrado como `location_folder_deleted`. En mantenimiento no se explora.

### Solo lectura y mantenimiento

El **selector del estado** (en la lista y junto al nombre en el resumen de la ficha) abre un menú que la pone al momento en:

| Estado | Qué pasa |
|---|---|
| **Activa** | Como siempre. |
| **Solo lectura** | Sus carpetas se ven y se descargan, pero no se escribe nada: para migrar los datos o copiarlos sin que nadie los cambie mientras tanto. |
| **En mantenimiento** | Sus carpetas no se abren (la web enseña el mensaje; WebDAV, la API y la extensión de VS Code reciben 503 [`location_maintenance`](../../referencia/codigos-de-error.md) y lo reintentan más tarde, sin borrar ni subir nada) y StorageWeb no se conecta a ella: las tareas (monitorización, espacio, copia fuera del servidor) la saltan y no avisan de que falla ni de que le queda poco espacio. *Probar* sigue funcionando, a mano, para saber si ya está bien. |

**Mensaje y hora de vuelta…**, en el mismo menú, abre un diálogo (con el estado de ahora marcado) para poner un **mensaje** para la gente («Mantenimiento programado», «Cambio de discos»…) y una **hora de vuelta**: llegada esa hora está activa otra vez sola. Elegir *En servicio* la reactiva en el momento. En la lista, una ubicación en mantenimiento o solo lectura lleva una franja de su color y su mensaje. Las tareas en segundo plano que estén moviendo, copiando o borrando en ella se paran antes del siguiente elemento. Mientras no esté activa, el *Resumen* lo dice (un aviso informativo), y queda en la auditoría (`location_maintenance`, `location_read_only`, `location_enabled`).

No es configuración sino cómo está ahora: también se puede cambiar en las ubicaciones que vienen de `config.json` o del entorno, que por lo demás se ven de solo lectura.

![Sistema → Almacenamiento externo con una ubicación SMB](../../img/admin/ubicaciones.webp)

Requisitos: las bibliotecas no se instalan por defecto con `pip`.

```bash
pip install 'storageweb[s3]'        # boto3
pip install 'storageweb[smb]'       # smbprotocol
pip install 'storageweb[sftp]'      # paramiko
pip install 'storageweb[azure]'     # azure-storage-blob
pip install 'storageweb[s3,smb,sftp,azure]'
```

FTP/FTPS y WebDAV no necesitan nada: usan la biblioteca estándar de Python. La imagen Docker ya incluye todas. Sin la que haga falta, la carpeta muestra el error con el comando que falta y las demás siguen funcionando.

La lista completa de opciones de cada tipo, con sus valores por defecto, está en la [referencia de configuración](../../referencia/configuracion.md#tipos-de-ubicacion-storagelocationstype).

### S3

| Campo | |
|---|---|
| `bucket` | Bucket (obligatorio) |
| `prefix` | Carpeta dentro del bucket donde va todo (vacía = el bucket entero) |
| `region` | Región (`eu-west-1`); vacía = la del entorno |
| `endpoint_url` | Solo para servicios que no son Amazon S3: `https://minio.empresa.local:9000` |
| `path_style` | Direcciones `endpoint/bucket` en vez de `bucket.endpoint` (MinIO suele necesitarlo) |
| `access_key`, `secret_key` | Credenciales. Vacías = las del entorno del servidor (`AWS_ACCESS_KEY_ID`, `~/.aws/credentials`, rol IAM) |

- Las carpetas son prefijos de clave. Al crear una carpeta vacía se guarda un objeto marcador `carpeta/`.
- **Renombrar o borrar una carpeta** copia o borra sus objetos uno a uno: con muchos archivos tarda.
- Permisos mínimos de la clave sobre el bucket: `s3:ListBucket`, `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject` (y `s3:AbortMultipartUpload` para las subidas grandes).

```json
{"storage": {"locations": [
  {"uid": "6f1c0a52-3d4e-4b8a-9c71-2e5d8f0b4a63", "label": "MinIO", "type": "s3", "bucket": "ficheros", "prefix": "storageweb",
   "endpoint_url": "https://minio.empresa.local:9000", "path_style": true,
   "access_key": "storageweb", "secret_key": "…"}
]}}
```

### SMB

| Campo | |
|---|---|
| `server`, `port` | Servidor y puerto (445) |
| `share` | Recurso compartido (`ficheros` en `\\nas\ficheros`) |
| `path` | Carpeta dentro del recurso (vacía = el recurso entero) |
| `username`, `password` | Cuenta con permiso de lectura y escritura (`EMPRESA\storageweb`) |
| `encrypt` | Cifrar el tráfico (SMB 3); actívalo salvo que el servidor no lo admita |

```json
{"storage": {"locations": [
  {"uid": "a3d2e8f1-5b7c-4e09-8a6d-1c4f7b2e9d30", "label": "NAS de la oficina", "type": "smb", "server": "nas.empresa.local",
   "share": "ficheros", "path": "storageweb", "username": "EMPRESA\\storageweb", "password": "…"}
]}}
```

### SFTP

| Campo | |
|---|---|
| `host`, `port` | Servidor y puerto SSH (22) |
| `path` | Carpeta del servidor: absoluta (`/srv/datos`) o relativa a la del usuario (vacía = esa carpeta) |
| `host_key` | Clave del servidor: la línea de `ssh-keyscan servidor` o la huella `SHA256:…` (`ssh-keygen -lf`). **Vacía = se acepta cualquiera**: cómodo para probar, pero no protege de un servidor suplantado |
| `username` | Usuario |
| `password` | Contraseña o, con clave privada, su frase de paso (si tiene) |
| `private_key` | Clave privada (OpenSSH o PEM; Ed25519, ECDSA o RSA). Se pega en el campo de varias líneas |

```bash
ssh-keyscan -t ed25519 files.empresa.local     # el valor de host_key
```

```json
{"storage": {"locations": [
  {"uid": "c8b5f2a7-0e1d-4f36-b9a4-7d2c6e8f1a05", "label": "Servidor de ficheros", "type": "sftp", "host": "files.empresa.local",
   "path": "/srv/storageweb", "host_key": "ssh-ed25519 AAAAC3Nza…", "username": "storageweb",
   "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----\n…\n-----END OPENSSH PRIVATE KEY-----"}
]}}
```

Una conexión SSH por ubicación, con un canal por hilo; si se cae, se reabre sola en la siguiente operación.

### WebDAV

| Campo | |
|---|---|
| `url` | Dirección WebDAV. Nextcloud y ownCloud: `https://servidor/remote.php/dav/files/USUARIO/`; Synology: `https://nas:5006/`; SharePoint: la de la biblioteca |
| `path` | Carpeta dentro de esa dirección (vacía = su raíz) |
| `verify_tls` | Comprobar el certificado (desactívalo solo con un certificado propio del NAS) |
| `username`, `password` | Usuario y contraseña. En Nextcloud y ownCloud, mejor una **contraseña de aplicación** (*Configuración → Seguridad*) |

Las descargas piden por rangos (`Range`); si el servidor no los admite, funcionan igual pero reanudar descarga desde el principio.

### FTP / FTPS

| Campo | |
|---|---|
| `host`, `port` | Servidor y puerto (21) |
| `path` | Carpeta del servidor: absoluta (`/datos`) o relativa a la del usuario |
| `tls` | FTPS explícito (`AUTH TLS`): **activado por defecto**. Sin él, la contraseña y los archivos viajan sin cifrar |
| `verify_tls` | Comprobar el certificado (desactívalo solo con un certificado propio) |
| `username`, `password` | Usuario y contraseña (usuario vacío = anónimo) |

- Modo pasivo. Cada operación abre su conexión (FTP no admite varias a la vez), así que es más lento que los demás tipos.
- Lista con `MLSD`; con servidores antiguos sin `MLSD`, usa `NLST` y pregunta por cada nombre (más lento todavía).
- Las descargas empiezan donde haga falta con `REST` (reanudar, vídeo).

### Azure Blob Storage

| Campo | |
|---|---|
| `account`, `container` | Cuenta de almacenamiento y contenedor |
| `prefix` | Carpeta dentro del contenedor (vacía = el contenedor entero) |
| `endpoint` | Solo para Azurite o nubes soberanas (vacío = `https://CUENTA.blob.core.windows.net`) |
| `account_key` o `sas_token` | Clave de la cuenta, o un token SAS del contenedor con lectura, escritura, borrado y lista |

Como en S3, las carpetas son prefijos (una carpeta vacía es un blob `carpeta/`) y **renombrar copia y borra** blob a blob, pasando por el servidor de StorageWeb.

### Cómo funcionan las subidas y descargas

- **Subidas por partes:** las partes se reciben en `<data_dir>/uploads/` y, al completarse, el archivo se envía a la ubicación. Esa carpeta necesita espacio para los archivos que se estén subiendo a la vez; el límite de espacio se comprueba ahí.
- **Descargas:** se leen de la ubicación mientras se envían, con soporte de `Range` (reanudar descargas, vídeo).
- **Fallos:** si la ubicación no responde o rechaza las credenciales, solo fallan sus carpetas, con el motivo. *Sistema → Almacenamiento externo → Probar la conexión* da el detalle.

### Secretos y bloqueo

- Los secretos (`secret_key`, `password`, `private_key`, `account_key`, `sas_token`) se guardan en la base de datos de StorageWeb (o en `config.json` si los pones ahí) y nunca se vuelven a mostrar. Si dejas el campo vacío al editar, se conserva el guardado. `check-config` y *Sistema → Información* los ocultan.
- Las ubicaciones de `config.json` o de `STORAGEWEB_STORAGE__LOCATIONS` (JSON) se ven en la página con su origen y de solo lectura; junto a ellas se pueden crear otras desde la web, que se guardan en la base de datos. Si un `uid` está en los dos sitios, manda el de `config.json`. Lo mismo con las carpetas compartidas (`storage.shares`) y la cuota de cada grupo (`storage.group_quotas`).
- El `uid` de una ubicación no cambia nunca (las carpetas lo usan); su etiqueta sí. No se puede quitar mientras alguna carpeta la use, y quitarla no borra ningún archivo.

## Limitaciones

- Los archivos no se mueven al cambiar una carpeta de sitio: cópialos antes (por ejemplo con `rclone copy` o `aws s3 sync`).
- Las copias de seguridad de StorageWeb (*Sistema → Copias*) son de la base de datos y la configuración, no de los archivos, estén donde estén.
