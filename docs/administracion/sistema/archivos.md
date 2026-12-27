# Archivos

*Sistema → Archivos* es cómo trata el servidor los archivos, sea cual sea la pantalla desde la que se usan: el tamaño máximo, las subidas a medias, lo que no existe para nadie, las carpetas compartidas que faltan y las páginas al día. Cómo se ven (el explorador predeterminado, las carpetas grandes, las marcas), en [Apariencia](apariencia.md); cómo se busca, en [Buscador](buscador.md).

Arriba, la banda dice cómo está en una línea: el tamaño máximo, las subidas de las últimas 24 horas, las que están a medias, las rechazadas, cuántos patrones ocultos hay y cada cuánto se ponen al día las páginas. Debajo, cinco pestañas.

![Sistema → Archivos](../../img/admin/archivos.webp)

## Ahora

Solo datos, del periodo elegido (24 horas, 7 días, 30 días o todo), sacados de la [auditoría](../../referencia/auditoria.md):

- **Las cifras**: las subidas y lo que ocupan, por vía (la web, WebDAV, VS Code, la API y los buzones); las rechazadas, por motivo; las que están a medias ahora; y cada cuánto se ponen al día las páginas.
- **A medias ahora**: las subidas grandes que se pararon, con lo que llevan, cuánto hace que no avanzan y cuándo se descartarán. **Descartar** borra lo que llevaba (pregunta antes).
- **Subidas**: un gráfico por hora o por día, con cada vía de un color; las columnas con rechazos van marcadas en rojo.
- **Por qué se rechazan**: demasiado grande, cuota llena, nombre o tamaño no válido, sin permiso, demasiadas a medias, se cortó la conexión, error al escribir.
- **Quién sube más**, por lo que ocupa (lo de los buzones, con el nombre de quien los creó).
- **Lo que ha pasado**: las subidas seguidas de una persona a una carpeta por la misma vía, en una línea; cada rechazo con su motivo; y lo que se descartó, a mano o la tarea *Subidas a medias*.

## Subidas

