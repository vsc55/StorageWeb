# Guía de uso

Esta guía es para las personas que usan StorageWeb para subir y descargar archivos. Lo que puedes hacer depende de los permisos que haya configurado el administrador.

## Iniciar sesión

Abre la dirección que te haya dado tu organización (por ejemplo `https://files.midominio.com`). Hay dos formas de entrar:

- **Usuario y contraseña:** para cuentas locales o del sistema.
- **Iniciar sesión con Microsoft:** con tu cuenta del trabajo (Entra ID / Microsoft 365).

![Página de inicio de sesión con el botón de Microsoft y la cuenta local plegada](../img/uso/inicio-sesion.webp)

Si tu organización usa Microsoft, su botón va primero y el usuario y la contraseña quedan plegados en **Usar una cuenta local**. Arriba a la derecha puedes elegir el tema y el idioma.

Si fallas la contraseña varias veces seguidas, el acceso se bloquea unos minutos. Es una protección contra ataques; espera y vuelve a intentarlo.

## Tu cuenta: idioma, tema y perfil

Pulsa tus iniciales, abajo en la barra de la izquierda, para abrir el menú de tu cuenta:

- **Mi perfil:** a la izquierda, un menú con sus secciones, como en la administración: **Cuenta** (nombre visible, email, idioma y tema), **Seguridad** (cambio de contraseña —te pide la actual—, verificación en dos pasos y sesiones abiertas), **Tokens de API**, **Unidad de red** (la dirección lista para copiar) y **Espacio** (lo que ocupa tu carpeta). *Tokens de API* y *Unidad de red* solo aparecen si el administrador las tiene activadas. Si entras con Microsoft o con un usuario del sistema, tu nombre y tu contraseña se gestionan en ese sistema.
- **Idioma:** **EN** / **ES**. Si no eliges ninguno, se usa el de tu navegador, o el que haya configurado el administrador (por defecto, inglés).
- **Tema:** **Sistema** (sigue la configuración de tu equipo), **Claro** u **Oscuro**.
- **Salir.**

Tus preferencias se guardan en tu cuenta. En la página de inicio de sesión también puedes elegir el idioma y el tema.

### Verificación en dos pasos

Si entras con usuario y contraseña, puedes añadir un segundo paso: un código de seis dígitos que genera una aplicación del móvil (Microsoft Authenticator, Google Authenticator, FreeOTP…) o una **passkey** (Windows Hello, Touch ID, el móvil o una llave de seguridad, que confirmas con la huella, la cara o el PIN). Así, aunque alguien sepa tu contraseña, no puede entrar. Puedes tener las dos cosas y varias passkeys (la del portátil, la del móvil…).

**Con una passkey:** en *Mi perfil → Seguridad*, escribe un nombre para reconocerla y pulsa **Añadir una passkey**; el navegador te pide la huella, la cara o el PIN. Si es lo primero que activas, guarda los códigos de recuperación que aparecen. Al entrar, después de la contraseña pulsa **Usar una passkey**. (Si el botón no aparece, el servidor aún no tiene su dirección con HTTPS: avisa al administrador.)

**Con una aplicación:**

1. En *Mi perfil → Seguridad*, junto a *Verificación en dos pasos*, pulsa **Usar una aplicación de autenticación**.
2. Escanea el código QR con la aplicación (o escribe la clave que aparece debajo).
3. Escribe el código que muestra la aplicación y pulsa **Activar**.
4. **Guarda los códigos de recuperación** que aparecen: se enseñan una sola vez. Cada uno te deja entrar una vez si no tienes el móvil (o la passkey) a mano.

![Activar la verificación en dos pasos: el QR, la clave y el código](../img/uso/mfa-alta.webp)

![Al entrar, el código después de la contraseña](../img/uso/mfa-codigo.webp)

