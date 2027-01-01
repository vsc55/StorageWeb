# Integridad

*Seguridad → Integridad* vigila que los archivos sigan siendo los que eran: avisa de lo que **cambia fuera de
StorageWeb** (en el disco o en el almacenamiento, sin pasar por la web, la unidad de red, la API ni la sincronización
de VS Code), de lo que **ya no coincide con su huella** (corrupción del disco o una manipulación) y de un **cambio
masivo** en poco tiempo, como hace un ransomware al cifrar. Lo cambiado fuera o dañado queda **bloqueado** hasta que un
administrador lo libera.

Necesita el índice de búsqueda ([Buscador](../sistema/buscador.md), motor *Con índice*): es el que lista las carpetas y
guarda la [huella](../../empezar/conceptos.md#carpetas-y-almacenamiento) de cada archivo.

![Integridad: la franja con el estado y lo que hay que revisar](../../img/admin/integridad.webp)


La **franja de arriba** lo resume en cualquier pestaña: roja con un posible cambio masivo, algo en cuarentena o algo que no
coincide con su huella; naranja con casos por revisar; verde si todo está en orden. Dice también cuándo fue la última
comprobación, y lleva **Comprobar ahora**: primero mira las carpetas en busca de lo cambiado fuera y después verifica las
huellas. En su flecha, cada cuánto se comprueba sola, cuándo toca y *Programación*.

## Ahora

Con un posible [cambio masivo](#cambio-masivo-posible-ransomware), lo primero es su aviso. Debajo, las cifras:

- Lo que pide atención: los archivos **en cuarentena** y los casos **por revisar**, con cuánto lleva esperando el más
  antiguo (las dos abren *Por revisar*); los **intentos bloqueados** de usar algo en cuarentena en 7 días y por dónde
  (web, unidad de red, API, enlaces, tareas), y lo que **no coincide** con su huella.
- Cuánto se vigila: los archivos **vigilados**, cuántos tienen **huella** (los que se pueden verificar), cuánto se ha
  **comprobado** en esta vuelta (y desde cuándo está lo más antiguo) y lo de **fuera de StorageWeb** (cambiado,
  aparecido o desaparecido) los últimos 7 días.

Después, lo del **periodo** elegido (24 horas, 7 días, 30 días o todo lo que se guarda; se recuerda):

- **Cambiado fuera de StorageWeb**: lo modificado, aparecido y desaparecido por hora, día o semana, con una raya roja
  encima cuando algo no coincidió. Si no cambió nada, lo dice en el sitio de la gráfica, con cuántos archivos se
  comprobaron.
- **Qué ha pasado**: la cronología, sacada de la auditoría, con los iguales seguidos en una línea («ana.garcia aceptó 520
  casos») y *Ver en la auditoría*.
- **Por carpeta**: lo mismo de cada carpeta, también lo comprobado.

Al final, lo **liberado** en 7 días (por un administrador o solo) y los **cambios masivos** del mes.

![La pestaña Ahora: el aviso de cambio masivo, las cifras y lo cambiado fuera de StorageWeb por día y por carpeta](../../img/admin/integridad-evolucion.webp)


## Por revisar

La lista de lo que hay que revisar, con un filtro por tipo y por carpeta (las cifras están en
[Ahora](#ahora)):

- **Cambiado fuera de StorageWeb**: el índice vio un archivo con otro tamaño, fecha o marca de cambio, y no lo cambió
  StorageWeb. Dice cómo estaba (tamaño y cuándo se comprobó bien) y cómo está.
- **Apareció fuera de StorageWeb**: un archivo nuevo que no subió nadie por StorageWeb (una copia hecha con el
  Explorador de Windows en el disco del servidor, lo que deja un programa…), también lo de dentro de una carpeta nueva.
- **Desapareció fuera de StorageWeb**: un archivo borrado (o sacado) directamente del disco o del almacenamiento. Dice
  cuánto ocupaba. No hay nada que bloquear.
- **No coincide su huella**: la verificación lo volvió a leer y su contenido ya no es el de su huella, aunque el tamaño y
  la fecha sí lo son. Ningún programa normal hace eso: es un fallo del disco o alguien que lo cambió y dejó la fecha.
- **Cambio masivo**: ver abajo.

Cada tipo tiene su color y su icono: rojo lleno el cambio masivo, rojo lo que no coincide, ámbar lo cambiado, azul lo
nuevo y gris lo desaparecido. La columna **Gravedad** lo resume: *Grave* (cambio masivo, no coincide), *Revisar*
(cambiado, nuevo) e *Info* (desaparecido), y la lista va de lo más grave a lo menos. La fila de fichas de encima
(**Mostrar:**) es la leyenda, con cuántos hay de cada tipo, y a la vez el filtro: al pulsar una se ven solo los de ese
tipo, y otra vez, todos. Con **Por tipo** (a la derecha, se recuerda), la lista se agrupa en un bloque plegable por tipo,
con lo que significa y **Aceptar los N** de ese tipo (por ejemplo, todas las copias nuevas de golpe). Con **Carpetas**,
como en el explorador: a la izquierda el árbol de las carpetas que tienen algo por revisar, cada una con cuántos (sumando
sus subcarpetas), y a la derecha los archivos de la elegida, cada uno con su *Es correcto*; arriba, el camino (para
subir), **Aceptar esta carpeta (N)**, que acepta todo lo de dentro a cualquier profundidad, la de arriba y **Poner en cuarentena** (esa carpeta). Con poco
sitio, la columna del tamaño y la fecha se oculta.

**Es correcto** cierra un caso (y libera su archivo); de uno que no coincidía, su huella de ahora pasa a ser la buena.
Para varios a la vez, se eligen con sus casillas y **Aceptar los elegidos**, o **Aceptar todos** (los que muestra el
filtro, si hay uno; pregunta antes). La lista va por páginas, con el mismo paginador que la auditoría (*Por página* se recuerda), y cambiar de página no recarga la web. Todo sin recargar la página. **La página se pone al día sola** cuando cambia un
caso (lo encuentra la tarea o el índice, otro administrador acepta uno…); cambia solo lo que tiene algo nuevo, y los casos que
has elegido siguen elegidos. Si tienes abierto el menú *Carpeta*, en vez de cambiarlo sale el aviso **Actualizar**. El botón de recargar (junto
a *Lista* y *Por tipo*) la pone al día cuando quieras.

**Se cierra solo** si el archivo vuelve a ser el de antes del cambio (recuperado de una copia de seguridad, de git…): con
su misma huella, aunque tenga otra fecha, o, si no la tenía, con el mismo tamaño y la misma fecha. Se ve al calcular su
huella de nuevo, en cada ejecución del índice y en *Comprobar ahora*; queda en *Aceptados* como cerrado por el sistema, con
la auditoría `integrity_restored`. Lo aparecido o desaparecido no se cierra así: no hay un «antes» al que volver.

**En la auditoría** queda todo: lo que pasó (`integrity_changed`, con el tamaño y las huellas SHA-256 de antes y de ahora; `integrity_mismatch`), que el archivo entra en cuarentena (`integrity_blocked`), cada intento de usarlo que se niega (`integrity_refused`: quién, por dónde y qué; uno por persona, archivo y vía cada 10 minutos) y su liberación (`integrity_accepted` por un administrador, `integrity_restored` sola). Ver la [referencia de auditoría](../../referencia/auditoria.md).

**Si el archivo ya no está** (lo borraron fuera, o la carpeta entera), su caso se cierra solo: no queda nada que
bloquear (auditoría `integrity_gone`). Si estaba movido y el índice lo encuentra en otro sitio, el caso se vuelve a abrir
allí y sigue bloqueado; los casos siguen a su archivo también cuando se mueve la carpeta entera. Los de
**Desapareció fuera** se quedan hasta que alguien los revise: ahí, que no esté es justo el aviso.

En el menú **Carpeta ▾** (en la fila de filtros, junto al botón de recargar), **Poner una carpeta en cuarentena…** deja todo lo que el índice tiene en una carpeta, o en una
subcarpeta, como casos **En cuarentena a mano** (violeta), bloqueado hasta que lo aceptes: para lo que entró sin que se viera
(por ejemplo, una copia anterior a una versión que no la detectaba entera). Se elige la carpeta y la ruta, con
*Examinar*; lo excluido y lo que ya tiene un caso abierto no se repiten. Queda una línea en la auditoría
(`integrity_quarantined`, con cuántos).

**Liberar una carpeta…** (en el mismo menú) es lo contrario: *Es correcto* de todos los casos por revisar de una carpeta y de
todo lo que tiene dentro, a cualquier profundidad (pregunta antes; cada caso queda en la auditoría como
`integrity_accepted`). Lo de fuera de esa carpeta sigue como estaba.

Una carpeta copiada fuera cuenta entera, a cualquier profundidad: cada archivo de dentro es un caso **Apareció fuera**,
aunque la carpeta sea grande y el índice tarde varias ejecuciones en recorrerla (y aunque el servidor se reinicie entre
medias). Lo que copia o sube StorageWeb, también una carpeta entera, no cuenta.

## Bloqueados

Con *Bloquear hasta que un administrador lo libere* (`integrity.block_enabled`, encendido de forma predeterminada), mientras un archivo cambiado
o aparecido fuera, o que no coincide, esté por revisar, queda **en cuarentena**: **nadie, tampoco un administrador**, lo
puede abrir, descargar, editar, mover, copiar, renombrar ni borrar, ni por la web, ni por la unidad de red, la API, la
extensión de VS Code o un enlace para compartir (respuesta `423` con el motivo `integrity_blocked`). Una carpeta que lo
lleva dentro tampoco se mueve, se copia, se borra ni se descarga en ZIP. En el explorador sale con un candado, sin
enlace ni acciones; su panel solo enseña sus datos y el aviso de cuarentena (ni botones, ni favoritos, ni copias). En
*Buscar*, su resultado sale con el candado, sin enlace ni el trozo que coincide, y su panel no lo lee; en *Duplicados*,
sin *Ver*. Se libera con **Es correcto**, o solo si vuelve a ser el de antes.

### Analizar lo que está en cuarentena

Para poder **descargar** un archivo en cuarentena y analizarlo (con un antivirus, comparándolo con una copia…) hace falta
el permiso *Descargar lo que está en cuarentena, para analizarlo*, que **un administrador no tiene por serlo**. Viene en
el rol **Analista de cuarentena**, que ya viene creado: como cada persona tiene un solo rol propio (el de administrador), se le da
con un grupo:

1. *Personas → Grupos → Nuevo* (por ejemplo, «Analistas de seguridad»), con las personas que lo necesiten.
2. En su ficha, **Rol**: *Analista de cuarentena*.

Solo vale para administradores, y solo desde la web con su sesión (ni la unidad de red, ni la API, ni un enlace). En el
explorador, su panel enseña además **Descargar** y las **copias idénticas** (para buscar otras iguales); lo demás
sigue bloqueado. Cada descarga queda en la auditoría como `integrity_downloaded`.

Quien lo abra por un **enlace para compartir** no sabe por qué: ve «Este archivo no está disponible ahora» con la
**referencia `Q423`** (la de la cuarentena), y en la actividad del enlace queda *rechazado* con `integrity`. Si alguien
te pasa esa referencia, el archivo está en *Por revisar*.

## Cambio masivo (posible ransomware)

Si en una carpeta cambian, aparecen o desaparecen fuera de StorageWeb al menos `integrity.mass_files` archivos (200 de
serie) en `integrity.mass_minutes` minutos (10), sale un **aviso crítico** en la pestaña *Ahora* (y la franja de la página, en rojo) y en el Resumen
(`integrity_mass_changed`), con cuántos, cuándo, las extensiones nuevas (`.locked`, `.encrypted`…) y algunos nombres.
Para frenarlo:

- **Poner la carpeta en solo lectura** (solo una compartida): nadie puede cambiar nada en ella hasta que se deshaga en su
  ficha. Si está fijada en `config.json`, se pone en solo lectura su ubicación; si no tiene, hay que cambiarla allí. Queda en la auditoría como `integrity_set_read_only`.
- **Ver en la auditoría**, y **No es un problema** si lo fue a propósito: no vuelve a avisar por esos mismos cambios (solo si después siguen cambiando muchos archivos fuera).

## Ajustes


![La pestaña Ajustes: qué se vigila, el cambio masivo, la vuelta completa y lo que no se vigila](../../img/admin/integridad-ajustes.webp)


- **Qué se vigila**: avisar de lo cambiado fuera (`integrity.watch_outside_enabled`), verificar la integridad
  (`integrity.verify_enabled`), bloquear (`integrity.block_enabled`) y avisar de un cambio masivo (`integrity.mass_alert_enabled`, con su umbral).
- **Vuelta completa** (`integrity.cycle_days`, 30 días) y **cada ejecución, como mucho** (`integrity.run_minutes`, 20
  minutos): la tarea primero mira las carpetas (si la tarea del índice no lo está haciendo ya) y luego comprueba los
  archivos que hace más que no se comprueban, y sigue en la siguiente. Cuándo
  se ejecuta, en [Mantenimiento → Programación](../sistema/mantenimiento.md) (*Verificar la integridad*, de forma predeterminada una vez al
  día; mejor a una hora fija, de madrugada).
- **Actividad contada** (`integrity.activity_keep_days`, 90 días) y **casos aceptados** (`integrity.closed_keep_days`, 365 días),
  en [*Mantenimiento → Cuánto se guarda*](../sistema/mantenimiento.md#cuanto-se-guarda):
  lo que se guarda de la pestaña *Ahora* y de lo ya aceptado; lo más antiguo lo borra esa misma tarea, así que con ella apagada no se borra (`0` = nunca). Los casos
  abiertos no se borran nunca.
- **No vigilar** (`integrity.exclude`): lo que cambian otros programas a propósito (una sincronización, un cálculo que deja
  sus resultados en una carpeta, una copia que se restaura cada noche). Un patrón por línea, como en *Ocultos para
  todos*: dentro de cada carpeta (`*.tmp`, `build/`) o con la carpeta de StorageWeb delante, por su nombre o el que se
  ve (`Proyectos/resultados/`). Lo que no se vigila no avisa, no se bloquea y no se verifica.
- **A quién se avisa**: el Resumen siempre; correo, Teams, Telegram o webhook según
  [Notificaciones](../sistema/notificaciones.md) (*Posible ransomware*, *Un archivo ya no coincide con su huella*,
  *Archivo cambiado fuera de StorageWeb*).

## Cómo sabe lo que hizo StorageWeb

Todo lo que escribe StorageWeb (la web, la unidad de red, la API, los trabajos en segundo plano, la papelera) queda
apuntado en la memoria del servicio y en la auditoría; lo que el índice ve cambiado sin nada de eso es de fuera. Se ve en
la ejecución siguiente del índice (cada 15 minutos de forma predeterminada) o al pulsar **Comprobar ahora**, no en el momento: Integridad avisa, no impide que alguien con
acceso al disco lo cambie.

En una ubicación remota, la verificación vuelve a descargar cada archivo: solo en las que tienen *Dentro y huella*.
