# Buscar

**Buscar**, en la barra lateral, encuentra archivos y carpetas **en todas tus carpetas y en la papelera**: por el nombre, la extensión, el tipo, el tamaño, la fecha, la carpeta y **lo que hay dentro**. Da igual mayúsculas, minúsculas y tildes («ano» encuentra «Año 2026»).

![La página Buscar con filtros, resultados y el panel del resultado elegido](../img/uso/buscar.webp)

## Buscar por el nombre

Escribe una o varias palabras y pulsa **Buscar** (o Intro): salen los nombres que las contienen **todas**. Con `-` delante, los que **no** la tienen (`informe -borrador`). Una frase entre comillas se busca entera (`"acta de la reunión"`).

En el explorador, escribir en *Filtrar o buscar…* filtra la carpeta en la que estás; con **Intro** te trae aquí con lo escrito.

Los resultados **van llegando** mientras busca, con lo que lleva mirado y **Detener**. Cada uno enlaza al archivo (se abre en el visor si se puede, si no se descarga) y a la carpeta donde está. Lo que está en la papelera sale marcado **En la papelera** y lleva a ella.

## Filtros

Debajo de la caja, las fichas añaden filtros sin escribirlos: **Tipo**, **Extensión**, **Tamaño**, **Modificado**, **Dónde**, **Contenido** y **Más** (buscar también dentro, que se cumplan todos los filtros o alguno, y la papelera). Los que están puestos salen en azul; la **X** de cada uno lo quita.

Cada filtro es también un trozo de la consulta, así que puedes escribirlos directamente (y la dirección de la página guarda la búsqueda: se puede compartir o añadir a favoritos del navegador):

| Escribe | Encuentra |
|---|---|
| `presupuesto acme` | nombres con las dos palabras |
| `-borrador` | quita los que la tienen en el nombre |
| `ext:pdf,docx` | esas extensiones |
| `tipo:imagen` | `documento`, `hoja`, `presentacion`, `imagen`, `video`, `audio`, `comprimido`, `codigo`, `carpeta` o `archivo` (varios con comas) |
| `tamaño:>10MB` | mayores que; `tamaño:<500KB` menores, `tamaño:1-5MB` entre |
| `modificado:<7d` | cambiados en los últimos 7 días; `>30d` hace más de 30; `hoy`, `ayer`, `semana`, `mes`, `año`; `2026-11` ese mes; `2026-01..2026-03` entre dos fechas |
| `en:"Mi carpeta/Proyectos"` | solo en esa carpeta y lo que tiene dentro (por el nombre que ves en la barra lateral) |
| `contenido:"orden de compra"` | archivos que tienen ese texto dentro |
| `papelera:no` | sin la papelera; `papelera:solo`, solo ella |

Las claves también valen en inglés (`name:`, `type:`, `size:`, `modified:`, `in:`, `content:`, `trash:`). Lo que no se entiende (un tamaño mal escrito, un tipo que no existe) se avisa encima de los resultados y no filtra.

### Panel de filtros

**Panel de filtros** abre a la izquierda cuántos resultados hay de cada tipo, extensión, tamaño, fecha, carpeta y en la papelera **entre lo encontrado**, con una casilla en cada uno: marcarlas filtra lo que se ve al momento, sin volver a buscar (dentro de un grupo vale cualquiera de las marcadas; entre grupos, todas). Arriba dice cuántos se ven y *Quitar las marcas* lo enseña todo otra vez. El panel abierto se recuerda en ese navegador.

### Condiciones

**Condiciones** abre la búsqueda avanzada: una fila por condición (*Nombre*, *Contenido*, *Extensión*, *Tipo*, *Tamaño*, *Modificado*, *Dónde*), cada una con *es / contiene* o *no es / no contiene*, y arriba si deben cumplirse **todas** o **alguna**. *Añadir una condición* suma filas. Al buscar, las condiciones se escriben como la consulta de arriba.

### Historial

**Historial**, junto a *Condiciones*, enseña tus últimas 20 búsquedas (sin repetir: una que vuelves a hacer sube arriba), y la página sin nada buscado las lista antes de *Cómo buscar*. Pulsar una la repite; la **X** la quita y *Borrar el historial* las quita todas. Se guarda en tu cuenta: lo ves en cualquier navegador y nadie más.

## Buscar dentro de los archivos

Con **Contenido** (o `contenido:"…"`) se busca el texto de dentro; con *Más → Buscar las palabras también dentro de los archivos*, las palabras de la caja valen en el nombre **o** en el contenido. Se lee:

- **Texto y código**: `.txt`, `.md`, `.csv`, `.log`, `.json`, `.py` y lo demás que no es binario.
- **Office y OpenDocument**: Word, Excel y PowerPoint (`.docx`, `.xlsx`, `.pptx`), y Writer, Calc e Impress (`.odt`, `.ods`, `.odp`).
- **PDF**, si el servidor tiene el extra `[search]` (en la imagen Docker viene incluido). Sin él, los PDF se buscan solo por el nombre.

Los resultados encontrados por dentro enseñan el trozo que coincide, resaltado. Los archivos más grandes de lo que permite el administrador (20 MB de serie) y los de algunas ubicaciones externas (si su ficha no lo permite: leerlos es descargarlos) se buscan solo por el nombre. Lo que está en la papelera, también.

Según lo que haya elegido el administrador en [Buscador](../administracion/sistema/buscador.md), se busca **en el momento** (lo que hay ahora mismo, pero leer muchos archivos tarda: afina con filtros como `ext:`, `en:` o `modificado:` para que mire menos) o **en un índice**, que contesta al momento; lo que cambias por StorageWeb sale enseguida en los dos.

## El panel del resultado

Pulsa una fila (o Intro sobre ella; ↑ ↓ para moverte) y a la derecha se abre lo que es: dónde está, su tamaño y fecha, **Abrir**, **Descargar** e **Ir a la carpeta** (con el archivo marcado) y, si tiene texto, **las líneas donde aparece lo que buscas**, resaltado y con su número. De una imagen, su miniatura. De lo que está en la papelera, **Ver en la papelera**.

## Límites

Para no tardar demasiado, se para a los 200 resultados, a los 8 segundos o si recorre demasiadas carpetas (el administrador puede cambiarlos en [Archivos](../administracion/sistema/archivos.md)); entonces lo dice y conviene afinar. Sin JavaScript, la página busca de una vez con **Buscar ahora**. Un programa con un token usa [la API](api.md#buscar).