Desde entonces, al entrar se te pide el código después de la contraseña. Si tu organización la exige, se te pedirá configurarla la primera vez que entres. Para cambiar algo en el perfil (añadir o quitar la app o una passkey, renombrarla, generar códigos de recuperación nuevos —anulan los anteriores— o desactivarla) primero confirmas que eres tú con un código o una passkey; durante 5 minutos ya no se vuelve a pedir. Si pierdes el móvil, las passkeys y los códigos, pide a un administrador que te la quite. Con la verificación activada, la [unidad de red](unidad-de-red.md) solo admite tokens de API, no tu contraseña.

Si entras con Microsoft, la verificación en dos pasos la gestiona tu organización en Microsoft.

![Mi perfil → Seguridad: contraseña, verificación en dos pasos y sesiones abiertas](../img/uso/perfil.webp)

## La pantalla

![El explorador: barra lateral, ubicaciones, lista de archivos y detalle del archivo seleccionado](../img/uso/explorador.webp)

- **Barra de la izquierda:** *Archivos* y, si eres administrador, el *Resumen* y las zonas *Personas*, *Acceso*, *Seguridad* y *Sistema* (Ctrl+K busca en todas). Abajo, tus iniciales abren el menú de tu cuenta.
- **Ubicaciones:** *Mi carpeta*, solo tuya, y las carpetas compartidas que te haya asignado el administrador. Las marcadas *(lectura)* solo permiten descargar. Bajo la ubicación abierta se ven la ruta actual y sus subcarpetas.
- **Lista:** pulsa el nombre de una carpeta para entrar en ella, o el de un archivo para descargarlo. Pulsa los títulos *Nombre*, *Tamaño* o *Modificado* para ordenar; la segunda pulsación invierte el orden. El cuadro *Filtrar o buscar…* oculta lo que no coincide mientras escribes; con **Intro** busca en todas tus carpetas (ver *Buscar archivos*).
- **Las demás tablas** (en *Mi perfil*, *Recientes*, la búsqueda y toda la administración) también se ordenan al pulsar el título de una columna (otra vez, al revés); con varias columnas, el botón **Columnas** de encima deja ocultar las que no quieras ver, y se recuerda en ese navegador. Las de *Usuarios* y *Auditoría* van por páginas y se ordenan enteras, no solo la página que se ve.
- **Carpetas con muchos elementos:** de una vez se muestran 200 (el administrador puede cambiarlo, de 50 a 5000). Según cómo lo haya configurado, el resto **se carga al bajar** (lo normal), se ve **por páginas** (*Anterior* / *Siguiente*) o **solo con el filtro**. Debajo de la lista pone cuántos se ven de cuántos. En estas carpetas el filtro busca entre **todos** sus elementos, no solo los que ya se ven, sin distinguir mayúsculas ni tildes.
- **Detalle (derecha):** sin nada seleccionado, muestra la carpeta, su **cuota** si tiene (cuánto lleva usado y qué porcentaje; a partir del 90 % (el administrador puede cambiarlo) y al superarla aparece además un aviso encima de la lista; lo que no quepa en la cuota no se puede subir, copiar ni mover a esa carpeta, salvo que el administrador haya dejado las cuotas solo como aviso) y el **espacio libre** de su almacenamiento, con una barra del espacio usado (naranja a partir del 80 %, roja del 95 %). En S3 y Azure no hay un tamaño fijo y lo dice; en otros almacenamientos remotos no se muestra. Al pulsar una fila (fuera del nombre) se selecciona y se muestran su tipo, tamaño, fecha y acciones. En pantallas estrechas el detalle aparece debajo de la lista, y en el móvil los paneles se apilan.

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
tiene activadas).

