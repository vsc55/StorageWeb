# Copias de seguridad

Hay que proteger dos cosas, y cada una se copia de forma distinta:

| Qué | Contiene | Cómo |
|---|---|---|
| **Estado del servicio** | Base de datos (usuarios, ajustes web, auditoría), `config.json`, `secret_key`, `encryption.key` | `storageweb backup-create` |
| **Archivos de los usuarios** | `/srv/storageweb` (homes y carpetas compartidas) | Herramientas incrementales: rsync, borg, restic o snapshots |

## `storageweb backup-create`

```bash
sudo storageweb-admin backup-create --keep 14
# /var/lib/storageweb/backups/storageweb-backup-20261112-031500.tar.gz
sudo storageweb-admin backup-list
```

- **Copia consistente** con el servicio en marcha: usa la API de backup en línea de SQLite y comprueba la integridad de la copia. Copiar el archivo `.db` a mano mientras el servicio escribe puede dar una copia dañada.
- **Contenido:** `manifest.json` (versión y esquema), `storageweb.db`, `config.json`, `secret_key` y `encryption.key` (la [clave de cifrado](../seguridad/secretos.md) de los ajustes).
- **Permisos `0600`:** contiene hashes de contraseñas y, con la clave, los secretos de los ajustes (el `client_secret`, contraseñas de ubicaciones), así que guárdala cifrada fuera del servidor.
- **Rotación:** `--keep N` conserva las N más recientes de la carpeta. Con `--folder CARPETA` eliges otra carpeta.
- **Al lado de cada copia**, `<copia>.tar.gz.json`: su manifiesto y lo que ocupa cada archivo de dentro, para que la
  página la enseñe sin abrirla (abrir entera una copia grande tarda). Lo que manda es lo de dentro de la copia: si ese
  archivo falta o no corresponde a la copia (otro tamaño o fecha), la página enseña lo que dice el principio de la copia
  y la marca **Sin metadatos**, hasta que se regeneran; al borrar la copia se borra con ella. No va en la base de datos a propósito: restaurar una copia la devolvería a como estaba
  entonces, sin las copias hechas después.

## Desde la web

*Sistema → Copias de seguridad* tiene arriba una banda que dice cómo están en una línea: cuándo se hizo la última, cada
cuánto se hacen solas, cuántas se guardan y lo que ocupan, y si van fuera del servidor (en naranja si las automáticas no
se están haciendo, si ninguna se puede restaurar aquí o si falló el último envío). Si alguna no se puede restaurar aquí,
dice cuántas; si no se puede ninguna, además, es un aviso del *Resumen*, con su punto en el menú. A su derecha, **Hacer una copia ahora**: hace la copia en segundo plano, con
un modal que va marcando cada paso (copiar la base de datos, añadir `config.json` y las claves, comprimir, borrar las
más antiguas y, si se envían fuera, enviarla). Debajo, cinco pestañas.

![Sistema → Copias de seguridad](../../img/admin/copias.webp)

### Ahora

Solo datos, del periodo elegido (24 horas, 7 días, 30 días o todo), sacados de la [auditoría](../../referencia/auditoria.md)
(`backup_*`):

- **Las cifras**: la última copia (de dónde salió, lo que ocupa y si se envió fuera); cuántas **se pueden restaurar**
  aquí, con una tira de un trozo por copia (hasta 24); las **guardadas aquí** frente a
  las que se conservan, lo que ocupan, la más antigua y si se irá con la próxima; lo **enviado fuera** en el periodo
  (con los fallos); y las **restauraciones**.
- **Copias hechas**: un gráfico por hora o por día según quién las hizo (automáticas, desde la web, desde la línea de
  comandos) y las fallidas.
- **Lo que ocupa cada copia** (las últimas, con lo que queda libre en el disco), en verde si se puede restaurar aquí,
  en naranja si no es compatible (rayada, la de una versión anterior; lisa, la de una más nueva) y en rojo si está dañada.
