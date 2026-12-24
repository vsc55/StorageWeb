# Apariencia

*Sistema → Apariencia* es cómo se ve la web y lo que cada persona tiene de serie hasta que lo cambia para sí: el tema, la marca, las tablas y listas, el explorador, las carpetas y la página de los enlaces para compartir.

## Tema y marca

Cuatro zonas:

- **Tema** (`default_theme`), con una tarjeta por opción: *Sistema*, de serie, sigue el modo claro u oscuro del dispositivo de cada persona; *Claro* u *Oscuro*. Vale para quien no ha elegido uno en su menú o su perfil y para la página de inicio de sesión.
- **Color principal** (`branding.primary_color`): botones, enlaces y resaltados, en los dos temas. Se elige entre las muestras (la primera es el azul de serie) u *Otro…*, con el selector de color.
- **Logo** (`branding.logo`): sustituye al cubo de serie en la barra lateral, la página de inicio de sesión y la pestaña del navegador. Se sube al soltarlo en su zona o al elegirlo, sin pulsar *Guardar*.
- **Página de inicio de sesión** (`branding.login_art`): una de las cinco ilustraciones de serie, que toman el color principal, *Aleatoria* para una distinta en cada carga, o una foto propia (`branding.login_image`), que se sube igual que el logo.

![Sistema → Apariencia: tema, color principal, logo e imagen del inicio de sesión](../../img/admin/marca.webp)

## Tablas y listas

Las opciones de **Por página** de las listas que van por páginas (auditoría, *Recientes*: `tables.page_sizes`, de 1 a 12 números) y la que tiene cada persona hasta que elige otra (`tables.per_page`, una de ellas).

## El explorador de serie

En la pestaña **Explorador** se decide cómo ve el explorador quien no lo ha cambiado:

- **Columnas y su orden** (`tables.browse_columns`, de serie *Nombre*, *Tipo*, *Tamaño* y *Modificado*): dos listas lado a lado, las columnas que se ven (en su orden) y las *Sin usar*, cada una con su recuento. Se arrastran por su asa para ordenarlas o para pasarlas de una lista a otra; con el teclado, Alt+↑/↓ sobre el asa y los botones −/+. *Nombre* también se mueve, pero siempre se ve. Debajo, **Así se ve**: la cabecera del explorador a escala con lo elegido y el panel de detalles, que cambia según se edita.
- **Ancho (píxeles)** (`tables.browse_widths`): vacío = el de StorageWeb (el número en gris); lo que le sobre a la tabla queda en un hueco al final.
- **Panel de detalles abierto** (`tables.browse_details`, encendido de serie): el panel de la derecha con lo seleccionado.

Cada persona puede cambiarlo para sí desde el propio explorador ([Columnas](../../uso/archivos.md)); *Volver a las columnas de serie* y *Restablecer los anchos* la devuelven a lo de aquí. Un ancho que nunca tocó sigue a lo que se ponga aquí, también después.

La pestaña es un maestro y detalle: a la izquierda, **Lo de serie** y las **personas con sus propios ajustes** (con lo que cambiaron: columnas, cuántos anchos, el panel); a la derecha, lo elegido. Al elegir a una persona se ve su explorador con un punto ámbar en lo que se aparta de lo de serie, y se puede:

- **Cambiarlo** y guardar con la barra de la página, como cualquier ajuste: lo verá la próxima vez que abra una carpeta. Si eliges a otra persona sin guardar, se pregunta antes de descartarlo. Si queda igual que lo de serie, deja de tener ajustes propios y vuelve a seguir lo de aquí. Cada fila (y el panel) tiene su ↺, que la devuelve a lo de serie: ancho vacío y, si es una columna, si se ve y en qué sitio. En la tabla de lo de serie, el ↺ de una fila vuelve a lo de StorageWeb.
- **Volver a lo de serie**, como si hubiera pulsado *Volver a las columnas de serie*.