Se ven enteros los archivos de texto de hasta 2 MB (el administrador puede cambiarlo; las imágenes, los PDF, el vídeo y el audio no tienen límite). Un texto más grande, como un log, se ve **por partes**: de entrada la última, con los botones *Principio*, *Anterior*, *Siguiente* y *Final* para moverse; solo se lee esa parte, también en almacenamiento remoto. Un Markdown más grande, o un archivo que no es texto, se descarga. Si no está en UTF-8, se muestra como Windows-1252 (lo habitual en archivos antiguos de Windows) y lo avisa. Las imágenes de otras webs no se cargan dentro de un documento, para que nadie sepa quién lo está leyendo; queda un enlace para abrirlas. Los diagramas `mermaid` se dibujan (sin JavaScript se ve su código). Ver un archivo cuenta en la auditoría como una descarga (detalle `view`), una vez aunque saltes de un punto a otro de un vídeo.

El administrador decide en *Sistema → Vista previa* si hay visor, qué tipos multimedia se ven (imágenes, PDF, vídeo y audio, cada uno aparte), si se dibujan los diagramas, el tamaño máximo, la lista de extensiones que se abren y las que no se abren nunca. De serie no se abren los archivos de texto que suelen guardar secretos o claves (`.env`, `.pem`, `.key`, `.ppk`, `.asc`): se descargan. *Restablecer* devuelve una lista a la de serie y, antes, dice qué extensiones se añaden y cuáles se quitan. Ver `preview.*` en la [referencia de configuración](../referencia/configuracion.md).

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
- **Recientes** (en la barra de la izquierda, debajo de *Archivos*): lo último que has abierto, descargado, subido o editado desde la web, con su carpeta. Lo que hacen la unidad de red o la sincronización de VS Code no cuenta.
  - **Buscar:** escribe parte del nombre o de la carpeta y pulsa *Buscar* (o Intro); no importan los acentos ni las mayúsculas.
  - **Por páginas:** arriba y abajo de la lista, *Primera*, *Anterior*, *Siguiente* y *Última*, y **Por página** para elegir cuántos ver (se recuerda). Las opciones y cuántos de serie los decide el administrador en *Sistema → General y marca → Tablas y listas*.
  - **Ir:** abre la carpeta donde está el archivo, con él ya elegido y a la vista (aunque la carpeta sea muy grande).
  - **X** quita ese archivo de la lista y **Limpiar Recientes** la deja en blanco. Es solo la lista: el archivo no se toca, y si lo vuelves a abrir, vuelve a salir.
  - Si renombras o mueves algo desde StorageWeb, *Recientes* lo sigue; si lo eliminas para siempre, desaparece de la lista.

![Recientes: tus favoritos y lo último que has abierto, descargado o subido](../img/uso/recientes.webp)

## Seleccionar varios

Marca las casillas de la izquierda, o la de la cabecera para seleccionar todo lo visible. Aparece una barra con **Descargar** (uno o varios; varios o una carpeta, en un ZIP), **Mover a…**, **Copiar a…**, **Renombrar** (un elemento) y **Eliminar** (uno o varios). Pulsa **Esc** o *Quitar selección* para deseleccionar.

![Tres archivos seleccionados con la barra de acciones](../img/uso/seleccion.webp)

**Eliminar, mover y copiar varios** se hacen en el servidor, en segundo plano: sale una ventana con el porcentaje,
la barra, lo último que ha hecho y lo que hace ahora, el tiempo y **Cancelar** (para antes del siguiente). **Seguir en
segundo plano** la cierra y deja la operación como una línea abajo a la izquierda, con su barra, que se ve en cualquier
página: sigue aunque cambies de carpeta, recargues o cierres la pestaña. Pulsa la línea para volver a abrir la
ventana. Al terminar, la ventana (o la línea, si estaba en segundo plano) dice cómo ha ido, con lo que no se pudo y el
motivo, y la carpeta se actualiza sola; **Cerrar** (o la **X** de la línea) la quita. Puedes tener hasta tres a la
vez, una encima de otra. Si el servicio se reinicia a mitad, la operación se corta (lo ya hecho, hecho está).

## Subir archivos

