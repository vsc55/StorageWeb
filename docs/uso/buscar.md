# Buscar

**Buscar**, en la barra lateral, encuentra archivos y carpetas **en todas tus carpetas y en la papelera**: por el nombre, la extensión, el tipo, el tamaño, la fecha, la carpeta y **lo que hay dentro**. Da igual mayúsculas, minúsculas y tildes («ano» encuentra «Año 2026»).

![La página Buscar con filtros, resultados y el panel del resultado elegido](../img/uso/buscar.webp)

## Buscar por el nombre

Escribe una o varias palabras y pulsa **Buscar** (o Intro): salen los nombres que las contienen **todas**. Con `-` delante, los que **no** la tienen (`informe -borrador`). Una frase entre comillas se busca entera (`"acta de la reunión"`).

En el explorador, escribir en *Filtrar o buscar…* filtra la carpeta en la que estás; con **Intro** te trae aquí con lo escrito.

Los resultados **van llegando** mientras busca, con lo que lleva mirado y **Detener**. Si el servidor está ocupado con las búsquedas de otras personas, dice *Esperando su turno* y empieza sola. Cada uno enlaza al archivo (se abre en el visor si se puede, si no se descarga) y a la carpeta donde está. Lo que está en la papelera sale marcado **En la papelera** y lleva a ella.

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
| `duplicados:` | los archivos con copias idénticas en otros sitios (ver [Duplicados](#duplicados)); el resto de la consulta dice cuáles |

Las fichas y las condiciones escriben la consulta en el idioma en que ves StorageWeb, pero las claves valen siempre en los dos: en inglés son `name:`, `type:`, `size:`, `modified:`, `in:`, `content:`, `trash:`, `duplicates:`. Lo que no se entiende (un tamaño mal escrito, un tipo que no existe) se avisa encima de los resultados y no filtra.

### Panel de filtros

**Panel de filtros** abre a la izquierda cuántos resultados hay de cada tipo, extensión, tamaño, fecha, carpeta y en la papelera **entre lo encontrado**, con una casilla en cada uno: marcarlas filtra lo que se ve al momento, sin volver a buscar (dentro de un grupo vale cualquiera de las marcadas; entre grupos, todas). Arriba dice cuántos se ven y *Quitar las marcas* lo enseña todo otra vez. El panel abierto se recuerda en ese navegador.

### Condiciones

**Condiciones** abre la búsqueda avanzada: una fila por condición (*Nombre*, *Contenido*, *Extensión*, *Tipo*, *Tamaño*, *Modificado*, *Dónde*), cada una con *es / contiene* o *no es / no contiene*, y arriba si tienen que cumplirse **todas** o **alguna**. *Añadir una condición* suma filas. Al buscar, las condiciones se escriben como la consulta de arriba.

### Historial

StorageWeb apunta tus últimas 20 búsquedas, sin repetir: una que vuelves a hacer sube arriba y cuenta una vez más (recargar la página o volver atrás en unos minutos no cuenta). De cada una guarda también cuántos resultados dio la última vez. Se guarda en tu cuenta: lo ves en cualquier navegador y nadie más.

![El desplegable del historial bajo la caja de Buscar, con las fijadas primero](../img/uso/buscar-desplegable.webp)

- **En la caja de Buscar**: al pulsar en ella sale un desplegable con tus búsquedas (las fijadas primero) y, al escribir, solo las que contienen lo escrito. Con el teclado: **↑ ↓** eligen, **Intro** repite la elegida, **Supr** la quita del historial y **Esc** lo cierra. Sin nada escrito, debajo de la caja salen las últimas como fichas, en *Buscar otra vez*.
- **La pestaña Historial**: arriba las **fijadas** y, debajo, las demás por día en una línea de tiempo, con su hora, cuántas veces la hiciste y lo que encontró («nada encontrado» en rojo). Cada búsqueda se ve como en la caja: las palabras en negrita, los filtros como fichas (*Extensión*, *Tipo*, *Modificado*…) y lo que va con «-» delante como *sin …*. Pulsar una la repite; *Filtrar el historial* busca entre ellas al escribir.
- **Fijar** (la estrella): la búsqueda queda arriba siempre (hasta 20 fijadas), no cuenta para las otras 20 y *Vaciar el historial* no la quita (solo su **X**). Pulsar la estrella otra vez la suelta.

![La pestaña Historial: las fijadas arriba y las demás por día en una línea de tiempo](../img/uso/buscar-historial.webp)

## Buscar dentro de los archivos

Con **Contenido** (o `contenido:"…"`) se busca el texto de dentro; con *Más → Buscar las palabras también dentro de los archivos*, las palabras de la caja valen en el nombre **o** en el contenido. Se lee:

- **Texto y código**: `.txt`, `.md`, `.csv`, `.log`, `.json`, `.py` y lo demás que no es binario.
- **Office y OpenDocument**: Word, Excel y PowerPoint (`.docx`, `.xlsx`, `.pptx`), y Writer, Calc e Impress (`.odt`, `.ods`, `.odp`).
- **PDF**, si el servidor tiene el extra `[search]` (en la imagen Docker viene incluido). Sin él, los PDF se buscan solo por el nombre.

Los resultados encontrados por dentro enseñan el trozo que coincide, resaltado. Los archivos más grandes de lo que permite el administrador (20 MB de forma predeterminada) y los de algunas ubicaciones remotas (si su ficha no lo permite: leerlos es descargarlos) se buscan solo por el nombre. Lo que está en la papelera, también.

Según lo que haya elegido el administrador en [Buscador](../administracion/sistema/buscador.md), se busca **en el momento** (lo que hay ahora mismo, pero leer muchos archivos tarda: afina con filtros como `ext:`, `en:` o `modificado:` para que mire menos) o **en un índice**, que contesta al momento; lo que cambias por StorageWeb sale enseguida en los dos.

## Duplicados

![La pestaña Duplicados: cifras, filtros y los archivos repetidos, uno desplegado con sus copias](../img/uso/duplicados.webp)

Con el [índice](../administracion/sistema/buscador.md) encendido, la pestaña **Duplicados** (arriba, entre *Buscar* e *Historial*) enseña lo que está **más de una vez** en tus carpetas: el mismo contenido en varios sitios, aunque se llamen distinto. Dos archivos son iguales si tienen la misma **huella** (el SHA-256 de su contenido), nunca por el nombre. Solo cuenta lo que tú ves: las copias en carpetas de otros no salen.

- Arriba, cuántos **archivos repetidos** hay y en cuántos sitios, el **espacio de más** que ocupan (todas las copias menos una), la carpeta **donde más** sobra y cuánto de lo que podría estar repetido **se ha mirado** ya (mientras no llega al 100 %, pueden faltar duplicados).
- Los filtros: por el nombre, en una carpeta, por tipo, por tamaño y **Solo dentro de una misma carpeta** (las copias repetidas dentro de una misma carpeta de StorageWeb). Como las demás tablas, se ordena al pulsar el título de una columna (de forma predeterminada, por el espacio de más) y va por páginas, con *Columnas* y *Recargar* arriba.
- Cada fila es un archivo; la flecha despliega sus copias: dónde está cada una, su fecha, quién la subió y cuál es **la más antigua**. Si el visor lo abre, el ojo (o su nombre) enseña su contenido, el de la más antigua, como en el explorador; se abre solo para ver (sin *Editar*) y su botón de volver te trae de vuelta a esta lista, con sus filtros y su orden. Un archivo en cuarentena (*Integridad*) no se abre.
- **Exportar** (a la derecha de los filtros, junto a *Dejar la más antigua*) descarga la lista con una fila por copia, en CSV o JSON, con los filtros puestos.

**Quedarme con una…** (en cada archivo) abre una ventana con sus copias: eliges la que se queda (de forma predeterminada, la más antigua) y ves de cada una sus enlaces para compartir, descargas y en cuántos favoritos está. Las demás **van a la papelera** en segundo plano, con la ventana de progreso de siempre (las de una carpeta sin papelera **se eliminan para siempre**: salen marcadas *Se elimina: sin papelera*); las de carpetas de solo lectura no se tocan. Opciones:

- **Sus enlaces y favoritos pasan a la que se queda** (predeterminado): un enlace a una copia que se elimina sigue funcionando, ahora con la que queda.
- **Dejar un acceso directo en su sitio**: un archivo `.url` que abre la que se queda (necesita la dirección pública de StorageWeb).

![Quedarme con una: la copia que se queda y las que van a la papelera](../img/uso/duplicados-quedarme.webp)

Para hacerlo con varios a la vez, márcalos y pulsa **Dejar la más antigua**. Cada copia eliminada queda en la auditoría como un borrado más, y el conjunto como `duplicates_resolved`.

La consulta `duplicados:` hace lo mismo desde la caja de búsqueda, con el resto como filtro (`duplicados: tamaño:>1MB ext:pdf`): salen agrupados **por archivo** o **por carpeta**, los 20 primeros; el resto, en la pestaña *Duplicados*.

## En el explorador

Con el índice, el **panel de detalles** de un archivo dice además:

- **Copias idénticas** (plegada: la cabecera dice cuántas y cuánto ocupan de más): dónde están las demás y *Ver en Duplicados*.
- **Su historial** (plegado: se abre al pulsarlo): subido, copiado (de cuál), editado, renombrado o movido, cuándo y quién (lo hecho fuera de StorageWeb sale como *fuera de StorageWeb*). En el disco del servidor y en SMB se le sigue por su id: al moverlo o renombrarlo no se vuelve a leer.
- **Su huella** (SHA-256), entera y con *Copiar*: sirve para comprobar que lo que descargas llegó igual (`sha256sum archivo` en Linux y macOS, `Get-FileHash archivo` en Windows). Se guarda y se vuelve a calcular cuando el archivo cambia; si aún no la tiene, se calcula al elegirlo (hasta 64 MB del disco del servidor) o con **Calcular la huella** (más grande o de una ubicación remota: es descargarlo).

Y entre las columnas que se pueden añadir (clic derecho en una cabecera) está **Copias**: cuántas veces está ese contenido en tus carpetas.

## El panel del resultado

Pulsa una fila (o Intro sobre ella; ↑ ↓ para moverte) y a la derecha se abre lo que es: dónde está, su tamaño y fecha, **Abrir**, **Descargar** e **Ir a la carpeta** (con el archivo marcado) y, si tiene texto, **las líneas donde aparece lo que buscas**, resaltado y con su número. De una imagen, su miniatura. De lo que está en la papelera, **Verlo en la papelera**.

## Límites

Se busca dentro de los archivos solo en las carpetas donde puedes **descargar**; en las demás, por el nombre.

Para no tardar demasiado, se para a los 200 resultados, a los 8 segundos o si recorre demasiadas carpetas (el administrador puede cambiarlos en [*Sistema → Buscador → Límites*](../administracion/sistema/buscador.md#limites)); entonces lo dice y conviene afinar. Sin JavaScript, la página busca de una vez con **Buscar ahora**. Un programa con un token usa [la API](api.md#buscar).
