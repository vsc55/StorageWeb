"""Registro de los campos de configuración: un solo sitio por campo.

Cada :class:`Field` dice qué es el campo (``doc``, para la referencia generada), cómo se llama en la
web (``label``, el mismo texto que su formulario), en qué página de la administración se edita
(``page``, una clave de ``web/nav.py``) y con qué otras palabras se busca (``words``, buscador Ctrl+K).

Añadir o cambiar un campo de configuración: ``defaults.py`` (valor), ``loader.py`` (validación), este
registro y la plantilla de su página. Los de ``auth.<método>`` los declara su proveedor
(``providers/<método>/``; ver ``settings/auth_methods.py``).
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from ..i18n import _, _l
from .defaults import PERMISSIONS, SECRET_PATHS


@dataclass(frozen=True)
class Field:
    doc: str
    label: object = None
    page: str = ""
    words: str = ""
    form: object = None  # valor → texto del formulario, si no basta con el general (form_value)
    managed: bool = False  # lo escribe StorageWeb, no la persona: en la web, solo lectura (sin «cambiado» ni Restablecer)
    tip: object = None     # cómo se ve y se usa en su página (solo en la ⓘ: la referencia habla de config.json)


FIELDS: dict[str, Field] = {
    "app_name": Field(
        doc="Nombre que se muestra en la cabecera y en el título de las páginas.",
        label=_l("Application name"),
        page="general",
        words="nombre aplicación título name title"),
    "default_locale": Field(
        doc=("Idioma por defecto de la interfaz (`es`, de serie, o `en`) cuando el usuario no ha elegido uno y el "
             "navegador no indica ninguno disponible."),
        label=_l("Default language"),
        page="general",
        words="idioma español inglés language locale"),
    "default_theme": Field(
        doc=("Tema de la web para quien no ha elegido uno en su menú o en su perfil (también la pantalla de entrada): "
             "`system` (el del sistema operativo de quien la ve, de serie), `light` (claro) o `dark` (oscuro)."),
        label=_l("Default theme"),
        page="appearance",
        words="tema claro oscuro modo noche apariencia colores theme dark light mode"),
    "timezone": Field(
        doc=("La zona horaria de StorageWeb, como nombre IANA (`Europe/Madrid`, `America/Mexico_City`, `UTC`); de "
             "serie, `Europe/Madrid`. Vacía = la del sistema (en Docker o con systemd, la variable `TZ`). En ella se "
             "enseñan las fechas de la web (se guardan en UTC; las exportaciones a CSV, en UTC) y van las tareas de "
             "mantenimiento a una hora (`maintenance.schedule_at`)."),
        label=_l("Time zone"),
        page="general",
        words="zona horaria hora timezone tz utc horario región"),
    "tables.page_sizes": Field(
        doc="Lo que se puede elegir en *Por página* de las listas que van por páginas (la auditoría, *Recientes*): de "
            "1 a 12 números entre 1 y 1000, siempre en orden. Lo que elige cada persona se recuerda.",
        label=_l("«Per page» options"),
        page="appearance",
        words="por página paginación elementos registros listas tablas opciones per page pagination"),
    "tables.per_page": Field(
        doc="*Por página* de serie en esas listas, hasta que cada persona elige otro: una de las opciones de "
            "`tables.page_sizes`.",
        label=_l("«Per page» by default"),
        page="appearance",
        words="por página paginación de serie predeterminado elementos registros listas tablas per page default"),
    "server.host": Field(doc="Dirección en la que escucha el servidor. Con un proxy inverso delante, `127.0.0.1`."),
    "server.port": Field(doc="Puerto TCP de escucha."),
    "server.threads": Field(doc="Hilos de Waitress para atender peticiones en paralelo."),
    "server.behind_proxy": Field(
        doc=("Confiar en las cabeceras `X-Forwarded-*` (IP real, HTTPS, host) de un proxy inverso. Actívalo solo si "
         "hay un proxy delante.")),
    "network.public_url": Field(
        doc=("Nombre público (FQDN) por el que entran los usuarios: `files.empresa.es`, con puerto o subruta si hace"
         " falta (`files.empresa.es/archivos`). Se asume HTTPS; escribe `http://` delante solo para pruebas en "
         "local. Se usa para las URLs externas: las de vuelta de los proveedores de inicio de sesión (`/auth/oidc-<uid>/callback`, "
         "que nunca se guardan: se calculan siempre de aquí) y la de salida. Vacío = la dirección con la que entra el navegador "
         "(su host y puerto). Se puede cambiar desde la web."),
        label=_l("Name users type in the browser"),
        page="network",
        words="fqdn dominio url pública https proxy public domain"),
    "network.proxy_hops": Field(
        doc=("Con `server.behind_proxy`, número de proxies inversos encadenados delante del servicio (nginx = `1`; una "
             "CDN o un balanceador más nginx = `2`). Se confía en ese número de valores de `X-Forwarded-*`, incluido "
             "`X-Forwarded-Prefix` para servir bajo una subruta: decide qué valor de `X-Forwarded-For` es la dirección "
             "del usuario (*Red y HTTPS → Comprobar* dice si cuadra). Se puede cambiar desde la web y vale sin "
             "reiniciar; para que no se pueda, ponlo en config.json o en el entorno."),
        label=_l("Chained proxies"),
        page="network",
        words="saltos hops proxy cdn balanceador x-forwarded-for ip real"),
    "network.trusted_proxies": Field(
        doc=("Con `server.behind_proxy`, de qué direcciones o redes se aceptan las cabeceras `X-Forwarded-*`: las del "
             "proxy inverso. A quien conecte directamente desde otra dirección se le quitan, así que no puede decir "
             "que es otra IP (pasar por el propio equipo para abrir `/metrics`, o esquivar el bloqueo de intentos). "
             "De serie, el propio equipo y las redes privadas (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, "
             "`fc00::/7`), donde suele estar el proxy, también en Docker. Si el proxy está en otra red, añádela; si "
             "sabes su dirección exacta, pon solo esa. Se puede cambiar desde la web y vale sin reiniciar; para que "
             "solo quien administra el servidor pueda ampliarla, ponla en config.json o en el entorno."),
        label=_l("Trusted proxies"),
        page="network",
        words="proxies de confianza redes x-forwarded cabeceras falsear ip trusted"),
    "server.instance_id": Field(
        doc=("Identificador de este servidor, el mismo aunque cambien su dirección o su puerto: la extensión de VS Code "
             "lo usa para saber si una dirección nueva es el mismo servidor (y seguir donde lo dejó) o es otro (y "
             "empezar de cero preguntando antes de tocar nada). Va en cada respuesta de la unidad de red "
             "(`X-StorageWeb-Server`). Vacío = se genera uno al azar la primera vez y se guarda en la base de datos "
             "(viaja con las copias de seguridad). Si se pone: de 8 a 64 letras, números, `.`, `_` o `-`; dos "
             "servidores distintos no deben compartirlo.")),
    "server.max_upload_mb": Field(
        doc=("Tamaño máximo de cada petición HTTP: cada parte de una subida y la subida clásica sin JavaScript. No "
         "limita el tamaño de los archivos (ver `storage.max_file_size_mb`).")),
    "secret_key": Field(
        doc=("Clave para firmar las cookies de sesión, de al menos 32 caracteres. Vacía = se genera y guarda en "
             "`<data_dir>/secret_key`.")),
    "data_dir": Field(doc="Carpeta de datos del servicio (base de datos, `secret_key`, copias de seguridad)."),
    "database": Field(doc="Ruta del fichero SQLite. Vacía = `<data_dir>/storageweb.db`."),
    "settings_profile": Field(
        doc=("Perfil de ajustes web: nombre del juego de ajustes guardados en la base de datos que usa esta "
         "instancia (letras, números, `_` y `-`). Varias instancias pueden compartir base de datos con ajustes "
         "distintos.")),
    "session.lifetime_hours": Field(doc="Duración de la sesión iniciada, en horas sin actividad."),
    "session.max_hours": Field(
        doc=("Lo más que dura una sesión desde que se inicia, en horas, aunque se use sin parar (1–8760; `0` = sin "
             "límite). Pasado ese tiempo hay que volver a entrar.")),
    "session.cookie_secure": Field(
        doc=("Enviar la cookie de sesión solo por HTTPS. Debe ser `true` en producción; `false` solo para pruebas en"
         " `http://localhost`.")),
    "storage.home_location_template": Field(
        doc=("Ruta de la carpeta personal dentro de la ubicación de `storage.home_location` (relativa a ella). Debe "
             "contener `{username}`. Solo se usa con una ubicación; en el disco del servidor manda `home_template`."),
        label=_l("Template inside the location"),
        page="storage",
        words="home carpeta personal plantilla ubicación almacenamiento s3 smb"),
    "storage.home_template": Field(
        doc=("Ruta de la carpeta personal en el disco del servidor (sin `storage.home_location`). Debe contener "
             "`{username}`, que se sustituye por el nombre de usuario saneado."),
        label=_l("Personal folder template"),
        page="storage",
        words="home carpeta personal plantilla"),
    "storage.create_home": Field(
        doc="Crear la carpeta personal en el primer acceso del usuario.",
        label=_l("Create the personal folder on first access"),
        page="storage",
        words="home crear"),
    "storage.allowed_folders": Field(
        doc="Carpetas del disco del servidor que se pueden usar: las carpetas compartidas y personales que están en el "
            "disco (sin ubicación de almacenamiento) tienen que estar dentro de alguna, y el botón *Examinar* de la "
            "administración solo enseña lo que hay en ellas. Rutas absolutas (las relativas, respecto al config.json). "
            "Se compara la ruta real: un enlace simbólico que sale de ellas está fuera. Una carpeta que ya existía "
            "fuera deja de abrirse («no disponible») hasta que se mueva o se añada su carpeta. Vacío = cualquiera, "
            "salvo las rutas de red (`\\\\equipo\\recurso`), que solo valen dentro de una de ellas. "
            "Para que solo lo cambie quien administra el servidor, póngase en el config.json o en una variable de "
            "entorno: así la web no lo puede ampliar.",
        label=_l("Allowed server folders"),
        page="server_folders",
        words="carpetas permitidas servidor disco base raíz límite restringir examinar allowed folders"),
    "storage.create_shares": Field(
        doc="Crear las carpetas compartidas si no existen (útil en desarrollo y Docker).",
        label=_l("Create shared folders if they do not exist"),
        page="files",
        words="compartidas crear shares"),
    "storage.show_hidden": Field(
        doc="Mostrar en la web los archivos y carpetas que empiezan por punto. La unidad de red (WebDAV) los muestra siempre.",
        label=_l("Show hidden files on the web"),
        page="appearance",
        words="ocultos punto hidden dotfiles"),
    "storage.quota_warn_percent": Field(
        doc="Desde qué porcentaje de la cuota se avisa: la barra pasa a ámbar y el Resumen lo dice (de 50 a 99).",
        label=_l("Warn from (percent of the quota)"),
        page="quotas",
        words="cuota aviso porcentaje llena casi warn percent full"),
    "storage.search_max_results": Field(
        doc="La búsqueda por nombre (web y API) para al llegar a tantos resultados (de 10 a 5000) y lo dice.",
        label=_l("Search: at most (results)"),
        page="search",
        words="buscar búsqueda resultados límite search results limit"),
    "storage.search_seconds": Field(
        doc=("Segundos como mucho que dura una búsqueda por nombre (de 1 a 120); al cumplirlos para y enseña lo que "
             "lleva. En almacenamiento remoto recorrer carpetas es lento: súbelo si hace falta."),
        label=_l("Search: at most (seconds)"),
        page="search",
        words="buscar búsqueda tiempo segundos lenta search time seconds"),
    "storage.search_max_folders": Field(
        doc="Carpetas como mucho que recorre una búsqueda por nombre (de 100 a 1 000 000).",
        label=_l("Search: at most (folders looked at)"),
        page="search",
        words="buscar búsqueda carpetas recorrer límite search folders"),
    "storage.search_engine": Field(
        doc=("Cómo busca la página Buscar: `live` (de serie) = en el momento, recorriendo las carpetas (siempre al "
             "día, más lento en carpetas grandes o remotas); `index` = en un índice de la base de datos, mucho más "
             "rápido. El índice lo rellena la tarea de mantenimiento *Índice de búsqueda* poco a poco, y lo que "
             "cambia por StorageWeb se repasa enseguida; lo cambiado directamente en el disco se ve en la vuelta "
             "siguiente. Lo que aún no está indexado se busca en el momento."),
        label=_l("Search engine"),
        page="search",
        words="buscar motor índice indexar base de datos rápido search engine index fast"),
    "storage.search_index_content": Field(
        doc=("El índice guarda también el texto de dentro de los archivos (donde se busca por contenido): buscar por "
             "contenido es inmediato, pero la base de datos crece. Apagado, el contenido se lee en el momento."),
        label=_l("The index also keeps the text inside the files"),
        page="search",
        words="índice contenido texto guardar tamaño base de datos index content text"),
    "storage.search_hashes": Field(
        doc=("Con el índice, calcular la huella (SHA-256 del contenido) de cada archivo y guardarla: encuentra "
             "**duplicados** (*Buscar → Duplicados*) y el panel de detalles del explorador la enseña para comprobar una "
             "descarga. Se vuelve a calcular cuando el archivo cambia. Primero lo que podría estar repetido (lo que "
             "comparte tamaño con otro: el principio y, si coincide, entero) y después lo demás. En el disco del "
             "servidor, todos; en una ubicación externa, solo si su ficha dice *Dentro y huella* y solo lo que podría "
             "estar repetido, porque calcularla es descargar el archivo (en el panel, *Calcular la huella* lo hace "
             "con uno)."),
        label=_l("Compute fingerprints"),
        page="search",
        words="huella hash duplicados repetidos copias sha256 fingerprint duplicates copies"),
    "storage.search_service_hashes": Field(
        doc=("Aprovechar la huella que da el propio servicio al listar, sin descargar nada: el MD5 de S3 (su ETag, si "
             "se subió de una vez) o de Azure, y la que guarda Nextcloud u ownCloud. Solo se compara con otras de su "
             "mismo tipo."),
        label=_l("Use the one of the service"),
        page="search",
        words="huella servicio md5 etag s3 azure nextcloud duplicados service hash"),
    "storage.search_hash_min_mb": Field(
        doc=("Los archivos más pequeños que esto (en MB, de 0 a 10240; de serie 0, todos) no se miran para los "
             "duplicados. Los vacíos no cuentan nunca."),
        label=_l("Minimum size (MB)"),
        page="search",
        words="huella duplicados tamaño mínimo pequeños hash minimum size"),
    "storage.search_content": Field(
        doc=("La página Buscar puede buscar también dentro de los archivos: texto, código, Word, Excel, PowerPoint, "
             "OpenDocument y, con el extra `[search]` (`pypdf`), PDF. Se lee en el momento, sin índice. En el disco "
             "del servidor, siempre; en una ubicación externa, solo si su ficha lo permite (*Buscar dentro de sus "
             "archivos*), porque leer un archivo es descargarlo."),
        label=_l("Search inside the files too"),
        page="search",
        words="buscar contenido dentro texto pdf word excel search content inside full text"),
    "storage.search_content_max_mb": Field(
        doc="Los archivos más grandes que esto (en MB, de 1 a 200) se buscan solo por el nombre.",
        label=_l("Search inside files of at most (MB)"),
        page="search",
        words="buscar contenido tamaño máximo grande search content size limit"),
    "storage.upload_stale_hours": Field(
        doc=("Horas sin actividad tras las que se descarta una subida por partes a medias (de 1 a 720): hasta entonces "
             "se puede reanudar; después se borra su `.part`."),
        label=_l("Discard unfinished uploads after (hours)"),
        page="files",
        words="subida reanudar abandonada parte part limpieza upload resume stale"),
    "storage.live_seconds": Field(
        doc=("Cada cuántos segundos (de 1 a 600) las páginas abiertas del explorador, *Recientes*, la papelera y la "
             "*Auditoría* preguntan si algo ha cambiado —por la web, la unidad de red (la extensión de VS Code), la API o un "
             "trabajo— y se ponen al día solas, sin recargar. Solo con la pestaña a la vista; si la persona está a "
             "medias de algo (elegidos, renombrando, un diálogo abierto), le avisa en vez de cambiarle la lista. "
             "La pregunta es mínima: no recorre carpetas. 0 = nunca."),
        label=_l("Keep open pages up to date (every … seconds)"),
        page="files",
        words="actualizar tiempo real en vivo solo refrescar cambios live refresh real time"),
    "storage.live_scan_seconds": Field(
        doc=("Lo que se cambia **fuera** de StorageWeb (directamente en el disco del servidor) no pasa por él: en las "
             "carpetas de disco local que alguien tiene abiertas, se comparan cada tantos segundos (de 1 a 3600) sus "
             "nombres, tamaños y fechas con los de la vez anterior. En las ubicaciones remotas (S3, SMB, SFTP…) no se "
             "hace: recorrerlas cada poco sale caro. 0 = nunca."),
        label=_l("Look for changes made outside StorageWeb (every … seconds)"),
        page="files",
        words="actualizar cambios fuera disco externo recorrer comprobar live scan outside disk changes"),
    "storage.recent_hours": Field(
        doc=("Los archivos modificados en las últimas tantas horas (de 1 a 720) llevan la marca **Reciente** en el "
             "explorador y en *Recientes*. En *Recientes*, los que alguien cambió **después** de que la persona los "
             "usara (abrir, descargar, subir o editar) llevan **Modificado después**, sea cuando sea. 0 = sin marcas."),
        label=_l("Mark files modified in the last (hours)"),
        page="appearance",
        words="reciente nuevo modificado marca cambiado últimas horas recent new modified badge"),
    "storage.page_size": Field(
        doc="Elementos de una carpeta que el explorador muestra de una vez (de 50 a 5000). Las carpetas con más se "
            "ven según `storage.listing_mode`. La API y la unidad de red siempre listan la carpeta entera.",
        label=_l("Items shown at once"),
        page="appearance",
        words="paginar paginación página miles elementos listado scroll"),
    "storage.listing_mode": Field(
        doc="Cómo se ve una carpeta con más de `storage.page_size` elementos: `scroll` (se cargan más al bajar), "
            "`pages` (por páginas, con *Anterior* y *Siguiente*) o `search` (solo los primeros; el resto, con el "
            "filtro). En los tres, el filtro de la carpeta busca entre todos sus elementos.",
        label=_l("Folders with many items"),
        page="appearance",
        words="paginar paginación páginas scroll desplazamiento cargar más buscar filtro miles"),
    "storage.browse_columns": Field(
        doc="Las columnas que ve en el explorador quien no las ha cambiado, **en su orden**: `name` (*Nombre*, que "
            "siempre se ve: si no está, va la primera), `type` (tipo), `size` (tamaño), `mtime` (modificado), "
            "`added_by` y `added_at` (quién lo subió y cuándo), `edited_by` y `edited_at` (quién lo editó y cuándo), "
            "`downloads`, `links` (compartido), `favorite` y `opened` (cuándo lo usó la persona). Cada persona las "
            "cambia para sí en *Columnas*; *Volver a las columnas de serie* vuelve a estas. "
            "Ej.: `[\"name\", \"type\", \"size\", \"mtime\"]`.",
        label=_l("Default columns of the file browser"),
        page="appearance",
        words="columnas explorador tabla orden visibles predeterminadas serie todos columns browser default"),
    "storage.browse_widths": Field(
        doc="El ancho de serie de las columnas del explorador, en píxeles (de 50 a 1200), por su clave (las de "
            "`storage.browse_columns`, y `name` para *Nombre*); las que no estén, el suyo (*Nombre*, 360). Lo que "
            "sobra de la tabla queda en un hueco al final. Cada persona puede ensancharlas para sí; *Restablecer los "
            "anchos* vuelve a estos. Ej.: `{\"name\": 420, \"mtime\": 170}`.",
        label=_l("Default widths of the columns"),
        page="appearance",
        words="ancho anchura columnas píxeles explorador predeterminado width",
        # «clave:píxeles, …» (el campo oculto de la tabla de admin/browse-defaults.js)
        form=lambda value: ", ".join(f"{k}:{v}" for k, v in (value or {}).items())),
    "storage.browse_details": Field(
        doc="Si el **panel de detalles** de la derecha del explorador empieza abierto para quien no lo ha plegado "
            "(cada persona lo pliega o abre para sí con su botón).",
        label=_l("Details panel open by default"),
        page="appearance",
        words="panel detalles derecha plegar abierto lateral explorador details panel"),
    "storage.hidden": Field(
        doc="Archivos y carpetas **ocultos para todos**: no se listan ni se pueden abrir ni crear, ni en la web ni por "
            "WebDAV ni por la API (la extensión de VS Code tampoco los sincroniza). Patrones como los de `.gitignore`, "
            "sobre la ruta dentro de cada carpeta: `Thumbs.db`, `*.tmp` (en cualquier sitio), `.git/` (solo carpetas), "
            "`/privado` (desde la raíz). Los archivos siguen en el disco. Es para no mostrar cosas (basura del sistema, "
            "carpetas técnicas), no un control de acceso: para eso, los permisos de las carpetas. La lista no se envía a "
            "los clientes.",
        label=_l("Hidden for everyone"),
        page="files",
        words="ocultar ocultos patrones ignorar gitignore excluir hidden",
        form=lambda value: "\n".join(value or ())),          # un patrón por línea (la lista de etiquetas data-list="pattern")
    "storage.home_quota_mb": Field(
        doc="Cuota por defecto de las **carpetas personales**, en MB; `0` = sin cuota. Cada usuario puede tener otra "
            "en su ficha, y cada grupo una para sus miembros (`storage.group_quotas`).",
        label=_l("Quota of personal folders (MB)"),
        page="quotas",
        words="cuota espacio limite quota personal"),
    "storage.group_quotas": Field(
        doc="Cuota de la carpeta personal de los miembros de cada grupo, en MB, por el **identificador del grupo** (su "
            "uid, el que se copia en su ficha): `{\"3f2c9a8e-…\": 5120}`. Si alguien está en varios, la mayor (`0` = sin cuota gana). La del propio usuario manda sobre la de sus grupos. Se edita en la "
            "ficha de cada grupo (se guarda en el grupo); la de un grupo puesta aquí en config.json no se puede "
            "cambiar desde la web.",
        label=_l("Personal folder quota of the members (MB)"),
        page="quotas",
        words="cuota grupo miembros quota group"),
    "storage.quota_enforce": Field(
        doc="Si las cuotas **impiden escribir**: lo que no quepa no se puede subir, copiar ni mover (web, API y "
            "unidad de red responden 507). `false` = solo avisan (a partir del 90 % y al superarla).",
        label=_l("Block uploads that do not fit in the quota"),
        page="quotas",
        words="cuota bloquear impedir subir quota enforce block"),
    "storage.max_file_size_mb": Field(
        doc="Tamaño máximo por archivo en MB; `0` = sin límite.",
        label=_l("Maximum size per file (MB)"),
        page="files",
        words="tamaño límite subida upload size limit"),
    "storage.home_location": Field(
        doc=("Ubicación de `storage.locations` (su `uid`) donde están las carpetas personales. Vacía = el disco "
             "del servidor (con `home_template`); con una ubicación, la ruta dentro de ella es "
             "`home_location_template`."),
        label=_l("Where personal folders live"),
        page="storage",
        words="ubicación almacenamiento s3 smb nas carpetas personales home"),
    "storage.locations": Field(
        doc="Almacenamientos externos, que eligen las carpetas por su `uid` (ver *Tipos de ubicación*, abajo). Los "
            "de config.json o del entorno se ven en la web de solo lectura, junto a los creados desde la web (que "
            "se guardan en su propia tabla).",
        label=_l("Storage locations"),
        page="locations",
        words="almacenamiento externo s3 smb nas minio bucket samba windows ubicación"),
    "storage.locations[].uid": Field(
        doc="Identificador: un UUID (p. ej. `3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19`; en la web se crea solo, y la ⓘ "
            "de cualquier campo de una ubicación nueva trae uno de ejemplo). Las carpetas, las carpetas personales y "
            "la copia fuera se refieren a ella por él; no cambia nunca, y una ubicación nueva nunca hereda nada de "
            "una borrada (su última prueba, su espacio, su estado).", page="locations"),
    "storage.locations[].label": Field(doc="Nombre visible (obligatorio): lo que ve la gente. Se puede cambiar.",
                                       page="locations"),
    "storage.locations[].description": Field(
        doc="Descripción opcional, para quien administra: para qué es, quién la gestiona… (hasta 300 caracteres). "
            "Se ve en la lista de ubicaciones.", page="locations"),
    "storage.locations[].type": Field(doc="Tipo de almacenamiento; sus opciones, en la tabla de su tipo (abajo).",
                                      page="locations"),
    "storage.locations[].search": Field(
        doc=("Qué busca en esta ubicación la página Buscar (y el índice): `off` = nada (sus carpetas no salen en "
             "las búsquedas); `names` (de serie) = el nombre, el tamaño y la fecha, que es solo listar; `content` = "
             "también lo de dentro de los archivos, que es descargarlos (tráfico y, en S3 o Azure, coste); `hash` = "
             "lo mismo y, además, la huella de los que comparten tamaño con otro, para encontrar duplicados "
             "(`storage.search_hashes`)."),
        label=_l("What the search looks at"),
        page="locations",
        words="buscar contenido dentro nombres índice descargar search content names index"),
    "storage.locations[].quota_exempt": Field(
        doc="Sus carpetas no tienen cuota ni se mide su uso (un bucket que ya limita el proveedor, un NAS con sus "
            "cuotas). Por defecto, `false`.", page="locations"),
    "storage.locations[].windows_server": Field(
        doc="El servidor es Windows (SFTP, FTP, WebDAV): se rechazan los nombres que Windows no acepta tal cual. "
            "Por defecto, `false`.", page="locations"),
    "storage.locations[].low_space_percent": Field(
        doc="Con menos de este % libre, el *Resumen* (y las notificaciones) avisan de que queda poco espacio, si el "
            "tipo lo dice (SMB, SFTP, WebDAV). De `0` (nunca) a `99`; por defecto, `10`.", page="locations"),
    "storage.shares": Field(
        doc="Lista de carpetas compartidas (ver los campos de cada elemento abajo). Las de config.json o del "
            "entorno se ven en la web de solo lectura, junto a las creadas desde la web (que se guardan en su propia "
            "tabla); si un nombre está en los dos sitios, manda config.json.",
        label=_l("Shared folders"),
        page="folders"),
    "storage.shares[].name": Field(
        doc="Identificador en la URL (`/f/<name>/`): letras, números, `_` y `-`. `home` está reservado.",
        page="folders"),
    "storage.shares[].label": Field(doc="Nombre visible. Por defecto, `name`.", page="folders"),
    "storage.shares[].location": Field(
        doc=("Ubicación de `storage.locations` (su `uid`) donde está la carpeta (S3, SMB). Vacía = el disco del "
             "servidor (también lo montado en él: NFS, SMB/CIFS…)."),
        page="folders"),
    "storage.shares[].path": Field(
        doc=("En el disco: ruta en el servidor (relativa = respecto a la carpeta del `config.json`). En una "
             "ubicación: ruta dentro de ella (vacía = su raíz)."),
        page="folders"),
    "storage.shares[].quota_mb": Field(
        doc="Cuota de la carpeta compartida en MB; `0` o ausente = sin cuota. Solo avisa.", page="folders"),
    "storage.shares[].trash": Field(
        doc=("Papelera en esta carpeta (con `trash.enabled`): lo borrado se puede restaurar. `false` = lo que se "
             "borra aquí se elimina para siempre al momento. Por defecto, `true`."),
        page="folders"),
    "storage.shares[].read_only": Field(
        doc="Solo lectura: únicamente se permite descargar, también a los administradores.",
        page="folders"),
    "storage.shares[].users": Field(doc='Usuarios con acceso; `["*"]` = todos.', page="folders"),
    "storage.shares[].read_only_users": Field(
        doc=("Usuarios de `users` que solo pueden leer; `\"*\"` = todos los que entran por `[\"*\"]`. Quien entra "
         "también por un grupo con escritura puede escribir."),
        page="folders"),
    "storage.shares[].groups": Field(
        doc=("Grupos con acceso: identificador (uid) de un grupo de *Personas → Grupos* —el de su ficha; el de "
         "*Administradores* es siempre `00000000-0000-5000-8000-000000000001`—, o el identificador externo de uno "
         "que llega de un proveedor aunque no esté dado de alta (grupo del sistema con PAM, Object ID o App Role de "
         "Entra ID). Un uid del rango reservado `00000000-0000-…` que no sea de serie es un error."),
        page="folders"),
    "storage.shares[].read_only_groups": Field(
        doc=("Grupos de `groups` que solo pueden leer (los edita la matriz de accesos). Quien entra también por otro"
         " grupo o por `users` con escritura puede escribir."),
        page="folders"),
    "permissions.user.upload": Field(doc="El rol `user` puede subir archivos.", page="permissions"),
    "permissions.user.download": Field(doc="El rol `user` puede descargar archivos.", page="permissions"),
    "permissions.user.mkdir": Field(doc="El rol `user` puede crear carpetas.", page="permissions"),
    "permissions.user.rename": Field(doc="El rol `user` puede renombrar archivos y carpetas.", page="permissions"),
    "permissions.user.delete": Field(doc="El rol `user` puede eliminar archivos y carpetas.", page="permissions"),
    "permissions.user.edit": Field(doc="El rol `user` puede editar archivos de texto en el navegador (desde el visor).",
                                   page="permissions"),
    "permissions.user.trash": Field(
        doc=("El rol `user` puede ver la **papelera**: lo borrado en su carpeta personal y lo que borró él mismo en "
             "las compartidas, con restaurar y eliminar para siempre. Apagado de serie: sin él, solo los "
             "administradores ven y restauran (la papelera funciona igual: todo borrado se puede recuperar)."),
        page="permissions"),
    "permissions.user.quarantine": Field(
        doc=("Descargar lo que *Seguridad → Integridad* tiene **en cuarentena**, para analizarlo. Solo cuenta para "
             "administradores, y un administrador no lo tiene por serlo: se le da con un rol que lo lleve (el de serie "
             "*Analista de cuarentena*) en uno de sus grupos. En el rol `user` no sirve de nada."),
        page="permissions"),
    "permissions.default_role": Field(
        doc=("El rol de las **cuentas nuevas**: las que se dan de alta desde la web o con `storageweb-admin "
             "user-add` sin `--role`, las importadas y las que crea un método de inicio de sesión al entrar si el suyo "
             "(Entra ID: *Rol de los usuarios nuevos*) está vacío. `user`, `admin` o la clave de un rol propio "
             "(*Acceso → Roles*). Las cuentas que ya existen no cambian."),
        label=_l("Role of new accounts"),
        page="permissions",
        words="rol por defecto cuentas nuevas alta usuarios nuevos default role"),
    "permissions.user.share": Field(doc=("El rol `user` puede crear **enlaces para compartir** con gente de fuera "
                                         "(ver `sharing.*`). Apagado de serie."), page="permissions"),
    "trash.enabled": Field(
        doc=("**Papelera**: borrar (web, unidad de red, VS Code) mueve el archivo o la carpeta a la papelera de esa "
             "carpeta de StorageWeb (`.sw-trash/`, en el mismo almacenamiento, invisible) y se puede restaurar. "
             "Apagado, borrar elimina para siempre al momento (lo que ya estaba en la papelera se queda y caduca). "
             "Quién la ve: el permiso *Ver la papelera* del rol; los administradores, todas."),
        label=_l("Trash"),
        page="trash",
        words="papelera borrar recuperar restaurar deshacer eliminados recycle bin trash undelete"),
    "trash.home": Field(
        doc=("Papelera en las carpetas personales. Cada carpeta compartida tiene la suya en su ficha "
             "(`storage.shares[].trash`)."),
        label=_l("Trash in personal folders"),
        page="trash",
        words="papelera carpeta personal home"),
    "trash.counts_quota": Field(
        doc=("Lo que está en la papelera cuenta para la cuota de la carpeta. Apagado de serie: borrar libera la "
             "cuota al momento y restaurar necesita que quepa."),
        label=_l("The trash counts for the quota"),
        page="trash",
        words="papelera cuota espacio contar quota"),
    "trash.replaced_folders": Field(
        doc=("Una **carpeta sustituida** al mover o copiar encima de ella por la unidad de red o VS Code (*Reemplazar*, "
             "`Overwrite: T`) va a la papelera, con todo lo que tenía dentro. Apagado, se elimina para siempre. Los "
             "archivos que se sobrescriben (subir o guardar encima, mover o copiar un archivo encima de otro) no van "
             "nunca. Encendido de serie."),
        label=_l("Replaced folders go to the trash"),
        page="clients",
        words="papelera sustituir reemplazar sobrescribir carpeta mover copiar webdav overwrite"),
    "integrity.watch_outside": Field(
        doc=("Avisar de lo que cambia **fuera de StorageWeb**: un archivo que el índice de búsqueda ve cambiado (otro "
             "tamaño, fecha o marca) sin que pasara por la web, la unidad de red, la API o la sincronización. Sale en "
             "*Seguridad → Integridad* para revisarlo, en la auditoría (`integrity_changed`) y en las notificaciones. "
             "Necesita el índice (`storage.search_engine = index`)."),
        label=_l("Warn about what changes outside StorageWeb"),
        page="integrity",
        words="integridad cambiado fuera modificado sin autorización segundo plano integrity outside tamper"),
    "integrity.verify": Field(
        doc=("Verificar la integridad: la tarea *Verificar integridad* vuelve a leer cada archivo y lo compara con su "
             "huella guardada. Si el contenido cambió pero el tamaño y la fecha no, es corrupción del disco o una "
             "manipulación que ocultó la fecha (`integrity_mismatch`). En el disco del servidor y en las ubicaciones "
             "con *Dentro y huella*."),
        label=_l("Verify the integrity"),
        page="integrity",
        words="integridad verificar comprobar huella corrupción disco bitrot verify checksum"),
    "integrity.block": Field(
        doc=("Poner en cuarentena lo cambiado o aparecido fuera de StorageWeb, o con la integridad dañada, hasta que un "
             "administrador lo libere (*Es correcto*): nadie, tampoco un administrador, lo puede abrir, descargar, "
             "editar, mover, copiar, renombrar ni borrar, ni por la web, ni por la unidad de red, la API, VS Code o un "
             "enlace compartido."),
        label=_l("Block it until an administrator releases it"),
        page="integrity",
        words="integridad bloquear cuarentena liberar descargar block quarantine release"),
    "integrity.mass_alert": Field(
        doc=("Avisar de un **cambio masivo**: muchos archivos de una carpeta cambiados, creados o borrados fuera de "
             "StorageWeb en poco tiempo (`integrity.mass_files` en `integrity.mass_minutes`), como hace un ransomware al "
             "cifrar. Aviso crítico en el Resumen y en *Integridad* (`integrity_mass_change`)."),
        label=_l("Warn about a mass change"),
        page="integrity",
        words="integridad masivo ransomware cifrado aviso crítico mass change encrypt"),
    "integrity.mass_files": Field(
        doc="Cambio masivo: cuántos archivos cambiados fuera de StorageWeb (de 10 a 1 000 000)…",
        label=_l("Mass change: files"),
        page="integrity",
        words="integridad masivo umbral archivos mass threshold files"),
    "integrity.mass_minutes": Field(
        doc="… en cuántos minutos (de 10 a 1440; se cuenta por trozos de 10 minutos).",
        label=_l("Mass change: in minutes"),
        page="integrity",
        words="integridad masivo umbral minutos mass threshold minutes"),
    "advisories.min_days": Field(
        doc=("Cuántos días (de 0 a 365) tiene que llevar publicada una versión para recomendarla. En "
             "*Vulnerabilidades*, una versión nueva más reciente va a *Esperando*, con su barra de madurez y el día en "
             "que estará lista; si entre la instalada y ella hay otra que ya los cumple, va a *Listas para "
             "actualizar* con esa. Una versión maliciosa suele detectarse y retirarse en los primeros días. 0 = "
             "cualquiera. Se aplica desde la siguiente comprobación. Es el mismo plazo que usan `tools/deps.py` y "
             "`tools/vendor.py` (`--min-days`)."),
        label=_l("Recommend versions published at least (days)"),
        page="vulnerabilities",
        words="vulnerabilidades versión nueva reciente días publicada madura recomendada min days"),
    "advisories.history_days": Field(
        doc=("Cuántos días (de 0 a 3650) se guarda el historial de las comprobaciones de vulnerabilidades: lo que "
             "dibuja la pestaña *Estado* (las cifras, los gráficos y lo que ha pasado). Por cada comprobación, sus "
             "cifras y qué bibliotecas estaban instaladas en qué versión, listas, esperando o con vulnerabilidades "
             "(unos pocos KB). 0 = sin historial (se borra el que hubiera)."),
        label=_l("Keep the history of checks (days)"),
        page="vulnerabilities",
        words="vulnerabilidades historial evolución estado comprobaciones conservar días"),
    "integrity.cycle_days": Field(
        doc=("Cada cuántos días (de 1 a 3650) se vuelve a comprobar cada archivo: la tarea comprueba en cada ejecución "
             "los que hace más que no se comprueban, hasta dar la vuelta completa en este tiempo."),
        label=_l("Full round in (days)"),
        page="integrity",
        words="integridad vuelta completa días ciclo verify cycle days"),
    "integrity.run_minutes": Field(
        doc="Lo que dura como mucho cada ejecución de *Verificar integridad* (de 1 a 600 minutos); sigue en la siguiente.",
        label=_l("Each run, at most (minutes)"),
        page="integrity",
        words="integridad tiempo ejecución minutos verify budget"),
    "integrity.exclude": Field(
        doc=("Lo que no se vigila: rutas o patrones que cambian otros programas a propósito (una sincronización, un "
             "cálculo que deja sus resultados en una carpeta, una copia que se restaura cada noche), con la sintaxis de "
             "`.gitignore` como *Ocultos para todos*. Valen dentro de cada carpeta (`*.tmp`, `build/`) o con la "
             "carpeta de StorageWeb delante, por su nombre o su nombre visible (`Proyectos/resultados/`)."),
        label=_l("Do not watch"),
        page="integrity",
        words="integridad excluir no vigilar rutas patrones programa externo exclude ignore"),
    "trash.keep_days": Field(
        doc=("Días que se conserva lo borrado antes de que la limpieza (cada hora) lo elimine para siempre; `0` = sin "
             "límite de días."),
        label=_l("Keep deleted items (days)"),
        page="trash",
        words="papelera días conservar retención caducar limpieza"),
    "trash.max_percent": Field(
        doc=("Tamaño máximo de la papelera de cada carpeta, en % de su cuota (sin cuota, del tamaño de su "
             "almacenamiento si se sabe: no en S3 ni Azure). Al pasarse, la limpieza elimina lo más antiguo. `0` = sin "
             "este límite."),
        label=_l("Largest trash (percent)"),
        page="trash",
        words="papelera tamaño máximo porcentaje límite espacio"),
    "trash.max_mb": Field(
        doc=("Tamaño máximo de la papelera de cada carpeta en MB; al pasarse, la limpieza elimina lo más antiguo. "
             "`0` = sin este límite. Con los tres límites a `0`, no se elimina nada solo."),
        label=_l("Largest trash (MB)"),
        page="trash",
        words="papelera tamaño máximo mb límite espacio"),
    "sharing.links": Field(
        doc=("Enlaces para compartir un archivo o una carpeta con gente sin cuenta (`/s/<token>`): con caducidad, "
             "contraseña opcional y límite de descargas, o un **buzón** para que suban archivos. Los crea quien tenga "
             "el permiso *Compartir con enlaces* (los administradores siempre). Apagado, ninguno funciona (ni los ya "
             "creados) y no se pueden crear."),
        label=_l("Share links"),
        page="sharing",
        words="enlaces compartir fuera público externo link share anonymous"),
    "sharing.default_days": Field(
        doc="Cuántos días dura un enlace si quien lo crea no elige otra cosa (de `1` a `3650`).",
        label=_l("Days a link lasts by default"),
        page="sharing",
        words="enlaces caducidad días"),
    "sharing.max_days": Field(
        doc=("Lo máximo que puede durar un enlace, en días (de `0` a `3650`); `0` = sin máximo, y entonces se pueden "
             "crear enlaces que no caducan."),
        label=_l("Days a link can last at most"),
        page="sharing",
        words="enlaces caducidad máximo días"),
    "sharing.require_password": Field(
        doc="Exigir contraseña a todos los enlaces nuevos (los ya creados no cambian).",
        label=_l("Require a password for every link"),
        page="sharing",
        words="enlaces contraseña obligatoria"),
    "sharing.keep_days": Field(
        doc=("Días que se conservan los enlaces **quitados o caducados** (siguen en la lista, con los filtros "
             "*Quitados* y *Caducados*) antes de que la limpieza diaria borre su fila; `0` = nunca se borran. Su "
             "historial no se borra con ellos: sigue `sharing.history_days` y se ve en el filtro *Borrados*."),
        label=_l("Keep removed or expired links (days)"),
        page="sharing",
        words="enlaces conservar quitados caducados borrar limpieza días retención"),
    "sharing.history_days": Field(
        doc=("Días que se conserva el **historial** de los enlaces (cada visita, descarga, subida, contraseña "
             "equivocada… con su IP y navegador); `0` = lo mismo que la auditoría (`maintenance.audit_retention_days`). "
             "Con un número, no puede ser menor que `sharing.keep_days`: un enlace no se queda sin su historial."),
        label=_l("Keep the history of the links (days)"),
        page="sharing",
        words="enlaces historial actividad trazabilidad conservar retención días ip navegador"),
    "sharing.upload_links": Field(
        doc=("Permitir **buzones**: enlaces a una carpeta para que alguien de fuera suba archivos sin ver lo que hay "
             "(necesitan además poder subir a esa carpeta)."),
        label=_l("Allow drop boxes (upload links)"),
        page="sharing",
        words="buzón subir enlace recibir archivos upload drop box"),
    "security.max_login_failures": Field(
        doc=("Intentos fallidos desde una misma **IP** (contraseñas, códigos de la verificación en dos pasos, "
             "contraseñas de enlaces) antes de bloquearla `security.lockout_minutes`."),
        label=_l("Failed attempts from one address before locking it"),
        page="security",
        words="intentos fallidos contraseña bloqueo ip"),
    "security.account_lockout_failures": Field(
        doc=("Intentos fallidos contra una misma **cuenta** (desde cualquier IP) antes de bloquearla "
             "`security.lockout_minutes`. Antes de llegar, los dos primeros no cuentan y desde el tercero cada uno "
             "obliga a esperar el doble que el anterior (1 s, 2 s, 4 s… hasta 1 minuto) antes de poder intentarlo "
             "otra vez: quien prueba contraseñas desde muchas IPs va a un intento por minuto, y nadie deja fuera a "
             "una persona con unas pocas contraseñas malas."),
        label=_l("Failed attempts on one account before locking it"),
        page="security",
        words="intentos fallidos cuenta bloqueo esperar retraso fuerza bruta lockout"),
    "security.account_free_failures": Field(
        doc=("Fallos contra una cuenta que **no hacen esperar** (de 0 a 100): desde el siguiente, cada uno obliga a "
             "esperar el doble que el anterior antes de otro intento, empezando por 1 segundo. `0` = desde el "
             "primero. 2 de serie: equivocarse un par de veces escribiendo no hace esperar a nadie."),
        label=_l("Failed attempts on one account without waiting"),
        page="security",
        words="intentos fallidos cuenta libres esperar retraso"),
    "security.account_max_wait_seconds": Field(
        doc=("La **espera más larga** entre intentos contra una cuenta, en segundos (de 1 a 3600): las esperas se "
             "doblan (1 s, 2 s, 4 s…) hasta llegar a ella y siguen así hasta el bloqueo "
             "(`security.account_lockout_failures`). Es el ritmo máximo de quien prueba contraseñas de una cuenta "
             "desde muchas IPs: con 60 (de serie), un intento por minuto."),
        label=_l("Longest wait between attempts on one account (seconds)"),
        page="security",
        words="intentos fallidos cuenta espera máxima segundos retraso"),
    "security.lockout_minutes": Field(
        doc="Duración del bloqueo tras demasiados intentos fallidos, en minutos.",
        label=_l("Lockout minutes"),
        page="security",
        words="bloqueo minutos lockout"),
    "security.ipban_enabled": Field(
        doc=("Bloquear automáticamente las IPs con muchas infracciones (contraseñas erróneas, CSRF no válido, tokens"
         " de API no válidos). Las direcciones de loopback y las de la lista blanca nunca se bloquean."),
        label=_l("Block addresses with many offenses"),
        page="security",
        words="ip bloqueo automático ban infracciones"),
    "security.ipban_threshold": Field(
        doc="Infracciones que bloquean una IP.",
        label=_l("Offenses"),
        page="security",
        words="ip bloqueo infracciones umbral"),
    "security.ipban_window_minutes": Field(
        doc="Ventana en la que se cuentan las infracciones, en minutos.",
        label=_l("In (minutes)"),
        page="security"),
    "security.ipban_minutes": Field(
        doc="Duración del bloqueo automático, en minutos; `0` = hasta que un admin lo quite.",
        label=_l("Block for (minutes)"),
        page="security",
        words="ip bloqueo duración"),
    "security.ipban_escalate": Field(
        doc=("Reincidentes: cada bloqueo automático de la misma dirección en 30 días dura más que el anterior: la "
             "duración de serie, luego 1 día, 1 semana y para siempre. Nunca con una dirección compartida "
             "(`security.ipban_shared_accounts`): una oficina detrás de una sola dirección no acaba bloqueada para "
             "siempre por los despistes de unos pocos."),
        label=_l("Longer blocks for repeat offenders"),
        page="security",
        words="reincidentes repetidores escalado bloqueo más largo"),
    "security.ipban_names_threshold": Field(
        doc=("Probar muchos nombres: con tantos nombres **que no existen** desde una misma dirección en "
             "`security.ipban_names_window_minutes`, se bloquea (adivinar cuentas, o probar una contraseña en "
             "muchas). Solo cuentan los que no existen, y nunca con una dirección compartida. `0` = no."),
        label=_l("Different names that do not exist"),
        page="security",
        words="nombres distintos adivinar cuentas spraying"),
    "security.ipban_names_window_minutes": Field(
        doc="La ventana, en minutos, de `security.ipban_names_threshold`.",
        label=_l("In (minutes)"),
        page="security",
        words="nombres ventana minutos"),
    "security.ipban_trap_names": Field(
        doc=("Nombres trampa: nombres que nadie usa aquí (`admin`, `root`, `test`…). Si no existe una cuenta con "
             "ese nombre, la dirección que lo intente queda bloqueada al momento; desde una dirección compartida, "
             "cuenta como una falta más. Uno por línea, sin distinguir mayúsculas."),
        label=_l("Trap names"),
        page="security",
        words="nombres trampa admin root honeypot"),
    "security.ipban_shared_accounts": Field(
        doc=("Una dirección desde la que entraron bien al menos tantas personas distintas en los últimos 7 días es "
             "compartida (una oficina, una VPN): no se le aplican los reincidentes, probar muchos nombres ni los "
             "nombres trampa, solo el bloqueo normal. `0` = ninguna es compartida."),
        label=_l("A shared address: people who signed in from it (7 days)"),
        page="security",
        words="compartida oficina vpn nat falsos positivos"),
    "security.api_tokens": Field(
        doc="Permitir tokens de API personales (`Authorization: Bearer sw_…`) para scripts.",
        label=_l("Allow personal API tokens"),
        page="clients",
        words="api tokens scripts"),
    "security.webdav": Field(
        doc=("Unidad de red: servidor WebDAV en `/dav/` (Windows, macOS, Linux, rclone…). Se entra con el nombre "
             "de usuario y un token de API como contraseña. Necesita `api_tokens` salvo que se admita la "
             "contraseña de la cuenta."),
        label=_l("Network drive (WebDAV)"),
        page="clients",
        words="webdav unidad red network drive dav rclone mapear windows finder"),
    "security.api_explorer": Field(
        doc=("El **explorador de la API** en `/api/v1/docs`: cada operación con sus parámetros, sus respuestas, "
             "ejemplos para copiar (curl, Python, JavaScript, PHP…) y un botón para **probarla** contra este servidor "
             "con un token o con la propia sesión. Solo para quien ha iniciado sesión; lo que se prueba tiene los "
             "permisos de quien lo prueba. Apagado, la dirección da 404."),
        label=_l("API explorer"),
        page="clients",
        words="api explorador documentación probar swagger openapi scalar"),
    "security.admin_tokens": Field(
        doc=("Tokens de API de alcance **administración**: con uno, un programa usa la API de administración "
             "(`/api/v1/admin`: usuarios, grupos, roles, carpetas compartidas, sesiones, bloqueos de IP, auditoría, "
             "mantenimiento, copias y ajustes). **Apagado de serie.** Solo los crean administradores, duran como mucho "
             "30 días, piden confirmar la verificación en dos pasos si la tienen, valen solo desde "
             "`security.admin_token_networks` si se ponen redes, y el Resumen avisa mientras haya alguno. Apagarlo "
             "deja sin valor los que existan para la administración (siguen valiendo para los archivos)."),
        label=_l("Allow administration API tokens"),
        page="clients",
        words="token api administración admin automatizar scim"),
    "security.admin_token_networks": Field(
        doc=("Desde qué direcciones o redes (CIDR) valen los tokens de administración; vacío = desde cualquiera. Desde "
             "otra, `403` con el motivo `network_not_allowed`. Pon aquí el servidor o la red desde la que se automatiza."),
        label=_l("Networks allowed for administration tokens"),
        page="clients",
        words="token administración redes ip permitidas cidr"),
    "security.api_token_max_days": Field(
        doc=("Días como mucho que puede durar un token de API; `0` = sin límite (se pueden crear sin caducidad). "
             "Con un límite no se pueden crear sin caducidad ni más largos, al rotarlos o conectar una aplicación se "
             "recortan, y los que ya existen dejan de valer al cumplir ese tiempo desde que se crearon."),
        label=_l("Longest API token lifetime (days)"),
        page="clients",
        words="tokens caducidad máximo días política expiry lifetime"),
    "security.api_token_unused_days": Field(
        doc=("Días sin usarse tras los que el Resumen avisa de los tokens de API que siguen valiendo (mejor "
             "revocarlos: si uno se filtra, sigue funcionando). `0` = sin aviso; de 0 a 3650."),
        label=_l("Warn about tokens unused for (days)"),
        page="clients",
        words="tokens sin usar aviso revocar días unused"),
    "security.api_token_max_scope": Field(
        doc=("Lo más que puede pedir un token personal o el de una aplicación conectada (VS Code): `write` (lectura y "
             "escritura, de serie) o `read` (solo listar y descargar: nadie crea uno que suba, mueva o borre; una "
             "aplicación que pide escribir recibe uno de lectura). Los que ya existen no cambian; los de "
             "administración, aparte."),
        label=_l("What personal tokens can ask for"),
        page="clients",
        words="tokens alcance lectura escritura solo lectura scope read write"),
    "security.api_tokens_per_user": Field(
        doc=("Cuántos tokens vigentes puede tener cada persona a la vez (los personales y los de las aplicaciones "
             "conectadas; los de administración, aparte). Al llegar, tiene que revocar uno para crear otro. `0` = sin "
             "límite."),
        label=_l("Tokens per person, at most"),
        page="clients",
        words="tokens máximo por persona límite cuántos"),
    "security.api_token_mfa": Field(
        doc=("Pedir la **verificación en dos pasos** para crear o rotar un token personal, a quien la tiene (como ya se "
             "pide para los de administración): una sesión abierta en un equipo ajeno no basta para sacar un token."),
        label=_l("Ask for the two-step verification to create one"),
        page="clients",
        words="tokens verificación dos pasos mfa crear rotar"),
    "security.app_connect": Field(
        doc=("Conectar una aplicación **desde el navegador** (`/connect/<aplicación>`: la extensión de VS Code abre "
             "esta web, la persona inicia sesión y vuelve con un token de lectura y escritura). Apagado, la página da "
             "404 y la aplicación se conecta con un token hecho a mano. Entrar con la cuenta de Windows es aparte "
             "(`desktop_sign_in` de un Entra ID en `auth.oidc.providers`)."),
        label=_l("Connect from the browser"),
        page="clients",
        words="conectar aplicación navegador vscode visual studio code connect"),
    "security.webdav_read_only": Field(
        doc=("La unidad de red **solo para ver y descargar**: subir, crear carpetas, renombrar, mover, copiar y borrar "
             "se rechazan (`403`, motivo `read_only`) para todos. La web sigue igual."),
        label=_l("Read only for everyone"),
        page="clients",
        words="webdav unidad red solo lectura read only"),
    "security.webdav_networks": Field(
        doc=("Desde qué direcciones o redes (CIDR) se puede usar la unidad de red; vacío = desde cualquiera. Desde "
             "otra, `403` con el motivo `network_not_allowed` (no cuenta como intento fallido). Para dejarla solo en "
             "la oficina o la VPN."),
        label=_l("Networks it can be used from"),
        page="clients",
        words="webdav unidad red redes ip permitidas cidr oficina vpn"),
    "security.webdav_passwords": Field(
        doc=("Admitir también la contraseña de la cuenta (usuarios locales y PAM) en WebDAV. Desactivado: solo "
             "tokens, que se pueden revocar y limitar a lectura."),
        label=_l("Also accept the account password in WebDAV"),
        page="clients",
        words="webdav contraseña password"),
    "security.mfa_required": Field(
        doc=("Quién debe tener la **verificación en dos pasos** (TOTP): `off` (nadie, quien quiera la activa en *Mi "
             "perfil*), `admins` (los administradores) o `all` (todas las cuentas). Solo las cuentas con contraseña "
             "(locales y PAM): quien entra con Microsoft Entra ID usa el segundo factor de Microsoft. Quien la debe y "
             "no la tiene la configura al iniciar sesión; quien la tiene la usa siempre, diga lo que diga esto."),
        label=_l("Two-step verification required for"),
        page="auth",
        words="mfa 2fa totp verificación dos pasos segundo factor autenticador authenticator two-step"),
    "security.passkeys": Field(
        doc=("Permitir **passkeys** (WebAuthn: Windows Hello, Touch ID, el móvil o una llave de seguridad) como "
             "segundo paso, además de la app de códigos; cada cuenta puede tener varias. Necesitan que "
             "`network.public_url` tenga un nombre (no una IP) y HTTPS, salvo `localhost`: la passkey queda atada a "
             "ese nombre y no se puede mover a otro. Desactivado, no se ofrecen ni se aceptan (las cuentas que solo "
             "tengan passkeys entran con sus códigos de recuperación)."),
        label=_l("Allow passkeys"),
        page="auth",
        words="passkey passkeys webauthn fido llave seguridad windows hello touch id huella security key"),
    "security.passkey_login": Field(
        doc=("**Entrar solo con una passkey**, sin escribir el usuario ni la contraseña: un botón *Entrar con una "
             "passkey* en la página de inicio de sesión. La passkey tiene que verificar a la persona (PIN, huella o "
             "cara), así que vale por los dos pasos. Solo para las cuentas que guardan aquí su contraseña (las "
             "locales): en las de PAM decide el sistema si la cuenta sigue valiendo, y eso solo se sabe con su "
             "contraseña. Necesita `security.passkeys`. Las passkeys añadidas con esto encendido se guardan en el "
             "dispositivo (*credencial residente*), que es lo que permite elegirlas sin escribir el usuario."),
        label=_l("Sign in with a passkey only, without the password"),
        page="auth",
        words="passkey sin contraseña passwordless entrar login usernameless residente"),
    "security.login_order": Field(
        doc=("El **orden de las formas de entrar**: una lista de claves de método (`entra`, `local`, `pam`…). Ordena los "
             "botones de los proveedores (SSO) en la página de inicio de sesión y las filas de *Seguridad → Inicio de "
             "sesión → Formas de entrar*, donde se cambia arrastrándolas. Las que no están van detrás, en su orden de "
             "serie; vacía, todas en el de serie. Puede nombrar un método que aún no existe: ocupa su sitio cuando "
             "llegue."),
        label=_l("Order of the ways to sign in"),
        page="auth",
        words="orden botones página entrada login proveedores sso arrastrar order buttons"),
    "security.password_check": Field(
        doc=("Al poner una contraseña (crear una cuenta, cambiarla en *Mi perfil* o un administrador a otra persona), "
             "rechazar las **más comunes**: la lista de unas 19 000 que viaja con StorageWeb o, si se ha descargado o "
             "subido una en *Seguridad → Contraseñas* (o con `storageweb-admin password-list`), la propia del "
             "servidor (`<data_dir>/common_passwords.txt`). No se consulta nada fuera. Las contraseñas que ya existen "
             "no se tocan."),
        label=_l("Reject common passwords"),
        page="passwords",
        words="contraseña común débil filtrada lista password common weak breached blocklist"),
    "security.password_min_distinct": Field(
        doc=("Caracteres distintos que tiene que tener como mínimo una contraseña nueva, de `1` (sin comprobar) a "
             "`20`: `aaaaaaaaaa` o `abababababab` son largas, pero se adivinan enseguida."),
        label=_l("Different characters at least"),
        page="passwords",
        words="contraseña caracteres distintos repetidos password distinct"),
    "security.password_require": Field(
        doc=("Tipos de caracteres que tiene que tener una contraseña nueva: `lower` (minúscula), `upper` "
             "(mayúscula), `digit` (número) y `symbol` (cualquier otro). De serie, ninguno: la longitud protege más "
             "y obligar a mezclar las hace difíciles de recordar más que de adivinar (NIST SP 800-63B)."),
        label=_l("It must contain"),
        page="passwords",
        words="contraseña mayúscula minúscula número símbolo complejidad password complexity uppercase digit"),
    "security.password_reject_username": Field(
        doc="Rechazar las contraseñas que contienen el nombre de usuario (sin distinguir mayúsculas).",
        label=_l("Reject passwords that contain the user name"),
        page="passwords",
        words="contraseña nombre usuario password username"),
    "security.password_blocklist": Field(
        doc=("Palabras propias que una contraseña nueva no puede **contener**, sin distinguir mayúsculas: el nombre "
             "de la empresa, del servicio, la ciudad… De 4 caracteres o más. Se aplica aunque las comunes estén "
             "apagadas."),
        label=_l("Forbidden words"),
        page="passwords",
        words="contraseña palabras prohibidas lista negra empresa password blocklist banned words"),
    "security.password_breach_check": Field(
        doc=("Rechazar las contraseñas que aparecen en **filtraciones conocidas**, preguntando a Pwned Passwords de "
             "Have I Been Pwned (`api.pwnedpasswords.com`) al ponerlas. Solo se envían los 5 primeros caracteres de "
             "su SHA-1 (k-anonimato): ni la contraseña ni su hash completo salen del servidor. **Sale a internet**; "
             "si el servicio no contesta, la contraseña se acepta."),
        label=_l("Reject passwords that appear in known data breaches (Have I Been Pwned)"),
        page="passwords",
        words="contraseña filtrada filtraciones pwned hibp have i been pwned breach leaked"),
    "security.password_list_urls": Field(
        doc=("De dónde se descarga la lista propia de contraseñas comunes (*Descargar ahora* en *Seguridad → "
             "Contraseñas* o `storageweb-admin password-list --download`): direcciones `https://` de ficheros de "
             "texto con una por línea, que se juntan. De serie, las de SecLists de las que sale la lista de serie, en "
             "su versión actual. Solo se guardan las de 10 caracteres o más, en minúsculas, con un tope de 64 MB."),
        label=_l("Download the list from"),
        page="passwords",
        words="contraseñas comunes lista descargar actualizar seclists url password list download"),
    "security.password_min_length": Field(
        doc=("Longitud mínima de una contraseña nueva de las cuentas locales, de `10` (nunca menos) a `128`. Se aplica "
             "al ponerla (alta, *Mi perfil*, un administrador o la CLI); las que ya existen no se tocan."),
        label=_l("Minimum password length"),
        page="passwords",
        words="contraseña longitud mínima caracteres largo password length minimum"),
    "preview.enabled": Field(
        doc=("Abrir en el navegador, sin descargarlos, los archivos de texto y Markdown, las imágenes, los PDF, los "
             "vídeos y el audio (doble clic en el explorador; cada tipo multimedia se puede apagar aparte). "
             "Desactivado, todos se descargan como cualquier otro archivo."),
        label=_l("Open files in the browser"),
        page="preview",
        words="visor vista previa ver abrir markdown texto preview viewer"),
    "preview.diagrams": Field(
        doc=("Dibujar los diagramas `mermaid` de los `.md` (con Mermaid, en un marco aislado del resto de la página). "
             "Desactivado, se ve su código y Mermaid no se descarga."),
        label=_l("Draw Mermaid diagrams"),
        page="preview",
        words="diagramas mermaid gráficos diagrams"),
    "preview.highlight": Field(
        doc="Colorear el código (Python, PHP, JavaScript, SQL, YAML, PowerShell… y los bloques de código de los `.md`) "
            "con highlight.js. Desactivado, se ve sin colores y highlight.js no se descarga. Los archivos de más de "
            "1 MB se ven siempre sin colores.",
        label=_l("Color the code"),
        page="preview",
        words="colores sintaxis resaltado highlight código syntax"),
    "preview.images": Field(
        doc=("Ver las imágenes en el visor: `png`, `jpg`, `gif`, `webp`, `bmp`, `ico` y `avif`. El SVG no: puede llevar "
             "código, así que se ve como texto (si `svg` está en las extensiones). Desactivado, se descargan."),
        label=_l("Show images"),
        page="preview",
        words="imágenes fotos png jpg jpeg gif webp images pictures photos"),
    "preview.thumbnails": Field(
        doc=("Miniaturas de las imágenes en el explorador (en la lista y, más grande, en el panel de detalle). Las "
             "genera el servidor con **Pillow**, que es opcional (`pip install storageweb[thumbnails]`; sin él se "
             "ven iconos), y las guarda en `<data_dir>/thumbnails`, nunca en la carpeta de nadie. Solo de las "
             "imágenes que abre el visor (`preview.images`), con el decodificador de su formato y nada más. Ver una "
             "miniatura no cuenta en la auditoría."),
        label=_l("Thumbnails in the file browser"),
        page="preview",
        words="miniaturas thumbnails imágenes vista explorador pillow fotos"),
    "preview.thumbnail_max_mb": Field(
        doc=("La imagen más grande de la que se hace miniatura, en MB (de `1` a `500`): el servidor la lee entera "
             "para reducirla. Más grande, se ve el icono."),
        label=_l("Thumbnails: largest image (MB)"),
        page="preview",
        words="miniaturas tamaño máximo imagen"),
    "preview.thumbnail_cache_mb": Field(
        doc=("Lo que pueden ocupar las miniaturas guardadas, en MB (de `10` a `100000`). Una vez al día se borran las "
             "que nadie ha pedido en 60 días y, si aun así ocupan más, las menos usadas. Cada una ocupa unos 10 KB."),
        label=_l("Thumbnails: space for the cache (MB)"),
        page="preview",
        words="miniaturas caché espacio disco"),
    "preview.pdf": Field(
        doc=("Ver los PDF en el visor, con el visor de PDF del propio navegador (aislado de la página). Desactivado, o "
             "en un navegador sin visor de PDF, se descargan."),
        label=_l("Show PDF documents"),
        page="preview",
        words="pdf documentos documents acrobat"),
    "preview.video": Field(
        doc=("Reproducir los vídeos en el visor: `mp4`, `m4v`, `webm` y `ogv`, con lo que sepa reproducir el navegador; "
             "se piden por partes, así que se puede saltar a cualquier punto. Desactivado, se descargan."),
        label=_l("Play videos"),
        page="preview",
        words="vídeo video películas mp4 webm reproducir play movies"),
    "preview.audio": Field(
        doc=("Reproducir el audio en el visor: `mp3`, `wav`, `ogg`, `oga`, `opus`, `m4a`, `aac`, `flac` y `weba`. "
             "Desactivado, se descargan."),
        label=_l("Play audio"),
        page="preview",
        words="audio música sonido mp3 wav flac reproducir music sound play"),
    "preview.max_mb": Field(
        doc=("Tamaño máximo, en MB, de un archivo de texto para verse entero en el navegador (de 1 a 20); más grande, "
             "se lee por partes de ese tamaño, que el visor añade solas al bajar o al subir: un registro "
             "(`.log`, `.out`, `.err`) empieza por el final y lo demás por el principio. El Markdown más grande se "
             "descarga. No se aplica a imágenes, PDF, vídeo ni audio."),
        label=_l("Largest file to view (MB)"),
        page="preview",
        words="tamaño máximo visor size limit"),
    "preview.extensions": Field(
        doc=("Extensiones (sin el punto) que se abren en el visor: la lista entera. De serie, Markdown (`md`…, con "
             "formato), HTML y SVG (`html`, `svg`…, siempre como código), texto y datos (`txt`, `log`, `csv`, `json`, "
             "`yml`…) y código (`py`, `js`, `ps1`, `sh`, `sql`…). Si la cambias, se guarda la tuya entera; "
             "*Restablecer* vuelve a la de serie. Archivos como `README` o `Dockerfile` se abren siempre."),
        label=_l("Extensions that open in the viewer"),
        page="preview",
        words="extensiones texto código markdown abrir extensions"),
    "preview.blocked_extensions": Field(
        doc=("Extensiones que nunca se abren en el visor, aunque estén en la lista anterior: se descargan. De serie, "
             "archivos de texto que suelen guardar secretos o claves: `asc`, `env`, `key`, `pem` y `ppk`. Un archivo "
             "sin extensión que empieza por punto cuenta como si lo fuera: `.env` se bloquea con `env`."),
        label=_l("Never open in the viewer"),
        page="preview",
        words="extensiones bloquear excluir nunca descargar block exclude"),
    "maintenance.audit_retention_days": Field(
        doc="Días que se conserva la auditoría; `0` = siempre. La limpieza se hace una vez al día.",
        label=_l("Keep the audit log (days)"),
        page="audit",
        words="auditoría retención días borrar"),
    "maintenance.backup_keep": Field(
        doc="Copias que se conservan en `<data_dir>/backups`; las más antiguas se borran.",
        label=_l("Backups to keep"),
        page="backups",
        words="copias conservar backup retención"),
    "maintenance.offsite_location": Field(
        doc="Copia **fuera del servidor**: cada copia de seguridad (automática o desde la web) se envía también a "
            "esta [ubicación de almacenamiento](../administracion/sistema/ubicaciones.md) (su `uid`; S3, SMB, SFTP…); "
            "vacío = no. "
            "Si el servidor se pierde, desde *Copias de seguridad* de uno nuevo con la misma ubicación se traen "
            "y se restauran.",
        label=_l("Also send backups to"),
        page="backups",
        words="copia fuera remota externa offsite nube s3 nas ubicación backup"),
    "maintenance.offsite_path": Field(
        doc="Carpeta dentro de la ubicación donde se guardan las copias (se crea si no existe).",
        label=_l("Folder in the location"),
        page="backups",
        words="copia remota carpeta offsite backup"),
    "maintenance.scheduler_seconds": Field(
        doc=("Cada cuántos segundos mira el **programador** del servicio qué tareas de mantenimiento tocan, de `10` a "
             "`300`; de serie `60`. Una tarea se ejecuta en la primera vuelta tras cumplirse su intervalo, así que "
             "puede retrasarse hasta este tiempo. Se aplica desde la vuelta siguiente, sin reiniciar."),
        label=_l("The scheduler looks every (seconds)"),
        page="maintenance",
        words="programador cada segundos mira vuelta intervalo cron scheduler tick"),
    "maintenance.schedule": Field(
        doc=("Cada cuánto se ejecuta cada tarea de mantenimiento, en minutos, por su nombre (`cleanup`, `trash_check`, "
             "`link_cleanup`…); `0` = nunca (solo con *Ejecutar ahora*). Solo las que se cambian: el resto va cada "
             "cuánto de serie. De 5 a 43200 minutos. Ej.: `{\"trash_check\": 360, \"link_cleanup\": 0}`."),
        label=_l("How often each task runs"),
        page="maintenance",
        words="programar programación tareas cada cuánto intervalo minutos horas mantenimiento"),
    "maintenance.schedule_at": Field(
        doc=("Las tareas que van a una hora en lugar de cada cierto tiempo, por su nombre: `\"03:00\"` (todos los "
             "días), `\"1,3,5 03:00\"` (esos días de la semana, 1 = lunes, 7 = domingo), `\"m1,15 04:30\"` (esos días "
             "del mes; si el mes no llega, el último); una o varias horas (`\"03:00,15:00\"`). Si el servicio estaba "
             "parado a esa hora, la hace al arrancar; si nunca se hizo, espera a su hora. En la zona horaria "
             "`timezone` (*Sistema → General*). Una tarea en *Nunca* (`maintenance.schedule` a `0`) no va ni a su "
             "hora. Ej.: `{\"backup\": \"03:00\", \"dependency_check\": \"7 04:30\"}`."),
        label=_l("At what time each task runs"),
        page="maintenance",
        words="hora fija programar a las madrugada cron día semana mes lunes"),
    "maintenance.offsite_keep": Field(
        doc="Copias que se conservan en la ubicación; las más antiguas se borran (las de `antes-de-restaurar` y "
            "las subidas a mano, no).",
        label=_l("Backups to keep in the location"),
        page="backups",
        words="copias conservar remota offsite retención"),
    "audit.min_level": Field(
        doc="Desde qué nivel se guarda cada evento en la auditoría: `debug` (todo: también listar carpetas, buscar, "
            "abrir en el visor, favoritos, tema e idioma), `info` (lo normal: entrar, subir, descargar, cambios), "
            "`warning` (intentos rechazados), `error` (fallos) o `critical` (incidentes de seguridad y cambios que no "
            "se deshacen). Ver los niveles de cada acción en la [referencia de la auditoría](auditoria.md).",
        label=_l("Record in the audit log from level"),
        page="audit",
        words="auditoría nivel debug info warning error critical registrar guardar"),
    "audit.forward_min_level": Field(
        doc="Desde qué nivel se reenvía cada evento al syslog o al fichero JSON (`audit.syslog`, `audit.file`); por "
            "defecto, desde `info`: lo de `debug` se guarda aquí pero no llena el SIEM.",
        label=_l("Send to the SIEM from level"),
        page="audit",
        words="siem syslog nivel reenviar debug info warning"),
    "audit.syslog": Field(
        doc="Reenviar cada evento de la auditoría a un **syslog o SIEM**: `udp://host:514`, `tcp://host:514` o "
            "`tls://host:6514` (RFC 5425); vacío = no. Se envía desde una cola en segundo plano: un colector lento o "
            "caído nunca frena el servicio (la auditoría sigue completa en la base de datos).",
        label=_l("Send the audit log to syslog"),
        page="audit",
        words="siem syslog auditoría reenviar rsyslog splunk sentinel wazuh graylog qradar elastic"),
    "audit.syslog_format": Field(
        doc="Formato del mensaje (siempre con cabecera RFC 5424): `rfc5424` (datos estructurados), `json` (el evento "
            "en JSON) o `cef` (Common Event Format: ArcSight, QRadar, Microsoft Sentinel).",
        label=_l("Message format"),
        page="audit",
        words="siem syslog formato json cef rfc5424"),
    "audit.syslog_facility": Field(
        doc="Facilidad syslog: `local0` … `local7`, `auth`, `authpriv` o `user`.",
        label=_l("Syslog facility"),
        page="audit",
        words="siem syslog facility facilidad"),
    "audit.syslog_ca": Field(
        doc="Con `tls://`: fichero PEM con la CA del colector, si no la firma una de las del sistema.",
        label=_l("CA of the collector (PEM)"),
        page="audit",
        words="siem syslog tls certificado ca"),
    "audit.tls_verify": Field(
        doc="Con `tls://`: comprobar el certificado del colector. Desactivarlo solo para pruebas.",
        label=_l("Check the certificate of the collector"),
        page="audit",
        words="siem syslog tls certificado verificar"),
    "audit.own_activity": Field(
        doc="Cada persona ve lo suyo de la auditoría en *Mi perfil → Mi actividad*: lo que hizo con archivos, enlaces y "
            "su cuenta, lo que otros hicieron con sus enlaces y lo que un administrador hizo sobre su cuenta (sin decir "
            "quién), y puede exportarlo. Desactivado, la sección no sale; la auditoría lo sigue guardando todo.",
        label=_l("Each person sees their own activity"),
        page="audit",
        words="mi actividad historial registro perfil usuario exportar"),
    "audit.own_activity_level": Field(
        doc=("Desde qué nivel ve cada persona su actividad en *Mi perfil → Mi actividad* (`debug`, `info`, `warning`, "
             "`error` o `critical`): con `info`, por ejemplo, no ve lo de depuración (listar carpetas, buscar, abrir en "
             "el visor, favoritos). La auditoría lo sigue guardando según `audit.min_level`."),
        label=_l("Each person sees from level"),
        page="audit",
        words="mi actividad nivel depuración información aviso perfil"),
    "audit.file": Field(
        doc="Escribir también cada evento en este fichero, uno en JSON por línea, para que lo lea un agente (Filebeat, "
            "Fluent Bit, Wazuh…); vacío = no. Se abre en cada escritura, así que se puede rotar con logrotate. Como el "
            "servidor añade líneas a ese fichero: fuera de la carpeta de datos (y nunca el config.json), dentro de "
            "`storage.allowed_folders` si las hay, y una ruta de red solo si está en ellas.",
        label=_l("Also write the audit log to a JSON file"),
        page="audit",
        words="siem auditoría fichero json filebeat fluent wazuh agente"),
    "notifications.language": Field(
        doc="Idioma de los avisos para la administración (`en` o `es`); vacío = el idioma por defecto "
            "(`default_locale`). Los avisos personales van en el idioma que cada persona eligió en su perfil.",
        label=_l("Language of the notifications"),
        page="notifications",
        words="notificaciones avisos idioma language"),
    "notifications.remind_hours": Field(
        doc="Cada cuántas horas se recuerda un aviso del Resumen que sigue pendiente (de 0 a 720; 0 = nunca). De "
            "serie, una vez al día.",
        label=_l("Remind pending warnings every (hours)"),
        page="notifications",
        words="notificaciones recordatorio recordar pendiente horas reminder"),
    "notifications.email.enabled": Field(
        doc="Enviar avisos por **correo**, por un servidor SMTP o por Microsoft 365 "
            "(`notifications.email.method`). También lleva los avisos personales, a la dirección de cada cuenta.",
        label=_l("Send notifications by email"),
        page="notifications",
        words="notificaciones correo email smtp enviar mail"),
    "notifications.email.method": Field(
        doc="Cómo se envía el correo: `smtp` (de serie: un servidor de correo saliente) o `graph` (**Microsoft 365** "
            "con Microsoft Graph, sin SMTP: lo que Microsoft recomienda ahora que retira la autenticación básica "
            "de SMTP).",
        label=_l("How the email is sent"),
        page="notifications",
        words="correo método smtp microsoft 365 office graph exchange online"),
    "notifications.email.graph_auth": Field(
        doc="Con Microsoft 365, con qué se entra: `app` (una aplicación de Entra ID con el permiso `Mail.Send` de "
            "aplicación y su secreto; envía como el buzón de `notifications.email.sender`) o `user` (alguien inicia "
            "sesión con la cuenta que envía, desde la página; StorageWeb guarda su token cifrado y envía como ella).",
        label=_l("Microsoft 365: sign in with"),
        page="notifications",
        words="microsoft 365 graph aplicación cuenta iniciar sesión delegado mail.send"),
    "notifications.email.graph_secret_warn_days": Field(
        doc="Con Microsoft 365 y `app`: cuántos días antes de que caduque el secreto empieza el aviso del Resumen (y "
            "la barra del secreto se pone en ámbar), de 1 a 365. Como `secret_warn_days` de un Entra ID del inicio "
            "de sesión.",
        label=_l("Warn before the secret expires (days)"),
        page="notifications",
        words="microsoft 365 secreto caducidad aviso días renovar"),
    "notifications.email.graph_tenant": Field(
        doc="Con Microsoft 365: el tenant de Entra ID (su GUID o su dominio, `empresa.onmicrosoft.com`). Lo rellena "
            "*Registrar la aplicación en Entra ID*.",
        label=_l("Tenant ID"),
        page="notifications",
        words="microsoft 365 tenant inquilino entra"),
    "notifications.email.graph_client_id": Field(
        doc="Con Microsoft 365 y `app`: el *Application (client) ID* de la aplicación de Entra ID que envía. Lo "
            "rellena *Registrar la aplicación en Entra ID*.",
        label=_l("Application (client) ID"),
        page="notifications",
        words="microsoft 365 client id aplicación entra"),
    "notifications.email.graph_user_tenant": Field(
        doc="Con Microsoft 365 y `user`: el tenant de la aplicación propia con que se inicia sesión con la cuenta (su "
            "GUID o su dominio). Lo rellena *Registrarla en Entra ID* del modo cuenta; aparte de `graph_tenant`.",
        label=_l("Tenant of the sign-in application"),
        page="notifications",
        words="microsoft 365 tenant cuenta aplicación propia iniciar sesión"),
    "notifications.email.graph_user_client_id": Field(
        doc="Con Microsoft 365 y `user`: el *Application (client) ID* de la aplicación propia con que se inicia sesión "
            "con la cuenta (solo `Mail.Send` y `offline_access` delegados, sin secreto). Vacío = el cliente público de "
            "Microsoft («Microsoft Graph Command Line Tools»). Aparte de `graph_client_id` (la del modo `app`): cada "
            "modo conserva la suya.",
        label=_l("Sign-in application (client) ID"),
        page="notifications",
        words="microsoft 365 client id cuenta aplicación propia iniciar sesión cliente público"),
    "notifications.email.graph_user_app_name": Field(
        doc="El nombre en Entra ID de esa aplicación propia, para enseñarlo junto a su identificador. No se escribe en "
            "la web: lo guarda *Registrarla en Entra ID* (una registrada a mano no lo tiene).",
        label=_l("Name of the sign-in application"),
        page="notifications",
        words="microsoft 365 nombre aplicación propia iniciar sesión",
        managed=True),
    "notifications.email.graph_client_secret": Field(
        doc="Con Microsoft 365 y `app`: el secreto de esa aplicación. Nunca se muestra en la web.",
        label=_l("Client secret"),
        page="notifications",
        words="microsoft 365 secreto client secret"),
    "notifications.email.graph_secret_expires": Field(
        doc="Con Microsoft 365 y una aplicación: cuándo caduca su secreto (ISO 8601). No se escribe en la web: la "
            "guardan *Registrar la aplicación en Entra ID* y *Renovar el secreto*, y *Reparar la aplicación* la lee de "
            "Entra ID (el secreto pegado a mano se reconoce por sus tres primeros caracteres). Con ella se avisa en el "
            "Resumen 30 días antes.",
        label=_l("The secret expires on"),
        page="notifications",
        words="microsoft 365 secreto caducidad caduca expira renovar",
        managed=True),
    "notifications.email.graph_secret_months": Field(
        doc="Meses que vale un secreto que crea StorageWeb para la aplicación de correo (registrar, renovar, "
            "reparar); 24 de serie. El portal de Entra ofrece hasta 24, pero por la API pueden durar más (hasta 1200 "
            "aquí); si las directivas del tenant piden menos, pon ese número. El asistente de registro lo pregunta y "
            "lo guarda.",
        label=_l("Months a new secret lasts"),
        page="notifications",
        words="microsoft 365 secreto meses duración caducidad"),
    "notifications.email.host": Field(
        doc="El servidor de correo saliente (SMTP): `smtp.office365.com`, `smtp.gmail.com`, el relé de la empresa…",
        label=_l("SMTP server"),
        page="notifications",
        words="smtp servidor correo host relay office365 gmail"),
    "notifications.email.port": Field(
        doc="Puerto del servidor SMTP: 587 con STARTTLS, 465 con TLS directo, 25 sin cifrar.",
        label=_l("Port"),
        page="notifications",
        words="smtp puerto port 587 465 25"),
    "notifications.email.security": Field(
        doc="Cómo se protege la conexión: `starttls` (de serie: se cifra tras conectar, puerto 587), `tls` (cifrada "
            "desde el principio, puerto 465) o `none` (sin cifrar: solo a un relé de la red interna).",
        label=_l("Connection security"),
        page="notifications",
        words="smtp tls starttls ssl cifrado seguridad"),
    "notifications.email.username": Field(
        doc="Usuario del servidor SMTP; vacío = sin autenticación (un relé que acepta por IP).",
        label=_l("SMTP user"),
        page="notifications",
        words="smtp usuario login autenticación"),
    "notifications.email.password": Field(
        doc="Contraseña (o contraseña de aplicación) del usuario SMTP. Nunca se muestra en la web.",
        label=_l("SMTP password"),
        page="notifications",
        words="smtp contraseña password clave"),
    "notifications.email.sender": Field(
        doc="La dirección del remitente (`storageweb@empresa.es`): con SMTP, una que el servidor deje usar a ese "
            "usuario; con Microsoft 365 y una aplicación, el buzón como el que se envía. Con la cuenta conectada se "
            "envía como ella. Como nombre se pone el de la aplicación (`app_name`).",
        label=_l("Sender address"),
        page="notifications",
        words="remitente from sender dirección correo"),
    "notifications.email.to": Field(
        doc="A quién van los avisos para la administración: una lista de direcciones (un buzón compartido, una lista "
            "de distribución…). Si son varias, cada una en copia oculta.",
        label=_l("Send to"),
        page="notifications",
        words="destinatarios para to correo direcciones lista"),
    "notifications.email.admins": Field(
        doc="Enviar también los avisos para la administración a cada administrador (rol `admin`, cuenta habilitada) "
            "que tenga un correo en su cuenta.",
        label=_l("Also to the administrators"),
        page="notifications",
        words="administradores admins correo destinatarios"),
    "notifications.email.tls_verify": Field(
        doc="Comprobar el certificado del servidor SMTP. Desactivarlo solo con un servidor interno con certificado "
            "propio.",
        label=_l("Check the certificate of the SMTP server"),
        page="notifications",
        words="smtp tls certificado verificar"),
    "notifications.teams.enabled": Field(
        doc="Publicar los avisos en un canal de **Microsoft Teams**, como tarjetas, con un flujo de *Workflows* "
            "(`notifications.teams.url`).",
        label=_l("Send notifications to Microsoft Teams"),
        page="notifications",
        words="teams microsoft canal workflows power automate webhook"),
    "notifications.teams.url": Field(
        doc="La dirección del flujo *Publicar en un canal cuando se recibe una solicitud de webhook* de Workflows (en "
            "el canal: *⋯ → Workflows*). Empieza por `https://` y lleva su firma: nunca se muestra en la web.",
        label=_l("Address of the Teams workflow"),
        page="notifications",
        words="teams workflows url dirección webhook flujo"),
    "notifications.telegram.enabled": Field(
        doc="Enviar los avisos por **Telegram** con un bot (`notifications.telegram.token`) a los chats de "
            "`notifications.telegram.chats`.",
        label=_l("Send notifications to Telegram"),
        page="notifications",
        words="telegram bot chat grupo canal mensaje"),
    "notifications.telegram.token": Field(
        doc="El token del bot que da @BotFather al crearlo (`123456789:AA…`). Nunca se muestra en la web.",
        label=_l("Token of the bot"),
        page="notifications",
        words="telegram bot token botfather"),
    "notifications.telegram.chats": Field(
        doc="A qué chats escribe el bot: el número de una persona o de un grupo (los grupos empiezan por `-`, los "
            "supergrupos por `-100`) o `@nombre` de un canal público. El bot tiene que estar en el grupo o el canal, "
            "y una persona tiene que haberle escrito antes. *Buscar chats* en la página enseña los que le han "
            "escrito.",
        label=_l("Chats"),
        page="notifications",
        words="telegram chat id grupo canal destinatarios"),
    "notifications.telegram.quiet": Field(
        doc="Los avisos que no son urgentes llegan sin sonido (``disable_notification``): solo suenan los que piden "
            "atención ya (una IP bloqueada, una copia que falla…). Activado de serie.",
        label=_l("Without sound unless urgent"),
        page="notifications",
        words="telegram sonido silencio silencioso notificación urgente"),
    "notifications.telegram.topics": Field(
        doc="En un grupo de Telegram con temas, a qué tema va cada tipo de aviso de la administración: "
            "`{\"security\": 12, \"system\": 15}` (`security`, `accounts`, `system`, `overview`). El número del tema "
            "es el que se ve en el enlace de un mensaje suyo (`t.me/c/…/<tema>/…`). Lo que no tiene tema va al "
            "general; se aplica a los chats que son grupos con temas (con varios, los mismos números).",
        label=_l("Topics"),
        page="notifications",
        words="telegram temas topics foro grupo hilo"),
    "notifications.telegram.personal": Field(
        doc="También los avisos personales por Telegram, a quien vincule su Telegram en *Mi perfil → "
            "Notificaciones* (con el bot de `token`). Activado de serie.",
        label=_l("Personal notices by Telegram too"),
        page="notifications",
        words="telegram personal perfil vincular avisos personales"),
    "notifications.webhook.enabled": Field(
        doc="Enviar los avisos como JSON por POST a una dirección propia (un programa, n8n, Home Assistant, Slack o "
            "Discord con un adaptador…). El formato, en la guía de Notificaciones.",
        label=_l("Send notifications to a webhook"),
        page="notifications",
        words="webhook json post http integración n8n slack discord"),
    "notifications.webhook.url": Field(
        doc="La dirección del webhook (`https://…`; `http://` solo en la red interna). Nunca se muestra en la web: "
            "suele llevar un token.",
        label=_l("Address of the webhook"),
        page="notifications",
        words="webhook url dirección endpoint"),
    "notifications.webhook.secret": Field(
        doc="Si se rellena, cada envío va firmado: `X-StorageWeb-Signature: sha256=<HMAC-SHA256 de «<marca>.<cuerpo>» "
            "con este secreto>` y `X-StorageWeb-Timestamp: <marca>` (segundos Unix), para que quien lo recibe "
            "compruebe que viene de aquí. Nunca se muestra en la web.",
        label=_l("Signing secret"),
        page="notifications",
        words="webhook firma secreto hmac signature"),
    "notifications.webhook.tls_verify": Field(
        doc="Comprobar el certificado del webhook (`https://`). Desactivarlo solo con un servidor interno con "
            "certificado propio.",
        label=_l("Check the certificate of the webhook"),
        page="notifications",
        words="webhook tls certificado verificar"),
    "notifications.events": Field(
        doc="Qué canales reciben cada aviso para la administración, solo los que cambian respecto a lo de serie: "
            "`{\"ip_banned\": [\"email\", \"teams\"], \"user_created\": []}`. Los avisos y a dónde van de serie, "
            "en la guía de Notificaciones.",
        label=_l("What is notified, and where"),
        tip=_l("A chip with a dashed border is a channel that is off: it sends nothing. If it is marked (in blue), that "
               "notification will start arriving there as soon as the channel is turned on. «All to all» and «None» mark "
               "or unmark every channel of the group, also those that are off."),
        page="notifications",
        words="notificaciones eventos avisos matriz canales qué se avisa"),
    "notifications.personal": Field(
        doc="Avisar a cada persona de lo suyo (archivos recibidos en sus buzones, enlaces que caducan, inicios de "
            "sesión desde una dirección nueva, cambios en su seguridad, cuota casi llena), por correo a la dirección de "
            "su cuenta o por Telegram si lo vinculó (`notifications.telegram.personal`). Cada una elige en *Mi perfil → "
            "Notificaciones* cuáles y por qué canal. Necesita el correo o Telegram encendidos.",
        label=_l("Personal notifications"),
        page="notifications",
        words="notificaciones personales usuarios correo perfil avisos propios"),
    "notifications.personal_off": Field(
        doc="Los avisos personales que no se ofrecen (sus nombres, como `link_download`): nadie los recibe ni los ve "
            "en su perfil.",
        label=_l("Personal notifications not offered"),
        page="notifications",
        words="notificaciones personales apagar ofrecer"),
    "metrics.enabled": Field(
        doc="Publicar métricas para Prometheus en `/metrics` (peticiones, subidas y descargas, inicios de sesión, IPs "
            "bloqueadas, espacio de las carpetas, ubicaciones remotas…).",
        label=_l("Publish metrics for Prometheus"),
        page="monitoring",
        words="métricas prometheus grafana monitorización metrics monitoring"),
    "metrics.token": Field(
        doc="Token que tiene que enviar Prometheus (`Authorization: Bearer <token>`, `bearer_token` en su "
            "configuración); al menos 16 caracteres. Nunca se muestra en la web.",
        label=_l("Metrics token"),
        page="monitoring",
        words="métricas token prometheus"),
    "metrics.allowed_networks": Field(
        doc="IPs o redes (CIDR) desde las que se puede leer `/metrics` sin token. Sin token ni redes, solo desde el "
            "propio servidor.",
        label=_l("Networks allowed to read the metrics"),
        page="monitoring",
        words="métricas redes permitidas ip prometheus"),
    "branding.primary_color": Field(
        doc="Color principal de la interfaz (`#rrggbb`). Vacío = el de serie.",
        label=_l("Use my own main color"),
        page="appearance",
        words="color marca branding"),
    "branding.logo": Field(
        doc="Logo propio: lo rellena la subida desde *Sistema → Apariencia* (`logo.png`, `logo.svg`…).",
        label=_l("Logo"),
        page="appearance",
        words="logo imagen marca branding image"),
    "branding.login_art": Field(
        doc="Ilustración de serie del lateral del inicio de sesión: `classic`, `sync` (sincronización), `waves` (ondas), "
            "`mosaic` (mosaico de archivos), `layers` (capas) o `random` (una distinta en cada carga). Toma el color "
            "principal. Una imagen propia "
            "(`branding.login_image`) manda sobre ella.",
        label=_l("Sign-in illustration"),
        page="appearance",
        words="ilustración imagen fondo inicio sesión login marca branding illustration background"),
    "branding.share_art": Field(
        doc=("Fondo de la página que ve quien abre un **enlace para compartir**: una lista de `classic`, `sync`, "
             "`waves`, `mosaic`, `layers` (las ilustraciones del inicio de sesión) y `photo` (su foto propia, "
             "`branding.share_image`, si la hay): con una, siempre esa; con varias, una distinta en cada visita. "
             "Vacía = el mismo fondo que el inicio de sesión; `[\"random\"]` = uno al azar de todos en cada visita."),
        label=_l("Background of the shared link page"),
        page="appearance",
        words="enlace compartir página pública fondo imagen ilustración share link background"),
    "branding.share_layout": Field(
        doc=("El texto a la izquierda de la tarjeta en la página de un **enlace para compartir**: `brand` (el nombre "
             "del servidor y por qué el enlace es de fiar: privado, con caducidad, comprobable con su huella), `who` "
             "(quién lo comparte y el nombre de lo compartido, en grande) o `none` (sin texto: la tarjeta en el centro "
             "y el aviso de privacidad debajo)."),
        label=_l("Text of the shared link page"),
        page="appearance",
        words="enlace compartir página pública texto diseño marca share link text layout"),
    "branding.share_panel": Field(
        doc=("Cómo se separa del fondo el texto de la página de un **enlace para compartir** (con `branding.share_layout` "
             "`brand` o `who`), para que se lea sobre cualquier imagen: `card` (un panel gemelo de la tarjeta: mismo "
             "fondo, borde y sombra), `band` (una franja oscura a toda la altura, a la izquierda), `fade` (un velo que "
             "oscurece la imagen hacia la izquierda, sin panel), `veil` (un velo más fuerte en toda la imagen, sin "
             "panel) o `blur` (desenfoca lo de detrás, con borde y sombra)."),
        label=_l("Panel of the text of the shared link page"),
        page="appearance",
        words="enlace compartir página pública texto panel fondo velo desenfoque franja share link panel"),
    "branding.share_image": Field(
        doc=("Foto propia del fondo de la página de un enlace para compartir: la rellena la subida desde *Sistema → "
             "Apariencia* (`share.jpg`, `share.webp`…). Sale si `branding.share_art` incluye `photo`."),
        label=_l("Shared link page photo"),
        page="appearance",
        words="foto imagen fondo enlace compartir página pública share link background photo"),
    "branding.login_image": Field(
        doc="Imagen del lateral del inicio de sesión: la rellena la subida desde *Sistema → Apariencia* "
            "(`login.jpg`, `login.webp`…). Vacío = la ilustración de serie elegida (`branding.login_art`).",
        label=_l("Sign-in image"),
        page="appearance",
        words="imagen fondo inicio sesión login marca branding background image"),
}
# Los permisos del rol «user» se llaman como el permiso
for _perm in PERMISSIONS:
    _path = f"permissions.user.{_perm}"
    FIELDS[_path] = Field(doc=FIELDS[_path].doc, page="permissions", words="permiso rol usuario permission role")


def item_path(path: str) -> tuple[str, str, str] | None:
    """``(familia, uid, campo)`` de la ruta de un campo de un proveedor de una lista (``auth.oidc.providers.<uid>.<campo>``,
    settings/items.py), o ``None``."""
    from . import items  # noqa: PLC0415 (items → auth_methods → fields)
    for listed in items.lists():
        if path.startswith(listed + "."):
            key, _sep, name = path[len(listed) + 1:].partition(".")
            if key and name and "." not in name:
                return listed.split(".")[1], key, name
    return None


def field(path: str) -> Field | None:
    if path in FIELDS:
        return FIELDS[path]
    if path.startswith("storage.shares"):
        return FIELDS["storage.shares"]
    found = item_path(path) if path.startswith("auth.") else None
    if found:
        from .auth_methods import item_doc  # noqa: PLC0415
        return item_doc(found[0], found[2])
    return None


def is_managed(path: str) -> bool:
    """El valor lo guarda StorageWeb (p. ej. la caducidad de un secreto, leída de Entra ID): la web lo enseña pero no
    lo marca como cambiado, no lo cuenta en la página ni deja restablecerlo."""
    info = field(path)
    return bool(info and info.managed)


def is_change(path: str, default) -> bool:
    """Si un valor distinto del de serie se enseña como un cambio («modificado», Restablecer y el contador de su
    página). No lo que guarda StorageWeb (``managed``), ni lo escrito en un campo cuyo valor de serie es vacío (un
    texto o una lista): Restablecer solo lo borraría, y eso se hace en el propio campo. Tampoco un secreto (vacío de
    serie): configurado no es un cambio; tiene su propio *Borrar* (:func:`is_secret`), porque en blanco quiere decir
    «conservar». Un diccionario vacío de serie (la matriz de avisos, la programación) no es «sin valor»: cada clave
    tiene el suyo."""
    if is_managed(path) or path in SECRET_PATHS:
        return False
    return default not in ("", None, [])


def is_secret(path: str) -> bool:
    """Un secreto (se guarda cifrado y nunca vuelve a la página): en vez de Restablecer, *Borrar*. También el de un
    proveedor de una lista (su ``item_secrets``: ``auth.oidc.providers.<uid>.client_secret``)."""
    if path in SECRET_PATHS:
        return True
    found = item_path(path) if path.startswith("auth.") else None
    if found:
        from .auth_methods import get  # noqa: PLC0415
        conf = get(found[0])
        return bool(conf and found[2] in conf.item_secrets)
    return False


def label(path: str) -> str:
    """Etiqueta del campo en la web; si no tiene, su ruta."""
    if path.startswith("permissions.user."):
        from ..core.permissions import PERMISSION_LABELS  # noqa: PLC0415 (core depende de settings)
        return str(PERMISSION_LABELS.get(path.rsplit(".", 1)[1], path))
    info = field(path)
    return str(info.label) if info and info.label else path


def page_of(path: str) -> str:
    """Página de la administración donde se edita el campo (``system`` si no se edita en la web)."""
    info = field(path)
    return info.page if info and info.page else "system"


def display(path: str, value, limit: int = 120) -> str:
    """Un valor de configuración en texto para mostrarlo (los secretos, ocultos)."""
    if is_secret(path):
        return "********" if value else _("empty")
    if isinstance(value, bool):
        return _("on") if value else _("off")
    if value in ("", [], {}, None):
        return _("empty")
    if isinstance(value, list) and all(isinstance(item, dict) for item in value):
        # Carpetas, ubicaciones…: por su nombre (una ubicación, por su etiqueta: su uid no dice nada); nunca su
        # contenido (puede llevar secretos)
        return ", ".join(str(item.get("name") or item.get("label") or "?") for item in value)[:limit]
    if isinstance(value, list):
        return ", ".join(map(str, value))[:limit]
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)[:limit]
    return str(value)[:limit]


def form_value(path: str, value):
    """Un valor tal como lo muestra el formulario de su página (para que *Restablecer* lo ponga sin guardar)."""
    info = FIELDS.get(path)
    if info is not None and info.form is not None:
        return info.form(value)
    if isinstance(value, list):
        return ", ".join(map(str, value))
    if path == "network.public_url":
        return str(value or "").removeprefix("https://")
    return value
