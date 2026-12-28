# Enlaces para compartir

Un enlace (`/s/<token>`) deja a alguien **sin cuenta** descargar un archivo o una carpeta, o subir archivos a una
carpeta (un **buzón**), sin ver nada más. Cómo se crea y se usa está en la guía:
[Compartir con un enlace](../../uso/compartir.md). Aquí, lo que controla el administrador.

## La página

*Acceso → Enlaces para compartir* tiene arriba una **banda** con cuántos enlaces funcionan, los que caducan esta semana,
los buzones, las descargas de 7 días y las contraseñas fallidas de hoy (en naranja si un enlace recibe varias seguidas
en 24 horas; en gris con los enlaces apagados). El interruptor de la cabecera (`links.enabled`) los apaga todos: no
funciona ninguno, tampoco los ya creados, hasta que se enciende. Debajo, tres pestañas:

- **Ahora** (solo datos del periodo: 24 horas, 7 días, 30 días o todo, que se recuerda): los activos (con cuántos son buzones y
  cuántos llevan contraseña), las descargas, las subidas a buzones y las contraseñas fallidas; lo de cada día (o cada
  hora) por serie —descargas, aperturas, subidas, rechazadas o contraseña mal—; los que más se usan y lo que ha pasado
  (creados, revocados, descargas, subidas, contraseñas mal), cada uno con un enlace a su actividad.
- **Enlaces**: todos los de todos, para revocar el que haga falta (abajo), con el filtro por estado, el tipo
  (descarga, buzón, con contraseña, caducan esta semana; se recuerda) y una búsqueda por archivo, carpeta o persona.
  Se ven de dos formas (se recuerda): **un enlace por fila** —quién, el archivo y su carpeta en columnas aparte, el
  tipo, el estado, cuándo caduca, las descargas, cuándo se creó, la última visita y su actividad— o **por archivo**:
  una fila por archivo o carpeta con lo de todos sus enlaces junto (cuántos y cuántos funcionan, quién los compartió,
  descargas, archivos recibidos, visitas, el último creado y la última visita), cuyo nombre despliega debajo sus
  enlaces más recientes, cada uno en las mismas columnas y con una raya del color de su estado (verde funciona, rojo
  caducado o agotado, violeta revocado), para revocarlos o ver su actividad; un botón junto a *Columnas* los despliega
  o los pliega todos. El nombre de un archivo en la vista de enlaces, o *Solo los enlaces
  de…* en el desplegable, deja solo los de ese archivo (el chip de encima vuelve a todos). En la vista de enlaces
  cada fila lleva también la raya de su estado. El icono de enlace de cada fila (o el número de enlaces en la vista
  por archivo) abre la misma ventana que la columna *Compartido* del explorador, con el resumen y la actividad de
  ese archivo y sus enlaces para cambiarlos o revocarlos (la carpeta es la de quien lo compartió); desde una fila se
  abre en el resumen, en la pestaña de ese enlace (*Caducados*, *Revocados*…) y con su fila marcada; la raya de arriba
  de la ventana es del color de su estado. Las visitas, las descargas y las barras de la ventana suman todos los enlaces del archivo,
  también los caducados y los revocados. La ✕ lo revoca.
  La tabla va por páginas (*Por página*, arriba y abajo) y su cabecera se queda arriba al bajar por la página.
  Los nombres largos se cortan con «…», que enseña el nombre entero. Las columnas se ordenan pulsando su cabecera
  (la lista entera, no solo la página que se ve), se
  ensanchan arrastrando su borde (la tabla cabe de entrada: *Archivo* es la que se estira o encoge, y la de las
  acciones se queda a la derecha) y se cambian de sitio arrastrando la cabecera; *Columnas* las oculta y *Restablecer
  el orden y los anchos* vuelve a como estaban (se recuerda en ese navegador).
- **Ajustes**: *Duración* (los días predeterminados y como mucho) y *Qué se permite* (contraseña obligatoria, buzones); al pie, cuánto se
  guardan, que se cambia en *Mantenimiento*.

## Ajustes y todos los enlaces

*Acceso → Enlaces para compartir* (`links.*`) decide si se pueden compartir archivos y carpetas con gente sin
cuenta, cuánto duran los enlaces (predeterminado: 7 días, como mucho 30; con máximo `0`, también sin caducidad), si todos
llevan contraseña y si se permiten **buzones** (enlaces para que alguien de fuera suba archivos a una carpeta sin ver
lo que hay). Debajo están todos los enlaces de todos, con su dueño, su estado y sus descargas, para revocar el que
haga falta; las direcciones no se enseñan (un administrador no abre los enlaces de los demás desde ahí).

Para crear enlaces hace falta el permiso *Compartir con enlaces* del rol (ver [Roles y permisos](../personas/roles.md)).
Cada enlace funciona con los permisos **de ahora** de quien lo creó: si se desactiva su cuenta, pierde la carpeta
o el permiso, deja de funcionar al momento. Sigue al archivo si se renombra o se mueve desde StorageWeb; si se
borra, el enlace queda revocado, con su historial, y restaurar el archivo no lo revive. Los de cada persona están en *Mi perfil → Enlaces para compartir*.

