# La papelera

Lo que se elimina, desde la web, la [unidad de red](unidad-de-red.md) o la [extensión de VS Code](vscode.md), no se pierde: va a la **papelera** de su carpeta de StorageWeb (tu carpeta personal o cada carpeta compartida), con todo lo que tenía dentro y su estructura de carpetas, y desde ahí se **restaura**. Una carpeta vacía también va.

- **Dónde se ve:** *Papelera*, en la barra de la izquierda debajo de *Archivos*, si tu rol tiene el permiso *Ver la papelera* (los administradores siempre, y ven todas). Sin él, la papelera funciona igual, pero solo un administrador puede restaurar.
- **Qué ves:** lo borrado en tu carpeta personal y, en las compartidas, **lo que borraste tú**. Cada borrado es una fila: si borras `informe.txt`, creas otro y lo borras también, salen los dos, cada uno con su fecha.
- **Arriba**, como en [*Recientes*](archivos.md#favoritos-y-recientes): bajo el título, cuántos elementos hay, cuánto ocupan y a
  los cuántos días se eliminan, y a la derecha la vista (**Lista** o **Explorador**, se recuerda la última). Debajo, en
  las dos vistas, el filtro por **la fecha en que se borró** (*Hoy*, *Últimos 7 días*, *Últimos 30 días* o *Entre
  fechas…*, con las dos incluidas) y el buscador, y a la derecha **Vaciar papelera**; en la Lista, justo encima de la
  tabla, las carpetas (si hay varias) y, a la derecha, **Recargar** y **Columnas** (en el Explorador, *Recargar* va
  junto a la ruta).
- **Dos formas de verla.** En las dos, primero las carpetas y luego los
  archivos, por nombre, con una columna **Tipo** (Carpeta o la extensión); pulsa una cabecera para ordenar por ella
  (las carpetas siguen arriba, como en el explorador):
  - **Lista:** la flecha de una carpeta la despliega en la misma tabla (y sus subcarpetas); el buscador filtra por
    nombre y las casillas permiten elegir varios (también de dentro de una carpeta) para **restaurarlos** o
    **eliminarlos para siempre** de una vez, con la barra de progreso.
  - **Explorador:** ocupa el alto de la ventana: a la izquierda tus carpetas de StorageWeb (con lo que ocupa su
    papelera frente a su límite), en el centro lo borrado, con su propio desplazamiento (doble clic en una carpeta para
    entrar), y a la derecha los datos de lo elegido, con **Restaurar**, **Restaurar en otra carpeta…** (eliges el
    destino; si allí ya hay algo con ese nombre, se restaura con otro) y **Eliminar para siempre**.
- **Dentro de una carpeta borrada:** pulsa su nombre para ver lo que tenía y navegar por sus carpetas. Ahí puedes
  **restaurar un solo archivo o una subcarpeta** (vuelve a donde estaba dentro de la carpeta, que se crea si hace falta)
  o eliminarlo para siempre; lo demás sigue en la papelera. *Restaurar la carpeta entera* la devuelve completa.
- **Restaurar** lo devuelve a su sitio (si su carpeta ya no existe, se vuelve a crear). Si ahí ya hay algo con ese nombre, se pregunta: **Conservar los dos** (el restaurado se llama `informe (restaurado).txt`) o **Reemplazar** (el que hay ahora va a la papelera, así que tampoco se pierde; si un administrador la ha apagado en esa carpeta, se elimina para siempre y la pregunta lo dice). Si al reemplazar algo falla (no cabe, no hay permiso, se corta la conexión…), el que había se queda en su sitio y el borrado sigue en la papelera. Tampoco se reemplaza algo que esté [en cuarentena](../administracion/seguridad/integridad.md). Si no cabe en la cuota, no se restaura hasta que haya sitio. Restaurar es escribir en esa carpeta: hace falta poder **subir** en ella (y **crear carpetas** si hay que volver a crear la suya), y *Reemplazar* solo aparece si puedes **eliminar** ahí. Si la carpeta ya no está donde estaba cuando se borró (un administrador cambió la ruta de la compartida, por ejemplo), solo se puede *Restaurar en otra carpeta…*.
- **Muchos elementos:** la tabla trae un trozo y, al bajar, el siguiente (*Mostrar más*); buscar y ordenar miran toda
  la papelera, no solo lo que se ve. Una carpeta muy grande puede salir con su tamaño como «≥ …» un rato: se termina de
  medir en segundo plano.
- **Descargar sin restaurar:** el botón de descarga de cada fila (y *Descargar sin restaurar* en el detalle del
  Explorador) descarga un archivo tal cual o una carpeta en ZIP, sin sacarlo de la papelera. Hace falta poder descargar en
  esa carpeta.
- **Eliminar para siempre** y **Vaciar** (todo lo que ves, o lo de una carpeta con el filtro) no se pueden deshacer.
- **Favoritos y enlaces:** las estrellas de lo borrado se apartan y vuelven al restaurar; los enlaces para compartir quedan revocados y no reviven.
- **Recientes** enseña lo borrado en gris, *En la papelera*, con el botón **Restaurar**; lo eliminado para siempre ya no sale.
- Lo que lleva mucho tiempo en la papelera, o lo más antiguo si ocupa demasiado, se elimina solo; la página dice cuándo.

![La papelera en vista Lista: una carpeta borrada desplegada, con descargar, restaurar y eliminar en cada fila](../img/uso/papelera.webp)

![La papelera en vista Explorador: las carpetas a la izquierda, lo borrado en el centro y los datos de lo elegido a la derecha](../img/uso/papelera-explorador.webp)

Cuánto tiempo se guarda lo eliminado, cuánto puede ocupar y en qué carpetas hay papelera lo decide el administrador: ver [Papelera](../administracion/sistema/papelera.md).
