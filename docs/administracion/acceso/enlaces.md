# Enlaces para compartir

Un enlace (`/s/<token>`) deja a alguien **sin cuenta** descargar un archivo o una carpeta, o subir archivos a una
carpeta (un **buzón**), sin ver nada más. Cómo se crea y se usa está en la guía:
[Compartir con un enlace](../../uso/compartir.md). Aquí, lo que controla el administrador.

## La página

*Acceso → Enlaces para compartir* tiene arriba una **banda** con cuántos enlaces funcionan, los que caducan esta semana,
los buzones, las descargas de 14 días y las contraseñas fallidas de hoy (en naranja si un enlace recibe varias seguidas
en 24 horas; en gris con los enlaces apagados). Debajo, tres pestañas:

- **Ahora** (solo datos del periodo: 24 horas, 7 o 30 días, que se recuerda): los activos (con cuántos son buzones y
  cuántos llevan contraseña), las descargas, las subidas a buzones y las contraseñas fallidas; lo de cada día (o cada
  hora) por serie —descargas, aperturas, subidas, rechazadas o contraseña mal—; los que más se usan y lo que ha pasado
  (creados, quitados, descargas, subidas, contraseñas mal), cada uno con un enlace a su actividad.
- **Enlaces**: todos los de todos, para quitar el que haga falta (abajo).
- **Ajustes**: los de abajo y cuánto se guardan.

## Ajustes y todos los enlaces

*Acceso → Enlaces para compartir* (`sharing.*`) decide si se pueden compartir archivos y carpetas con gente sin
cuenta, cuánto duran los enlaces (de serie 7 días, como mucho 30; con máximo `0`, también sin caducidad), si todos
llevan contraseña y si se permiten **buzones** (enlaces para que alguien de fuera suba archivos a una carpeta sin ver
lo que hay). Debajo están todos los enlaces de todos, con su dueño, su estado y sus descargas, para quitar el que
haga falta; las direcciones no se enseñan (un administrador no abre los enlaces de los demás desde ahí).

Para crear enlaces hace falta el permiso *Compartir con enlaces* del rol (ver [Roles y permisos](../personas/roles.md)).
Cada enlace funciona con los permisos **de ahora** de quien lo creó: si se desactiva su cuenta, pierde la carpeta
o el permiso, deja de funcionar al momento. Sigue al archivo si se renombra o se mueve desde StorageWeb y se borra
con él. Los de cada persona están en *Mi perfil → Enlaces*.

![Acceso → Enlaces para compartir, pestaña Ahora: cifras, lo de cada día, los que más se usan y lo que ha pasado](../../img/admin/compartir.webp)

## Actividad de cada enlace

Cada visita (también a cada subcarpeta), contraseña equivocada o correcta, descarga (qué y cuánto), ZIP, subida a un
buzón e intento rechazado (caducado, sin descargas, quitado…) queda con su fecha y hora, la IP y el navegador. Se ve
en *Actividad* (en *Mi perfil → Enlaces* para su dueño y en esta lista para los administradores), con un resumen
(visitas, descargas, rechazos, último acceso) y la descarga en CSV. Quitar un enlace no lo borra: queda *Quitado*,
con quién y cuándo.

## Cuánto se conservan

Las dos listas (*Mi perfil → Enlaces* y la de esta página) enseñan de entrada los enlaces **activos**, con un filtro
encima que dice cuántos hay de cada clase: *activos*, *caducados* (o sin descargas), *quitados*, *borrados* y *en
total*. La limpieza diaria borra los quitados o caducados hace más de `sharing.keep_days` días (30 de serie; `0` =
nunca), pero su historial se queda: esos enlaces aparecen en *Borrados*, con lo que compartían, el primer y el último
suceso y su *Actividad* entera. El historial se borra pasados `sharing.history_days` días (`0`, de serie, = siempre);
con un número, nunca menos que `sharing.keep_days`, para que
ningún enlace se quede sin su historial. Lo que borra la limpieza queda en la auditoría (`links_purged`). Los dos se
cambian en [*Mantenimiento → Cuánto se guarda*](../sistema/mantenimiento.md#cuanto-se-guarda).

## Seguridad de los enlaces

Quien tenga la dirección entra, sin cuenta, solo a ese archivo o carpeta:

- **El token** son 24 bytes aleatorios (192 bits). En la base de datos está su SHA-256 (para encontrarlo) y,
  cifrado con la clave de los secretos, el token (para que su dueño pueda volver a copiarlo): con la base de datos
  sola no se abre ninguno. Un token que no existe cuenta como infracción de la IP, así que probar tokens acaba en
  bloqueo.
- **Nunca sale de lo compartido**: la ruta pedida pasa por las mismas comprobaciones que el explorador (`..`,
  enlaces simbólicos, lo oculto para todos); un enlace a un archivo solo da ese archivo.
- **Contraseña** opcional (obligatoria con `sharing.require_password`), al menos 8 caracteres, guardada como hash.
  Los fallos van al limitador de intentos (por IP y enlace) y cuentan como infracción de la IP; una contraseña
  correcta vale una hora en ese navegador.
- **Caducidad** (`sharing.max_days`) y **límite de descargas**, contadas de forma atómica (cada archivo o ZIP, una).
- **Permisos de ahora** de quien lo creó, en cada petición; los buzones nunca sobrescriben (`nombre (1).ext`) y
  cuentan para la cuota de la carpeta.
- Las páginas públicas van con `Referrer-Policy: no-referrer` (el token va en la dirección y no debe salir a otra
  web), sin caché y con `X-Robots-Tag: noindex`; las descargas, como adjunto y aisladas (CSP `sandbox`).
- La actividad de un enlace en CSV no deja pasar fórmulas: el navegador de quien lo abre (`User-Agent`) lo escribe
  cualquiera.

## Auditoría

Cada descarga y subida (`link_download`, `link_upload`), las contraseñas equivocadas (`link_password_failed`, nivel
`warning`) y la limpieza (`links_purged`). Ver la [lista de acciones](../../referencia/auditoria.md).
