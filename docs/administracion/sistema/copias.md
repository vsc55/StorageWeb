# Copias de seguridad

Hay que proteger dos cosas, y cada una se copia de forma distinta:

| Qué | Contiene | Cómo |
|---|---|---|
| **Estado del servicio** | Base de datos (usuarios, ajustes web, auditoría), `config.json`, `secret_key`, `encryption.key` | `storageweb backup-create` |
| **Archivos de los usuarios** | `/srv/storageweb` (homes y carpetas compartidas) | Herramientas incrementales: rsync, borg, restic o snapshots |

## `storageweb backup-create`

```bash
sudo storageweb-admin backup-create
# /var/lib/storageweb/backups/storageweb-backup-manual-20261112-101500.tar.gz
sudo storageweb-admin backup-list
```

- **Copia consistente** con el servicio en marcha: usa la API de backup en línea de SQLite y comprueba la integridad de la copia. Con la base de datos en [un servidor](../../instalacion/base-de-datos.md#las-copias) se leen todas las filas como estaban en un mismo momento, y la copia es igual: se puede restaurar con cualquier motor. Copiar el archivo `.db` a mano mientras el servicio escribe puede dar una copia dañada.
- **Contenido:** `manifest.json` (versión y esquema), `storageweb.db`, `storageweb-finder.db` (el [índice de *Buscar*](buscador.md), con las huellas que compara [*Integridad*](../seguridad/integridad.md)), `config.json`, `secret_key` y `encryption.key` (la [clave de cifrado](../seguridad/secretos.md) de los ajustes).
  Nada más: lo que se queda fuera está en [*Qué no lleva*](#que-no-lleva).
- **Permisos `0600`:** contiene hashes de contraseñas y, con la clave, los secretos de los ajustes (el `client_secret`, contraseñas de ubicaciones), así que guárdala cifrada fuera del servidor.
- **A mano o programada:** así, tal cual, es una copia **hecha a mano** y no elimina ninguna. Con **`--scheduled`**, para
  cron o un timer, cuenta como automática y después se eliminan las que la [retención](#retencion) ya no guarda.
  `--keep N` es lo mismo, pero guardando solo las N más recientes en lugar de seguir los ajustes. Con `--folder CARPETA`
  eliges otra carpeta.
- **Al lado de cada copia**, `<copia>.tar.gz.json`: su manifiesto y lo que ocupa cada archivo de dentro, para que la
  página la enseñe sin abrirla (abrir entera una copia grande tarda). Lo que manda es lo de dentro de la copia: si ese
  archivo falta o no corresponde a la copia (otro tamaño o fecha), la página enseña lo que dice el principio de la copia
  y la marca **Sin metadatos**, hasta que se regeneran; al borrar la copia desde la web se borra con ella (por la API, no: la copia sigue en la lista como *Falta el archivo*). No va en la base de datos a propósito: restaurar una copia la devolvería a como estaba
  entonces, sin las copias hechas después.

## Qué no lleva {#que-no-lleva}

| Qué | Dónde está | Si se pierde |
|---|---|---|
| **Los archivos de los usuarios** y su papelera | `/srv/storageweb` y las demás carpetas compartidas | No se recuperan: tienen su propia copia ([Archivos de los usuarios](#archivos-de-los-usuarios)) |
| El logo y las fotos | `<data_dir>/branding/` | Se vuelven a subir en *Sistema → Apariencia* |
| La lista propia de contraseñas comunes | `<data_dir>/common_passwords.txt` | Se vuelve a descargar o a subir en [*Seguridad → Contraseñas*](../seguridad/contrasenas.md#la-lista-de-contrasenas-comunes) |
| Las subidas a medias a una ubicación remota | `<data_dir>/uploads/` | Se empiezan de nuevo |
| Las miniaturas | `<data_dir>/thumbnails/` | Se rehacen solas |
| Lo que vale una sola vez: los códigos para conectar una aplicación, los inicios de sesión a medias y los códigos de recuperación que aún no se han enseñado | La base de datos, unos minutos | Se empieza otra vez |
| Las variables de entorno | La unidad de systemd, Compose… | Se vuelven a poner. La clave de `STORAGEWEB_ENCRYPTION_KEY` sí va en la copia |

Para no tener que rehacer nada, incluye `<data_dir>/branding/` y `<data_dir>/common_passwords.txt` en la copia de los archivos.

## Desde la web

*Sistema → Copias de seguridad* tiene arriba una banda que dice cómo están en una línea: cuándo se hizo la última, cada
cuánto se hacen solas, cuántas se guardan y lo que ocupan, y si van fuera del servidor (en naranja si las automáticas no
se están haciendo, si ninguna se puede restaurar aquí o si falló el último envío). Si alguna no se puede restaurar aquí,
dice cuántas; si no se puede ninguna, además, es un aviso del *Resumen*, con su punto en el menú. A su derecha, **Hacer una copia ahora**: hace la copia en segundo plano, con
un modal que va marcando cada paso (copiar la base de datos, añadir `config.json` y las claves, comprimir, eliminar las
que ya no se guardan y, si se envían fuera, enviarla). Debajo, seis pestañas.

![Sistema → Copias de seguridad](../../img/admin/copias.webp)

### Ahora

Solo datos, del periodo elegido (24 horas, 7 días, 30 días o todo), sacados de la [auditoría](../../referencia/auditoria.md)
(`backup_*`):

- **Las cifras**: la última copia (de dónde salió, lo que ocupa y si se envió fuera); cuántas **se pueden restaurar**
  aquí, con una tira de un trozo por copia (hasta 24); las **guardadas aquí**, lo que ocupan, la más antigua y cuántas se
  irán con la próxima; lo **enviado fuera** en el periodo
  (con los fallos); y las **restauraciones**.
- **Hasta dónde puedes volver**: la copia más antigua que se puede restaurar aquí y, si hay alguna de cada uno de los últimos
  días, de cuántos. Debajo, los escalones de la [retención](#retencion) guardada, de hoy hacia atrás: un cuadro por copia que
  puede guardar cada uno, con su color si la tiene y hueco si falta (con más de 31, una barra). Una misma copia puede contar en
  varios; las hechas o subidas a mano y las protegidas no cuentan, y se dice cuántas son. Si no hay copias automáticas
  programadas y nadie las hace solas (tampoco un cron), avisa, con un enlace para programarlas. No depende del periodo.
- **Lo que viene**: cuándo se hará la próxima automática y las próximas veces que se eliminará alguna, con cuántas, de qué día
  son y, si no es por los escalones, por qué (no sirven aquí, de antes de restaurar, pasan del espacio límite). Sin
  automáticas programadas, las que sobran se van al hacer la próxima copia desde la web o la API.
- **Copias hechas**: un gráfico por hora o por día según quién las hizo (automáticas, desde la web, desde la línea de
  comandos) y las fallidas.
- **Lo que ocupa cada copia** (las últimas, con lo que queda libre en el disco), en verde si se puede restaurar aquí,
  en naranja si no es compatible (rayada, la de una versión anterior; lisa, la de una más nueva) y en rojo si está dañada.
- **Compatibilidad**: la versión de StorageWeb y del esquema de aquí y, por grupos, cuántas copias se pueden restaurar y
  cuántas no, lo que ocupan y con qué versiones se hicieron. **Eliminar las que no sirven** borra, después de
  preguntar, las no compatibles de una versión anterior y las dañadas; las de una versión más nueva se quedan, porque
  servirán al actualizar.
- **Lo que ha pasado**: cada copia (con su envío fuera, si fue a la vez), lo descargado, subido, borrado, traído y
  restaurado, las que alguien protegió o dejó de proteger, y los fallos.

### Copias

Arriba, **lo que ocupan**: una barra con un trozo por copia (del color de su origen) frente a lo que queda libre en el
disco, cuánto ocupa cada origen y cuántas se irán con la próxima, con lo que liberan.

Debajo, **la lista por días** (Hoy, Ayer, la fecha), la más nueva primero:

- **Filtros por origen** (todas, automáticas, desde la web, línea de comandos, subidas, traídas, de antes de restaurar),
  con cuántas hay de cada uno, y un **buscador** (fecha, nombre, origen o quién).
- **No compatible**, en naranja: la copia es de otra versión de StorageWeb, con una base de datos que la de este servidor no
  conoce, y no se puede restaurar aquí. **Dañada**: no se puede leer. Al pasar el ratón, el motivo.
- **Sin metadatos**: no tiene al lado su `<copia>.tar.gz.json`. En su menú **⋯** (y en su ventana), **Regenerar los
  metadatos** (solo sale en estas) lo vuelve a hacer leyendo la copia entera; si resulta que está cortada o dañada, pasa a
  *Dañada*. **Origen desconocido**: alguien la dejó en la carpeta sin pasar por
  StorageWeb, y la auditoría no sabe nada de ella.
- **Falta el archivo**, en rojo: la copia se ha borrado o movido fuera de StorageWeb y solo queda su
  `<copia>.tar.gz.json`. No cuenta como guardada ni en la retención; su ventana dice cómo
  recuperarla (**traerla de fuera del servidor**, si se envió; **subirla** desde tu equipo con el mismo nombre, o
  devolver el archivo a su carpeta) y lo último que se supo de ella. También se puede **quitar de la lista**. Al volver
  el archivo, es una copia más. Mientras falte alguna, hay un
  aviso en el *Resumen* y un punto en el menú.
- Cada copia: la hora, su **origen** y quién, el archivo, la versión de StorageWeb y del esquema con que se hizo, lo que
  ocupa, **por qué se guarda** (con el color de su escalón) y **hasta cuándo** (ver [Retención](#retencion)) y, si se envían fuera, si también está
  allí. A la derecha, el **alfiler** (*Proteger*: no se elimina sola hasta que se deja de proteger), **ⓘ** (una ventana con todo lo que se sabe de ella
  sin abrirla, en dos columnas: su origen, su manifiesto y si se puede restaurar aquí; lo que lleva archivo a archivo y
  sus últimos sucesos, con un enlace a la auditoría para el resto; la raya de arriba es verde si se puede restaurar
  aquí, naranja si no es compatible y roja si está dañada. Si no se puede, una franja dice por qué, con su versión frente a la
  de este servidor, y se puede eliminar desde ahí, salvo que sea de una versión más nueva),
  y **⋯**, con lo demás: *Descargar*, *Restaurar* (si se puede aquí; la abre en la pestaña *Restaurar*), *Enviar fuera*,
  *Regenerar los metadatos* (si le faltan) y *Eliminar*.
- **Marcar varias**: aparece una barra con cuántas y lo que ocupan, y **Descargar** (una tras otra), **Enviar fuera**
  (sin una ubicación elegida en *Fuera del servidor*, apagado) y **Eliminar**.
- **Exportar** da la lista en CSV o JSON, también con por qué se guarda cada una y hasta cuándo.

### Automáticas

- **Cada cuánto**: la copia automática la hace el propio servicio con la tarea *Copia automática*, que se programa como
  las demás en [*Sistema → Mantenimiento → Programación*](mantenimiento.md) (`backup` en `maintenance.schedule`, de forma predeterminada
  *Nunca*). La pestaña dice cada cuánto y cuándo toca la próxima, con *Ejecutar ahora*. Es una alternativa al timer de
  systemd: no actives los dos. Si pasa el doble de ese tiempo sin una copia, el *Resumen* avisa.
- **Lo que se guarda**: los escalones en una línea, cuántas copias habrá con el tiempo y cuántas se irán con la próxima.
  Se cambia en *Retención*.
- **Las últimas ejecuciones de la tarea**, con lo que hizo cada una.

### Retención {#retencion}

Qué copias se guardan: muchas de las recientes y unas pocas de las antiguas, para poder volver lejos sin llenar el disco.
Se aplica **al hacer la siguiente copia** automática, desde la web o desde la API, y con `backup-create --scheduled`.

**Los escalones.** Cada uno pide unas copias, y una copia se guarda si la pide **alguno**. Con `0`, el escalón no cuenta.

| Escalón | Qué guarda | Ajuste | Predeterminado |
|---|---|---|---|
| Las últimas | Todas, sean de cuando sean | `maintenance.backup_keep_count` | 7 |
| Una al día | La más nueva de cada día | `maintenance.backup_keep_daily_count` | 14 días |
| Una a la semana | La más nueva de cada semana, de lunes a domingo | `maintenance.backup_keep_weekly_count` | 8 semanas |
| Una al mes | La más nueva de cada mes | `maintenance.backup_keep_monthly_count` | 12 meses |
| Una al año | La más nueva de cada año | `maintenance.backup_keep_yearly_count` | 3 años |

Los días, semanas, meses y años se cuentan hacia atrás desde hoy, en la zona horaria de StorageWeb. Con una copia al día,
lo predeterminado son unas 32 copias y tres años. Hay tres políticas ya hechas: **Sencilla** (solo las 7 últimas),
**Equilibrada** (la predeterminada) y **Larga** (14, 31, 26, 24 y 10). A la derecha, **Lo que tendrás con el tiempo**:
cuántas copias serán, lo que ocuparán y hasta dónde podrás volver con los números escritos, antes de guardarlos.

El selector de arriba cambia entre las de **este servidor** y las de **fuera**, que tienen sus propios escalones
(`maintenance.offsite_keep_*`): se puede guardar poco aquí y mucho allí.

**Límites y excepciones**

- **Las hechas a mano también siguen los escalones** (`maintenance.backup_rotate_manual`, desactivado de forma
  predeterminada): las que hace alguien desde la web, la API o `backup-create`. Desactivado, se quedan aparte: no ocupan
  sitio en los escalones y **no se eliminan nunca solas**, ni aquí ni fuera. Se reconocen por su nombre,
  `storageweb-backup-manual-<fecha>.tar.gz`.
- **Como mucho, este espacio** (`maintenance.backup_max_mb`, `0` = sin límite): si las que se guardan por los escalones se
  pasan, se van antes las más antiguas.
- **Las que ya no sirven aquí** (`maintenance.backup_unusable_keep_days`, 30 días): las no compatibles de una versión
  anterior y las dañadas no cuentan en los escalones y se eliminan a los días de saberse. Las de una versión más nueva se
  tratan como las demás, porque servirán al actualizar.
- **Las de antes de restaurar** (`maintenance.backup_safety_keep_days`, 90 días; `0` = siempre).

El espacio y los días son solo para las copias de este servidor.

**Nunca se eliminan solas** la más nueva que se puede restaurar, las **protegidas** (con el alfiler de *Copias*; tampoco
fuera del servidor), las que se suben a mano ni, si no siguen los escalones, las hechas a mano.

**Ver qué copias se irían** enseña, con los números escritos y sin guardarlos, qué copias se eliminarían con la próxima y
por qué, y por qué se queda cada una de las demás. Solo informa: ahí mismo se puede proteger una copia o dejar de protegerla, y
los números se guardan con la barra de abajo de la página. Cuántas se eliminaron queda en la auditoría, en la copia que se
hizo (`backup_created`, `removed_count=`).

### Fuera del servidor

Adónde se envían (ver [Copia fuera del servidor](#copia-fuera-del-servidor)), **cómo va** el envío (la última, los
últimos diez, *Probar la ubicación* y *Enviar la última otra vez*) y **las copias de allí**, que solo se leen al pedirlo.

### Restaurar

En paneles, como *Usuarios*: un panel del alto de la ventana con, a la izquierda, la **lista de copias** (con su propio
scroll y un buscador), en grupos por si sirven aquí (*Se puede restaurar*, *Al actualizar StorageWeb*, *Dañada* y *No
compatible*), cada una con un icono de su origen, la versión con que se hizo y lo que ocupa; al pie, fija, **subir una copia** de este u otro
servidor (soltándola o eligiéndola), que se comprueba antes de añadirla. A la derecha, la **ficha** de la elegida (de
serie, la más nueva): su fecha, si se puede restaurar y el nombre del archivo (con copiar); si se puede, también
*Descargar*, *Enviar fuera* y *Eliminar* y una franja con su origen, la versión de StorageWeb y del esquema, lo que ocupa
y si está fuera. Y tres pestañas:

- **Restaurar**: lo que pasará y la confirmación; debajo, la última restauración desde la web y cómo se hace
  [desde la línea de comandos](#restaurar-desde-la-linea-de-comandos). Si la elegida no sirve aquí, por qué y **qué
  puedes hacer**: restaurar la última que sí sirve (o hacer una copia ahora, si no hay ninguna), actualizar StorageWeb si
  la copia es más nueva, descargarla para un servidor con su versión si es anterior, o eliminarla.
- **Qué lleva**: cada archivo de la copia con lo que ocupa.
- **Historial**: lo que se ha hecho con ella (hecha, subida, traída, descargada, enviada fuera o no, restaurada).

Elegir otra copia o pestaña cambia solo el panel, sin recargar.

### Restaurar desde la web

En la pestaña **Restaurar**, con la copia elegida, hay que escribir **RESTAURAR** para confirmarlo. Entonces, con el servicio en marcha:

```mermaid
sequenceDiagram
    participant A as Admin
    participant S as StorageWeb
    participant D as Base de datos
    A->>S: Restaurar (escribe RESTAURAR)
    S->>S: Mantenimiento: el resto de peticiones recibe 503
    S->>S: Cancela lo que hay en segundo plano y espera a lo que está en marcha
    S->>D: Copia de lo actual («before-restore»)
    S->>D: Sustituye la base de datos y aplica las migraciones
    S->>D: Vuelve a cifrar los secretos con la clave de este servidor
    S->>D: Cierra todas las sesiones
    S->>S: Fin del mantenimiento
    S-->>A: Hecho (sigue dentro si es admin en la copia)
```

1. El servicio se pone **en mantenimiento**: el resto de peticiones (web, unidad de red, API) reciben `503` con `Retry-After` durante el momento que dura.
2. **Se para todo lo demás.** Lo que está en segundo plano (mover o borrar varios archivos, buscar, las tareas programadas) se cancela, y se espera a las peticiones que ya habían empezado. Si a los 30 segundos algo sigue en marcha, no se restaura nada y la página dice que se intente otra vez. Las descargas no lo impiden.
3. Se hace una **copia de lo actual**, `storageweb-backup-before-restore-<fecha>.tar.gz`, para poder volver atrás (restaurándola igual).
4. La base de datos se sustituye por la de la copia, entera o nada (en SQLite, con su API de copia; en un servidor, en una transacción), y se aplican las migraciones si la copia es de una versión anterior. Las de una versión **más nueva**, y las anteriores a la 0.10.0 (su base de datos ya no es compatible), se rechazan.
5. Se **cierran todas las sesiones**, para que no revivan las que había cuando se hizo la copia. Quien restaura sigue dentro si su cuenta es un administrador activo en la copia; si no, vuelve a la página de inicio de sesión.
6. Queda en la auditoría (de la base de datos restaurada) como `backup_restored`.

Desde la web **no** se restauran `config.json` ni la `secret_key` (las sesiones firmadas seguirían valiendo), ni, claro, los archivos de los usuarios. Los secretos de la copia se vuelven a cifrar con la clave de este servidor (con la de la copia, que va dentro), así que también funciona con una copia de otro servidor. Si varias instancias comparten la base de datos (`settings_profile`), para las demás antes de restaurar: solo la que restaura se pone en mantenimiento.

Las copias de antes de restaurar se guardan 90 días, y las subidas, hasta que las elimines (ver [Retención](#retencion)).

!!! warning "Restaura solo copias que sean tuyas"
    Una copia lleva **toda la base de datos**: cuentas, contraseñas (su hash), administradores, tokens y ajustes. Restaurar una copia que te pasa otra persona es darle el servidor: puede traer su propia cuenta de administrador. StorageWeb comprueba que el archivo sea una copia bien formada (solo los archivos que tiene que llevar, sin rutas que salgan de su sitio ni enlaces), pero no puede saber quién la hizo. Restaura solo copias de tus servidores, guardadas donde nadie más pueda cambiarlas.

## Programar las copias

**Lo más sencillo, en cualquier instalación,** es la tarea *Copia automática* del propio servicio ([*Automáticas*](#automaticas)): no necesita nada más. Lo de abajo es para quien prefiera su propio programador. No actives los dos.

=== "systemd (deb, rpm, Gentoo)"

    El timer viene instalado pero desactivado: hace una copia diaria entre las 03:15 y las 03:45 (`backup-create --scheduled`; el retraso es al azar) y guarda las que diga la [retención](#retencion).

    ```bash
    sudo systemctl enable --now storageweb-backup.timer
    systemctl list-timers storageweb-backup.timer
    journalctl -u storageweb-backup.service
    ```

    Para cambiar la hora, usa `sudo systemctl edit storageweb-backup.timer`. La retención se cambia en la web.

=== "cron (OpenRC)"

    ```cron
    # /etc/cron.d/storageweb
    15 3 * * *  root  storageweb-admin backup-create --scheduled >/dev/null
    ```

=== "Docker"

    En el cron del equipo, con el contenedor en marcha. La copia queda en el volumen, en `/data/db/backups`:

    ```cron
    15 3 * * *  root  docker exec storageweb storageweb backup-create --scheduled >/dev/null
    ```

=== "Windows"

    Usa la tarea *Copia automática*. Una tarea del Programador de Windows también puede lanzar `backup-create --scheduled`, pero con una cuenta que pueda leer y escribir en la carpeta de datos.

Después, sácalas del servidor: con la [copia fuera del servidor](#copia-fuera-del-servidor) de StorageWeb o con rsync, restic o similar. Una copia que solo está en el mismo disco no protege frente a la pérdida del disco.

## Copia fuera del servidor

StorageWeb puede enviar cada copia, además, a una [ubicación de almacenamiento](ubicaciones.md) (un bucket S3, un NAS por SMB, un servidor SFTP…). Se configura en *Sistema → Copias de seguridad → Fuera del servidor*:

- **Enviar también las copias a** (`maintenance.offsite_location`): la ubicación; vacío = solo en este servidor.
- **Carpeta en la ubicación** (`maintenance.offsite_path`, `storageweb-backups` de forma predeterminada): se crea si no existe.
- **Copias que se guardan allí**: las eligen sus propios escalones, en [*Retención*](#retencion) (`maintenance.offsite_keep_*`); las demás se eliminan allí al enviar otra. Las protegidas, las de *antes de restaurar*, las que se suben a mano y, si no siguen los escalones, las hechas a mano no se eliminan solas.

Se envían todas: la automática del servicio, la de *Hacer una copia ahora* y la de `storageweb backup-create` (también la del timer de systemd y la de cron, que leen la ubicación aunque se haya elegido desde la web; `--no-offsite` para no enviarla). Si el envío falla, la copia del servidor se queda igualmente, el *Resumen* lo avisa y en *Copias de seguridad* cada copia tiene **Enviar fuera** para reintentarlo. En la auditoría quedan `backup_sent_offsite` y `backup_offsite_failed`.

!!! warning "Llevan la base de datos y las claves"
    Una copia contiene los hashes de las contraseñas, `secret_key` y `encryption.key` (con la que se descifran los secretos de los ajustes). Usa una ubicación a la que solo lleguen los administradores, con su propio usuario y, si el servicio lo permite, cifrado en reposo y versiones (S3 *Object Lock*, instantáneas del NAS) para que un atacante que entre en el servidor no pueda borrarlas.

**Recuperar un servidor perdido:** el orden completo está en [Recuperar el servidor](../../operacion/recuperacion.md). Si la copia está en una ubicación remota, instala StorageWeb en el nuevo, da de alta la misma ubicación y elígela en *Copias de seguridad → Fuera del servidor*. En esa misma pestaña, **Ver las copias de allí** las lista (solo se conecta cuando lo pides); **Traer a este servidor** descarga una a la lista de copias, comprueba que se puede restaurar y desde ahí se **restaura** como cualquier otra (auditoría `backup_fetched`).

## Archivos de los usuarios

Un ejemplo con restic:

```bash
restic -r sftp:backup@nas:/storageweb backup /srv/storageweb /var/lib/storageweb/backups
```

Se pueden copiar en caliente. Los archivos `.sw-upload-*.part` son subidas en curso y se pueden excluir.

## Restaurar desde la línea de comandos

Para cuando la web no arranca, o para restaurar también la configuración. Se hace **con el servicio parado**. Si el servidor es nuevo, sigue mejor [Recuperar el servidor](../../operacion/recuperacion.md).

=== "deb / rpm / desde el código"

    ```bash
    sudo systemctl stop storageweb
    sudo storageweb-admin backup-restore /var/lib/storageweb/backups/storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
    sudo systemctl start storageweb
    ```

    `storageweb-admin` se ejecuta como el usuario `storageweb`: tiene que poder leer el archivo. Una copia que traes de fuera, déjala en `/var/lib/storageweb/backups` y a su nombre (`chown storageweb:storageweb`).

=== "Gentoo (OpenRC)"

    ```bash
    sudo rc-service storageweb stop
    sudo storageweb-admin backup-restore /var/lib/storageweb/backups/storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
    sudo rc-service storageweb start
    ```

=== "Docker"

    Con el contenedor parado, `docker exec` no vale: se usa otro contenedor de la misma imagen, con el mismo volumen, que se borra al acabar.

    ```bash
    docker stop storageweb
    docker run --rm --volumes-from storageweb ghcr.io/vsc55/storageweb:X.Y.Z \
      backup-restore /data/db/backups/storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
    docker start storageweb
    ```

    `X.Y.Z` es la versión que tienes puesta. Si pones la clave en `STORAGEWEB_ENCRYPTION_KEY`, pásala también con `-e`. Con Compose:

    ```bash
    docker compose stop storageweb
    docker compose run --rm storageweb backup-restore /data/db/backups/storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
    docker compose up -d
    ```

=== "Windows"

    Desde PowerShell como administrador:

    ```powershell
    cd C:\StorageWeb
    venv\Scripts\storageweb --config C:\StorageWeb\config.json service stop
    venv\Scripts\storageweb --config C:\StorageWeb\config.json backup-restore C:\StorageWeb\data\backups\storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
    venv\Scripts\storageweb --config C:\StorageWeb\config.json service start
    ```

La orden comprueba la integridad de la copia, restaura también el índice de *Buscar* si lo lleva (si no, se queda el que hay), aplica las migraciones pendientes si es de una versión anterior y vuelve a cifrar los secretos con la clave de este servidor (si no tenía, se queda con la de la copia). Rechaza las copias de una versión **más nueva** que la instalada y las de antes de la 0.10.0.

**En qué se diferencia de restaurar desde la web:**

| | Desde la web | Desde la línea de comandos |
|---|---|---|
| El servicio | En marcha: se pone solo en mantenimiento | Lo paras tú |
| Lo que había antes | Una copia más de la lista (*antes de restaurar*), que se borra a los 90 días | `storageweb.db.before-restore-<fecha>`, junto a la base de datos (si está en un servidor, en la carpeta de datos, también como archivo de SQLite): solo la base de datos, y **no la borra ninguna tarea** |
| `secret_key` | No se toca | La de la copia, salvo que `config.json` o el entorno fijen otra |
| `config.json` | No se toca | Con `--config-to RUTA` se escribe aparte, para que la revises |
| Las sesiones | Se cierran todas | **No se cierran**: las que había al hacer la copia vuelven a valer si no han caducado |

Para el servicio con normalidad, sin matarlo: así lo último que se escribió queda en el archivo que se guarda como `before-restore`.

**La configuración:** añade `--config-to /var/lib/storageweb/config.restaurado.json`, revísala antes de copiarla a `/etc/storageweb/config.json` y borra después el archivo, que puede llevar secretos. Si los lleva cifrados (`enc:v1:…`) y este servidor ya tenía su propia clave de cifrado, no valen aquí: escríbelos otra vez con `storageweb-admin secret-encrypt`. (Los de la base de datos sí se vuelven a cifrar solos.)

Después, arranca el servicio y comprueba: `storageweb-admin config-check` y `storageweb-admin audit-list --limit 5`.

Restaura los archivos de los usuarios con la herramienta con la que los copiaste.

!!! tip "Prueba la restauración"
    Una copia que nunca se ha restaurado no es una copia. Restáurala de vez en cuando en otra máquina o en otro `data_dir`:
    `storageweb --config /tmp/prueba.json backup-restore copia.tar.gz`.
