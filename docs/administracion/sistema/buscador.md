# Buscador

*Sistema → Buscador* decide cómo busca la página [Buscar](../../uso/buscar.md) de cada persona.

Arriba, el estado del índice a todo el ancho; debajo, en tres tarjetas, el motor, lo de dentro de los archivos y los límites.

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

## Ubicaciones externas

En cada [ubicación externa](ubicaciones.md) se elige **Qué mira la búsqueda** (`storage.locations[].search`): **Nada** (`off`: sus carpetas no salen nunca en una búsqueda), **Solo nombres** (`names`, de serie: nombre, tamaño y fecha, que es solo listar) o **También lo de dentro** (`content`: lee los archivos, que es descargarlos: tráfico y, en S3 o Azure, coste). Vale igual con los dos motores; *Detalles* del índice lo enseña con el enlace a su ficha. En el disco del servidor se busca siempre también dentro (si está encendido *Buscar también dentro de los archivos*).
