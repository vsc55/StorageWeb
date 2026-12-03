# Vulnerabilidades en las bibliotecas

![Seguridad → Vulnerabilidades: una biblioteca (inventada) con un aviso y una versión más nueva](../../img/admin/vulnerabilidades.webp)

*Seguridad → Vulnerabilidades* pregunta por cada biblioteca instalada, las de Python (todo el entorno, también las
dependencias de las dependencias) y las de JavaScript que viajan con StorageWeb (Mermaid, highlight.js y Scalar):

- a [OSV.dev](https://osv.dev) si tiene **vulnerabilidades conocidas** (CVE, avisos de GitHub, PYSEC), con su gravedad
  (la publicada por la base de datos o, si no hay, la puntuación CVSS 3.x de su vector) y un enlace a cada aviso. Un
  mismo fallo con varios nombres (GHSA, PYSEC, CVE) cuenta una vez;
- a PyPI y npm si hay una **versión más nueva**. En Python, la más nueva **que se podría instalar aquí**: final (ni previa ni de desarrollo), no retirada, para este Python y que cumple lo que piden los demás paquetes instalados (por ejemplo, `botocore` pide `python-dateutil<3.0.0`). Si la última publicada no lo es, sale debajo con quién la bloquea («la 4.0.0 no es compatible: botocore pide <3.0.0,>=2.1»).

Arriba, una **banda** dice cómo está todo de un vistazo: en verde si no hay vulnerabilidades conocidas, en rojo si
las hay (o si la base de vulnerabilidades no respondió: entonces el botón es *Reintentar*), en gris si nunca se ha
comprobado o se está comprobando; con cuándo se comprobó y cuántas bibliotecas, y el botón dentro. La flecha del
botón dice cada cuánto se comprueba sola y cuándo toca la siguiente, con *Cambiar la programación…*. Debajo, **una sola
tabla** con el **tipo** de cada biblioteca (Python o JavaScript), por estados, cada uno con su fila de título: *Con
vulnerabilidades*, *Con versión nueva* y *Al día*; la versión más nueva, cuando la hay, sale resaltada. La columna **Origen** dice de dónde viene cada una, y así si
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
(JavaScript) y las que nadie pide. Cada rama dice cuántas tiene dentro y cuántas con versión nueva o vulnerabilidades;
una biblioteca que piden varias sale entera una vez y en las demás ramas como *ya arriba* o *más abajo* (al pulsarlo,
lleva a ella). Los filtros dejan solo lo que lleva a lo filtrado, y el buscador, lo que se llama así. La vista
**Diagrama** dibuja todas desde StorageWeb (y las herramientas de desarrollo y las que nadie pide), cada una en la
columna de su camino más largo; las flechas que llevan a algo con versión nueva o vulnerabilidades salen de su color.
Con un filtro (no *Todas*) solo salen las que lo tienen y su camino desde StorageWeb. Al pasar el ratón por una se
ven solo sus flechas; al pulsarla, su diagrama. Una con vulnerabilidades sale muy marcada (la alerta, borde rojo y
halo); una con solo una versión nueva, con su flecha naranja. Encima, *Mostrar:* enciende o apaga lo de StorageWeb, lo
de desarrollar y lo que nadie pide; *Ampliar* lo pone en toda la ventana (Esc lo devuelve); lo que muevas se
recuerda y *Recolocar* lo devuelve a su sitio; *Horizontal* / *Vertical* cambia la orientación (se recuerdan), y *Desplegar todo* / *Plegar todo* y el
botón de cada caja pliegan lo que cuelga de ella. Cuando el filtro deja fuera lo que cuelga de una caja, sale «…».
En los dos diagramas las cajas se arrastran (y sus flechas las siguen) y arrastrando el fondo se desplaza. Se filtra con *Todas*, *Con una versión más nueva* y *Con
vulnerabilidades* (estas dos se combinan y vienen encendidas de serie; se recuerda en el navegador); si no queda
ninguna, solo un aviso, sin tabla vacía. **Comprobar ahora** la hace en segundo plano con una barra de progreso: *Seguir en segundo plano* cierra la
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
