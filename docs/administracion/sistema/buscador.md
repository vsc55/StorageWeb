# Buscador

*Sistema → Buscador* decide cómo busca la página [Buscar](../../uso/buscar.md) de cada persona.

Arriba, el estado del índice a todo el ancho; debajo, las huellas y los duplicados y, en tres tarjetas, el motor, lo de dentro de los archivos y los límites.

## Motor

**Motor de búsqueda** (`storage.search_engine`):

- **En el momento** (`live`, de serie): cada búsqueda recorre las carpetas. Siempre al día y sin nada que mantener, pero lento en carpetas grandes o en almacenamiento remoto (S3, SMB, SFTP…), y se para en los *Límites*.
- **Con índice** (`index`): busca en un índice de la base de datos (SQLite, con búsqueda de texto completo por trigramas). Contesta al momento aunque haya cientos de miles de archivos. Encuentra lo mismo que en el momento.

El índice lo rellena la tarea de mantenimiento **Índice de búsqueda** (`search_index`, cada 15 minutos de serie; se cambia en [Mantenimiento → Programación](mantenimiento.md)). Cada vuelta lista carpetas, de las nunca listadas a las que hace más que se miraron, durante como mucho dos minutos, y lee el texto de lo nuevo o cambiado; la siguiente sigue donde se quedó. Lo que ya no está se quita, y también las carpetas que dejan de buscarse (una compartida borrada, una ubicación en *Nada*).

Para que no falte nada:

- **Lo que cambia por StorageWeb** (la web, la unidad de red, la extensión de VS Code, la API, los trabajos) marca su carpeta, y antes de buscar en ella se vuelve a listar: lo subido hace un momento ya sale.
- **Lo cambiado directamente en el disco** del servidor (o en el almacenamiento remoto por otro lado) entra en la vuelta siguiente de la tarea.
- **Una carpeta que aún no se ha indexado entera** se busca en el momento, como con el otro motor.

**El índice guarda también el texto de dentro de los archivos** (`storage.search_index_content`, encendido de serie): buscar por contenido es inmediato, pero la base de datos crece (hasta 1 MB de texto por archivo). Apagado, el índice guarda solo nombres, tamaños y fechas, y el contenido se lee en el momento.

## Dentro de los archivos

**Buscar también dentro de los archivos** (`storage.search_content`, encendido de serie): texto, código, Word, Excel, PowerPoint y OpenDocument y, con el extra opcional `[search]` (`pypdf`, incluido en la imagen Docker), PDF; la página dice si está instalado. **De hasta (MB)** (`storage.search_content_max_mb`, 20 de serie): los más grandes se buscan solo por el nombre.

## Límites

`storage.search_max_results` (200), `search_seconds` (8) y `search_max_folders` (20 000): una búsqueda se para en el primero que alcanza y lo dice. Con el índice casi nunca se llega; en el momento, en almacenamiento remoto o carpetas muy grandes, conviene ajustarlos.

## Índice

El estado del índice: el **% indexado** (las carpetas ya miradas y, donde se guarda el texto, los textos ya leídos, de todo lo que se busca) con su barra y cuántas carpetas están listas del todo, cuántos archivos tiene, cuántos con su texto y cuándo se miró la última carpeta. **Detalles** lo despliega por cada carpeta compartida, personal o de una ubicación: su % mirado (mientras no llega al 100 %, en ella se busca en el momento), el % de su texto leído (o *no se guarda*) y qué se busca en ella, con el enlace a la ficha de la ubicación para cambiarlo.

- **Actualizar ahora** pasa la tarea entera, en segundo plano (la ventana de progreso de siempre).
- **Vaciar** lo borra (pide confirmación; auditoría `search_index_cleared`), en segundo plano y por tandas, con su % en la ventana de progreso de siempre (se puede cancelar: queda a medio vaciar). Mientras, la tarea no arranca, ni desde aquí ni desde *Mantenimiento*; y con la tarea en marcha no se puede vaciar. No se pierde nada: se vuelve a rellenar poco a poco y, mientras, se busca en el momento.

Con el motor *Con un índice* este bloque se pone al día solo, sin recargar la página: cada 2 segundos mientras la tarea trabaja y cada 15 cuando está parada (solo con la pestaña a la vista). Con él se renuevan también las cifras de *Huellas y duplicados* y la tabla *Lo que da cada carpeta*; los ajustes no se tocan, así que no se pierde lo que se esté escribiendo.

