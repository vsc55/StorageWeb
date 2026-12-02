# Vulnerabilidades en las bibliotecas

![Seguridad → Vulnerabilidades: una biblioteca (inventada) con un aviso y una versión más nueva](../../img/admin/vulnerabilidades.webp)

*Seguridad → Vulnerabilidades* pregunta por cada biblioteca instalada, las de Python (todo el entorno, también las
dependencias de las dependencias) y las de JavaScript que viajan con StorageWeb (Mermaid, highlight.js y Scalar):

- a [OSV.dev](https://osv.dev) si tiene **vulnerabilidades conocidas** (CVE, avisos de GitHub, PYSEC), con su gravedad
  (la publicada por la base de datos o, si no hay, la puntuación CVSS 3.x de su vector) y un enlace a cada aviso. Un
  mismo fallo con varios nombres (GHSA, PYSEC, CVE) cuenta una vez;
- a PyPI y npm si hay una **versión más nueva**. En Python, la más nueva **que se podría instalar aquí**: final (ni previa ni de desarrollo), no retirada, para este Python y que cumple lo que piden los demás paquetes instalados (por ejemplo, `botocore` pide `python-dateutil<3.0.0`). Si la última publicada no lo es, sale debajo con quién la bloquea («la 4.0.0 no es compatible: botocore pide <3.0.0,>=2.1»).

La tabla dice el **tipo** de cada biblioteca (Python o JavaScript) y se ordena por cualquier columna; la versión
más nueva, cuando la hay, sale resaltada. La lista de todas las bibliotecas llega abierta si alguna tiene una versión
nueva o vulnerabilidades, y se puede filtrar con *Solo con una versión más nueva* y *Solo con vulnerabilidades* (se
recuerda). **Comprobar ahora** la hace en segundo plano con una barra de progreso: *Seguir en segundo plano* cierra la
barra y la comprobación sigue en el servidor (también si sales de la página); *Ver el progreso* la vuelve a abrir, y
el botón no se puede pulsar otra vez hasta que acaba. **Comprobación automática:** la hace sola la tarea de
mantenimiento *Vulnerabilidades*, de serie **una vez al día**; cada cuánto se cambia en *Sistema → Mantenimiento →
Programación*. Si ya hay una en marcha, esa vez no empieza otra. En un servidor sin salida a internet, ponla en
*Nunca* (solo con el botón).

**Sale a internet** (`pypi.org`, `registry.npmjs.org` y `api.osv.dev`, por el proxy del sistema si lo hay:
`HTTPS_PROXY`), así que solo se hace al pulsar el botón o con la comprobación automática: nunca al arrancar ni al
abrir una página. De este servidor solo se envían los nombres y las versiones de las bibliotecas, y la lista la
decide el servidor (no la petición). Queda en la auditoría (`dependencies_checked`; la automática, con el usuario
`system`). El resultado se guarda: la página lo enseña hasta la siguiente comprobación y, si encontró
vulnerabilidades, el **Resumen** y el *Estado de la seguridad* lo avisan (en rojo si alguna es alta o crítica). En un
servidor sin salida a internet, la página lo dice y no hay más.
