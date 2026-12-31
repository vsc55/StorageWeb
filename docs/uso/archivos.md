# Trabajar con archivos

## La pantalla

![El explorador: barra lateral, ubicaciones, lista de archivos y detalle del archivo seleccionado](../img/uso/explorador.webp)

- **Barra de la izquierda:** [*Inicio*](inicio.md) (adonde llegas al entrar), *Archivos*, *Recientes*, *Papelera* (si puedes verla) y, si eres administrador, el *Resumen* y las zonas *Personas*, *Acceso*, *Seguridad* y *Sistema* (Ctrl+K busca en todas). Abajo, tus iniciales abren el menú de tu cuenta.
- **Ubicaciones:** *Mi carpeta*, solo tuya, y las carpetas compartidas que te haya asignado el administrador. Las marcadas *lectura* solo permiten descargar. Bajo la ubicación abierta se ven la ruta actual y sus subcarpetas.
- **Lista:** pulsa el nombre de una carpeta para entrar en ella, o el de un archivo para descargarlo. Pulsa el título de una columna para ordenar por ella; la segunda pulsación invierte el orden (las carpetas siguen arriba). El cuadro *Filtrar o buscar…* oculta lo que no coincide mientras escribes; con **Intro** busca en todas tus carpetas (ver [Buscar](buscar.md)).
- **Columnas, como en el Explorador de Windows:** el botón **Columnas** de la barra (o el clic derecho sobre una cabecera) elige cuáles se ven: además de las predeterminadas (*Tipo*, *Tamaño* y *Modificado*, salvo que la administración haya elegido otras), **quién lo subió** (o creó la carpeta) y **cuándo**, **quién lo editó** y **cuándo**, las **descargas**, si está **compartido** con enlaces, si es **favorito** y cuándo lo **usaste tú**. Para cambiar su **orden**, arrastra una cabecera a otro sitio (también *Nombre*, que siempre se ve); para su **ancho**, arrastra su borde derecho (con doble clic en el borde se ajusta a lo más largo de la columna; lo que sobra queda en un hueco al final, sin mover las demás). Se guarda en tu cuenta (lo ves igual en cualquier navegador); *Restablecer los anchos* vuelve a los predeterminados y *Volver a las columnas predeterminadas* lo deshace todo. Si la administración cambia tu explorador (o lo predeterminado) mientras lo tienes abierto, se pone al día solo. Lo de quién y cuántas descargas sale de la auditoría: lo hecho desde StorageWeb (web, unidad de red, extensión, API) mientras se guarda; lo copiado directamente al disco del servidor no consta.
- **Compartido:** el número de enlaces activos; al pulsarlo se abre la ventana de sus enlaces (su actividad, cambiarlos, su código QR…). Ver [Compartir con un enlace](compartir.md).
- **VS Code:** el botón `<>` de la barra abre la [extensión de VS Code](vscode.md#sincronizar-una-carpeta) para sincronizar la carpeta que estás viendo con una de tu equipo (si el servidor no está añadido en VS Code, lo añade primero).
- **Las demás tablas** (en *Mi perfil*, *Recientes*, la búsqueda y toda la administración) también se ordenan al pulsar el título de una columna (otra vez, al revés); con varias columnas, el botón **Columnas** de encima deja ocultar las que no quieras ver, y se recuerda en ese navegador. Las de *Usuarios* y *Auditoría* van por páginas y se ordenan enteras, no solo la página que se ve.
- **Carpetas con muchos elementos:** de una vez se muestran 200 (el administrador puede cambiarlo, de 50 a 5000). Según cómo lo haya configurado, el resto **se carga al bajar** (lo normal), se ve **por páginas** (*Anterior* / *Siguiente*) o **solo con el filtro**. Debajo de la lista pone cuántos se ven de cuántos. En estas carpetas el filtro busca entre **todos** sus elementos, no solo los que ya se ven, sin distinguir mayúsculas ni tildes.
- **Detalle (derecha):** sin nada seleccionado, muestra la carpeta, su **cuota** si tiene (cuánto lleva usado y qué porcentaje; a partir del 90 % (el administrador puede cambiarlo) y al superarla aparece además un aviso encima de la lista; lo que no quepa en la cuota no se puede subir, copiar ni mover a esa carpeta, salvo que el administrador haya dejado las cuotas solo como aviso) y el **espacio libre** de su almacenamiento, con una barra del espacio usado (naranja a partir del 80 %, roja del 95 %). En S3 y Azure no hay un tamaño fijo y lo dice; en otros almacenamientos remotos no se muestra. Al pulsar una fila (fuera del nombre) se selecciona y se muestran su tipo, tamaño, fecha, **quién lo subió, editó o creó** (si se hizo desde StorageWeb; la fecha, al pasar el ratón) y acciones. El botón del panel de la barra lo **pliega** para dar más sitio a la lista (se guarda en tu cuenta). En pantallas estrechas el detalle aparece debajo de la lista, y en el móvil los paneles se apilan.
- **Reciente:** un punto verde junto al nombre de los archivos modificados en las últimas 24 horas (el administrador puede cambiar las horas o quitarlo). Al pasar el ratón, cuándo.
- **Bloqueado** (un candado junto al nombre): el archivo cambió o apareció fuera de StorageWeb (directamente en el disco o el almacenamiento del servidor) o ya no coincide con su huella, y la administración lo tiene que revisar ([Integridad](../administracion/seguridad/integridad.md)). Mientras tanto está en cuarentena: nadie (tampoco un administrador) lo puede abrir, descargar, editar, mover, copiar, renombrar ni borrar, tampoco por la unidad de red, la extensión de VS Code, la API ni un enlace para compartir.
- **En uso** (una persona junto al nombre): alguien lo tiene abierto desde la [unidad de red](unidad-de-red.md#que-se-puede-hacer), por ejemplo con Word o Excel. Al pasar el ratón, y en el panel de detalles, dice quién y hasta cuándo. Puedes abrirlo y descargarlo, pero no cambiarlo, moverlo ni eliminarlo. *Liberar*, en el panel, lo suelta: solo lo tuyo o, si eres administrador, lo de cualquiera.
- **Archivos**, en la barra de la izquierda, te devuelve a la última carpeta en la que estabas (por ejemplo, al volver de *Recientes* o de la papelera); si ya no existe, a *Mi carpeta*.
- **Al día sola:** la carpeta abierta, *Recientes* y la *Papelera* se ponen al día sin recargar cuando algo cambia: lo que subes o borras desde otra pestaña, desde la unidad de red o la extensión de VS Code, lo que hace otra persona en una carpeta compartida o un trabajo en segundo plano. Lo mira cada pocos segundos, solo con la pestaña a la vista. En el explorador no recarga nada: lo nuevo **entra en su sitio** (resaltado un momento), lo borrado **sale** y lo que cambia (un enlace creado, un favorito, las descargas) se actualiza en su fila, aunque tengas archivos elegidos o una ventana abierta; lo elegido sigue elegido. *Recientes* y la *Papelera* hacen lo mismo: cambian solo las filas y las cuentas con algo nuevo. Si en ellas has cargado más al bajar o has desplegado una carpeta, no te cambia la lista: abajo sale *Ha cambiado algo aquí* con **Actualizar**. Lo que se cambie directamente en el disco del servidor tarda un poco más en verse (medio minuto, de forma predeterminada).

![Una carpeta compartida: sin selección, el detalle muestra la cuota y el espacio libre](../img/uso/compartida.webp)

<p align="center">
  <img src="../img/uso/movil.webp" alt="StorageWeb en el móvil: la barra arriba y los paneles apilados" width="300">
  &nbsp;&nbsp;
  <img src="../img/uso/explorador-oscuro.webp" alt="El explorador con el tema oscuro" width="560">
</p>

## Ver archivos en el navegador

Los archivos de texto, las imágenes, los PDF, los vídeos y el audio se abren en el navegador, sin descargarlos: con **doble clic**, pulsando su nombre o con **Abrir** en el panel de detalle. El resto (Office, comprimidos…) se descarga como siempre.

- **Markdown** (`.md`): se ve con formato (títulos, listas, tablas, código, citas, diagramas `mermaid`, enlaces e imágenes de la misma carpeta) y, en pantallas anchas, con un índice a la derecha. **Código** muestra el texto tal cual. Los enlaces a otros `.md` se abren también en el visor.
- **Texto y código** (`.txt`, `.log`, `.csv`, `.json`, `.yml`, `.ini`, `.py`, `.js`, `.ps1`, `.sql` y muchos más): con números de línea, **Ajustar líneas** para las largas y **Copiar todo**. En los `.log`, los avisos salen en ámbar y los errores en rojo. Para buscar dentro, la búsqueda del navegador (Ctrl+F).
- **Colores del código:** Python, PHP, JavaScript, TypeScript, SQL, YAML, JSON, PowerShell, Bash, C#, Java, Go… se ven coloreados, y también los bloques de código de los `.md` (con su lenguaje: ```` ```python ````). La cabecera dice el lenguaje. Los archivos de más de 1 MB y los `.log` (que tienen sus propios colores) se ven sin ellos.
- **HTML y SVG**: se ve su código, nunca la página. Abrirla aquí podría ejecutar lo que lleve dentro con tu sesión; para verla, descárgala.
- **Imágenes** (`.png`, `.jpg`, `.gif`, `.webp`, `.bmp`, `.ico`, `.avif`): entera en la ventana, sobre un fondo de cuadros donde es transparente; al pulsarla se ve a su tamaño real (y otra vez, de vuelta).
- **PDF**: con el visor de PDF de tu navegador (páginas, zoom, buscar, imprimir…). Si el navegador no tiene, se descarga.
- **Vídeo** (`.mp4`, `.m4v`, `.webm`, `.ogv`) y **audio** (`.mp3`, `.wav`, `.ogg`, `.opus`, `.m4a`, `.aac`, `.flac`, `.weba`): con su reproductor; puedes saltar a cualquier punto sin esperar a que baje entero. Si tu navegador no sabe reproducirlo (un formato que no tiene), lo dice y ofrece la descarga.
- Con las flechas de arriba pasas al archivo anterior o al siguiente de la carpeta que también se pueda ver.

![El visor con un documento Markdown: formato, un diagrama, el índice, Vista y Código](../img/uso/visor-markdown.webp)

![Un .log en el visor: números de línea, avisos y errores en color, Ajustar líneas y Copiar todo](../img/uso/visor-texto.webp)

![Un archivo de Python en el visor, con los colores del código](../img/uso/visor-codigo.webp)

![Una imagen en el visor, con su nombre, su tipo y Descargar](../img/uso/visor-imagen.webp)

Las imágenes se ven en **miniatura** en la lista y, más grandes, en el panel de detalle (si el administrador las
tiene encendidas).

Los textos se ven en su propia caja, que ocupa lo que queda libre de la ventana y se desplaza sola, también a los lados: la página no se mueve. Los **números de línea** van en una columna aparte (*Numerar líneas* los quita) y, al pasar el ratón, se resalta la línea entera; *Numerar líneas* y *Ajustar líneas* se recuerdan en ese navegador. Se ven enteros los archivos de texto de hasta 2 MB (el administrador puede cambiarlo; las imágenes, los PDF, el vídeo y el audio no tienen límite). Un texto más grande se ve **por partes** que se añaden solas al bajar o al subir, así que se lee entero sin pulsar nada; un registro (`.log`, `.out`, `.err`) se abre por el final y lo demás por el principio, y *Principio* y *Final* llevan a cada extremo. Solo se lee lo que se va viendo, también en almacenamiento remoto. Con más de 32 MB en la página dejan de añadirse y vuelven *Anterior* y *Siguiente*. Los números de línea de una parte solo se saben en el disco del propio servidor; en almacenamiento remoto, una parte que no empieza al principio se ve sin ellos. *Copiar todo* y la búsqueda del navegador (Ctrl+F) solo llegan a lo ya cargado. Un Markdown más grande, o un archivo que no es texto, no se ve aquí: la página ofrece descargarlo. Si no está en UTF-8, se muestra como Windows-1252 (lo habitual en archivos antiguos de Windows) y lo avisa. Las imágenes de otras webs no se cargan dentro de un documento, para que nadie sepa quién lo está leyendo; queda un enlace para abrirlas. Los diagramas `mermaid` se dibujan (sin JavaScript se ve su código). Ver un archivo cuenta en la auditoría como una descarga (`mode=view`), una vez aunque saltes de un punto a otro de un vídeo.

El administrador decide en [*Sistema → Vista previa*](../administracion/sistema/vista-previa.md) si hay visor, qué tipos multimedia se ven (imágenes, PDF, vídeo y audio, cada uno aparte), si se dibujan los diagramas, el tamaño máximo, la lista de extensiones que se abren y las que no se abren nunca. De forma predeterminada no se abren los archivos de texto que suelen guardar secretos o claves (`.env`, `.pem`, `.key`, `.ppk`, `.asc`): se descargan. *Volver a lo predeterminado* devuelve una lista a la predeterminada y, antes, dice qué extensiones se añaden y cuáles se quitan. Ver `preview.*` en la [referencia de configuración](../referencia/configuracion.md).

### Editar un archivo de texto

Si tienes el permiso *Editar archivos de texto* (el administrador lo da en *Acceso → Roles*; los administradores lo tienen siempre), el visor muestra **Editar**: el archivo se abre en un cuadro de texto, **Guardar** (o **Ctrl+S**) lo guarda y vuelves al visor. Se edita el archivo entero, así que solo los que se ven enteros y en UTF-8; los de solo lectura, no.

- Ocupa toda la ventana y el código se ve **con sus colores**, como en el visor (hasta 256 KB; más grande, sin colores).
- **Barra de herramientas**, arriba del cuadro, con el lenguaje del archivo: en los `.md`, **negrita** (Ctrl+B), *cursiva* (Ctrl+I), tachado, código, enlace, título, lista, lista numerada, cita y bloque de código (pulsar otra vez quita el formato); en el código, **comentar o descomentar** las líneas seleccionadas (Ctrl+/, con el comentario de cada lenguaje: `#`, `//`, `--`, `<!-- -->`…) y sangrar o quitar sangría. Todo se deshace con Ctrl+Z.
- **Números de línea** a la izquierda, con la línea del cursor marcada; se ocultan o se muestran con **Números de línea** en la barra de estado (el navegador lo recuerda).
- **Barra de estado**, abajo: línea y columna (y cuántas líneas o caracteres hay seleccionados), *Sin guardar* si hay cambios, la sangría (**Espacios: 4**; pulsa para cambiar entre 2 espacios, 4 o tabuladores) y los finales de línea (**LF** o **CRLF**; pulsa para guardarlo con los otros).
- **Tab** sangra como el archivo (con tabuladores si ya los usa; si no, con los espacios que use); con varias líneas seleccionadas, las sangra todas, y **Mayús+Tab** les quita sangría. Para salir del cuadro con el teclado, **Esc** y luego **Tab**.
- Se guarda como estaba: en UTF-8, con sus finales de línea (Windows o Unix), su salto de línea final y su marca BOM si la tenía.
- Si sales con cambios sin guardar, el navegador te avisa.
- **No pisa los cambios de otro**: si alguien cambió el archivo desde que lo abriste (desde la web, la unidad de red o VS Code), no se guarda; te lo dice, conserva lo que escribiste y te deja abrir la versión actual en otra pestaña para comparar. Si guardas otra vez, sustituyes la suya.
- Guardar cuenta para la cuota y queda en la auditoría (`edit`) y en *Recientes*.

![El editor de texto: barra de herramientas de Markdown arriba, el archivo con colores y la barra de estado abajo](../img/uso/editor.webp)

## Favoritos y recientes

- **Favoritos:** pulsa la estrella junto a la ruta para guardar la carpeta en la que estás, o **Añadir a favoritos** en el panel de detalle para un archivo o una carpeta. Salen arriba en el panel izquierdo; pulsa uno para ir a la carpeta o abrir el archivo.
- **Quitar un favorito:** pasa el ratón por encima en la lista y pulsa la **X** que aparece a la derecha (en una pantalla táctil, la X se ve siempre). Se quita al momento, sin recargar la página, y solo de tu lista: el archivo o la carpeta no se tocan. También se quita volviendo a pulsar la estrella o *Quitar de favoritos* en el panel de detalle. Vale también para un favorito cuyo archivo ya no existe.
- Si renombras o mueves algo desde StorageWeb (la web o la unidad de red), sus favoritos lo siguen; si lo borras, se apartan con él en la papelera y vuelven al restaurarlo.
- **Recientes** (en la barra de la izquierda, debajo de *Archivos*): lo último que has abierto, descargado, subido, copiado o editado desde la web, con su carpeta (de una copia, la nueva). Lo que hacen la unidad de red o la sincronización de VS Code no cuenta.
  - **Cuatro vistas**, con el selector de arriba a la derecha (se recuerda la última):
    - *Por días*: *Hoy*, *Ayer*, los días de esta semana y luego por fecha.
    - *Por carpeta*: cada carpeta con cuántos archivos tiene en la lista, cuándo la usaste y *Abrir la carpeta*.
    - *En frases*: «Abriste informe.pdf en Mi carpeta», día a día; si el archivo cambió después de que lo usaras, o
      está en la papelera, lo dice debajo con *Abrir lo último* o *Restaurar*.
    - *Calendario*: el mes, con cada día más oscuro cuanto más archivos usaste; al elegir un día, a la derecha, lo de
      ese día. Con las flechas, a otros meses.
  - **Buscar:** escribe parte del nombre o de la carpeta y la lista se filtra sola; no importan los acentos ni las mayúsculas.
  - **Filtrar** por lo que hiciste: *Todos*, *Abierto o descargado*, *Subido*, *Copiado* o *Editado*, con cuántos hay de cada uno. El filtro y la búsqueda valen en las cuatro vistas.
  - **Por fechas** (salvo en *Calendario*, que ya es elegir el día): *Hoy*, *Últimos 7 días*, *Últimos 30 días* o *Entre fechas…*, que pide *Desde* y *Hasta* (los dos días incluidos).
  - **Sin páginas:** en *Por días*, *Por carpeta* y *En frases*, al bajar se cargan más solos.
  - **Ir:** abre la carpeta donde está el archivo, con él ya elegido y a la vista (aunque la carpeta sea muy grande).
  - **X** quita ese archivo de la lista y **Vaciar Recientes** la deja en blanco. Es solo la lista: el archivo no se toca, y si lo vuelves a abrir, vuelve a salir.
  - Si renombras o mueves algo desde StorageWeb, *Recientes* lo sigue; si lo eliminas para siempre, desaparece de la lista.
  - Lo de hace mucho sale solo de la lista: de forma predeterminada, pasado un año (lo decide el administrador; el archivo no se toca).
  - **Modificado después** (el icono azul de sincronizar): el archivo cambió (lo cambió otra persona, la unidad de red, la sincronización de VS Code…) **después** de la última vez que lo usaste: lo que tienes descargado ya no es lo último. Al pasar el ratón, cuándo. Si no, el punto verde de **Reciente** si se modificó en las últimas 24 horas.

![Recientes: lo último que has abierto, descargado o subido](../img/uso/recientes.webp)

## Seleccionar varios

Marca las casillas de la izquierda, o la de la cabecera para seleccionar todo lo visible. Aparece una barra con **Descargar** (uno o varios; varios o una carpeta, en un ZIP), **Mover a…**, **Copiar a…**, **Renombrar** (un elemento) y **Eliminar** (uno o varios). Pulsa **Esc** o *Quitar selección* para deseleccionar.

![Tres archivos seleccionados con la barra de acciones](../img/uso/seleccion.webp)

**Eliminar, mover y copiar varios** se hacen en el servidor, en segundo plano: sale una ventana con el porcentaje,
la barra, lo último que ha hecho y lo que hace ahora, el tiempo y **Cancelar** (para antes del siguiente). **Seguir en
segundo plano** la cierra y deja la operación como una línea abajo a la izquierda, con su barra, que se ve en cualquier
página: sigue aunque cambies de carpeta, recargues o cierres la pestaña. Pulsa la línea para volver a abrir la
ventana. Al terminar, la ventana (o la línea, si estaba en segundo plano) dice cómo ha ido, con lo que no se pudo y el
motivo, y la carpeta se actualiza sola; **Cerrar** (o la **X** de la línea) la quita. Puedes tener hasta tres a la
vez, una encima de otra, con 10 000 elementos cada una como mucho (una carpeta cuenta como uno, tenga lo que tenga).
El resultado de una terminada se guarda una hora. Si el servidor está ocupado con las de otras personas, la tuya dice *Esperando su
turno* y empieza sola. Si el servicio se reinicia a mitad, la operación se corta: lo ya
hecho, hecho está. Lo que se estaba moviendo o eliminando en ese momento lo revisa StorageWeb al volver, a los pocos minutos, para que
sus enlaces y favoritos sigan llevando a su sitio.

## Subir archivos

- Pulsa **Subir archivos** y elige uno o varios, o **arrástralos** sobre la página.
- Para subir una **carpeta entera**, con sus subcarpetas, pulsa **Subir carpeta** o arrástrala sobre la página. Las carpetas que falten se crean (hace falta el permiso de crear carpetas); las que ya existen se aprovechan. Las carpetas vacías no se suben.
- La barra muestra el progreso total. Puedes **Cancelar** en cualquier momento.
- Los archivos grandes se envían por partes. Si se corta la conexión, la subida se reintenta sola y continúa donde iba. Si cierras la página, vuelve a soltar el **mismo archivo en la misma carpeta** y continuará desde el último punto.
- Si ya existe un archivo con el mismo nombre, no se sobrescribe: el nuevo se guarda como `nombre (1).ext`.
- El texto de la zona de subida indica si hay un tamaño máximo por archivo.

## Descargar, crear carpetas, renombrar y eliminar

- **Descargar:** pulsa el nombre del archivo, o selecciónalo y usa **Descargar**. Las descargas grandes se pueden reanudar con el navegador o con un gestor de descargas.
- **Descargar varios o una carpeta entera:** van en un solo **ZIP**, que se genera mientras se descarga (sin esperas ni límite de tamaño). En cada carpeta, el botón *Descargar* la trae como ZIP. Lo oculto no va dentro, igual que no se ve en la lista.
- **Nueva carpeta:** el botón de la barra superior abre un pequeño formulario.
- **Renombrar y Eliminar:** desde la barra de selección o el panel de detalle. Lo eliminado va a la [papelera](papelera.md) de esa carpeta (salvo que el administrador la haya apagado en ella: entonces se borra para siempre y la confirmación no habla de la papelera). Si puedes ver la papelera, la confirmación ofrece además **Eliminar para siempre**, sin pasar por ella.

Si no ves alguna de estas opciones, tu rol no tiene ese permiso o la carpeta es de solo lectura ([qué permiso pide cada acción](../referencia/permisos.md)).

## Mover y copiar

- **Con la selección:** *Mover a…* o *Copiar a…* y elige la carpeta de destino: cualquiera de las tuyas, también otra compartida.
- **Arrastrando:** suelta los elementos sobre una carpeta de la lista o del árbol de la izquierda para **moverlos**; si mantienes `Ctrl` al soltarlos, se **copian**.

Si en el destino ya hay algo con el mismo nombre, antes de empezar se pregunta qué hacer, **uno a uno** (con varios, *1 de N* y su barra). Para cada uno se ve su nombre entero y una tabla con el tamaño y la fecha de **el que copias** (o mueves) y **el que ya está allí**, con cuál es el más nuevo; *Hacer lo mismo con los que quedan* decide el resto de una vez y *Cancelar todo* no hace nada. Las opciones:

- **Reemplazar**: queda el que llega y lo que había va a la papelera. Si esa carpeta no tiene papelera, **se elimina para siempre**, y la ventana lo avisa. Necesita poder eliminar en el destino.
- **Conservar los dos**: el que llega se guarda con otro nombre (`informe (1).pdf`). Es lo predeterminado, y lo único que tiene sentido al copiar algo en su misma carpeta.
- **Omitir**: ese no se mueve ni se copia; al acabar se dice cuántos se omitieron.

Mover dentro de la misma carpeta de StorageWeb necesita el permiso de renombrar; copiar, o mover a otra carpeta de StorageWeb, el de descargar en el origen y el de subir en el destino (mover, además, el de eliminar en el origen).

## Buscar archivos

Escribe en *Filtrar o buscar…*: mientras escribes, filtra la carpeta en la que estás. Pulsa **Intro** para buscar **en todas tus carpetas** (y en la papelera) en la página [Buscar](buscar.md), que también busca por extensión, tipo, tamaño, fecha y dentro de los archivos.