Si el índice se para, la búsqueda vuelve a ir en el momento (más lenta) y, sobre todo, [Integridad](../seguridad/integridad.md) deja de ver lo que cambia fuera de StorageWeb. Por eso el [Resumen](../index.md) avisa cuando su tarea está en *Nunca*, cuando la última vuelta terminó con un error o cuando hace demasiado que no termina ninguna (tres veces su intervalo, y al menos una hora más): el programador parado o la tarea atascada. La tarjeta *Sistema* del Resumen dice también cuánto lleva indexado y cuándo terminó su última vuelta.

## Huellas y duplicados

Con el índice, cada archivo guarda además lo que su almacenamiento da **gratis al listar** (sin peticiones de más) y, si hace falta, su **huella** (el SHA-256 de su contenido). Con ellas la pestaña [Duplicados](../../uso/buscar.md#duplicados) de *Buscar* encuentra lo repetido, y el índice reconoce lo **movido o renombrado** sin volver a leerlo.

- **Con huella**: de lo que podría estar repetido (lo que comparte tamaño con otro), cuánto la tiene ya.
- **Duplicados**: los grupos de copias idénticas de todo lo indexado y lo que ocupan de más.
- **Movidos sin releer**: lo movido o renombrado que el índice reconoció los últimos 7 días.

**Lo que da cada carpeta**: por cada carpeta compartida, personal o de una ubicación, su **marca de cambio** (el *ETag* de S3, Azure y WebDAV, o solo la fecha y el tamaño), si tiene un **id** que sobrevive a mover o renombrar (el disco del servidor, SMB, FTP si da `unique`, Nextcloud/ownCloud), si da una **huella propia** (el MD5 de S3 o Azure, la de Nextcloud) y cuánto tiene ya **huella nuestra**. Con id, un archivo movido o renombrado se reconoce al momento; sin él, por su tamaño, fecha y marca (y su nombre o su carpeta); si no cuadra, se vuelve a leer. Lo que deja de estar se guarda 48 horas por si aparece en otro sitio.

La tarjeta **Huellas**:

- **Calcular huellas** (`storage.search_hashes`, encendido de serie): la tarea calcula y **guarda en el índice** la huella de cada archivo, y la vuelve a calcular cuando cambia (otro tamaño, otra fecha u otra marca de cambio). Primero lo que podría estar repetido (lo que comparte tamaño con otro: la de sus primeros 64 KB y, si coincide con la de otro, la del archivo entero) y después todo lo demás. En el disco del servidor, todos: el panel de detalles del explorador enseña la huella para comprobar una descarga (si aún no la tiene, la calcula al elegir el archivo, hasta 64 MB; más grande, con *Calcular la huella*). En una ubicación externa, solo en *Dentro y huella* y solo lo que podría estar repetido, porque calcularla es descargar el archivo; en el panel, *Calcular la huella* lo hace con uno.
- **Aprovechar la del servicio** (`storage.search_service_hashes`, encendido de serie): el MD5 que da S3 (su ETag, si se subió de una vez) o Azure, y la suma que guarda Nextcloud u ownCloud, sin descargar nada. Solo se compara con otras de su mismo tipo.
- **Tamaño mínimo** (`storage.search_hash_min_mb`, 0 de serie: todos): lo más pequeño no se mira. Los archivos vacíos no cuentan nunca.

Al abrir *Duplicados* (o el panel de detalles de un archivo) se ponen al día antes las carpetas cambiadas por StorageWeb y, durante un par de segundos, las huellas pendientes del disco del servidor: una copia recién hecha sale enseguida. Lo de las ubicaciones externas, en la vuelta siguiente de la tarea.

La tarea dice en su resultado cuántos movidos reconoció y cuántas huellas calculó.

## Ubicaciones externas

En cada [ubicación externa](ubicaciones.md) se elige **Qué mira la búsqueda** (`storage.locations[].search`): **Nada** (`off`: sus carpetas no salen nunca en una búsqueda), **Solo nombres** (`names`, de serie: nombre, tamaño y fecha, que es solo listar), **También lo de dentro** (`content`: lee los archivos, que es descargarlos: tráfico y, en S3 o Azure, coste) o **Dentro y huella** (`hash`: además, la huella de lo que comparte tamaño con otro, para los duplicados). Vale igual con los dos motores; *Detalles* del índice lo enseña con el enlace a su ficha. En el disco del servidor se busca siempre también dentro (si está encendido *Buscar también dentro de los archivos*).