- Pulsa **Subir archivos** y elige uno o varios, o **arrástralos** sobre la página.
- Para subir una **carpeta entera**, con sus subcarpetas, pulsa **Subir carpeta** o arrástrala sobre la página. Las carpetas que falten se crean (hace falta el permiso de crear carpetas); las que ya existen se aprovechan. Las carpetas vacías no se suben.
- La barra muestra el progreso total. Puedes **Cancelar** en cualquier momento.
- Los archivos grandes se envían por partes. Si se corta la conexión, la subida se reintenta sola y continúa donde iba. Si cierras la página, vuelve a soltar el **mismo archivo en la misma carpeta** y continuará desde el último punto.
- Si ya existe un archivo con el mismo nombre, no se sobrescribe: el nuevo se guarda como `nombre (1).ext`.
- El texto de la zona de subida indica si hay un tamaño máximo por archivo.

## Descargar, crear carpetas, renombrar y eliminar

- **Descargar:** pulsa el nombre del archivo, o selecciónalo y usa **Descargar**. Las descargas grandes se pueden reanudar con el navegador o con un gestor de descargas.
- **Descargar varios o una carpeta entera:** van en un solo **ZIP**, que se genera mientras se descarga (sin esperas ni límite de tamaño). En cada carpeta, el botón de descargar la baja como ZIP. Lo oculto no va dentro, igual que no se ve en la lista.
- **Nueva carpeta:** el botón de la barra superior abre un pequeño formulario.
- **Renombrar y Eliminar:** desde la barra de selección o el panel de detalle. Lo eliminado va a la [papelera](#papelera) de esa carpeta (salvo que el administrador la haya desactivado en ella: entonces se borra para siempre y la confirmación no habla de la papelera). Si puedes ver la papelera, la confirmación ofrece además **Eliminar para siempre**, sin pasar por ella.

Si no ves alguna de estas opciones, tu rol no tiene ese permiso o la carpeta es de solo lectura.

## Papelera

Lo que se elimina, desde la web, la [unidad de red](unidad-de-red.md) o la [extensión de VS Code](vscode.md), no se pierde: va a la **papelera** de su carpeta de StorageWeb (tu carpeta personal o cada carpeta compartida), con todo lo que tenía dentro y su estructura de carpetas, y desde ahí se **restaura**. Una carpeta vacía también va.

- **Dónde se ve:** *Papelera*, en la barra de la izquierda debajo de *Archivos*, si tu rol tiene el permiso *Ver la papelera* (los administradores siempre, y ven todas). Sin él, la papelera funciona igual, pero solo un administrador puede restaurar.
- **Qué ves:** lo borrado en tu carpeta personal y, en las compartidas, **lo que borraste tú**. Cada borrado es una fila: si borras `informe.txt`, creas otro y lo borras también, salen los dos, cada uno con su fecha.
- **Arriba**, junto al título, cuántos elementos hay, cuánto ocupan y a los cuántos días se eliminan; debajo, una sola
  barra: el buscador (y el filtro de carpetas, si hay varias) a la izquierda y, a la derecha, la vista (**Lista** o
  **Explorador**, se recuerda la última), **Columnas** y **Vaciar**.
- **Dos formas de verla.** En las dos, primero las carpetas y luego los
  archivos, por nombre, con una columna **Tipo** (Carpeta o la extensión); pulsa una cabecera para ordenar por ella
  (las carpetas siguen arriba, como en el explorador):
  - **Lista:** la flecha de una carpeta la despliega en la misma tabla (y sus subcarpetas); el buscador filtra por
    nombre y las casillas permiten elegir varios (también de dentro de una carpeta) para **restaurarlos** o
    **eliminarlos para siempre** de una vez, con la barra de progreso.
  - **Explorador:** ocupa el alto de la ventana (*Columnas* añade las de la Lista: dónde estaba, quién lo borró y
    cuándo se elimina): a la izquierda tus carpetas de StorageWeb (con lo que ocupa su
    papelera frente a su límite), en el centro lo borrado, con su propio desplazamiento (doble clic en una carpeta para
    entrar), y a la derecha los datos de lo elegido, con **Restaurar**, **Restaurar en otra carpeta…** (eliges el
    destino; si allí ya hay algo con ese nombre, se restaura con otro) y **Eliminar para siempre**.
- **Dentro de una carpeta borrada:** pulsa su nombre para ver lo que tenía y navegar por sus carpetas. Ahí puedes
  **restaurar un solo archivo o una subcarpeta** (vuelve a donde estaba dentro de la carpeta, que se crea si hace falta)
  o eliminarlo para siempre; lo demás sigue en la papelera. *Restaurar la carpeta entera* la devuelve completa.
- **Restaurar** lo devuelve a su sitio (si su carpeta ya no existe, se vuelve a crear). Si ahí ya hay algo con ese nombre, se pregunta: **Conservar los dos** (el restaurado se llama `informe (restaurado).txt`) o **Reemplazar** (el que hay ahora va a la papelera, así que tampoco se pierde). Si no cabe en la cuota, no se restaura hasta que haya sitio.
- **Muchos elementos:** la tabla trae un trozo y, al bajar, el siguiente (*Mostrar más*); buscar y ordenar miran toda
  la papelera, no solo lo que se ve. Una carpeta muy grande puede salir con su tamaño como «≥ …» un rato: se termina de
  medir en segundo plano.
- **Descargar sin restaurar:** el botón de descarga de cada fila (y *Descargar sin restaurar* en el detalle del
  Explorador) baja un archivo tal cual o una carpeta en ZIP, sin sacarlo de la papelera. Hace falta poder descargar en
  esa carpeta.
- **Eliminar para siempre** y **Vaciar** (todo lo que ves, o lo de una carpeta con el filtro) no se pueden deshacer.
- **Favoritos y enlaces:** las estrellas de lo borrado se apartan y vuelven al restaurar; los enlaces para compartir quedan quitados y no reviven.
- **Recientes** enseña lo borrado en gris, *En la papelera*, con el botón **Restaurar**; lo eliminado para siempre ya no sale.
- Lo que lleva mucho tiempo en la papelera, o lo más antiguo si ocupa demasiado, se elimina solo; la página dice cuándo.

![La papelera en vista Lista: una carpeta borrada desplegada, con descargar, restaurar y eliminar en cada fila](../img/uso/papelera.webp)

![La papelera en vista Explorador: las carpetas a la izquierda, lo borrado en el centro y los datos de lo elegido a la derecha](../img/uso/papelera-explorador.webp)


## Compartir con un enlace

Si tienes el permiso *Compartir con enlaces* (lo da el administrador; los administradores lo tienen siempre),
elige un archivo o una carpeta y pulsa **Compartir enlace** (en la barra de selección o en el panel de detalle):

- **Qué pueden hacer:** *Ver y descargar* o, en una carpeta, *Solo subir (buzón)*: quien lo abra te envía archivos
  sin ver lo que hay en ella (nunca se sobrescribe nada: si ya hay uno con ese nombre, se guarda como
  `nombre (1).ext`).
- **Cuándo caduca**, una **contraseña** opcional (dásela por otro medio), cuántas **descargas** como mucho y un
  **mensaje** para quien lo abra.

Al crearlo sale la dirección para copiarla. Quien la abra no necesita cuenta: ve el archivo, o el contenido de la
carpeta (puede entrar en sus subcarpetas y descargarlo todo en un ZIP), y quién lo comparte. En **Mi perfil →
Enlaces** están todos los tuyos: vuelve a copiar uno o **deja de compartir** (deja de funcionar al momento). Si
renombras o mueves lo compartido desde StorageWeb, el enlace lo sigue; si lo borras, se borra con él.

![Compartir enlace: qué pueden hacer, cuándo caduca, contraseña y descargas](../img/uso/compartir.webp)

![Lo que ve quien abre el enlace de una carpeta: quién la comparte, su mensaje, el contenido y Descargar todo](../img/uso/enlace.webp)

## Mover y copiar

- **Con la selección:** *Mover a…* o *Copiar a…* y elige la carpeta de destino: cualquiera de las tuyas, también otra compartida.
- **Arrastrando:** suelta los elementos sobre una carpeta de la lista o del árbol de la izquierda para **moverlos**; si mantienes `Ctrl` al soltarlos, se **copian**.

Nunca se sobrescribe nada: si en el destino ya hay algo con el mismo nombre, ese elemento no se mueve y se avisa. Mover dentro de la misma carpeta de StorageWeb necesita el permiso de renombrar; copiar, o mover a otra carpeta de StorageWeb, el de descargar en el origen y el de subir en el destino (mover, además, el de eliminar en el origen).

## Buscar archivos

Escribe en *Filtrar o buscar…*: mientras escribes, filtra la carpeta en la que estás. Pulsa **Intro** para buscar por nombre **en todas tus carpetas**. Da igual mayúsculas, minúsculas y tildes («ano» encuentra «Año 2026»), y con varias palabras busca los nombres que las contienen todas. Los resultados enlazan al archivo y a la carpeta donde está.

![Resultados de buscar «presupuesto» en todas las carpetas](../img/uso/buscar.webp)

Para no tardar demasiado, la búsqueda se para a los 200 resultados, a los 8 segundos o si recorre demasiadas carpetas (el administrador puede cambiar los tres límites) (sobre todo en almacenamiento remoto: S3, SMB…); entonces lo avisa y conviene afinar las palabras. Con un token de API, `GET /search?q=…` devuelve los resultados en JSON.

En *Mi perfil → Espacio* ves lo mismo para tu carpeta personal.

## Sesiones y tokens de API

En *Mi perfil → Seguridad* ves los dispositivos en los que tienes la sesión abierta y puedes cerrar los demás. Si cambias la contraseña, las otras sesiones se cierran solas.

Si necesitas usar tus archivos desde un script, crea un **token de API** en *Mi perfil → Tokens de API*: elige si solo puede leer o también escribir, y cuándo caduca. Se muestra una sola vez; guárdalo como una contraseña. Ejemplos de uso en la [guía de seguridad](../administracion/seguridad.md#sesiones-y-tokens-de-api).

![Mi perfil → Tokens de API: la lista, cada uno con Rotar y Revocar, y el formulario para crear otro](../img/uso/perfil-tokens.webp)

Cada token tiene dos acciones: **Rotar** te da un secreto nuevo con el mismo nombre, alcance y caducidad (contada desde hoy) y anula el anterior en el acto; úsalo si crees que alguien lo ha visto, o para renovarlo antes de que caduque. Lo que lo use (un script, la unidad de red, la extensión de VS Code) necesitará el nuevo. **Revocar** lo anula sin crear otro.

Con un token también puedes conectar tus carpetas como **unidad de red** en Windows, macOS o Linux: ver [Unidad de red](unidad-de-red.md). Y con la [extensión de VS Code](vscode.md) puedes trabajar con tus archivos desde el editor y sincronizar una carpeta del equipo; al **iniciar sesión en el navegador** desde ella, StorageWeb te pregunta si la permites y crea un token llamado «Visual Studio Code (*nombre del equipo*)», que puedes revocar aquí como cualquier otro.

## Cerrar sesión

Pulsa tus iniciales, abajo en la barra de la izquierda, y **Salir**. Si entraste con Microsoft y tu organización lo ha configurado, también se cierra tu sesión de Microsoft.

## Preguntas frecuentes

¿Quién ve mis archivos?
:   En *Mi carpeta*, solo tú desde la web. Los administradores del servidor tienen acceso al disco.

¿Hay papelera?
:   No. Lo eliminado se borra del servidor; pregunta al administrador por las copias de seguridad de los archivos.

¿Por qué no puedo subir a una carpeta compartida?
:   Es de solo lectura o tu rol no tiene permiso de subida.
