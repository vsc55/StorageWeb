# Vulnerabilidades en las bibliotecas

![Seguridad → Vulnerabilidades: una biblioteca (inventada) con un aviso y una versión más nueva](../../img/admin/vulnerabilidades.webp)

*Seguridad → Vulnerabilidades* pregunta por cada biblioteca instalada, las de Python (todo el entorno, también las
dependencias de las dependencias) y las de JavaScript que viajan con StorageWeb (Mermaid, highlight.js y Scalar):

- a [OSV.dev](https://osv.dev) si tiene **vulnerabilidades conocidas** (CVE, avisos de GitHub, PYSEC), con su gravedad
  (la publicada por la base de datos o, si no hay, la puntuación CVSS 3.x de su vector) y un enlace a cada aviso. Un
  mismo fallo con varios nombres (GHSA, PYSEC, CVE) cuenta una vez;
- a PyPI y npm si hay una **versión más nueva**. En Python, la más nueva **que se podría instalar aquí**: final (ni previa ni de desarrollo), no retirada, para este Python y que cumple lo que piden los demás paquetes instalados (por ejemplo, `botocore` pide `python-dateutil<3.0.0`). Si la última publicada no lo es, sale debajo con quién la bloquea («la 4.0.0 no es compatible: botocore pide <3.0.0,>=2.1»).

La página tiene arriba, siempre a la vista, la **franja** con el estado de la última comprobación y *Comprobar ahora*
(se describe más abajo) y, debajo, tres pestañas: **Ahora** (cómo ha ido y qué ha pasado), **Bibliotecas** (la tabla,
el árbol y el diagrama; es la que se abre de forma predeterminada, y la pestaña dice cuántas hay por actualizar) y **Ajustes**.

## Ahora

![Seguridad → Vulnerabilidades → Ahora: las cifras, los gráficos de cada una y lo que ha pasado (datos inventados)](../../img/admin/vulnerabilidades-estado.webp)

Arriba, el **periodo** de lo que se ve (30 días, 6 meses o 1 año; se recuerda), con cuántas comprobaciones hubo, y
cuatro cifras: **con vulnerabilidades** (y cuántos días seguidos lleva sin ninguna o, si hay alguna, desde
cuándo está abierta la más antigua), **listas para actualizar** (y desde cuándo lo está la más antigua), **esperando**
(y qué día estará lista la próxima) y el **tiempo hasta actualizar**: cuántos días pasan de media desde que una versión
está lista (o, si no llegó a estarlo, desde que salió) hasta que se instala, con lo actualizado en los últimos 90 días.

Debajo, un **gráfico pequeño por cifra** (con vulnerabilidades, listas, esperando), una columna por día: lo que dijo la última comprobación de ese día o, si ese día no se comprobó, la anterior.
Al lado, **qué ha pasado**, comparando cada comprobación con la anterior, por días y lo más nuevo primero (y, al final, la
primera comprobación guardada, con lo que había entonces): una vulnerabilidad
nueva (con su gravedad) o resuelta (con cuántos días estuvo abierta), una biblioteca actualizada (y cuánto llevaba
lista), instalada o quitada, una versión nueva publicada (y hasta cuándo espera) o que ya está lista. Los botones de
encima dejan solo las vulnerabilidades, las actualizaciones o las versiones nuevas.

Sale del **historial de comprobaciones**: cada una (con el botón o la automática) guarda sus cifras y qué bibliotecas
estaban instaladas en qué versión, listas, esperando o con vulnerabilidades (unos pocos KB). Se conserva lo de
*Conservar el historial de comprobaciones (días)*, en [*Mantenimiento → Cuánto se guarda*](../sistema/mantenimiento.md#cuanto-se-guarda) (`vulnerabilities.history_keep_days`, **365** de forma predeterminada; 0 = siempre). Una comprobación en la que la base de vulnerabilidades no respondió no se guarda: diría «ninguna». Hasta
la primera comprobación con el historial puesto, la pestaña lo dice y no dibuja nada.

La página **se pone al día sola** cuando llega un resultado nuevo, también de la comprobación automática: si la
tienes abierta, cambian solo las cifras, los gráficos, lo que ha pasado y las filas con algo nuevo, sin cambiar de
pestaña (si tienes abierto un desplegable de lo que cambia, avisa con *Actualizar*). En las vistas *Árbol* y *Diagrama* la
página se renueva entera. El menú de la zona
pone un punto en *Vulnerabilidades*, y la página en la pestaña *Bibliotecas*: rojo si hay vulnerabilidades y naranja
si hay algo por actualizar (listo o esperando al plazo).

## Bibliotecas

**Listas o esperando.** Una versión nueva tiene que llevar publicada un **plazo** antes de ponerla: *Recomendar
versiones publicadas hace al menos (días)*, en la pestaña *Ajustes* (**7 días** de forma predeterminada; 0 =
cualquiera; vale desde la siguiente comprobación). Una versión maliciosa (una cuenta robada, una dependencia cambiada)
suele descubrirse y retirarse en sus primeros días; esperar ese plazo evita fijarla. Así, las que tienen versión nueva
se reparten en dos grupos:

- **Listas para actualizar**: la versión nueva ya cumple el plazo, con cuánto lleva publicada («hace 12 días»). Si la
  última es más reciente pero entre la instalada y ella hay otra que ya lo cumple, la que sale es esa, y debajo la
  última con su barra («la 3.3.0 espera ▮▯▯▯▯▯▯ lista el 13 dic»). Por ejemplo, la instalada es la 3.1.0, la 3.3.0
  salió ayer y la 3.2.0 hace un mes: se actualiza a la 3.2.0.
- **Esperando**: la nueva aún no cumple el plazo y no hay otra. En vez de los días que lleva, una **barra de
  madurez** (una raya por día del plazo, llenas las que ya lleva publicada; con un plazo de más de 14 días, cada raya
  son varios) y **el día en que estará lista**. Al pasar el ratón, cuándo se publicó.

Es el mismo plazo que usan las herramientas de desarrollo ([Desarrollo](../../desarrollo/index.md)): `tools/deps.py
review` propone igual la anterior que ya lo cumple y `tools/vendor.py --outdated` también.

La **franja** de arriba dice cómo está todo de un vistazo: en verde si no hay vulnerabilidades conocidas, en rojo si
las hay (o si la base de vulnerabilidades no respondió: entonces el botón es *Reintentar*), en naranja si hay algo por
actualizar, en azul si nunca se ha
comprobado o se está comprobando; con cuándo se comprobó y cuántas bibliotecas, y el botón dentro. Si la base no
respondió, las vulnerabilidades que ya se conocían siguen, con su fecha, mientras la biblioteca esté en la misma
versión; de una que se ha actualizado no se sabe nada hasta la siguiente. La flecha del
botón dice cada cuánto se comprueba sola y cuándo toca la siguiente, con *Cambiar la programación…*. En *Bibliotecas*, **una sola
tabla** con el **tipo** de cada biblioteca (Python o JavaScript), por estados, cada uno con su fila de título: *Con
vulnerabilidades*, *Listas para actualizar*, *Esperando*, *Sin saber la versión más nueva* (PyPI o npm no contestaron) y *Al día*; la columna *Actualizar a* dice a qué versión (en
verde si ya se puede poner) o, si la instalada es la última y sigue afectada, *sin versión corregida todavía*. La columna **Origen** dice de dónde viene cada una, y así si
actualizarla llega con StorageWeb o depende de otra cosa: *StorageWeb* (la pide siempre), *Opcional: …* (la pide un
extra, con lo que activa: S3, SMB, miniaturas…), *Incluida en StorageWeb* (las de JavaScript), *Para desarrollar
StorageWeb* (pruebas y documentación), *La pide …* (otra biblioteca instalada; con más de dos, el resto al pasar el
ratón) o *Nadie la pide* (se instaló a mano o la dejó algo que ya se quitó). Al **pulsar el Origen** se ve **por qué
está instalada**: todos los caminos desde StorageWeb (o desde las herramientas de desarrollo) hasta ella, por ejemplo
`StorageWeb → Flask → Jinja2 → MarkupSafe`, y qué supone para actualizarla (si llega con StorageWeb o con lo que la
pide). Desde ahí, *Ver el diagrama* abre el **diagrama de dependencias** de esa biblioteca: a la izquierda quién la
pide, hasta StorageWeb; en el centro, ella; a la derecha, lo que pide ella. Pulsar otra caja (o elegirla en la lista)
centra el diagrama en esa. La vista **Árbol** (junto a *Tabla*; se recuerda) enseña lo mismo de una vez: StorageWeb
arriba con lo que pide siempre, cada parte opcional y las herramientas de desarrollo; aparte, las incluidas
(JavaScript) y las que nadie pide. Cada rama dice cuántas tiene dentro y cuántas listas para actualizar (en verde),
esperando (en ámbar, con un reloj) o con vulnerabilidades; cada biblioteca con versión nueva lleva una pastilla verde
con la versión a la que actualizar o una ámbar con el día en que estará lista (debajo del árbol, una leyenda
explica cada marca);
una biblioteca que piden varias sale entera una vez y en las demás ramas como *ya arriba* o *más abajo* (al pulsarlo,
lleva a ella). Los filtros dejan solo lo que lleva a lo filtrado, y el buscador, lo que se llama así. La vista
**Diagrama** dibuja todas desde StorageWeb (y las herramientas de desarrollo y las que nadie pide), cada una en la
columna de su camino más largo, cada columna (o fila, en vertical) centrada respecto a la más larga; las flechas que llevan a algo con versión nueva o vulnerabilidades salen de su color
(verde, lista; ámbar, esperando; rojo, vulnerabilidades).
Con un filtro (no *Todas*) solo salen las que lo tienen y su camino desde StorageWeb: con *Listas para actualizar* y
*Esperando*, lo que hay que actualizar y todo lo que hay entre medias hasta StorageWeb. Los controles del diagrama flotan
sobre el dibujo, en sus esquinas, como en un mapa: arriba a la izquierda, *Mostrar*; arriba a la derecha, la
orientación, *Recolocar*, «⋯» (*Desplegar todo* / *Plegar todo*) y *Ampliar*; abajo a la derecha, el zoom con
*Encajar* y *Centrar*. Ampliado, los filtros flotan arriba en medio. Si con los filtros no queda nada, el aviso ocupa
el sitio del diagrama, como en la tabla. Al pasar el ratón por una se
ven solo sus flechas; al pulsarla, su diagrama. Una con vulnerabilidades sale muy marcada (la alerta, borde rojo y
halo); una lista para actualizar, con borde verde y la versión dentro; una que espera, con borde ámbar discontinuo y,
en la esquina, el día en que estará lista. Encima, *Mostrar:* enciende o apaga lo de StorageWeb, lo
de desarrollar y lo que nadie pide; *Ampliar* lo pone en toda la ventana (Esc lo devuelve);
el **zoom** (− y +, o Ctrl + rueda sobre el diagrama; *Encajar* lo deja entero a la vista; pulsar el número vuelve al
100 %; se recuerda) aleja para verlo todo o para tener sitio donde separar las cajas. Alrededor del dibujo hay sitio
libre (más cuanto más alejado): arrastrando el fondo se mueve todo a la vez hacia cualquier lado, también cuando cabe
entero, y las cajas se pueden llevar más allá del borde; *Centrar* lo pone en el centro de lo que se ve (y *Encajar*
también lo centra); lo que muevas se
recuerda y *Recolocar* devuelve cada caja a su sitio, separando columnas y cajas para llenar lo que se
ve con el zoom que tengas (ampliado, la ventana entera; al 50 %, el doble de sitio), sin cambiar el zoom, y lo
centra; *Horizontal* / *Vertical* cambia la orientación (se recuerdan), y *Desplegar todo* / *Plegar todo* y el
botón de cada caja pliegan lo que cuelga de ella. Cuando el filtro deja fuera lo que cuelga de una caja, sale «…».
En los dos diagramas las cajas se arrastran (y sus flechas las siguen) y arrastrando el fondo se desplaza. Se filtra con *Todas*, *Listas para actualizar*, *Esperando* y
*Con vulnerabilidades* (estas tres se combinan y vienen encendidas de forma predeterminada; se recuerda en el navegador); si no queda
ninguna, solo un aviso, sin tabla vacía. **Comprobar ahora** la hace en segundo plano con una barra de progreso: *Seguir en segundo plano* cierra la
barra y la comprobación sigue en el servidor (también si sales de la página); *Ver el progreso* la vuelve a abrir, y
el botón no se puede pulsar otra vez hasta que acaba. **Comprobación automática:** la hace sola la tarea de
mantenimiento *Vulnerabilidades*, de forma predeterminada **una vez al día**; cada cuánto se cambia en *Sistema → Mantenimiento →
Programación*. Si ya hay una en marcha, esa vez no empieza otra. En un servidor sin salida a internet, ponla en
*Nunca* (solo con el botón).

## Ajustes

La pestaña *Ajustes* tiene lo que se guarda (el **plazo** de las versiones nuevas y cuánto se conserva el
**historial**) y, al lado, lo que vive en otra página con su enlace: la **comprobación automática** (cada cuánto y
la siguiente; se programa en *Sistema → Mantenimiento*), los **avisos** (quién recibe una notificación, en *Sistema →
Notificaciones*) y qué sale a internet.

**Sale a internet** (`pypi.org`, `registry.npmjs.org` y `api.osv.dev`, por el proxy del sistema si lo hay:
`HTTPS_PROXY`), así que solo se hace al pulsar el botón o con la comprobación automática: nunca al arrancar ni al
abrir una página. De este servidor solo se envían los nombres y las versiones de las bibliotecas, y la lista la
decide el servidor (no la petición). Queda en la auditoría (`vulnerabilities_checked`; la automática, con el usuario
`system`). El resultado se guarda: la página lo enseña hasta la siguiente comprobación y, si encontró
vulnerabilidades, el **Resumen** y el *Estado de la seguridad* lo avisan (en rojo si alguna es alta o crítica). En un
servidor sin salida a internet, la página lo dice y no hay más. Todo lo demás que puede salir del servidor está en
[Integraciones](../../arquitectura/integraciones.md).
