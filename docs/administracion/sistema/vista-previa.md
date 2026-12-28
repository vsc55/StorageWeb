# Vista previa

El **visor** abre los archivos en el navegador sin descargarlos: el Markdown con su formato, el texto y el código con
números de línea y colores, y las imágenes, los PDF, los vídeos y el audio con lo que trae el navegador. Cómo se usa
está en [Ver archivos en el navegador](../../uso/archivos.md#ver-archivos-en-el-navegador); aquí, lo que decide el
administrador en *Sistema → Vista previa*.

## La página

Arriba, una banda dice cómo está en una línea: si el visor está encendido y hasta qué tamaño, qué tipos multimedia
abre, cuántas extensiones hay en la lista y las miniaturas (en naranja si están encendidas sin Pillow: no se hace
ninguna). Debajo, cinco pestañas.

![Sistema → Vista previa](../../img/admin/vista-previa.webp)

### Ahora

Solo datos, del periodo elegido (24 horas, 7 días, 30 días o todo), sacados de la
[auditoría](../../referencia/auditoria.md) (`download`: con `mode=view`, lo abierto en el visor, sin `mode`, lo
descargado desde la web):

- **Las cifras**: lo **abierto en el visor** (por cuántas personas y cuántos archivos distintos); lo **descargado** desde la
  web y qué parte se podría haber visto en el visor; lo que **no se puede ver** (las descargas de extensiones que no
  están en la lista, y cuántas extensiones son); y las **miniaturas** guardadas frente al espacio de su caché.
- **Lo que se abre en el visor**: un gráfico por hora, día o semana, por tipo (Markdown, texto y código, imágenes, PDF,
  vídeo, audio).
- **Lo más descargado que no se puede ver**: las extensiones más descargadas que no se abren. Las de texto que el visor
  sabría abrir llevan **+ Añadir**, que la pone en la lista de *Qué archivos* sin guardar (hay que *Guardar*); las que no
  tienen sentido como texto (documentos de oficina, comprimidos, programas) y las bloqueadas, no.
- **Lo más abierto** y **Quién usa más el visor**.
- **Lo que ha pasado**: lo abierto seguido por una persona en una carpeta, en una línea (con cuántos de cada tipo); las
  descargas de lo que no se puede ver; los cambios de estos ajustes y lo que borró la limpieza de miniaturas.

### Visor

- **Abrir los archivos en el navegador** (`preview.enabled`): apagado, todos los archivos se descargan.
- **Tamaño máximo para verlo** (`preview.max_mb`, de 1 a 20): el visor lee el texto entero para enseñarlo; uno más
  grande se ve por partes (los registros, empezando por el final), salvo un Markdown: la página ofrece descargarlo.
- **Imágenes, PDF, vídeo y audio** (`preview.images`, `preview.pdf`, `preview.video`, `preview.audio`): una tarjeta por
  tipo, con unas extensiones de ejemplo, cuántos se abrieron en el periodo de *Ahora* y su interruptor. Apagado un tipo,
  sus archivos se descargan. Se ven con lo que trae el navegador, aislados (sin poder ejecutar nada), siempre con el
  tipo que les da el servidor y nunca como una página; no hay límite de tamaño (el navegador los pide por partes). El
  SVG puede llevar código: se ve siempre como código, igual que el HTML.

### Qué archivos

- **Las que se abren** (`preview.extensions`), con cuántas hay: el Markdown (`md`…) se ve con formato; el HTML y el
  SVG, como código; el resto, como texto. Las de imágenes, PDF, vídeo y audio van aparte (pestaña *Visor*), y los
  archivos como `README` o `Dockerfile` se abren siempre. La lista sale plegada (las primeras y «+ N más»; al escribir
  o añadir se despliega). **Volver a lo predeterminado** devuelve la lista predeterminada y antes dice qué extensiones se añaden y cuáles se
  quitan. Debajo, las extensiones más descargadas que se podrían añadir, de un clic (solo si hay alguna).
- **Bloqueadas** (`preview.blocked_extensions`), que ganan siempre: se descargan aunque estén en la lista de arriba. De
  serie, los archivos de texto que suelen guardar secretos o claves (`.env`, `.pem`, `.key`, `.ppk`, `.asc`); `.env`
  cuenta como `env`.
- **¿Se abre este archivo?**: escribe un nombre y dice al momento si se abre (y como qué), si se descarga (y por qué:
  el visor apagado, su tipo apagado en *Visor*, su extensión fuera de la lista) o si está bloqueado, **con las listas
  escritas aunque no estén guardadas**. Empieza con unos ejemplos ya probados (uno de la extensión más descargada que
  no se puede ver, `README`, una imagen y uno bloqueado); Intro deja el nombre escrito en la lista de probados, que se
  vuelven a probar al cambiar algo.

### Miniaturas

- **Miniaturas de las imágenes** (`preview.thumbnails`): en el explorador, cada imagen con su miniatura; grande en el
  panel de detalles. Las hace el servidor con [Pillow](../../referencia/dependencias.md) (opcional; la pestaña dice si
  está instalado y, si no, cómo instalarlo: `pip install storageweb[thumbnails]`; la imagen Docker lo lleva) y las guarda en su carpeta de datos,
  nunca en la carpeta de nadie; solo de las imágenes que abre el visor. Sin Pillow, se ve el icono de siempre.
- **De imágenes de hasta** (`preview.thumbnail_max_mb`, de 1 a 500 MB): las más grandes salen con su icono. Una imagen
  enorme en píxeles (una «bomba») se rechaza aunque pese poco.
- **Caché de miniaturas, hasta** (`preview.thumbnail_cache_mb`), con su barra: cuántas hay y cuánto ocupan. Al pasarse,
  se borran las menos usadas.
- **Limpieza de miniaturas** (programada en [Mantenimiento](mantenimiento.md), cada día: borra las que nadie ha pedido
  en 60 días —**Miniaturas sin usar en (días)**, `preview.thumbnail_keep_unused_days`, en [*Mantenimiento → Cuánto se guarda*](mantenimiento.md#cuanto-se-guarda); `0` = solo por el tamaño de la caché— y, si aun así ocupan más, las menos usadas), con su última vuelta y *Ejecutar ahora* (en segundo plano).

### Diagramas y colores

- **Dibujar los diagramas del Markdown** (`preview.diagrams`): los bloques `mermaid` de un `.md` se ven dibujados, en
  un marco aislado que no puede tocar nada más. Apagado, se ve su código y Mermaid no llega nunca al navegador.
- **Colores del código** (`preview.highlight`): Python, PHP, JavaScript, SQL… con sus colores, en el visor y en el
  editor (con highlight.js). Apagado, el código se ve en un solo color (más rápido en archivos muy largos) y
  highlight.js no se envía al navegador. Los textos muy grandes se ven sin colores aunque esté encendido.

Cada uno con una muestra de cómo se ve encendido y apagado y la versión de Mermaid o highlight.js, que van con
StorageWeb: no se pide nada a internet.

Todos los ajustes están en la [referencia de configuración](../../referencia/configuracion.md) (`preview.*`).