- **Compatibilidad**: la versión de StorageWeb y del esquema de aquí y, por grupos, cuántas copias se pueden restaurar y
  cuántas no, lo que ocupan y con qué versiones se hicieron. **Eliminar las que no sirven** borra, después de
  preguntar, las no compatibles de una versión anterior y las dañadas; las de una versión más nueva se quedan, porque
  servirán al actualizar.
- **Lo que ha pasado**: cada copia (con su envío fuera, si fue a la vez), lo descargado, subido, borrado, traído y
  restaurado, y los fallos.

### Copias

Arriba, **lo que ocupan**: una barra con un trozo por copia (del color de su origen) frente a lo que queda libre en el
disco, cuánto ocupa cada origen y cuántas caben aún (de las que se conservan, con lo que ocuparían).

Debajo, **la lista por días** (Hoy, Ayer, la fecha), la más nueva primero:

- **Filtros por origen** (todas, automáticas, desde la web, línea de comandos, subidas, traídas, de antes de restaurar),
  con cuántas hay de cada uno, y un **buscador** (fecha, nombre, origen o quién).
- **No compatible**, en naranja: la copia es de otra versión de StorageWeb, con una base de datos que la de este servidor no
  conoce, y no se puede restaurar aquí. **Dañada**: no se puede leer. Al pasar el ratón, el motivo.
- **Sin metadatos**: no tiene al lado su `<copia>.tar.gz.json`. En su menú **⋯** (y en su ventana), **Regenerar los
  metadatos** lo vuelve a hacer leyendo la copia entera; si resulta que está cortada o dañada, pasa a *Dañada*. Sirve
  también para comprobar cualquier otra copia. **Origen desconocido**: alguien la dejó en la carpeta sin pasar por
  StorageWeb, y la auditoría no sabe nada de ella.
- **Falta el archivo**, en rojo: la copia se ha borrado o movido fuera de StorageWeb y solo queda su
  `<copia>.tar.gz.json`. No cuenta como guardada ni en la rotación; su ventana dice cómo
  recuperarla (**traerla de fuera del servidor**, si se envió; **subirla** desde tu equipo con el mismo nombre, o
  devolver el archivo a su carpeta) y lo último que se supo de ella. También se puede **quitar de la lista**. Al volver
  el archivo, es una copia más. Mientras falte alguna, hay un
  aviso en el *Resumen* y un punto en el menú.
- Cada copia: la hora, su **origen** y quién, el archivo, la versión de StorageWeb y del esquema con que se hizo, lo que
  ocupa y, si se envían fuera, si también está allí. A la derecha, **ⓘ** (una ventana con todo lo que se sabe de ella
  sin abrirla, en dos columnas: su origen, su manifiesto y si se puede restaurar aquí; lo que lleva archivo a archivo y
  sus últimos sucesos, con un enlace a la auditoría para el resto; la raya de arriba es verde si se puede restaurar
  aquí, naranja si no es compatible y roja si está dañada. Si no se puede, una franja dice por qué, con su versión frente a la
  de este servidor, y se puede eliminar desde ahí, salvo que sea de una versión más nueva),
  **descargar**, **restaurar** (la abre en la pestaña *Restaurar*) y **⋯** (*Enviar fuera*, *Eliminar*).
- **Marcar varias**: aparece una barra con cuántas y lo que ocupan, y **Descargar** (una tras otra), **Enviar fuera**
  (sin una ubicación elegida en *Fuera del servidor*, apagado) y **Eliminar**.
- **Exportar** da la lista en CSV o JSON.

### Automáticas

- **Cada cuánto**: la copia automática la hace el propio servicio con la tarea *Copia automática*, que se programa como
  las demás en [*Sistema → Mantenimiento → Programación*](mantenimiento.md) (`maintenance.schedule.backup`, de forma predeterminada
  *Nunca*). La pestaña dice cada cuánto y cuándo toca la próxima, con *Ejecutar ahora*. Es una alternativa al timer de
  systemd: no actives los dos. Si pasa el doble de ese tiempo sin una copia, el *Resumen* avisa.
