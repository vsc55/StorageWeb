# Almacenamiento: disco, montajes y ubicaciones remotas

Cada carpeta (las personales y cada carpeta compartida) guarda sus archivos en un sitio:

| Dónde | Cómo se configura | Cuándo usarlo |
|---|---|---|
| **Disco del servidor** | Una ruta (`/srv/storageweb/shared/contabilidad`) | Lo normal |
| **Montaje** (NFS, SMB/CIFS, rclone, SSHFS…) | El sistema monta el recurso y StorageWeb usa su ruta, como si fuera el disco | Cuando ya hay un NAS o un servidor de archivos y se puede montar en el servidor |
| **S3** (Amazon S3, MinIO, Wasabi, Backblaze B2, Cloudflare R2…) | Una **ubicación** de tipo S3 | Almacenamiento de objetos, sin montar nada |
| **SMB** (Windows, Samba, NAS) | Una **ubicación** de tipo SMB | Un recurso compartido de red sin montarlo (contenedores sin privilegios, Windows) |
| **SFTP** (SSH) | Una **ubicación** de tipo SFTP | Un servidor Linux, un NAS o un hosting con acceso SSH |
| **WebDAV** (Nextcloud, ownCloud, SharePoint, NAS) | Una **ubicación** de tipo WebDAV | Una nube privada o un NAS que ya publica WebDAV |
| **FTP / FTPS** | Una **ubicación** de tipo FTP | Equipos y hostings que solo ofrecen FTP (mejor con TLS) |
| **Azure Blob Storage** | Una **ubicación** de tipo Azure | Organizaciones en Azure (encaja con Entra ID) |

Se pueden mezclar: unas carpetas en el disco, otras en un bucket y las personales en el NAS.

