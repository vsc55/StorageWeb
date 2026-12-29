# Buscador

*Sistema → Buscador* decide cómo busca la página [Buscar](../../uso/buscar.md) de cada persona.

Arriba, la banda dice cómo está en una línea: con índice, cuánto lleva indexado, cuántos archivos y cuántos con su texto, los grupos de duplicados y la última ejecución de la tarea (en naranja si la tarea que lo rellena está apagada); en el momento, que cada búsqueda recorre las carpetas. Debajo, cinco pestañas: *Ahora*, *Motor*, *Dentro de los archivos*, *Límites* y *Huellas y duplicados*.

## Ahora

Solo datos, del periodo elegido (24 horas, 7 días, 30 días o todo):

- **Las cifras**: el **% indexado** (las carpetas ya miradas y, donde se guarda el texto, los textos ya leídos, de todo lo que se busca) y cuántas carpetas están listas del todo, cuántos archivos tiene el índice y cuántos con su texto, los grupos de duplicados y lo que ocupan de más, y cuándo fue la última ejecución.
- **Cada carpeta** compartida, personal o de una ubicación, con tres barras: lo **mirado** (mientras no llega al 100 %, en ella se busca en el momento), el **texto leído** (o *no se guarda*) y lo que tiene **huella** (o *nada que mirar*: nada comparte tamaño con otro). Dice también qué se busca en ella, con el enlace a la ficha de la ubicación para cambiarlo. Se ven las seis primeras; el resto, con *Ver las otras*.
- **Lo que hizo la tarea**: un gráfico por hora, día o semana del periodo con lo añadido o cambiado, el texto leído, las huellas calculadas y lo que ya no está. El historial de la tarea guarda sus últimas ejecuciones (200 de forma predeterminada, `maintenance.max_history_runs`): si el periodo pide más, lo dice.
- **Lo que se lee por dentro** y **Lo más repetido** (los tres grupos que más ocupan de más, con el enlace a [Duplicados](../../uso/buscar.md#duplicados)).
- **Lo que ha pasado** en el periodo: las ejecuciones seguidas de la tarea en una línea con lo que hicieron, las hechas a mano, quién vació el índice, quién resolvió duplicados y quién cambió estos ajustes.

Los dos botones del índice están en la banda, a la derecha, a mano desde todas las pestañas:

- **Indexar ahora** pasa la tarea entera, en segundo plano (la ventana de progreso de siempre).
- **Vaciar** lo borra (pide confirmación; auditoría `finder_index_cleared`), en segundo plano y por tandas, con su % en la ventana de progreso de siempre (se puede cancelar: queda a medio vaciar). Mientras, la tarea no arranca, ni desde aquí ni desde *Mantenimiento*; y con la tarea en marcha no se puede vaciar. No se pierde nada: se vuelve a rellenar poco a poco y, mientras, se busca en el momento.

Con el motor *Con índice*, la banda, las cifras, *Cada carpeta* y lo de *Huellas y duplicados* se ponen al día solos, sin recargar la página: cada 2 segundos mientras la tarea trabaja y cada 15 cuando está parada (solo con la pestaña a la vista). Los ajustes no se tocan, así que no se pierde lo que se esté escribiendo.

Si el índice se para, la búsqueda vuelve a ir en el momento (más lenta) y, sobre todo, [Integridad](../seguridad/integridad.md) deja de ver lo que cambia fuera de StorageWeb. Por eso el [Resumen](../index.md) avisa cuando su tarea está en *Nunca*, cuando la última ejecución terminó con un error o cuando hace demasiado que no termina ninguna (tres veces su intervalo, y al menos una hora más): el programador parado o la tarea atascada. La tarjeta *Sistema* del Resumen dice también cuánto lleva indexado y cuándo terminó su última ejecución.

## Motor

**Motor de búsqueda** (`finder.engine`), dos tarjetas con lo bueno y lo malo de cada uno:

- **En el momento** (`live`, de forma predeterminada): cada búsqueda recorre las carpetas. Siempre al día y sin nada que mantener, pero lento en carpetas grandes o en almacenamiento remoto (S3, SMB, SFTP…), y se para en los *Límites*.
- **Con índice** (`index`): busca en un índice que va en su propio archivo, junto a la base de datos (`storageweb-finder.db`; SQLite, con búsqueda de texto completo por trigramas). Contesta al momento aunque haya cientos de miles de archivos. Encuentra lo mismo que en el momento.

El índice lo rellena la tarea de mantenimiento **Índice de búsqueda** (`finder_index`, cada 15 minutos de forma predeterminada; se cambia en [Mantenimiento → Programación](mantenimiento.md)). Cada ejecución lista carpetas, de las nunca listadas a las que hace más que se miraron, durante como mucho dos minutos, y lee el texto de lo nuevo o cambiado; la siguiente sigue donde se quedó. Lo que ya no está se quita, y también las carpetas que dejan de buscarse (una compartida borrada, una ubicación en *Nada*).

Para que no falte nada:

- **Lo que cambia por StorageWeb** (la web, WebDAV, la extensión de VS Code, la API, los trabajos) marca su carpeta, y antes de buscar en ella se vuelve a listar: lo subido hace un momento ya sale.
- **Lo cambiado directamente en el disco** del servidor (o en el almacenamiento remoto por otro lado) entra en la ejecución siguiente de la tarea.
- **Una carpeta que aún no se ha indexado entera** se busca en el momento, como con el otro motor.

**Guardar el texto de dentro de los archivos** (`finder.index_content`, encendido de forma predeterminada): buscar por contenido es inmediato, pero el índice crece (hasta 1 MB de texto por archivo). Apagado, el índice guarda solo nombres, tamaños y fechas, y el contenido se lee en el momento.

Debajo, **Qué se busca en cada sitio**: el disco del servidor (todas sus carpetas en una fila) y cada [ubicación remota](#ubicaciones-remotas), con lo que se busca en ella, lo que cuesta y *Cambiar*, que lleva a su ficha.

## Dentro de los archivos

**Buscar también dentro de los archivos** (`finder.content`, encendido de forma predeterminada) y **Leer archivos de hasta (MB)** (`finder.content_max_mb`, 20 de forma predeterminada: los más grandes se buscan solo por el nombre), con lo que cuesta: en el disco del servidor, leerlos; en una ubicación remota, descargarlos (cada vez en el momento, o una vez por cambio con índice y *Guardar el texto*).

Lo de dentro solo se busca en las carpetas donde la persona puede **descargar** ([Roles y permisos](../personas/roles.md)): en las demás se busca por el nombre, y ni sale el trozo encontrado ni se dice si está.

A la derecha, **lo que se lee por dentro**: texto y código, Word, Excel y PowerPoint, los de LibreOffice (OpenDocument) y, con el extra opcional `[search]` (`pypdf`, incluido en la imagen Docker), PDF; si falta, la pestaña lo avisa con un punto. Las imágenes, el vídeo y los comprimidos solo por nombre, tamaño y fecha; el texto de un PDF escaneado no se puede leer (no hay reconocimiento de texto).

## Límites

**Como mucho (resultados)** (`finder.max_results`, 200), **(segundos)** (`finder.max_seconds`, 8) y **(carpetas miradas)** (`finder.max_folders`, 20 000): una búsqueda se para en el primero que alcanza y lo dice; cada tarjeta enseña el aviso que ve la persona al llegar. Con el índice casi nunca se llega; en el momento, en almacenamiento remoto o carpetas muy grandes, conviene ajustarlos.

**Búsquedas recordadas por persona** (`finder.max_history`, 20, de 1 a 500; en [*Mantenimiento → Cuánto se guarda*](mantenimiento.md#cuanto-se-guarda)): cuántas guarda el historial de cada persona en *Buscar*, sin contar las fijadas.

## Huellas y duplicados

Con el índice, cada archivo guarda además lo que su almacenamiento da **gratis al listar** (sin peticiones de más) y, si hace falta, su **huella** (el SHA-256 de su contenido). Con ellas la pestaña [Duplicados](../../uso/buscar.md#duplicados) de *Buscar* encuentra lo repetido, y el índice reconoce lo **movido o renombrado** sin volver a leerlo.

- **Con huella**: de lo que podría estar repetido (lo que comparte tamaño con otro), cuánto la tiene ya.
- **Duplicados**: los grupos de copias idénticas de todo lo indexado y lo que ocupan de más.
- **Movidos sin releer**: lo movido o renombrado que el índice reconoció los últimos 7 días.

**Lo que da cada carpeta**: por cada carpeta compartida, personal o de una ubicación, su **marca de cambio** (el *ETag* de S3, Azure y WebDAV, o solo la fecha y el tamaño), si tiene un **id** que sobrevive a mover o renombrar (el disco del servidor, SMB, FTP si da `unique`, Nextcloud/ownCloud), si da una **huella propia** (el MD5 de S3 o Azure, la de Nextcloud) y cuánto tiene ya **huella nuestra**. Con id, un archivo movido o renombrado se reconoce al momento; sin él, por su tamaño, fecha y marca (y su nombre o su carpeta); si no cuadra, se vuelve a leer. Lo que deja de estar se guarda 48 horas por si aparece en otro sitio (`finder.gone_keep_hours`, de 1 a 720; en [*Mantenimiento → Cuánto se guarda*](mantenimiento.md#cuanto-se-guarda)).

La tarjeta **Huellas** (arriba, con sus ajustes; debajo, la tabla):

- **Calcular huellas** (`finder.hashes`, encendido de forma predeterminada): la tarea calcula y **guarda en el índice** la huella de cada archivo, y la vuelve a calcular cuando cambia (otro tamaño, otra fecha u otra marca de cambio). Primero lo que podría estar repetido (lo que comparte tamaño con otro: la de sus primeros 64 KB y, si coincide con la de otro, la del archivo entero) y después todo lo demás. En el disco del servidor, todos: el panel de detalles del explorador enseña la huella para comprobar una descarga (si aún no la tiene, la calcula al elegir el archivo, hasta 64 MB; más grande, con *Calcular la huella*). En una ubicación remota, solo en *Dentro y huella* y solo lo que podría estar repetido, porque calcularla es descargar el archivo; en el panel, *Calcular la huella* lo hace con uno.
- **Aprovechar la del servicio** (`finder.service_hashes`, encendido de forma predeterminada): el MD5 que da S3 (su ETag, si se subió de una vez) o Azure, y la suma que guarda Nextcloud u ownCloud, sin descargar nada. Solo se compara con otras de su mismo tipo.
- **Tamaño mínimo** (`finder.hash_min_mb`, 0 de forma predeterminada: todos): lo más pequeño no se mira. Los archivos vacíos no cuentan nunca.
- **Mudanzas recordadas** (`finder.moves_keep_days`, 90 días; `0` = siempre; en [*Mantenimiento → Cuánto se guarda*](mantenimiento.md#cuanto-se-guarda)): cuánto tiempo guarda el índice lo movido o renombrado que reconoció (el historial de un archivo).

Al abrir *Duplicados* (o el panel de detalles de un archivo) se ponen al día antes las carpetas cambiadas por StorageWeb y, durante un par de segundos, las huellas pendientes del disco del servidor: una copia recién hecha sale enseguida. Lo de las ubicaciones remotas, en la ejecución siguiente de la tarea.

La tarea dice en su resultado cuántos movidos reconoció y cuántas huellas calculó.

## Ubicaciones remotas

En cada [ubicación remota](ubicaciones.md) se elige **Qué mira la búsqueda** (`storage.locations[].search_mode`): **Nada** (`off`: sus carpetas no salen nunca en una búsqueda), **Solo nombres** (`names`, de forma predeterminada: nombre, tamaño y fecha, que es solo listar), **También lo de dentro** (`content`: lee los archivos, que es descargarlos: tráfico y, en S3 o Azure, coste) o **Dentro y huella** (`hash`: además, la huella de lo que comparte tamaño con otro, para los duplicados). Vale igual con los dos motores; *Motor → Qué se busca en cada sitio* y *Ahora → Cada carpeta* lo enseñan con el enlace a su ficha. En el disco del servidor se busca siempre también dentro (si está encendido *Buscar también dentro de los archivos*).
