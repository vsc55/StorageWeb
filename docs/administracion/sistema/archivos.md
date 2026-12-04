# Archivos

*Sistema → Archivos* es cómo trata el servidor los archivos, sea cual sea la pantalla desde la que se usan: el tamaño máximo, lo que no existe para nadie, las subidas a medias, las carpetas compartidas que faltan, las páginas al día y la búsqueda. Cómo se ven (el explorador de serie, las carpetas grandes, las marcas), en [Apariencia](apariencia.md).

En la pestaña **Archivos** también están:

- **Tamaño máximo por archivo (MB)** (`storage.max_file_size_mb`, 0 = sin límite): las subidas van por partes, así que no dependen del límite de cada petición del servidor.
- **Descartar las subidas a medias tras (horas)** (`storage.upload_stale_hours`, 24 de serie): una subida grande que se corta se puede reanudar hasta entonces; después se borra su parte.
- **Crear las carpetas compartidas si no existen** (`storage.create_shares`).

## Ocultos para todos

En la pestaña **Archivos**, **Ocultos para todos** (`storage.hidden`, se aplica a **todas** las carpetas, también a las compartidas): patrones, uno por línea, como los de `.gitignore`. Lo que coincide **no existe para nadie**: no se lista, no se puede abrir ni descargar, y no se puede crear, subir ni renombrar con ese nombre. Vale para la web, la unidad de red (WebDAV) y la API. Los archivos que ya estaban **siguen en el disco**: se ven en cuanto se quita el patrón.

![Sistema → Archivos: los ocultos para todos y el tamaño máximo](../../img/admin/archivos.webp)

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

Los patrones de un nombre (`*.tmp`, `.git/`) ocultan en cualquier sitio. Los que llevan una ruta (`docs/borradores/*.bak`) solo ocultan ahí: si la carpeta que lo contiene fuera a otro sitio, dejaría de estar oculto. Por eso, al **copiar** una carpeta (web, API, unidad de red) lo oculto se queda fuera, como en un ZIP; y **mover o renombrar** una carpeta que tiene dentro algo oculto por su ruta no se puede (se avisa: cópiala en su lugar). Lo mismo al *Restaurar en otra carpeta…* desde la papelera.

!!! warning "No es un control de acceso"
    Sirve para **no mostrar** lo que estorba (basura del sistema, carpetas técnicas), no para proteger datos: para que alguien no vea algo, usa los permisos de las carpetas. La lista de patrones no se envía nunca a los clientes. Pero, si alguien pide una ruta concreta que está oculta, la respuesta de WebDAV lo indica (`X-StorageWeb-Hidden: 1`), para que la extensión de VS Code no borre ese archivo del equipo creyendo que se borró en el servidor.

*Mostrar los archivos ocultos en la web* (`storage.show_hidden`, en [Apariencia](apariencia.md#carpetas)) es otra cosa: solo decide si **la web** muestra los archivos que empiezan por punto. La unidad de red los muestra siempre.

## Páginas al día

En la pestaña **Al día**:

- **Poner al día las páginas abiertas** (`storage.live_seconds`, 5 s de serie; 0 = nunca): cada cuánto la carpeta abierta, *Recientes*, la papelera y la *Auditoría* preguntan si algo cambió (por la web, la unidad de red —la extensión de VS Code—, la API o un trabajo) y se ponen al día sin recargar. La pregunta es mínima: no recorre carpetas ni conecta con el almacenamiento remoto, y no cuenta como actividad de la sesión (una pestaña abierta no la mantiene viva). Solo con la pestaña a la vista.
- **Buscar cambios hechos fuera de StorageWeb** (`storage.live_scan_seconds`, 30 s de serie; 0 = nunca): lo que se cambia directamente en el disco del servidor no pasa por StorageWeb; las carpetas **de disco local** que alguien tiene abiertas se comparan (nombres, tamaños y fechas) como mucho con esa frecuencia. En las ubicaciones remotas (S3, SMB, SFTP…) no se hace: recorrerlas cada poco sale caro.

## Búsqueda

En la pestaña **Buscar**, los límites de la búsqueda por nombre (`storage.search_max_results`, `search_seconds` y `search_max_folders`): recorre las carpetas y para en el primero que alcanza, y lo dice. En almacenamiento remoto o carpetas muy grandes conviene ajustarlos.