!!! tip "¿Y Google Drive, OneDrive o Dropbox?"
    Móntalos con [rclone](https://rclone.org/) (ver más abajo). Google Cloud Storage funciona como **S3** en su modo compatible (claves HMAC, `endpoint_url` `https://storage.googleapis.com`).

## El disco del servidor

En *Sistema → Almacenamiento*, el **disco del servidor** es la primera entrada de la lista, fija (no se crea ni se
quita), y tiene su ficha como las ubicaciones, con cuatro pestañas:

- **Resumen**: su espacio (se mide al momento, sin conectar a nada; con el 90 % o más usado, avisa), cuántas carpetas permitidas y cuántas en uso, y
  quién lo usa (cada carpeta compartida, la plantilla de las personales y las carpetas personales propias).
- **Permitidas** y **En uso**: las carpetas del disco donde puede haber carpetas de StorageWeb (abajo).
- **Explorar**: para mirar, sin cambiar ni borrar nada. Empieza en las carpetas permitidas (sin ninguna, en la carpeta
  común de las que están en uso) y no sale de ellas; cada carpeta dice si es de StorageWeb (una compartida, las
  personales o la propia de alguien) o cuántas tiene dentro. Una ruta de red no se abre nunca. Queda en la auditoría
  (`disk_browsed`).

En *Ahora*, el disco es el primero de «El espacio de cada una»: su barra va en gris, porque lo usado es de todo lo que
hay en el disco, no solo de StorageWeb.

![Sistema → Almacenamiento → Disco del servidor, pestaña Permitidas en la vista Tabla: cada carpeta permitida con lo que tiene dentro y su espacio libre](../../img/admin/carpetas-servidor.webp)

### Carpetas permitidas

En la pestaña *Permitidas* (`storage.allowed_folders`) se dice en qué carpetas del disco del servidor puede haber
carpetas compartidas y personales (rutas absolutas, por ejemplo `/srv/storageweb`). Vacío, como viene de serie, vale
cualquiera. Con una lista:

- No se puede guardar una carpeta compartida en el disco, la plantilla de las carpetas personales ni la carpeta
  personal propia de una persona (web y `storageweb-admin user-create/user-update --home-path`) fuera de ellas.
- Una que ya estaba fuera deja de abrirse («no disponible») hasta que se mueva o se añada su carpeta. La página
  enseña antes de guardar cuáles quedarían fuera.
- El botón *Examinar* solo lista lo que hay dentro de ellas.
- Se compara la ruta real: `..` y los enlaces simbólicos que salen de ellas cuentan como fuera.
- El archivo de la auditoría (`audit.file`, *Seguridad → Auditoría*) también tiene que estar dentro de ellas: el
  servidor añade líneas a ese archivo. Aunque no haya lista, nunca puede estar en la carpeta de datos ni ser el
  `config.json`, y una ruta de red (`\\equipo\recurso`) solo vale si está dentro de una carpeta permitida.

**Rutas de red**: una carpeta compartida o personal en el disco con una ruta de red (`\\nas\datos`, `//nas/datos`)
solo se acepta si está dentro de una carpeta permitida, **aunque no haya lista**: usarla es que el servidor se
conecte a ese equipo con la cuenta del servicio (en Windows, entregándole su hash NTLM). Para un NAS, mejor una
[ubicación SMB](#smb); si de verdad hay que usar la ruta, añádela a la lista.

Las ubicaciones (S3, SMB…) no son el disco del servidor y no se miran. Para que la lista no se pueda ampliar desde la
web, ponla en el `config.json` o en la variable `STORAGEWEB_STORAGE__ALLOWED_FOLDERS` (en JSON si alguna ruta tiene
espacios: `["/srv/storageweb", "/mnt/nas datos"]`): la página la muestra bloqueada.

Cada pestaña dice cómo está con un punto y una línea: *Permitidas* en naranja con «Sin restricción» si no hay lista;
*En uso* en rojo si alguna carpeta se queda fuera o tiene problemas. El punto del disco en la lista de la izquierda es
el mismo: verde, naranja sin restricción y rojo si alguna carpeta no se abre. Lo mismo llega al menú de *Sistema*
(*Almacenamiento*, con su punto) y al [Resumen](../index.md) como un aviso: informativo sin lista, de aviso si alguna
carpeta no se abre.

- **Permitidas**: la lista, de dos maneras que se eligen arriba a la derecha (se recuerda en el navegador):
  - **Tabla**: una fila por carpeta, con lo que tiene dentro (las carpetas de StorageWeb), si no existe («no existe»,
    «sin usar» —se puede quitar si no hace falta—) y su espacio libre, y la × para quitarla.
  - **Árbol**: cada disco con las carpetas en uso y las permitidas, cada nivel con un interruptor que permite todo lo
    que cuelga de él (y quita de la lista las que quedan dentro, que ya sobran). Lo permitido se tiñe de verde; una
    carpeta en uso fuera de todas sale en rojo.

  Se añade escribiendo la ruta o con *Examinar* (aquí recorre todo el disco, no solo las permitidas: es para ampliar
  la lista; solo mientras la lista se pueda cambiar desde la web); como cualquier ajuste, se aplica al guardar (la
  barra de guardar de siempre).
  - **Sin lista**, las carpetas que ya están en uso salen como **sugeridas**, cada una con *Permitir*, y el aviso de
    arriba tiene **Permitir solo las N que están en uso**, que las pone todas en la lista (falta guardar). Es la forma
    rápida de cerrar el resto del disco.
  - Si alguna carpeta en uso **se queda fuera** de la lista (por ejemplo, la carpeta personal propia de alguien puesta
    antes de la lista, o una permitida que se acaba de quitar), sale en rojo con **Permitir** para añadirla.
- **En uso**: una placa con cuántas hay, cuántas quedan dentro y fuera, cuántas tienen problemas (no existen o son
  de solo lectura) y el espacio libre de cada disco; debajo, un bloque por carpeta permitida con las que tiene dentro
  (qué es, la ruta real —y cómo se escribió, si se ve distinta— y si existe y se puede escribir) y, en rojo, las de
  fuera. Sin lista, se agrupan bajo la carpeta común de las que están en el mismo disco, con **Permitir esta
  carpeta** (la añade a *Permitidas*; falta guardar). La carpeta de las personales que aún no existe sale como «se
  crea al hacer falta». Las rutas de red no se comprueban (sería conectarse a ese equipo).

## Montajes

Es la opción más sencilla y la que mejor rinde: StorageWeb no sabe que la carpeta es remota. El usuario del servicio (`storageweb`) debe poder leer y escribir en el punto de montaje.

=== "NFS"

    ```bash
    # /etc/fstab
    nas.empresa.local:/export/archivos  /srv/storageweb/shared/nas  nfs  defaults,_netdev  0 0
    ```

=== "SMB / CIFS"

    ```bash
    # /etc/fstab (credenciales en un archivo con permisos 600)
    //nas.empresa.local/archivos  /srv/storageweb/shared/nas  cifs  credentials=/etc/storageweb/nas.cred,uid=storageweb,gid=storageweb,file_mode=0660,dir_mode=0770,_netdev  0 0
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
        driver_opts: {type: nfs, o: "addr=nas.empresa.local,rw,nfsvers=4", device: ":/export/archivos"}
    ```

Después, en *Acceso → Carpetas compartidas*, crea la carpeta con la ruta del montaje. Si el montaje falla, la carpeta aparece como que no existe (aviso en el Resumen) o, con `storage.create_shares`, se crearía vacía en el disco local: **monta antes de arrancar el servicio** (`_netdev`, `x-systemd.automount` o `After=remote-fs.target`).

## Ubicaciones remotas

Una **ubicación** es una conexión a un almacenamiento remoto (`storage.locations`), con su **etiqueta** (lo que se ve; se puede cambiar cuando quieras) y su **`uid`**, un UUID que la identifica y no cambia nunca:

- En la web se crea solo al guardarla: solo hay que poner la etiqueta.
- En `config.json` (o en `STORAGEWEB_STORAGE__LOCATIONS`) se escribe uno. Para sacar uno nuevo: `python -c "import uuid; print(uuid.uuid4())"`, o cópialo del ejemplo de la ⓘ de cualquier campo de una ubicación nueva.
- Las carpetas compartidas (`location_uid`), las carpetas personales (`storage.home_location`) y la copia fuera (`maintenance.offsite_location`) se refieren a ella por ese `uid`.
- Una ubicación nueva nunca hereda nada de una borrada (su última prueba, su espacio, su estado, sus avisos), aunque tenga la misma etiqueta.

Se gestionan en *Sistema → Almacenamiento*:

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

1. **Nueva ubicación** (arriba, en la cabecera): primero el tipo (SMB, SFTP, S3, Azure, WebDAV, FTP), una tarjeta cada uno con para qué sirve y lo que da (si dice su espacio, si trae su huella al listar, si mover es rápido o es copiar); del elegido, lo que vas a necesitar, lo que costará y, si falta, el paquete opcional que hay que instalar. Después, en la pestaña *Conexión*, sus datos y credenciales. *Clonar* (en la cabecera de una) empieza una nueva igual, con la etiqueta «(copia)» y sin sus secretos.
2. **Probar lo escrito** y **Guardar** (debajo de las pestañas): *Probar lo escrito* comprueba, sin guardar nada, que se puede listar la raíz con lo que hay en el formulario; *Guardar* solo se activa cuando esa prueba ha pasado con exactamente lo escrito, y guarda y vuelve a probar. Con cambios aparece también *Descartar*. Lo que escribes aquí no queda como borrador de ajustes: si sales con cambios sin guardar, se pregunta antes.
3. En *Acceso → Carpetas compartidas*, elige la ubicación en **Dónde están los archivos** y pon la **ruta dentro de ella** (`contabilidad`, `proyectos/2026`; vacía = su raíz).
4. Para las carpetas personales: *Acceso → Carpetas personales → Dónde están las carpetas personales* y, debajo, la **plantilla dentro de la ubicación** (`storage.home_location_template`, de forma predeterminada `homes/{username}`). Es distinta de la del disco del servidor (`storage.home_template`): las dos se guardan, así una puede estar fijada en `config.json` y cambiar de sitio desde la web sigue funcionando.

La página tiene dos partes, a la izquierda:

- **Ahora**: solo datos, sin conectarse a nada. Arriba *Actualizar* y el **periodo** (24 horas, 7 días —predeterminado— o 30 días, que es lo que se guardan las pruebas; se recuerda). Cuatro cifras (cuántas conectan, cuántas se usan y para qué, el espacio libre de las que lo dicen y cuál se llenará antes, con su ritmo), **el espacio de cada una** (su barra: lo de StorageWeb, lo demás y lo libre; lleva a su pestaña *Espacio*), **las pruebas de cada día** (una casilla por día del periodo, por hora con 24 horas: verde si conectó, rojo si alguna prueba falló, ámbar en mantenimiento, gris sin pruebas; las apuntan *Probar* y las tareas *Monitorización* y *Espacio del almacenamiento*) y **lo que ha pasado** en el periodo, en la cronología de siempre: lo de la [auditoría](../seguridad/auditoria.md) (quién creó, cambió, probó, exploró —con lo que borró— o puso en mantenimiento cada una) y, de las pruebas de las tareas, cuándo una dejó de responder y cuándo volvió. Sin ninguna ubicación, qué es una y para qué sirve.
- **Ubicaciones**: **lista y ficha**. Todas cuelgan de «Ubicaciones» en el menú de la izquierda, una línea cada una (su nombre, su tipo con lo usado o su estado, y un punto: conecta, falla, sin probar, solo lectura o en mantenimiento; la de `config.json` o del entorno, con su distintivo; con más de ocho, un buscador). La ficha de la elegida, a todo el ancho: su cabecera (la etiqueta del tipo, el nombre, quién la usa; **Probar**, **Explorar** y **Clonar**; el lápiz junto al nombre cambia el nombre y la descripción, en una ventana que guarda en el momento, sin volver a probar la conexión) y sus pestañas, que se recuerdan en la dirección (`?tab=`):

| Pestaña | Qué tiene |
|---|---|
| **Resumen** | El estado si no está en servicio (con *Reactivar*); la última prueba, el espacio y lo que ocupa StorageWeb; qué es (la dirección, el tipo con su usuario, quién la usa y en qué ruta, la descripción, qué mira la búsqueda, si cuenta para la cuota y quién la creó y la cambió). |
| **Espacio** | Lo libre, lo que ocupa StorageWeb, cuánto crece y cuándo se llenará; **cómo se ha ido llenando** (cada día medido, lo de StorageWeb y lo demás frente al total de ahora, con la raya del aviso), lo que ocupa cada carpeta y el aviso de poco espacio (abajo). |
| **Estado** | Activa, solo lectura o en mantenimiento (cada una con su icono), con lo que verá quien intente entrar y hasta cuándo (se guarda con la barra de guardar, que sale al cambiar algo; también en las que vienen de `config.json`); lo que ve cada uno ahora (la web, la unidad de red y VS Code, las tareas: cada uno con su estado) y, en la cronología de siempre, los cambios anteriores con cuánto duró cada pausa. |
| **Explorar** | Lo que hay en la ubicación (abajo). Solo se conecta al abrir la pestaña. |
| **Búsqueda** | Qué mira la búsqueda, **cómo va el índice aquí** (carpetas listadas, la última ejecución, archivos y cuántos cambiaron fuera, con su enlace a [Integridad](../seguridad/integridad.md); **Indexar ahora** pasa la tarea *Índice de búsqueda* entera solo por esta ubicación, en segundo plano y con su barra), lo que da su tipo al listar, lo que costarán sus huellas y los duplicados. |
| **Conexión** | Los datos de conexión (al crear una, también el nombre y la descripción) y las credenciales del tipo —**escritas aquí** o **una credencial guardada** de [*Seguridad → Credenciales*](../seguridad/credenciales.md), que se cambia allí una vez para todas las que la usan; *Guardarla como credencial* pasa lo escrito a una—, y cómo se usa: *El servidor es Windows* (en los tipos que lo tienen) y **No cuenta para la cuota** (`quota_exempt`, ver [Cuotas](../acceso/cuotas.md)). Al lado (encima, si no cabe), **cómo conecta con lo escrito**: un esquema que se rehace al escribir —StorageWeb, el protocolo con su cifrado y su puerto, el servidor, la cuenta con la que entra y la carpeta—, en verde si la última prueba conectó y en rojo si falló; debajo, esa prueba, **Probar lo escrito**, la dirección completa guardada y su identificador (para copiarlo a `config.json` o a la API). Al final, **Eliminar la ubicación**, que solo se puede si no la usa ninguna carpeta (los archivos no se borran). |

![Sistema → Almacenamiento → Ahora, con una ubicación SMB](../../img/admin/ubicaciones.webp)

![La ficha de una ubicación SMB, en la pestaña Resumen](../../img/admin/ubicaciones-ficha.webp)

Al cambiar algo, debajo de las pestañas sale la barra de guardar de siempre, con cuántos cambios hay, *Descartar* y *Guardar*: lo que cambia de la conexión (dónde está y con qué entra) hay que probarlo antes con *Probar lo escrito*; el nombre, la búsqueda o el aviso de espacio se guardan sin más. *Probar* lo hace en el momento, sin recargar, y **Probar todas** (en la banda de arriba) prueba todas a la vez y renueva su espacio (salvo las que están en mantenimiento). Una ubicación nueva solo tiene *Búsqueda* y *Conexión*: la dirección completa y su identificador se ven al guardarla.

**Qué mira la búsqueda** (`search_mode`, pestaña *Búsqueda*): *Nada* (sus carpetas no salen en la página [Buscar](../../uso/buscar.md)), *Solo nombres* (predeterminado: nombre, tamaño y fecha), *También lo de dentro* (lee los archivos para encontrar texto en ellos, que es descargarlos: tráfico y, en S3 o Azure, coste) o *Dentro y huella* (además, la huella de lo que comparte tamaño con otro, para encontrar duplicados, que salen en *Buscar → Duplicados*). Vale igual para la búsqueda en el momento y para el índice ([Buscador](buscador.md#huellas-y-duplicados)); con el buscador en el momento solo decide si sus carpetas salen.

Debajo, **Lo que da** su tipo al listar: si da una marca de cambio (un archivo solo se vuelve a leer si cambió), un id al mover (se sigue sin leerlo otra vez) y una huella propia, con lo que significa en ese tipo. Y, si el índice ya la conoce, **Lo que costará** calcular sus huellas: sus archivos, cuántos comparten tamaño con otro, cuántos traen ya su huella y cuántos (y cuánto) se descargarían; una vez, y después solo lo nuevo o cambiado.

Nada de eso conecta al abrir la página (salvo la pestaña *Explorar*): la última prueba la apuntan el botón *Probar* y las tareas de mantenimiento que ya prueban las ubicaciones (*Monitorización*, *Espacio del almacenamiento*), y el espacio, *Probar* y la tarea diaria *Espacio del almacenamiento*.

### Espacio

Cada ubicación dice cuánto espacio tiene si su protocolo lo permite:

| Tipo | Qué se sabe |
|---|---|
| SMB | Total y libre del recurso para esa cuenta (con sus cuotas). |
| SFTP | Total y libre, si el servidor tiene la extensión `statvfs@openssh.com` (OpenSSH y la mayoría de los NAS); si no, «este servidor no informa del espacio». |
| WebDAV | Lo libre y lo usado de las propiedades de cuota (RFC 4331: Nextcloud, ownCloud, Apache, IIS); sin cuota, no se sabe. |
| S3, Azure | Sin límite de espacio: el proveedor cobra por lo que se guarda. |
| FTP | Nada: no hay un comando estándar. |

La barra tiene tres partes: lo que ocupan ahí las **carpetas de StorageWeb**, lo de **otros** (otros programas, otras personas) y lo **libre**; en ámbar desde el 80 % usado y en rojo con **poco espacio**. La pestaña *Espacio* añade el **ritmo** de los últimos 7 días («4 GB/día», «se llenará en 41 días, hacia el 29 de enero») y **lo que ocupa cada carpeta** que la usa (las compartidas con su cuota, las personales con cuántas personas, la copia de seguridad fuera del servidor). Lo de StorageWeb lo mide la tarea diaria (lo que ya midieron las cuotas, o recorriendo cada carpeta con un tiempo acotado: si no le da tiempo, «al menos …»). Si una medida falla, se ve el error y la última medida buena. La historia se guarda 120 días ([se puede cambiar](mantenimiento.md#cuanto-se-guarda)).

**Avisar cuando el espacio libre baje del …%** (en la pestaña *Espacio*, `low_space_percent`, 10 de forma predeterminada, 0 = no avisar): por debajo, la ubicación sale en rojo y el *Resumen* avisa con «Queda poco espacio en …» (y, con las [notificaciones](notificaciones.md) encendidas, se envía como los demás avisos).

### Cómo se guarda un archivo

Un archivo aparece en su sitio cuando está **entero**. Si la conexión se corta a mitad, el que había sigue como estaba:

| Tipo | Cómo |
|---|---|
| S3, Azure | El servicio solo enseña el archivo cuando ha llegado completo |
| SMB, SFTP, FTP, WebDAV | Se escribe al lado con un nombre temporal (`.sw-upload-….part`) y después se renombra |
| Nextcloud, ownCloud, otro StorageWeb | Directamente: ya lo hacen ellos, y así no se pierden las versiones ni los enlaces del archivo |

La cuenta de la ubicación necesita permiso para **renombrar y borrar**, además de escribir. Si el servidor se cae en ese momento puede quedar un archivo temporal, que StorageWeb no enseña y se puede borrar. En las carpetas del propio servidor los borra la tarea *Subidas a medias*.

### Explorar

**Explorar** (una pestaña de la ficha) enseña lo que hay en la ubicación y **para qué es cada carpeta**. En la raíz, tres cifras (lo que ocupa lo de StorageWeb, las copias fuera del servidor y lo que no usa nadie, que se puede borrar) y una tabla agrupada: carpetas compartidas, las personales (la carpeta que las contiene, con cuántas son), copias fuera del servidor, las que contienen carpetas de StorageWeb, **sin usar** (ninguna carpeta de StorageWeb las usa: restos de una ruta cambiada, de una prueba, la personal de una cuenta que ya no existe…) y archivos sueltos. Dentro de una carpeta, la misma tabla sin grupos, con su tamaño (y una barra, de la más grande) y su fecha.

- **Solo para ver**: los archivos no se abren ni se descargan desde aquí; para eso está su carpeta compartida, con sus permisos.
- **Las carpetas personales** enseñan solo el nombre y lo que ocupan: nunca se entra en ellas. Las que no son de ninguna cuenta (una cuenta borrada) salen como *carpeta personal de una cuenta que ya no existe*.
- **Tamaños**: los que ya midieron las cuotas o el botón **Medir** (una carpeta, como mucho 20 segundos; *Medir todo*, las de la carpeta abierta, como mucho un minuto entre todas; lo que no dé tiempo sale como «al menos …»). Nada se recorre sin pedirlo. De cada ubicación se guardan las 500 últimas medidas.
- **Eliminar…** solo aparece en las carpetas que no usa nadie: pide **escribir su nombre**, no pasa por la papelera (no es de ninguna carpeta de StorageWeb) y se hace en segundo plano, con su barra; justo antes de borrar se vuelve a comprobar que sigue sin usarla nadie.
- Cada carpeta que se abre queda en la auditoría (`location_browsed`), y cada borrado como `location_folder_deleted`. En mantenimiento no se explora.

### Solo lectura y mantenimiento

La pestaña **Estado** de la ficha la pone en:

| Estado | Qué pasa |
|---|---|
| **Activa** | Como siempre. |
| **Solo lectura** | Sus carpetas se ven y se descargan, pero no se escribe nada: para migrar los datos o copiarlos sin que nadie los cambie mientras tanto. |
| **En mantenimiento** | Sus carpetas no se abren (la web enseña el mensaje; WebDAV, la API y la extensión de VS Code reciben 503 [`location_maintenance`](../../referencia/codigos-de-error.md) y lo reintentan más tarde, sin borrar ni subir nada) y StorageWeb no se conecta a ella: las tareas (monitorización, espacio, copia fuera del servidor) la saltan y no avisan de que falla ni de que le queda poco espacio. *Probar* sigue funcionando, a mano, para saber si ya está bien. |

Con un **mensaje** para la gente («Mantenimiento programado», «Cambio de discos»…) y una **hora de vuelta**: llegada esa hora está activa otra vez sola. Elegir *Activa* y guardar (o *Reactivar* en el *Resumen*) la deja como siempre. En la lista, una ubicación en mantenimiento o solo lectura lleva un punto de su color y su estado, y su *Resumen*, una franja con su mensaje. Las tareas en segundo plano que estén moviendo, copiando o borrando en ella se paran antes del siguiente elemento. Mientras no esté activa, el *Resumen* lo dice (un aviso informativo), y queda en la auditoría (`location_paused`, `location_set_read_only`, `location_enabled`).

No es configuración sino cómo está ahora: también se puede cambiar en las ubicaciones que vienen de `config.json` o del entorno, que por lo demás se ven de solo lectura.


Requisitos: las bibliotecas no se instalan de forma predeterminada con `pip`.

```bash
pip install 'storageweb[s3]'        # boto3
pip install 'storageweb[smb]'       # smbprotocol
pip install 'storageweb[sftp]'      # paramiko
pip install 'storageweb[azure]'     # azure-storage-blob
pip install 'storageweb[s3,smb,sftp,azure]'
```

FTP/FTPS y WebDAV no necesitan nada: usan la biblioteca estándar de Python. La imagen Docker ya incluye todas. Sin la que haga falta, la carpeta muestra el error con el comando que falta y las demás siguen funcionando.

La lista completa de opciones de cada tipo, con sus valores predeterminados, está en la [referencia de configuración](../../referencia/configuracion.md#tipos-de-ubicacion-storagelocationstype).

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
  {"uid": "6f1c0a52-3d4e-4b8a-9c71-2e5d8f0b4a63", "label": "MinIO", "type": "s3", "bucket": "archivos", "prefix": "storageweb",
   "endpoint_url": "https://minio.empresa.local:9000", "path_style": true,
   "access_key": "storageweb", "secret_key": "…"}
]}}
```

### SMB

| Campo | |
|---|---|
| `host`, `port` | Servidor y puerto (445) |
| `share` | Recurso compartido (`archivos` en `\\nas\archivos`) |
| `path` | Carpeta dentro del recurso (vacía = el recurso entero) |
| `username`, `password` | Cuenta con permiso de lectura y escritura (`EMPRESA\storageweb`) |
| `encrypt` | Cifrar el tráfico (SMB 3); actívalo salvo que el servidor no lo admita |

```json
{"storage": {"locations": [
  {"uid": "a3d2e8f1-5b7c-4e09-8a6d-1c4f7b2e9d30", "label": "NAS de la oficina", "type": "smb", "host": "nas.empresa.local",
   "share": "archivos", "path": "storageweb", "username": "EMPRESA\\storageweb", "password": "…"}
]}}
```

En un **Samba**, deja `mangled names` como viene. Con `mangled names = no`, si un nombre lleva `:` o `\`, no se ve ninguno de los archivos de esa carpeta: Windows no los admite, y la biblioteca de SMB rechaza la lista entera. Cambia el nombre en el servidor o quita esa línea.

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
  {"uid": "c8b5f2a7-0e1d-4f36-b9a4-7d2c6e8f1a05", "label": "Servidor de archivos", "type": "sftp", "host": "files.empresa.local",
   "path": "/srv/storageweb", "host_key": "ssh-ed25519 AAAAC3Nza…", "username": "storageweb",
   "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----\n…\n-----END OPENSSH PRIVATE KEY-----"}
]}}
```

Una conexión SSH por ubicación, con un canal por hilo; si se cae, se reabre sola en la siguiente operación.

### WebDAV

| Campo | |
|---|---|
| `url` | Dirección WebDAV. Nextcloud y ownCloud: `https://servidor/remote.php/dav/files/USUARIO/`; Synology: `https://nas:5006/`; SharePoint: la de la biblioteca. Escribe la definitiva, con `https://`: si redirige a otra, da error |
| `path` | Carpeta dentro de esa dirección (vacía = su raíz) |
| `tls_verify` | Comprobar el certificado (desactívalo solo con un certificado propio del NAS) |
| `username`, `password` | Usuario y contraseña. En Nextcloud y ownCloud, mejor una **contraseña de aplicación** (*Configuración → Seguridad*) |

Las descargas piden por rangos (`Range`); si el servidor no los admite, funcionan igual pero reanudar descarga desde el principio.

### FTP / FTPS

| Campo | |
|---|---|
| `host`, `port` | Servidor y puerto (21) |
| `path` | Carpeta del servidor: absoluta (`/datos`) o relativa a la del usuario |
| `tls` | FTPS explícito (`AUTH TLS`): **encendido de forma predeterminada**. Sin él, la contraseña y los archivos viajan sin cifrar |
| `tls_verify` | Comprobar el certificado (desactívalo solo con un certificado propio) |
| `username`, `password` | Usuario y contraseña (usuario vacío = anónimo) |

- Modo pasivo. Cada cosa que se hace a la vez necesita su conexión (FTP no admite varias por la misma), así que es más lento que los demás tipos.
- Lista con `MLSD`; con servidores antiguos sin `MLSD`, usa `NLST` y pregunta por cada nombre (más lento todavía).
- Las descargas empiezan donde haga falta con `REST` (reanudar, vídeo).

### Azure Blob Storage

| Campo | |
|---|---|
| `account`, `container` | Cuenta de almacenamiento y contenedor |
| `prefix` | Carpeta dentro del contenedor (vacía = el contenedor entero) |
| `endpoint_url` | Solo para Azurite o nubes soberanas (vacío = `https://CUENTA.blob.core.windows.net`) |
| `account_key` o `sas_token` | Clave de la cuenta, o un token SAS del contenedor con lectura, escritura, borrado y lista |

Como en S3, las carpetas son prefijos (una carpeta vacía es un blob `carpeta/`) y **renombrar copia y borra** blob a blob, pasando por el servidor de StorageWeb.

### Si una no responde

Un NAS apagado, un corte de red o un servicio caído no paran StorageWeb:

- **Solo fallan sus carpetas**, y lo dicen: «no responde: prueba de nuevo en unos minutos». La unidad de red, la API y la extensión de VS Code reciben 503 [`location_unreachable`](../../referencia/codigos-de-error.md) y lo reintentan más tarde, sin borrar ni subir nada. La causa (no conecta, no contesta…) está en el registro del servidor y en *Probar*.
- **Se la espera poco.** En *Conexión → Si no responde* se dice cuánto; vacío, lo general:

| En la ficha | Qué es | Lo general |
|---|---|---|
| **Espera para conectar** | Segundos que se espera a que acepte la conexión | [`storage.remote_connect_seconds`](../../referencia/configuracion.md): 10 |
| **Espera al ver carpetas** | Segundos sin recibir nada cuando alguien abre una carpeta o mira un archivo | [`storage.remote_query_seconds`](../../referencia/configuracion.md): 15 |
| **Máximo de una consulta** | Lo que puede durar entera, aunque vaya contestando. Súbelo si tienes carpetas enormes en un servidor lento | [`storage.remote_total_seconds`](../../referencia/configuracion.md): 60 |
| **Espera al leer** | Segundos sin recibir nada al descargar, y en lo que va en segundo plano | [`storage.remote_read_seconds`](../../referencia/configuracion.md): 30 |
| **Espera al guardar** | Segundos sin avanzar al guardar, mover o eliminar. Es más larga porque hay servidores que no dicen nada hasta que acaban | [`storage.remote_write_seconds`](../../referencia/configuracion.md): 60 |
| **Intentos por petición** | Solo en S3 y Azure: cuántas veces se intenta lo que falla | [`storage.remote_attempts`](../../referencia/configuracion.md): 2 |
| **Operaciones a la vez** | Cuántas cosas se le piden a la vez. Bájalo si el servidor admite pocas conexiones | [`storage.remote_at_once`](../../referencia/configuracion.md): las que caben entre todas las ubicaciones, que son la mitad de los hilos ([`server.slow_threads`](../../referencia/configuracion.md)) |
| **Fallos para dejarla** | Cuántas veces seguidas sin responder | [`storage.remote_cut_after`](../../referencia/configuracion.md): 3 |
| **Cuánto se la deja** | Segundos sin preguntarle | [`storage.remote_cut_seconds`](../../referencia/configuracion.md): 30 |

**Una transferencia larga no se corta** mientras avance, dure lo que dure: esas esperas son del tiempo sin recibir nada. Los intentos no alargan la espera de quien mira una carpeta: a una ubicación que no contesta no se le repite la pregunta. Al guardar sí, para que una parte que se pierde no estropee una subida de horas.

En FTP y WebDAV, una conexión que acaba de usarse queda abierta 20 segundos por si hace falta otra vez: si el servidor cuenta las conexiones de cada usuario, verá alguna sin actividad.

- **No frena a las demás.** Las operaciones remotas ocupan como mucho una parte del servidor; el resto queda para la web y para el disco local. Quien no encuentra sitio espera unos segundos y, si sigue sin haberlo, recibe un 503 con cuándo volver. Descargar y guardar dejan sitio para ver carpetas, y los trabajos en segundo plano no pasan de la mitad.
- **Se la deja descansar.** Tras varias veces seguidas sin responder, sus carpetas fallan al momento, sin esperar. Si se cae la conexión con varias operaciones en marcha, cuenta como una sola vez. Pasado un rato se prueba una vez y, si contesta, todo sigue: no hay que reiniciar nada. *Probar* le pregunta siempre, y si contesta también la recupera.
- **Se ve.** Mientras no se le pregunta sale en rojo en la lista, en su *Resumen* (desde cuándo y por qué) y como aviso en el [Resumen](../index.md), sin esperar a la prueba siguiente. En su ficha está también lo que se le pide ahora y su tope, y todo va en las [métricas](monitorizacion.md).

### Cómo funcionan las subidas y descargas

- **Subidas por partes:** las partes se reciben en `<data_dir>/uploads/` y, al completarse, el archivo se envía a la ubicación. Esa carpeta necesita espacio para los archivos que se estén subiendo a la vez; el límite de espacio se comprueba ahí.
- **Descargas:** se leen de la ubicación mientras se envían, con soporte de `Range` (reanudar descargas, vídeo).
- **Fallos:** si la ubicación rechaza las credenciales o [no responde](#si-una-no-responde), solo fallan sus carpetas, con el motivo. *Sistema → Almacenamiento → Probar* da el detalle.

### El servidor es Windows

Si una ubicación SFTP, FTP o WebDAV apunta a un **servidor Windows**, marca **El servidor es Windows** (`windows_server`). Así se rechazan los nombres que Windows no toma tal cual (acabados en punto o espacio, con `:` o dispositivos como `CON`): allí `secreto.md.` o `secreto.md::$DATA` abrirían `secreto.md` saltándose los *ocultos para todos*, y `CON` colgaría la petición. En un servidor Linux déjala sin marcar: allí esos nombres son válidos (`Reunión 10:30.txt`). SMB lo hace siempre, y el disco local cuando StorageWeb corre en Windows.

### Secretos y bloqueo

- Los secretos (`secret_key`, `password`, `private_key`, `account_key`, `sas_token`) se guardan en la base de datos de StorageWeb (o en `config.json` si los pones ahí) y nunca se vuelven a mostrar. Si dejas el campo vacío al editar, se conserva el guardado, salvo que cambies el destino (servidor, puerto, usuario…): entonces hay que volver a escribirlo, para que nadie lo mande a otro sitio. `config-check` y *Sistema → Información* los ocultan.
- Las ubicaciones de `config.json` o de `STORAGEWEB_STORAGE__LOCATIONS` (JSON) se ven en la página con su origen y de solo lectura; junto a ellas se pueden crear otras desde la web, que se guardan en la base de datos. Si un `uid` está en los dos sitios, manda el de `config.json`. Lo mismo con las carpetas compartidas (`storage.shares`) y la cuota de cada grupo (`quotas.group_quotas`).
- El `uid` de una ubicación no cambia nunca (las carpetas lo usan); su etiqueta sí. No se puede eliminar mientras alguna carpeta la use, y eliminarla no borra ningún archivo.

## Limitaciones

- Los archivos no se mueven al cambiar una carpeta de sitio: cópialos antes (por ejemplo con `rclone copy` o `aws s3 sync`).
- Las copias de seguridad de StorageWeb (*Sistema → Copias de seguridad*) son de la base de datos y la configuración, no de los archivos, estén donde estén.