- **Copias que se conservan** (`maintenance.backup_keep_count`), con una casilla por copia: la que se borrará con la próxima,
  en rojo. Las de antes de restaurar y las subidas no cuentan ni se borran solas.
- **Las últimas ejecuciones de la tarea**, con lo que hizo cada una.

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
    S->>D: Copia de lo actual («antes-de-restaurar»)
    S->>D: Sustituye la base de datos y aplica las migraciones
    S->>D: Vuelve a cifrar los secretos con la clave de este servidor
    S->>D: Cierra todas las sesiones
    S->>S: Fin del mantenimiento
    S-->>A: Hecho (sigue dentro si es admin en la copia)
```

1. El servicio se pone **en mantenimiento**: el resto de peticiones (web, unidad de red, API) reciben `503` con `Retry-After` durante el momento que dura.
2. Se hace una **copia de lo actual**, `storageweb-backup-antes-de-restaurar-<fecha>.tar.gz`, para poder volver atrás (restaurándola igual).
3. La base de datos se sustituye por la de la copia con la API de copia de SQLite, que no deja nunca un archivo a medias, y se aplican las migraciones si la copia es de una versión anterior. Las de una versión **más nueva**, y las anteriores a la 0.10.0 (su base de datos ya no es compatible), se rechazan.
4. Se **cierran todas las sesiones**, para que no revivan las que había cuando se hizo la copia. Quien restaura sigue dentro si su cuenta es un administrador activo en la copia; si no, vuelve a la página de inicio de sesión.
5. Queda en la auditoría (de la base de datos restaurada) como `backup_restored`.

Desde la web **no** se restauran `config.json` ni la `secret_key` (las sesiones firmadas seguirían valiendo), ni, claro, los archivos de los usuarios. Los secretos de la copia se vuelven a cifrar con la clave de este servidor (con la de la copia, que va dentro), así que también funciona con una copia de otro servidor. Si varias instancias comparten la base de datos (`settings_profile`), para las demás antes de restaurar: solo la que restaura se pone en mantenimiento.

Las copias de antes de restaurar y las subidas no entran en la rotación (`backup_keep_count`): se quedan hasta que las borres.

!!! warning "Restaura solo copias que sean tuyas"
    Una copia lleva **toda la base de datos**: cuentas, contraseñas (su hash), administradores, tokens y ajustes. Restaurar una copia que te pasa otra persona es darle el servidor: puede traer su propia cuenta de administrador. StorageWeb comprueba que el archivo sea una copia bien formada (solo los archivos que tiene que llevar, sin rutas que salgan de su sitio ni enlaces), pero no puede saber quién la hizo. Restaura solo copias de tus servidores, guardadas donde nadie más pueda cambiarlas.

## Programar las copias

=== "systemd (deb, rpm, Gentoo)"

    El timer viene instalado pero desactivado: hace una copia diaria a las 03:15 y conserva 14.

    ```bash
    sudo systemctl enable --now storageweb-backup.timer
    systemctl list-timers storageweb-backup.timer
    journalctl -u storageweb-backup.service
    ```

    Para cambiar la hora o la retención, usa `sudo systemctl edit storageweb-backup.timer` o `storageweb-backup.service`.

=== "cron (OpenRC)"

    ```cron
    # /etc/cron.d/storageweb
    15 3 * * *  root  storageweb-admin backup-create --keep 14 >/dev/null
    ```

=== "Docker"

    ```bash
    docker exec storageweb storageweb backup-create --keep 14     # queda en el volumen: /data/db/backups
    ```

Después, sácalas del servidor: con la [copia fuera del servidor](#copia-fuera-del-servidor) de StorageWeb o con rsync, restic o similar. Una copia que solo está en el mismo disco no protege frente a la pérdida del disco.

## Copia fuera del servidor

StorageWeb puede enviar cada copia, además, a una [ubicación de almacenamiento](ubicaciones.md) (un bucket S3, un NAS por SMB, un servidor SFTP…). Se configura en *Sistema → Copias de seguridad → Fuera del servidor*:

- **Enviar también las copias a** (`maintenance.offsite_location`): la ubicación; vacío = solo en este servidor.
- **Carpeta en la ubicación** (`maintenance.offsite_path`, `storageweb-backups` de forma predeterminada): se crea si no existe.
- **Copias que se guardan allí** (`maintenance.offsite_keep_count`, 14): las más antiguas se borran allí al enviar otra. Las de *antes de restaurar* y las subidas a mano no se borran solas.

Se envían todas: la automática del servicio, la de *Hacer una copia ahora* y la de `storageweb backup-create` (también la del timer de systemd o de cron, que lee la ubicación aunque se haya elegido desde la web; `--no-offsite` para no enviarla). Si el envío falla, la copia del servidor se queda igualmente, el *Resumen* lo avisa y en *Copias de seguridad* cada copia tiene **Enviar fuera** para reintentarlo. En la auditoría quedan `backup_sent_offsite` y `backup_offsite_failed`.

!!! warning "Llevan la base de datos y las claves"
    Una copia contiene los hashes de las contraseñas, `secret_key` y `encryption.key` (con la que se descifran los secretos de los ajustes). Usa una ubicación a la que solo lleguen los administradores, con su propio usuario y, si el servicio lo permite, cifrado en reposo y versiones (S3 *Object Lock*, instantáneas del NAS) para que un atacante que entre en el servidor no pueda borrarlas.

**Recuperar un servidor perdido:** instala StorageWeb en uno nuevo, da de alta la misma ubicación y elígela en *Copias de seguridad → Fuera del servidor*. En esa misma pestaña, **Ver las copias de allí** las lista (solo se conecta cuando lo pides); **Traer a este servidor** descarga una a la lista de copias, comprueba que se puede restaurar y desde ahí se **restaura** como cualquier otra (auditoría `backup_fetched`).

## Archivos de los usuarios

Un ejemplo con restic:

```bash
restic -r sftp:backup@nas:/storageweb backup /srv/storageweb /var/lib/storageweb/backups
```

Se pueden copiar en caliente. Los archivos `.sw-upload-*.part` son subidas en curso y se pueden excluir.

## Restaurar desde la línea de comandos

También restaura la `secret_key` y, si se pide, `config.json`. Se hace con el servicio parado:

1. Para el servicio: `sudo systemctl stop storageweb` (o `rc-service storageweb stop`, o `docker stop`).
2. Restaura:
   ```bash
   sudo storageweb-admin backup-restore /ruta/storageweb-backup-AAAAMMDD-HHMMSS.tar.gz --force
   ```
   - Antes guarda la base de datos actual como `storageweb.db.antes-de-restaurar-<fecha>`.
   - Comprueba la integridad de la copia.
   - Restaura la `secret_key` y aplica las migraciones pendientes si la copia es de una versión anterior.
   - Vuelve a cifrar los secretos con la clave de este servidor (si no tenía, se queda con la de la copia).
   - Se niega a restaurar copias de una versión **más nueva** que la instalada, y las de antes de la 0.10.0.
3. Si necesitas también la configuración, añade `--config-to /tmp/config.restaurado.json` y revísala antes de copiarla a `/etc/storageweb/config.json`.
4. Arranca el servicio y comprueba: `storageweb-admin config-check` y `storageweb-admin audit-list --limit 5`.

Restaura los archivos de los usuarios con la herramienta con la que los copiaste.

!!! tip "Prueba la restauración"
    Una copia que nunca se ha restaurado no es una copia. Restáurala de vez en cuando en otra máquina o en otro `data_dir`:
    `storageweb --config /tmp/prueba.json restore copia.tar.gz`.