*Todas*, junto a la lista, devuelve a lo de serie a todas las personas de una vez (pide confirmación).

Nadie pisa lo de otro:

- Si guardas mientras la persona tiene el explorador abierto, su pantalla se pone al día sola en unos segundos (lo mismo al cambiar lo de serie). Si en ese momento toca sus columnas con la página de antes, no se guarda: se le avisa y ve lo de ahora.
- Si la persona cambia su explorador mientras lo tienes cargado, la pestaña se pone al día sola (o avisa, si estás a medias de algo) y *Recargar* trae lo que tiene ahora. Si aun así guardas cambios hechos sobre lo de antes, no se guardan: se avisa y queda lo suyo. Cada cambio queda en la auditoría (`browse_layout_changed`, `browse_layout_reset`).

![Sistema → Apariencia → Explorador: lo de serie, con las columnas que se ven y las sin usar, y las personas con sus propios ajustes](../../img/admin/apariencia-explorador.webp)

## Carpetas

En la pestaña **Carpetas**, cómo se ven las carpetas en el explorador:

- **Elementos que se muestran de una vez** (`tables.folder_page_size`, de 50 a 5000) y qué pasa con el resto en las **carpetas con muchos elementos** (`tables.listing_mode`): se cargan más al bajar, por páginas, o solo los primeros y el resto con el filtro. En los tres, el filtro de la carpeta busca entre todos. La API y la unidad de red listan siempre la carpeta entera.
- **Mostrar los archivos ocultos en la web** (`storage.show_dotfiles`): los que empiezan por punto (`.env`, `.git`…). La unidad de red y la extensión de VS Code los muestran siempre. No es lo mismo que [Ocultos para todos](archivos.md#ocultos), que no se ven en ningún sitio.

### Lo modificado hace poco

**Marcar los archivos modificados en las últimas (horas)** (`storage.recent_hours`, 24 de serie; 0 = sin marcas): esos archivos llevan **Reciente** junto al nombre en el explorador y en *Recientes*. En *Recientes*, los que se cambiaron **después** de que la persona los usara llevan **Modificado después**, sean de cuando sean. Para saberlo, *Recientes* mira la fecha de cada archivo de la página: en disco local siempre; en almacenamiento remoto, durante un segundo como mucho (lo que no da tiempo sale sin marca).

## Enlaces para compartir

La pestaña **Enlaces para compartir** decide lo que ve quien abre un [enlace para compartir](../../uso/compartir.md):

- **Texto** (`branding.link_layout`), junto a la tarjeta: *La marca* (de serie: el nombre del servidor y por qué el enlace es de fiar —privado, con caducidad, comprobable con su huella—), *Quién lo comparte* (su nombre y el de lo compartido, en grande) o *Sin texto* (solo la tarjeta, en el centro, con el aviso de privacidad debajo).
- **Panel del texto** (`branding.link_panel`, solo con texto): cómo se separa el texto del fondo para que se lea sobre cualquier imagen. *Gemela de la tarjeta* (de serie: un panel con el mismo fondo, borde y sombra que la tarjeta del enlace; también en el tema claro), *Franja lateral* (una franja oscura a toda la altura, a la izquierda), *Velo desde la izquierda* (sin panel: la imagen se oscurece hacia el texto), *Velo más fuerte* (sin panel: toda la imagen más apagada) o *Desenfoque con borde* (desenfoca lo de detrás, con borde y sombra).
- **Fondo** (`branding.link_art`): *Como la página de inicio de sesión* (de serie: el mismo que la página de inicio de sesión), uno o varios de los cinco dibujos (varios = uno distinto en cada visita), *Aleatoria* (uno de todos en cada visita) o **tu foto**, que se sube aquí aparte (`branding.link_image`; al subirla queda elegida). Las miniaturas se ven como en la página: el dibujo sobre el fondo oscuro, con el velo que deja leer el texto.