- **Tamaño máximo por archivo (MB)** (`uploads.max_file_size_mb`, 0 = sin límite): uno más grande se rechaza antes de empezar a subir en el explorador, la subida por partes, la unidad de red y `PUT /api/v1/content/…`. **No se aplica** en `POST /api/v1/files/…` ni en el formulario de subida sin JavaScript: ahí el límite es el de cada petición (`server.max_request_mb`). Las subidas grandes van por partes, así que el límite no depende del de cada petición del servidor ni del proxy. Al lado, lo que ha supuesto en el último mes: cuántas se rechazaron por grandes, las más grandes que llegaron y, con un límite puesto, cuántas más se habrían rechazado con la mitad.
- **Descartar las subidas a medias tras (horas)** (`uploads.keep_unused_hours`, 24 de forma predeterminada, de 1 a 720; en [*Mantenimiento → Cuánto se guarda*](mantenimiento.md#cuanto-se-guarda)): una subida grande que se corta (navegador cerrado, conexión perdida) se puede reanudar hasta entonces; después la tarea *Subidas a medias* ([Mantenimiento](mantenimiento.md), cada hora) borra lo que llevaba. Cada persona tiene como mucho 20 a medias a la vez.

Debajo, **Subidas a medias**: todas las de ahora, de quien sean, con **Descartar** en cada una y **Exportar** (CSV o JSON). Descartar una deja `upload_discarded` en la auditoría.

## Ocultos

**Ocultos para todos** (`storage.hidden_patterns`, se aplica a **todas** las carpetas, también a las compartidas): patrones, uno por etiqueta, como los de `.gitignore`. Lo que coincide **no existe para nadie**: no se lista, no se puede abrir ni descargar, y no se puede crear, subir ni renombrar con ese nombre. Vale para la web, WebDAV y la API. Los archivos que ya estaban **siguen en el disco**: se ven en cuanto se quita el patrón.

```text
Thumbs.db          # ese nombre en cualquier carpeta (sin distinguir mayúsculas)
desktop.ini
.DS_Store
*.tmp              # por extensión
.git/              # solo carpetas con ese nombre, con todo lo de dentro
/privado           # solo en la raíz de cada carpeta (personal o compartida)
docs/borradores/*.bak
```

Se aplican a la ruta dentro de cada carpeta de StorageWeb (la personal o cada compartida). No se admiten excepciones (`!`), ni patrones que lo ocultarían todo (`*`).

- **Añadir de un clic**: lo que suelen dejar Synology (`@eaDir/`), Windows (`Thumbs.db`, `desktop.ini`, `$RECYCLE.BIN/`), macOS (`.DS_Store`, `._*`, `.Trashes/`), Office (`~$*`) y los programas de descarga (`*.part`, `*.crdownload`). Los que ya están en la lista no salen.
- **Probar una ruta**: escribe una ruta (acabada en `/` si es una carpeta) y dice si queda oculta y por qué patrón, con lo que hay en la lista aunque no esté guardado. Con Intro se queda en la lista de probadas, que se vuelven a probar al cambiar los patrones.

Los patrones de un nombre (`*.tmp`, `.git/`) ocultan en cualquier sitio. Los que llevan una ruta (`docs/borradores/*.bak`) solo ocultan ahí: si la carpeta que lo contiene fuera a otro sitio, dejaría de estar oculto. Por eso, al **copiar** una carpeta (web, API, WebDAV) lo oculto se queda fuera, como en un ZIP; y **mover o renombrar** una carpeta que tiene dentro algo oculto por su ruta no se puede (se avisa: cópiala en su lugar). Lo mismo al *Restaurar en otra carpeta…* desde la papelera.

!!! warning "No es un control de acceso"
    Sirve para **no mostrar** lo que estorba (basura del sistema, carpetas técnicas), no para proteger datos: para que alguien no vea algo, usa los permisos de las carpetas. La lista de patrones no se envía nunca a los clientes. Pero, si alguien pide una ruta concreta que está oculta, la respuesta de WebDAV lo indica (`X-StorageWeb-Hidden: 1`), para que la extensión de VS Code no borre ese archivo del equipo creyendo que se borró en el servidor.

*Mostrar en la web los archivos ocultos* (`storage.show_dotfiles`, en [Apariencia](apariencia.md#carpetas)) es otra cosa: solo decide si **la web** muestra los archivos que empiezan por punto. WebDAV los muestra siempre.

## Carpetas compartidas

- **Crear carpetas compartidas si no existen** (`storage.create_shares`): al entrar alguien en una carpeta compartida cuya carpeta no está, se crea vacía. Apagado, sale *No disponible* hasta que alguien la cree en el servidor (y la pestaña lleva un aviso si falta alguna).

Debajo, **Cómo están ahora**: cada carpeta compartida con dónde está y si existe. Solo se comprueban las del disco del servidor, que es inmediato; las de una [ubicación](ubicaciones.md) no se conectan al abrir la página (se ve al probarla), una ruta de red no se toca solo para mirarla, y una fuera de las [carpetas permitidas](ubicaciones.md#carpetas-permitidas) sale como *no permitida*: nadie puede entrar.

## Al día

Cómo se pone al día una página abierta, en cuatro pasos, y los dos intervalos, cada uno con lo que cuesta:

- **Poner al día las páginas abiertas** (`storage.live_seconds`, 5 s de forma predeterminada; 0 = nunca): cada cuánto la carpeta abierta, *Recientes*, la papelera y *Mi actividad* preguntan si algo cambió (por la web, WebDAV —también la extensión de VS Code—, la API o un trabajo) y se ponen al día sin recargar. La pregunta es mínima: no recorre carpetas ni conecta con el almacenamiento remoto, y no cuenta como actividad de la sesión (una pestaña abierta no la mantiene viva). Solo con la pestaña a la vista; si la persona está a medias de algo, en vez de cambiar la página le sale el aviso *Actualizar*.
- **Buscar cambios hechos fuera de StorageWeb** (`storage.live_scan_seconds`, 30 s de forma predeterminada; 0 = nunca): lo que se cambia directamente en el disco del servidor no pasa por StorageWeb; las carpetas **de disco local** que alguien tiene abiertas se comparan (nombres, tamaños y fechas) como mucho con esa frecuencia. En las ubicaciones remotas (S3, SMB, SFTP…) no se hace: recorrerlas cada poco sale caro.
