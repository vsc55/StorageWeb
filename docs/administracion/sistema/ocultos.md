# Archivos ocultos para todos

En *Sistema → Archivos y explorador*, **Ocultos para todos** (`storage.hidden`, se aplica a **todas** las carpetas, también a las compartidas): patrones, uno por línea, como los de `.gitignore`. Lo que coincide **no existe para nadie**: no se lista, no se puede abrir ni descargar, y no se puede crear, subir ni renombrar con ese nombre. Vale para la web, la unidad de red (WebDAV) y la API. Los archivos que ya estaban **siguen en el disco**: se ven en cuanto se quita el patrón.

![Sistema → Archivos y explorador: los ocultos para todos, el tamaño máximo y las carpetas grandes](../../img/admin/archivos.webp)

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

`storage.show_hidden` es otra cosa: solo decide si **la web** muestra los archivos que empiezan por punto. La unidad de red los muestra siempre.
