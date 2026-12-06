# Tu Inicio

Al entrar en StorageWeb llegas a **Inicio**, la primera entrada de la barra lateral. Reúne en piezas lo que StorageWeb ya sabe de ti: tu carpeta y su espacio, las carpetas compartidas a las que entras, tus enlaces, lo que han cambiado otras personas en lo que compartes, tus favoritos y, si programas, la extensión de VS Code y tus tokens. Arriba tienes un buscador que busca en todas tus carpetas a la vez.

![El Inicio: protege tu cuenta, VS Code y la API, tu carpeta, las compartidas, tus enlaces, las novedades y los favoritos](../img/uso/inicio.webp)

## Las piezas

| Pieza | Qué enseña | Cuándo está |
|---|---|---|
| **Protege tu cuenta** | Lo que falta para tener la cuenta bien protegida: la [verificación en dos pasos](cuenta.md#verificacion-en-dos-pasos), los códigos de recuperación o tokens que nadie usa desde hace meses, con un botón para arreglarlo | Solo se ve si falta algo |
| **Para desarrolladores** | La [extensión de VS Code](vscode.md) para descargar, el botón *Abrir en VS Code* que la conecta a este servidor y un formulario para crear un [token](api.md) para tus scripts | Si el servidor permite tokens de API |
| **Mi carpeta** | Lo que ocupa tu carpeta personal de su cuota (o el espacio libre del disco) y lo que tienes en la papelera | Siempre |
| **Carpetas compartidas** | Las compartidas a las que entras y si puedes escribir en ellas | Si entras en alguna |
| **Mis enlaces** | Cuántos [enlaces](compartir.md) funcionan, sus descargas de esta semana, los que caducan en tres días y lo que te han dejado en tus buzones | Si puedes compartir con enlaces |
| **Novedades** | Lo que otras personas han subido, cambiado, movido o eliminado en las carpetas compartidas en la última semana, y las descargas de tus enlaces | Si entras en alguna compartida |
| **Recientes** | Lo último que has abierto, descargado o subido (como *Recientes* de la barra lateral) | Siempre |
| **Favoritos** | Las carpetas y archivos que marcaste con la estrella | Siempre |
| **Mi actividad** | Cuántas cosas has hecho en la última semana, un gráfico por día y lo último, con *Ver todo* para [Mi actividad](cuenta.md#mi-actividad) | Si el administrador no la ha quitado; no sale de serie, se añade al personalizar |
| **Papelera** | Cuánto tienes en la [papelera](papelera.md) y cuándo se vacía sola | Si puedes ver la papelera |
| **Dónde has entrado** | Tus sesiones abiertas y los últimos tokens usados (para cerrarlas, *Sesiones*) | Siempre |
| **Tus archivos, también fuera del navegador** | Accesos a la [unidad de red](unidad-de-red.md), VS Code y los programas | Si el servidor tiene unidad de red o tokens |
| **Mis búsquedas** | Tus búsquedas fijadas y las últimas, cada una con lo que encontró; pulsar una la repite. Dos modos: *Todas* o *Solo las fijadas* | Siempre; no sale de serie |
| **Ordenar tu espacio** | Lo que más ocupa en tu carpeta, lo repetido (con enlace a [Duplicados](buscar.md#duplicados)), lo que nadie ha cambiado en un año y tu papelera | Si el servidor busca con índice; no sale de serie |
| **Subidas a medias** | Las subidas grandes que se cortaron (se fue la conexión, cerraste el navegador), con cuánto llevan, *Continuar* y *Descartar* | Siempre; no sale de serie |
| **Compartido contigo** | Las carpetas compartidas a las que te han dado acceso en los últimos 14 días: por qué vía entras y quién la cambió por última vez | Si entras en alguna compartida; no sale de serie |
| **En revisión** | Los archivos en cuarentena por [Integridad](../administracion/seguridad/integridad.md) (cambiaron fuera de StorageWeb): cuántos, los últimos con su carpeta y por qué, y si hay un aviso de posible cifrado masivo. Mientras haya alguno, la pieza se tiñe (ámbar, o rojo si es grave). | Solo para administradores, con el índice de búsqueda; no sale de serie |

De serie salen *Protege tu cuenta*, *Para desarrolladores*, *Mi carpeta*, *Carpetas compartidas*, *Mis enlaces*, *Novedades* (o *Recientes*, si no entras en ninguna compartida) y *Favoritos*.

Las piezas que piden atención **cambian de color** mientras dura: *Mi carpeta* en ámbar desde el aviso de la cuota (en rojo si la pasas: ya no se puede subir nada), *Mi actividad* en ámbar si hay entradas fallidas con tu nombre, *En revisión* en ámbar o rojo mientras haya algo en cuarentena y *Subidas a medias* en azul mientras quede alguna. Sin nada que avisar, todas tienen su color de siempre.

Aunque no tengas sus piezas, algunas cosas salen igual cuando hay algo que decir (y dejan de salir si pones la pieza):

- **Buscar otra vez**: bajo la caja de buscar, tus búsquedas fijadas y las últimas como fichas. Al pulsar en la caja sale además un desplegable con ellas (como en [Buscar](buscar.md#historial)): ↑ ↓ eligen, Intro busca, Supr la quita del historial.
- **Subidas a medias**: una franja con las que se cortaron. *Continuar* abre su carpeta y te pide **el mismo archivo** otra vez (el navegador no puede volver a leerlo sin que lo elijas): sigue donde se quedó, también desde otro equipo. Se borran solas tras unas horas sin avanzar.
- **Lo que más ocupa**: dentro de *Mi carpeta*, cuando pasas del 70 % de tu cuota (con el índice de búsqueda), lo más grande y lo repetido.
- **En revisión** (administradores): un aviso arriba mientras haya archivos en cuarentena, con los últimos y el botón *Revisar*; en rojo si hay un posible cifrado masivo o un archivo que ya no coincide con su huella.
- **Nueva**: en *Carpetas compartidas*, las que te acaban de dar salen arriba con esa marca hasta que las abres (o pasan 14 días).

!!! note "Las novedades solo son de las carpetas compartidas"
    Lo de tu carpeta personal no aparece en las novedades de nadie: solo lo que pasa en las compartidas en las que entras.

![La pieza Mi actividad: la semana en un gráfico y lo último que has hecho](../img/uso/inicio-actividad.webp)

## Personalizarlo

Pulsa **Personalizar** (arriba a la derecha):

![Personalizar: la bandeja con las piezas que se pueden añadir y, en cada pieza, mover y quitar](../img/uso/inicio-personalizar.webp)

- **Quitar** una pieza: su botón *Quitar*.
- **Añadir** una: la bandeja de arriba lista las que no tienes; pulsa la que quieras y se pone al final.
- **Cambiar el orden**: las flechas ← → de cada pieza, o arrástrala a su sitio.
- **Su ancho**: *Estrecha*, *Mediana* o *Ancha* (una, dos o tres columnas). Las que tienen tres columnas por dentro (*Protege tu cuenta*, *Para desarrolladores*, *Tus archivos, también fuera del navegador*) no cambian.
- **Qué enseña**, en las que tienen varios modos: *Mi actividad* (*Completa*, *Solo la gráfica* o *Solo la lista*) y *Mis búsquedas* (*Todas* o *Solo las fijadas*). Puedes tener una de cada modo: la bandeja la ofrece otra vez mientras quede alguno sin poner.
- **Restablecer** vuelve a las de serie.

Pulsa **Hecho** para guardarlo (si te vas de la página sin pulsarlo, también se guarda). Se guarda en tu cuenta, así que lo ves igual desde cualquier equipo; nadie más lo ve.

## VS Code y tus scripts, desde el Inicio

La pieza *Para desarrolladores* tiene los tres pasos:

1. **Descargar la extensión** (`storageweb-sync-<versión>.vsix`) e instalarla en VS Code (*Extensiones → ⋯ → Instalar desde VSIX…*, o la orden `code --install-extension …` que puedes copiar).
2. **Abrir en VS Code**: abre VS Code con este servidor ya escrito; la extensión te pide entrar en el navegador y queda conectada, sin copiar ningún token. Necesita la extensión 0.7.3 o posterior. Cuando ya está conectada, la pieza dice en qué equipos.
3. **Un token para tus scripts**: nombre, alcance y caducidad, y *Crear token*. El token se enseña **una sola vez**, con un `curl` de ejemplo para probarlo; luego lo ves (sin su valor) y lo revocas en *Mi perfil → Tokens de API*.