![Acceso → Enlaces para compartir, pestaña Ahora: cifras, lo de cada día, los que más se usan y lo que ha pasado](../../img/admin/compartir.webp)

## Actividad de cada enlace

Cada visita (también a cada subcarpeta), contraseña equivocada o correcta, descarga (qué y cuánto), ZIP, subida a un
buzón e intento rechazado (caducado, sin descargas, revocado…) queda con su fecha y hora, la IP y el navegador. Se ve
en *Actividad* (en *Mi perfil → Enlaces para compartir* para su dueño y en esta lista para los administradores; su flecha vuelve a
la página de la que se vino):

- **Cuatro cifras:** las visitas y de cuántas personas distintas (IP y navegador), las descargas frente a su límite
  (con su barra; en un buzón, los archivos recibidos), los rechazos con su motivo más repetido y la última visita.
- **Los últimos 30 días:** un gráfico por día de visitas, descargas (o subidas) y rechazos.
- **Lo que ha pasado**, por días: lo mismo seguido desde la misma IP y el mismo navegador, con menos de 30 minutos
  entre medias, va en una línea («Abierto 4 veces», con su hora de principio y de fin), con lo descargado y quién.
  Muchas visitas en muy poco tiempo (20 en 10 minutos) dicen «parece un programa» y, a un administrador, llevan a
  *Bloqueos*. Arriba, filtros: todo, visitas, descargas y subidas, rechazos.

La descarga en CSV lleva cada suceso suelto. Revocar un enlace no lo borra: queda *Revocado*, con quién y cuándo.

## Cuánto se conservan

Las dos listas (*Mi perfil → Enlaces para compartir* y la de esta página) enseñan de entrada los enlaces **activos**, con un filtro
encima que dice cuántos hay de cada clase: *activos*, *caducados* (o sin descargas), *revocados*, *eliminados* y *en
total*. La limpieza diaria borra los revocados o caducados hace más de `links.keep_days` días (30 de forma predeterminada; `0` =
nunca; uno sin caducidad que agotó sus descargas no se borra solo), pero su historial se queda: esos enlaces aparecen en *Eliminados*, con lo que compartían, el primer y el último
suceso y su *Actividad* entera. El historial se borra pasados `links.history_keep_days` días (`0`, de forma predeterminada, = siempre);
con un número, nunca menos que `links.keep_days`, para que
ningún enlace se quede sin su historial. Lo que borra la limpieza queda en la auditoría (`link_cleaned`). Los dos se
cambian en [*Mantenimiento → Cuánto se guarda*](../sistema/mantenimiento.md#cuanto-se-guarda).

## Seguridad de los enlaces

Quien tenga la dirección entra, sin cuenta, solo a ese archivo o carpeta:

- **El token** son 24 bytes aleatorios (192 bits). En la base de datos está su SHA-256 (para encontrarlo) y,
  cifrado (con la clave `encryption.key`), el token (para que su dueño pueda volver a copiarlo): con la base de datos
  sola no se abre ninguno. Un token que no existe cuenta como infracción de la IP, así que probar tokens acaba en
  bloqueo.
- **Nunca sale de lo compartido**: la ruta pedida pasa por las mismas comprobaciones que el explorador (`..`,
  enlaces simbólicos, lo oculto para todos); un enlace a un archivo solo da ese archivo.
- **Contraseña** opcional (obligatoria con `links.require_password`), al menos 8 caracteres, guardada como hash.
  Los fallos van al limitador de intentos (por IP y enlace) y cuentan como infracción de la IP; una contraseña
  correcta vale una hora en ese navegador.
- **Caducidad** (`links.max_days`) y **límite de descargas**, contadas de forma atómica (cada archivo o ZIP, una).
- **Permisos de ahora** de quien lo creó, en cada petición; los buzones nunca sobrescriben (`nombre (1).ext`) y
  cuentan para la cuota de la carpeta.
- Las páginas públicas van con `Referrer-Policy: no-referrer` (el token va en la dirección y no debe salir a otra
  web), sin caché y con `X-Robots-Tag: noindex`; las descargas, como adjunto y aisladas (CSP `sandbox`).
- La actividad de un enlace en CSV no deja pasar fórmulas: el navegador de quien lo abre (`User-Agent`) lo escribe
  cualquiera.

## Auditoría

Crear, cambiar y revocar un enlace (`link_created`, `link_updated`, `link_revoked`), cada descarga y subida
(`link_downloaded`, `link_uploaded`), una descarga cortada porque el enlace dejó de valer (`download_cut`), las contraseñas equivocadas (`link_password_failed`, nivel
`warning`), descargar la actividad en CSV (`link_activity_exported`) y la limpieza (`link_cleaned`). Ver la [lista de acciones](../../referencia/auditoria.md).
