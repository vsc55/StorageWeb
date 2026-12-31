"""Los campos de la zona *Sistema* de la administración (general, red, ubicaciones, archivos, vista previa, buscador,
notificaciones, mantenimiento, copias, apariencia…).
"""
from __future__ import annotations

from ...i18n import _l
from .model import Field


FIELDS: dict[str, Field] = {
    "app_name": Field(
        doc="Nombre que se muestra en la cabecera y en el título de las páginas.",
        label=_l("Application name"),
        page="general",
        words="nombre aplicación título name title"),
    "default_locale": Field(
        doc=("Idioma predeterminado de la interfaz (`es`, de forma predeterminada, o `en`) cuando el usuario no ha elegido uno y el "
             "navegador no indica ninguno disponible."),
        label=_l("Default language"),
        page="general",
        words="idioma español inglés language locale"),
    "default_theme": Field(
        doc=("Tema de la web para quien no ha elegido uno en su menú o en su perfil (también la página de inicio de sesión): "
             "`system` (el del sistema operativo de quien la ve, de forma predeterminada), `light` (claro) o `dark` (oscuro)."),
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
        doc="*Por página* predeterminado en esas listas, hasta que cada persona elige otro: una de las opciones de "
            "`tables.page_sizes`.",
        label=_l("«Per page» by default"),
        page="appearance",
        words="por página paginación predeterminado elementos registros listas tablas per page default"),
    "network.public_url": Field(
        doc=("Dirección pública (FQDN) por la que entran los usuarios: `files.empresa.es`, con puerto o subruta si hace"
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
             "del usuario (*Red y HTTPS → Ahora* dice si cuadra). Se puede cambiar desde la web y vale sin "
             "reiniciar; para que no se pueda, ponlo en config.json o en el entorno."),
        label=_l("Chained proxies"),
        page="network",
        words="saltos hops proxy cdn balanceador x-forwarded-for ip real"),
    "network.trusted_proxies": Field(
        doc=("Con `server.behind_proxy`, de qué direcciones o redes se aceptan las cabeceras `X-Forwarded-*`: las del "
             "proxy inverso. A quien conecte directamente desde otra dirección se le quitan, así que no puede decir "
             "que es otra IP (pasar por el propio equipo para abrir `/metrics`, o esquivar el bloqueo de intentos). "
             "De forma predeterminada, el propio equipo y las redes privadas (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, "
             "`fc00::/7`), donde suele estar el proxy, también en Docker. Si el proxy está en otra red, añádela; si "
             "sabes su dirección exacta, pon solo esa. Se puede cambiar desde la web y vale sin reiniciar; para que "
             "solo quien administra el servidor pueda ampliarla, ponla en config.json o en el entorno."),
        label=_l("Trusted proxies"),
        page="network",
        words="proxies de confianza redes x-forwarded cabeceras falsear ip trusted"),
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
        page="locations", place=("locations.disk", {"tab": "allowed"}),
        words="carpetas permitidas servidor disco base raíz límite restringir examinar allowed folders"),
    "storage.create_shares": Field(
        doc="Crear las carpetas compartidas si no existen (útil en desarrollo y Docker).",
        label=_l("Create shared folders if they do not exist"),
        page="files",
        words="compartidas crear shares"),
    "storage.show_dotfiles": Field(
        doc="Mostrar en la web los archivos y carpetas que empiezan por punto. La unidad de red (WebDAV) los muestra siempre.",
        label=_l("Show hidden files on the web"),
        page="appearance",
        words="ocultos punto hidden dotfiles"),
    "finder.max_results": Field(
        doc="La búsqueda por nombre (web y API) para al llegar a tantos resultados (de 10 a 5000) y lo dice.",
        label=_l("Search: at most (results)"),
        page="finder",
        words="buscar búsqueda resultados límite search results limit"),
    "finder.max_seconds": Field(
        doc=("Segundos como mucho que dura una búsqueda por nombre (de 1 a 120); al cumplirlos para y enseña lo que "
             "lleva. En almacenamiento remoto recorrer carpetas es lento: súbelo si hace falta."),
        label=_l("Search: at most (seconds)"),
        page="finder",
        words="buscar búsqueda tiempo segundos lenta search time seconds"),
    "finder.max_folders": Field(
        doc="Carpetas como mucho que recorre una búsqueda por nombre (de 100 a 1 000 000).",
        label=_l("Search: at most (folders looked at)"),
        page="finder",
        words="buscar búsqueda carpetas recorrer límite search folders"),
    "finder.engine": Field(
        doc=("Cómo busca la página Buscar: `live` (predeterminado) = en el momento, recorriendo las carpetas (siempre al "
             "día, más lento en carpetas grandes o remotas); `index` = en un índice de la base de datos, mucho más "
             "rápido. El índice lo rellena la tarea de mantenimiento *Índice de búsqueda* poco a poco, y lo que "
             "cambia por StorageWeb se repasa enseguida; lo cambiado directamente en el disco se ve en la vuelta "
             "siguiente. Lo que aún no está indexado se busca en el momento."),
        label=_l("Search engine"),
        page="finder",
        words="buscar motor índice indexar base de datos rápido search engine index fast"),
    "finder.index_content": Field(
        doc=("El índice guarda también el texto de dentro de los archivos (donde se busca por contenido): buscar por "
             "contenido es inmediato, pero la base de datos crece. Apagado, el contenido se lee en el momento."),
        label=_l("The index also keeps the text inside the files"),
        page="finder",
        words="índice contenido texto guardar tamaño base de datos index content text"),
    "finder.hashes": Field(
        doc=("Con el índice, calcular la huella (SHA-256 del contenido) de cada archivo y guardarla: encuentra "
             "**duplicados** (*Buscar → Duplicados*) y el panel de detalles del explorador la enseña para comprobar una "
             "descarga. Se vuelve a calcular cuando el archivo cambia. Primero lo que podría estar repetido (lo que "
             "comparte tamaño con otro: el principio y, si coincide, entero) y después lo demás. En el disco del "
             "servidor, todos; en una ubicación remota, solo si su ficha dice *Dentro y huella* y solo lo que podría "
             "estar repetido, porque calcularla es descargar el archivo (en el panel, *Calcular la huella* lo hace "
             "con uno)."),
        label=_l("Compute fingerprints"),
        page="finder",
        words="huella hash duplicados repetidos copias sha256 fingerprint duplicates copies"),
    "finder.service_hashes": Field(
        doc=("Aprovechar la huella que da el propio servicio al listar, sin descargar nada: el MD5 de S3 (su ETag, si "
             "se subió de una vez) o de Azure, y la que guarda Nextcloud u ownCloud. Solo se compara con otras de su "
             "mismo tipo."),
        label=_l("Use the one of the service"),
        page="finder",
        words="huella servicio md5 etag s3 azure nextcloud duplicados service hash"),
    "finder.hash_min_mb": Field(
        doc=("Los archivos más pequeños que esto (en MB, de 0 a 10240; predeterminado: 0, todos) no se miran para los "
             "duplicados. Los vacíos no cuentan nunca."),
        label=_l("Minimum size (MB)"),
        page="finder",
        words="huella duplicados tamaño mínimo pequeños hash minimum size"),
    "finder.content": Field(
        doc=("La página Buscar puede buscar también dentro de los archivos: texto, código, Word, Excel, PowerPoint, "
             "OpenDocument y, con el extra `[search]` (`pypdf`), PDF. Se lee en el momento, sin índice. En el disco "
             "del servidor, siempre; en una ubicación remota, solo si su ficha lo permite (*Buscar dentro de sus "
             "archivos*), porque leer un archivo es descargarlo."),
        label=_l("Search inside the files too"),
        page="finder",
        words="buscar contenido dentro texto pdf word excel search content inside full text"),
    "finder.moves_keep_days": Field(
        doc=("Cuántos días recuerda el índice del buscador las **mudanzas** que reconoce (un archivo movido o "
             "renombrado: su historial, en el panel del buscador); predeterminado: `90`, `0` = siempre."),
        label=_l("Moves remembered (days)"),
        page="maintenance",
        words="mudanzas movidos renombrados historia índice buscador días recordar"),
    "finder.gone_keep_hours": Field(
        doc=("Cuántas horas guarda el índice del buscador lo que deja de estar (de 1 a 720; predeterminado: `48`): si en "
             "ese tiempo aparece en otro sitio, lo reconoce como **movido o renombrado** y conserva su historial; "
             "después se olvida."),
        label=_l("What disappeared, kept (hours)"),
        page="maintenance",
        words="índice buscador desaparecido borrado movido renombrado horas gone moved"),
    "finder.max_history": Field(
        doc=("Cuántas búsquedas recuerda el **historial** de cada persona (*Buscar*), sin contar las fijadas, que "
             "son aparte (20 como mucho); predeterminado: `20`, de `1` a `500`."),
        label=_l("Searches remembered per person"),
        page="maintenance",
        words="historial búsquedas recordar persona últimas límite"),
    "finder.content_max_mb": Field(
        doc="Los archivos más grandes que esto (en MB, de 1 a 200) se buscan solo por el nombre.",
        label=_l("Search inside files of at most (MB)"),
        page="finder",
        words="buscar contenido tamaño máximo grande search content size limit"),
    "storage.recent_keep_days": Field(
        doc=("Cuántos días se guarda lo que cada persona abrió, descargó, subió o editó desde la web (*Recientes*): la "
             "tarea diaria *Recientes antiguos* borra lo anterior de la lista (los archivos no se tocan). De forma predeterminada "
             "`365`; `0` = siempre."),
        label=_l("Recent files kept (days)"),
        page="maintenance",
        words="recientes historial abiertos descargados lista días recent history"),
    "uploads.keep_unused_hours": Field(
        doc=("Horas sin actividad tras las que se descarta una subida por partes a medias (de 1 a 720): hasta entonces "
             "se puede reanudar; después se borra su `.part`."),
        label=_l("Discard unfinished uploads after (hours)"),
        page="maintenance",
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
    "tables.folder_page_size": Field(
        doc="Elementos de una carpeta que el explorador muestra de una vez (de 50 a 5000). Las carpetas con más se "
            "ven según `tables.listing_mode`. La API y la unidad de red siempre listan la carpeta entera.",
        label=_l("Items shown at once"),
        page="appearance",
        words="paginar paginación página miles elementos listado scroll"),
    "tables.listing_mode": Field(
        doc="Cómo se ve una carpeta con más de `tables.folder_page_size` elementos: `scroll` (se cargan más al bajar), "
            "`pages` (por páginas, con *Anterior* y *Siguiente*) o `search` (solo los primeros; el resto, con el "
            "filtro). En los tres, el filtro de la carpeta busca entre todos sus elementos.",
        label=_l("Folders with many items"),
        page="appearance",
        words="paginar paginación páginas scroll desplazamiento cargar más buscar filtro miles"),
    "tables.browse_columns": Field(
        doc="Las columnas que ve en el explorador quien no las ha cambiado, **en su orden**: `name` (*Nombre*, que "
            "siempre se ve: si no está, va la primera), `type` (tipo), `size` (tamaño), `mtime` (modificado), "
            "`added_by` y `added_at` (quién lo subió y cuándo), `edited_by` y `edited_at` (quién lo editó y cuándo), "
            "`downloads`, `links` (compartido), `favorite` y `opened` (cuándo lo usó la persona). Cada persona las "
            "cambia para sí en *Columnas*; *Volver a las columnas predeterminadas* vuelve a estas. "
            "Ej.: `[\"name\", \"type\", \"size\", \"mtime\"]`.",
        label=_l("Default columns of the file browser"),
        page="appearance",
        words="columnas explorador tabla orden visibles predeterminadas serie todos columns browser default"),
    "tables.browse_widths": Field(
        doc="El ancho predeterminado de las columnas del explorador, en píxeles (de 50 a 1200), por su clave (las de "
            "`tables.browse_columns`, y `name` para *Nombre*); las que no estén, el suyo (*Nombre*, 360). Lo que "
            "sobra de la tabla queda en un hueco al final. Cada persona puede ensancharlas para sí; *Restablecer los "
            "anchos* vuelve a estos. Ej.: `{\"name\": 420, \"mtime\": 170}`.",
        label=_l("Default widths of the columns"),
        page="appearance",
        words="ancho anchura columnas píxeles explorador predeterminado width",
        # «clave:píxeles, …» (el campo oculto de la tabla de admin/browse-defaults.js)
        form=lambda value: ", ".join(f"{k}:{v}" for k, v in (value or {}).items())),
    "tables.browse_details": Field(
        doc="Si el **panel de detalles** de la derecha del explorador empieza abierto para quien no lo ha plegado "
            "(cada persona lo pliega o abre para sí con su botón).",
        label=_l("Details panel open by default"),
        page="appearance",
        words="panel detalles derecha plegar abierto lateral explorador details panel"),
    "storage.hidden_patterns": Field(
        doc="Archivos y carpetas **ocultos para todos**: no se listan ni se pueden abrir ni crear, ni en la web ni por "
            "WebDAV ni por la API (la extensión de VS Code tampoco los sincroniza). Patrones como los de `.gitignore`, "
            "sobre la ruta dentro de cada carpeta: `Thumbs.db`, `*.tmp` (en cualquier sitio), `.git/` (solo carpetas), "
            "`/privado` (desde la raíz). Los archivos siguen en el disco. Es para no mostrar cosas (basura del sistema, "
            "carpetas técnicas), no un control de acceso: para eso, los permisos de las carpetas. La lista no se envía a "
            "los clientes.",
        label=_l("Hidden for everyone"),
        page="files",
        words="ocultar ocultos patrones ignorar gitignore excluir hidden",
        form=lambda value: "\n".join(value or ())),          # un patrón por línea (la lista de etiquetas data-list="pattern"),
    "uploads.max_file_size_mb": Field(
        doc="Tamaño máximo por archivo en MB; `0` = sin límite.",
        label=_l("Maximum size per file (MB)"),
        page="files",
        words="tamaño límite subida upload size limit"),
    "storage.remote_connect_seconds": Field(
        doc=("Segundos que se espera a que una ubicación acepte la conexión, si la suya no dice otra cosa (de 1 a "
             "600).")),
    "storage.remote_query_seconds": Field(
        doc=("Segundos sin recibir nada de una ubicación al ver una carpeta, mirar un archivo o crear una carpeta "
             "mientras alguien espera, si la suya no dice otra cosa (de 1 a 600).")),
    "storage.remote_total_seconds": Field(
        doc=("Segundos que puede durar entera una de esas consultas, aunque la ubicación vaya contestando, si la suya "
             "no dice otra cosa (de 1 a 600). No vale para leer ni guardar archivos, ni en segundo plano.")),
    "storage.remote_read_seconds": Field(
        doc=("Segundos sin recibir nada de una ubicación al leer un archivo o al consultar en segundo plano, si la "
             "suya no dice otra cosa (de 1 a 600). Es del silencio, no del total: una descarga larga que avanza no se "
             "corta.")),
    "storage.remote_write_seconds": Field(
        doc=("Segundos sin que avance lo que se guarda, se mueve o se borra en una ubicación, si la suya no dice otra "
             "cosa (de 1 a 600). Es del silencio, no del total. Hay servidores que no dicen nada hasta que acaban: por "
             "eso es más que lo demás.")),
    "storage.remote_attempts": Field(
        doc=("Cuántas veces se intenta una petición que falla, en S3 y Azure, si la ubicación no dice otra cosa (de 1 "
             "a 5). A quien no contesta a una consulta o a una descarga no se le repite.")),
    "storage.remote_at_once": Field(
        doc=("Cuántas operaciones se le piden a la vez a cada ubicación, si la suya no dice otra cosa (hasta 100). `0` "
             "= las que caben entre todas, que son `server.slow_threads`. Descargar y guardar dejan sitio para ver "
             "carpetas, y lo que va en segundo plano no pasa de la mitad. Quien no encuentra sitio espera un momento "
             "y, si no, recibe un 503.")),
    "storage.remote_cut_after": Field(
        doc=("Tras cuántas veces seguidas sin responder se deja de preguntar a una ubicación, si la suya no dice otra "
             "cosa (de 1 a 50). Mientras, sus carpetas fallan al momento y no frenan a nadie.")),
    "storage.remote_cut_seconds": Field(
        doc=("Segundos que se deja sin preguntar a una ubicación que no responde, si la suya no dice otra cosa (de 1 a "
             "600). Después se prueba una vez: si contesta, vuelve sola.")),
    "storage.locations": Field(
        doc="Almacenamientos remotos, que eligen las carpetas por su `uid` (ver *Tipos de ubicación*, abajo). Los "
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
    "storage.locations[].credential": Field(
        doc="El `uid` de una credencial guardada (`security.credentials`) con la que entrar, en vez de escribir aquí el "
            "usuario y la contraseña o la clave: de uno de los tipos que admite el de la ubicación.", page="locations"),
    "storage.locations[].search_mode": Field(
        doc=("Qué busca en esta ubicación la página Buscar (y el índice): `off` = nada (sus carpetas no salen en "
             "las búsquedas); `names` (predeterminado) = el nombre, el tamaño y la fecha, que es solo listar; `content` = "
             "también lo de dentro de los archivos, que es descargarlos (tráfico y, en S3 o Azure, coste); `hash` = "
             "lo mismo y, además, la huella de los que comparten tamaño con otro, para encontrar duplicados "
             "(`finder.hashes`)."),
        label=_l("What the search looks at"),
        page="locations",
        words="buscar contenido dentro nombres índice descargar search content names index"),
    "storage.locations[].quota_exempt": Field(
        doc="Sus carpetas no tienen cuota ni se mide su uso (un bucket que ya limita el proveedor, un NAS con sus "
            "cuotas). Predeterminado: `false`.", page="locations"),
    "storage.locations[].windows_server": Field(
        doc="El servidor es Windows (SFTP, FTP, WebDAV): se rechazan los nombres que Windows no acepta tal cual. "
            "Predeterminado: `false`.", page="locations"),
    "storage.locations[].low_space_percent": Field(
        doc="Con menos de este % libre, el *Resumen* (y las notificaciones) avisan de que queda poco espacio, si el "
            "tipo lo dice (SMB, SFTP, WebDAV). De `0` (nunca) a `99`; predeterminado: `10`.", page="locations"),
    "trash.enabled": Field(
        doc=("**Papelera**: borrar (web, unidad de red, VS Code) mueve el archivo o la carpeta a la papelera de esa "
             "carpeta de StorageWeb (`.sw-trash/`, en el mismo almacenamiento, invisible) y se puede restaurar. "
             "Apagado, borrar elimina para siempre al momento (lo que ya estaba en la papelera se queda y caduca). "
             "Quién la ve: el permiso *Ver la papelera* del rol; los administradores, todas."),
        label=_l("Trash"),
        page="trash",
        words="papelera borrar recuperar restaurar deshacer eliminados recycle bin trash undelete"),
    "trash.home_enabled": Field(
        doc=("Papelera en las carpetas personales. Cada carpeta compartida tiene la suya en su ficha "
             "(`storage.shares[].trash_enabled`)."),
        label=_l("Trash in personal folders"),
        page="trash",
        words="papelera carpeta personal home"),
    "trash.counts_quota": Field(
        doc=("Lo que está en la papelera cuenta para la cuota de la carpeta. Apagado de forma predeterminada: borrar libera la "
             "cuota al momento y restaurar necesita que quepa."),
        label=_l("The trash counts for the quota"),
        page="trash",
        words="papelera cuota espacio contar quota"),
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
    "preview.enabled": Field(
        doc=("Abrir en el navegador, sin descargarlos, los archivos de texto y Markdown, las imágenes, los PDF, los "
             "vídeos y el audio (doble clic en el explorador; cada tipo multimedia se puede apagar aparte). "
             "Apagado, todos se descargan como cualquier otro archivo."),
        label=_l("Open files in the browser"),
        page="preview",
        words="visor vista previa ver abrir markdown texto preview viewer"),
    "preview.diagrams": Field(
        doc=("Dibujar los diagramas `mermaid` de los `.md` (con Mermaid, en un marco aislado del resto de la página). "
             "Apagado, se ve su código y Mermaid no se descarga."),
        label=_l("Draw Mermaid diagrams"),
        page="preview",
        words="diagramas mermaid gráficos diagrams"),
    "preview.highlight": Field(
        doc="Colorear el código (Python, PHP, JavaScript, SQL, YAML, PowerShell… y los bloques de código de los `.md`) "
            "con highlight.js. Apagado, se ve sin colores y highlight.js no se descarga. Los archivos de más de "
            "1 MB se ven siempre sin colores.",
        label=_l("Color the code"),
        page="preview",
        words="colores sintaxis resaltado highlight código syntax"),
    "preview.images": Field(
        doc=("Ver las imágenes en el visor: `png`, `jpg`, `gif`, `webp`, `bmp`, `ico` y `avif`. El SVG no: puede llevar "
             "código, así que se ve como texto (si `svg` está en las extensiones). Apagado, se descargan."),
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
    "preview.thumbnail_keep_unused_days": Field(
        doc=("Una **miniatura** que nadie ha pedido en tantos días se borra (la tarea *Miniaturas*); predeterminado: `60`, "
             "`0` = solo se borran por el tamaño de la caché (`preview.thumbnail_cache_mb`)."),
        label=_l("Thumbnails not used in (days)"),
        page="maintenance",
        words="miniaturas caché borrar sin usar días"),
    "preview.thumbnail_cache_mb": Field(
        doc=("Lo que pueden ocupar las miniaturas guardadas, en MB (de `10` a `100000`). Una vez al día se borran las "
             "que nadie ha pedido en 60 días y, si aun así ocupan más, las menos usadas. Cada una ocupa unos 10 KB."),
        label=_l("Thumbnails: space for the cache (MB)"),
        page="preview",
        words="miniaturas caché espacio disco"),
    "preview.pdf": Field(
        doc=("Ver los PDF en el visor, con el visor de PDF del propio navegador (aislado de la página). Apagado, o "
             "en un navegador sin visor de PDF, se descargan."),
        label=_l("Show PDF documents"),
        page="preview",
        words="pdf documentos documents acrobat"),
    "preview.video": Field(
        doc=("Reproducir los vídeos en el visor: `mp4`, `m4v`, `webm` y `ogv`, con lo que sepa reproducir el navegador; "
             "se piden por partes, así que se puede saltar a cualquier punto. Apagado, se descargan."),
        label=_l("Play videos"),
        page="preview",
        words="vídeo video películas mp4 webm reproducir play movies"),
    "preview.audio": Field(
        doc=("Reproducir el audio en el visor: `mp3`, `wav`, `ogg`, `oga`, `opus`, `m4a`, `aac`, `flac` y `weba`. "
             "Apagado, se descargan."),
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
        doc=("Extensiones (sin el punto) que se abren en el visor: la lista entera. De forma predeterminada, Markdown (`md`…, con "
             "formato), HTML y SVG (`html`, `svg`…, siempre como código), texto y datos (`txt`, `log`, `csv`, `json`, "
             "`yml`…) y código (`py`, `js`, `ps1`, `sh`, `sql`…). Si la cambias, se guarda la tuya entera; "
             "*Restablecer* vuelve a la predeterminada. Archivos como `README` o `Dockerfile` se abren siempre."),
        label=_l("Extensions that open in the viewer"),
        page="preview",
        words="extensiones texto código markdown abrir extensions"),
    "preview.blocked_extensions": Field(
        doc=("Extensiones que nunca se abren en el visor, aunque estén en la lista anterior: se descargan. De forma predeterminada, "
             "archivos de texto que suelen guardar secretos o claves: `asc`, `env`, `key`, `pem` y `ppk`. Un archivo "
             "sin extensión que empieza por punto cuenta como si lo fuera: `.env` se bloquea con `env`."),
        label=_l("Never open in the viewer"),
        page="preview",
        words="extensiones bloquear excluir nunca descargar block exclude"),
    "maintenance.backup_keep_count": Field(
        doc="Las últimas copias que se guardan en `<data_dir>/backups`, sean de cuando sean. Es el primero de los "
            "[escalones de la retención](../administracion/sistema/copias.md#retencion): una copia se queda si la pide alguno.",
        label=_l("Latest backups to keep"),
        page="backups",
        words="copias conservar backup retención escalones últimas"),
    "maintenance.backup_keep_daily_count": Field(
        doc="Días de los que se guarda la copia más nueva, contando hoy; `0` = este escalón no cuenta.",
        label=_l("Backups to keep: one a day"),
        page="backups",
        words="copias conservar backup retención escalones diaria día"),
    "maintenance.backup_keep_weekly_count": Field(
        doc="Semanas (de lunes a domingo) de las que se guarda la copia más nueva, contando esta; `0` = no cuenta.",
        label=_l("Backups to keep: one a week"),
        page="backups",
        words="copias conservar backup retención escalones semanal semana"),
    "maintenance.backup_keep_monthly_count": Field(
        doc="Meses de los que se guarda la copia más nueva, contando este; `0` = no cuenta.",
        label=_l("Backups to keep: one a month"),
        page="backups",
        words="copias conservar backup retención escalones mensual mes"),
    "maintenance.backup_keep_yearly_count": Field(
        doc="Años de los que se guarda la copia más nueva, contando este; `0` = no cuenta.",
        label=_l("Backups to keep: one a year"),
        page="backups",
        words="copias conservar backup retención escalones anual año"),
    "maintenance.backup_rotate_manual": Field(
        doc=("Las copias **hechas a mano** (desde la web, la API o `storageweb backup-create`) entran en los escalones como "
             "las automáticas, aquí y fuera del servidor. Desactivado, se quedan hasta que alguien las elimine."),
        label=_l("The ones made by hand follow the steps too"),
        page="backups",
        words="copias conservar backup retención escalones manual a mano omitir excluir"),
    "maintenance.backup_max_mb": Field(
        doc="Espacio, en MB, que pueden ocupar las copias que se guardan por los escalones: si se pasa, se eliminan antes las más "
            "antiguas (nunca la más nueva que se puede restaurar). `0` = sin límite.",
        label=_l("Backups: at most this space (MB)"),
        page="backups",
        words="copias conservar backup retención escalones espacio límite tamaño máximo"),
    "maintenance.backup_unusable_keep_days": Field(
        doc="Días que se guarda una copia desde que se sabe que no se podrá restaurar aquí (de una versión anterior no "
            "compatible, o dañada); `0` = se elimina al hacer la siguiente.",
        label=_l("Backups that are no longer any use here: days they are kept"),
        page="backups",
        words="copias conservar backup retención escalones dañada incompatible días"),
    "maintenance.backup_safety_keep_days": Field(
        doc="Días que se guardan las copias que se hacen solas antes de restaurar otra; `0` = siempre.",
        label=_l("Backups from before restoring: days they are kept"),
        page="backups",
        words="copias conservar backup retención escalones antes de restaurar días"),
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
             "`300`; predeterminado: `60`. Una tarea se ejecuta en la primera vuelta tras cumplirse su intervalo, así que "
             "puede retrasarse hasta este tiempo. Se aplica desde la vuelta siguiente, sin reiniciar."),
        label=_l("The scheduler looks every (seconds)"),
        page="maintenance",
        words="programador cada segundos mira vuelta intervalo cron scheduler tick"),
    "maintenance.max_history_runs": Field(
        doc=("Cuántas **ejecuciones enteras** (con lo que encontró cada una) se guardan de cada tarea de "
             "mantenimiento, para su historial; predeterminado: `200`, `0` = todas. Al apuntar una nueva se borran las que "
             "sobran de esa tarea. Las que van cada pocos minutos llenan 200 en unas horas: si se quiere su historial "
             "de días, hay que subirlo (cada una ocupa poco, pero son muchas). La pestaña *Ahora* no depende de esto: "
             "cuenta con `maintenance.summary_keep_days`."),
        label=_l("Runs kept of each task"),
        page="maintenance",
        words="historial ejecuciones guardar conservar límite 200 tareas mantenimiento vueltas"),
    "maintenance.db_size_keep_days": Field(
        doc=("Cuántos días de **tamaño de la base de datos** se guardan (uno por día, de la tarea *Espacio del "
             "almacenamiento*: *Base de datos → Cómo ha crecido*); predeterminado: `90`, `0` = siempre."),
        label=_l("Days of database size"),
        page="maintenance",
        words="tamaño base datos crecido historia días guardar"),
    "maintenance.space_history_keep_days": Field(
        doc=("Cuántos días de **espacio** de los discos del servidor y de cada ubicación de almacenamiento se guardan "
             "(uno por día, de la tarea *Espacio del almacenamiento*: el *Resumen* y *Almacenamiento*, con el "
             "ritmo y «se llenaría en»); predeterminado: `120`, `0` = siempre."),
        label=_l("Days of disk and location space"),
        page="maintenance",
        words="espacio discos ubicaciones historia días ritmo llenaría guardar"),
    "maintenance.location_max_sizes": Field(
        doc=("Cuántas **medidas de carpetas** guarda el explorador de cada ubicación de almacenamiento (las más "
             "recientes); predeterminado: `500`, de `10` a `100000`."),
        label=_l("Folder sizes kept per location"),
        page="maintenance",
        words="explorador ubicaciones medidas tamaños carpetas guardar"),
    "maintenance.summary_keep_days": Field(
        doc=("Cuántos días se guarda el **resumen por tarea y hora** de la pestaña *Ahora* (cuántas veces se ejecutó "
             "cada tarea y cómo fue); predeterminado: `90`, `0` = siempre. *Todo*, en *Ahora*, es lo que se guarda."),
        label=_l("Days of the summary"),
        page="maintenance",
        words="resumen ahora días guardar conservar historial horas tareas mantenimiento"),
    "maintenance.schedule": Field(
        doc=("Cada cuánto se ejecuta cada tarea de mantenimiento, en minutos, por su nombre (`session_cleanup`, `trash_check`, "
             "`link_cleanup`…); `0` = nunca (solo con *Ejecutar ahora*). Solo las que se cambian: el resto va cada "
             "cuánto de forma predeterminada. De 5 a 43200 minutos. Ej.: `{\"trash_check\": 360, \"link_cleanup\": 0}`."),
        label=_l("How often each task runs"),
        page="maintenance",
        words="programar programación tareas cada cuánto intervalo minutos horas mantenimiento"),
    "maintenance.schedule_at": Field(
        doc=("Las tareas que van a una hora en lugar de cada cierto tiempo, por su nombre: `\"03:00\"` (todos los "
             "días), `\"1,3,5 03:00\"` (esos días de la semana, 1 = lunes, 7 = domingo), `\"m1,15 04:30\"` (esos días "
             "del mes; si el mes no llega, el último); una o varias horas (`\"03:00,15:00\"`). Si el servicio estaba "
             "parado a esa hora, la hace al arrancar; si nunca se hizo, espera a su hora. En la zona horaria "
             "`timezone` (*Sistema → General*). Una tarea en *Nunca* (`maintenance.schedule` a `0`) no va ni a su "
             "hora. Ej.: `{\"backup\": \"03:00\", \"vulnerability_check\": \"7 04:30\"}`."),
        label=_l("At what time each task runs"),
        page="maintenance",
        words="hora fija programar a las madrugada cron día semana mes lunes"),
    "maintenance.offsite_keep_count": Field(
        doc="Las últimas copias que se guardan en la ubicación de fuera. Sus escalones son como los de aquí (`maintenance.backup_keep_*`).",
        label=_l("Latest backups to keep in the location"),
        page="backups",
        words="copias conservar backup retención escalones remota offsite fuera últimas"),
    "maintenance.offsite_keep_daily_count": Field(
        doc="Días de los que se guarda la copia más nueva en la ubicación; `0` = no cuenta.",
        label=_l("Backups to keep in the location: one a day"),
        page="backups",
        words="copias conservar backup retención escalones remota offsite fuera diaria día"),
    "maintenance.offsite_keep_weekly_count": Field(
        doc="Semanas de las que se guarda la copia más nueva en la ubicación; `0` = no cuenta.",
        label=_l("Backups to keep in the location: one a week"),
        page="backups",
        words="copias conservar backup retención escalones remota offsite fuera semanal semana"),
    "maintenance.offsite_keep_monthly_count": Field(
        doc="Meses de los que se guarda la copia más nueva en la ubicación; `0` = no cuenta.",
        label=_l("Backups to keep in the location: one a month"),
        page="backups",
        words="copias conservar backup retención escalones remota offsite fuera mensual mes"),
    "maintenance.offsite_keep_yearly_count": Field(
        doc="Años de los que se guarda la copia más nueva en la ubicación; `0` = no cuenta.",
        label=_l("Backups to keep in the location: one a year"),
        page="backups",
        words="copias conservar backup retención escalones remota offsite fuera anual año"),
    "notifications.language": Field(
        doc="Idioma de los avisos para la administración (`en` o `es`); vacío = el idioma predeterminado "
            "(`default_locale`). Los avisos personales van en el idioma que cada persona eligió en su perfil.",
        label=_l("Language of the notifications"),
        page="notifications",
        words="notificaciones avisos idioma language"),
    "notifications.remind_hours": Field(
        doc="Cada cuántas horas se recuerda un aviso del Resumen que sigue pendiente (de 0 a 720; 0 = nunca). De "
            "serie, una vez al día.",
        label=_l("Remind pending alerts every (hours)"),
        page="notifications",
        words="notificaciones recordatorio recordar pendiente horas reminder"),
    "notifications.email.enabled": Field(
        doc="Enviar avisos por **correo**, por un servidor SMTP o por Microsoft 365 "
            "(`notifications.email.method`). También lleva los avisos personales, a la dirección de cada cuenta.",
        label=_l("Send notifications by email"),
        page="notifications",
        words="notificaciones correo email smtp enviar mail"),
    "notifications.email.method": Field(
        doc="Cómo se envía el correo: `smtp` (predeterminado: un servidor de correo saliente) o `graph` (**Microsoft 365** "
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
    "notifications.email.graph_tenant_id": Field(
        doc="Con Microsoft 365: el tenant de Entra ID (su GUID o su dominio, `empresa.onmicrosoft.com`). Lo rellena "
            "*Registrar la aplicación en Entra ID*.",
        label=_l("Tenant ID"),
        page="notifications",
        words="microsoft 365 tenant inquilino entra"),
    "notifications.email.graph_client_id": Field(
        doc="Con Microsoft 365 y `app`: el *Application (client) ID* de la aplicación de Entra ID que envía. Lo "
            "rellena *Registrar la aplicación en Entra ID*.",
        label=_l("Client ID"),
        page="notifications",
        words="microsoft 365 client id aplicación entra"),
    "notifications.email.graph_user_tenant_id": Field(
        doc="Con Microsoft 365 y `user`: el tenant de la aplicación propia con que se inicia sesión con la cuenta (su "
            "GUID o su dominio). Lo rellena *Registrarla en Entra ID* del modo cuenta; aparte de `graph_tenant_id`.",
        label=_l("Tenant of the sign-in application"),
        page="notifications",
        words="microsoft 365 tenant cuenta aplicación propia iniciar sesión"),
    "notifications.email.graph_user_client_id": Field(
        doc="Con Microsoft 365 y `user`: el *Application (client) ID* de la aplicación propia con que se inicia sesión "
            "con la cuenta (solo `Mail.Send` y `offline_access` delegados, sin secreto). Vacío = el cliente público de "
            "Microsoft («Microsoft Graph Command Line Tools»). Aparte de `graph_client_id` (la del modo `app`): cada "
            "modo conserva la suya.",
        label=_l("Client ID of the sign-in application"),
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
    "notifications.email.graph_secret_expires_at": Field(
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
            "reparar); 24 de forma predeterminada. El portal de Entra ofrece hasta 24, pero por la API pueden durar más (hasta 1200 "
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
        doc="Cómo se protege la conexión: `starttls` (predeterminado: se cifra tras conectar, puerto 587), `tls` (cifrada "
            "desde el principio, puerto 465) o `none` (sin cifrar: solo a un relé de la red interna).",
        label=_l("Connection security"),
        page="notifications",
        words="smtp tls starttls ssl cifrado seguridad"),
    "notifications.email.username": Field(
        doc="Usuario del servidor SMTP; vacío = sin autenticación (un relé que acepta por IP).",
        label=_l("SMTP user"),
        page="notifications",
        words="smtp usuario login autenticación"),
    "notifications.email.graph_credential": Field(
        doc=("O una credencial guardada de aplicación (`app_secret`, su `uid`): su secreto sustituye a "
             "`graph_client_secret`. Tiene que ser de esa aplicación (su ID de cliente, el de `graph_client_id`). "
             "Renovar el secreto desde aquí lo cambia en la credencial."),
        label=_l("Saved credential"),
        page="notifications",
        words="microsoft 365 graph credencial guardada secreto aplicación"),
    "notifications.email.credential": Field(
        doc=("O una credencial guardada de usuario y contraseña (su `uid`, de `security.credentials`): sustituye a "
             "`username` y `password`. Cambiarla en *Seguridad → Credenciales* la cambia aquí."),
        label=_l("Saved credential"),
        page="notifications",
        words="smtp credencial guardada usuario contraseña"),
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
    "notifications.email.to_admins": Field(
        doc="Enviar también los avisos para la administración a cada administrador (rol `admin`, cuenta activa) "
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
            "atención ya (una IP bloqueada, una copia que falla…). Encendido de forma predeterminada.",
        label=_l("Without sound unless urgent"),
        page="notifications",
        words="telegram sonido silencio silencioso notificación urgente"),
    "notifications.telegram.topics": Field(
        doc="En un grupo de Telegram con temas, a qué tema va cada tipo de notificación de la administración: "
            "`{\"security\": 12, \"system\": 15}` (`security`, `accounts`, `system`, `overview`). El número del tema "
            "es el que se ve en el enlace de un mensaje suyo (`t.me/c/…/<tema>/…`). Lo que no tiene tema va al "
            "general; se aplica a los chats que son grupos con temas (con varios, los mismos números).",
        label=_l("Topics"),
        page="notifications",
        words="telegram temas topics foro grupo hilo"),
    "notifications.telegram.personal_enabled": Field(
        doc="También las notificaciones personales por Telegram, a quien vincule su Telegram en *Mi perfil → "
            "Notificaciones* (con el bot de `token`). Encendido de forma predeterminada.",
        label=_l("Personal notifications by Telegram too"),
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
        doc="Qué canales reciben cada aviso para la administración, solo los que cambian respecto a lo predeterminado: "
            "`{\"ip_banned\": [\"email\", \"teams\"], \"user_created\": []}`. Los avisos y a dónde van de forma predeterminada, "
            "en la guía de Notificaciones.",
        label=_l("What is notified, and where"),
        tip=_l("A chip with a dashed border is a channel that is off: it sends nothing. If it is marked (in blue), that "
               "notification will start arriving there as soon as the channel is turned on. «All to all» and «None» mark "
               "or unmark every channel of the group, also those that are off."),
        page="notifications",
        words="notificaciones eventos avisos matriz canales qué se avisa"),
    "notifications.personal_enabled": Field(
        doc="Avisar a cada persona de lo suyo (archivos recibidos en sus buzones, enlaces que caducan, inicios de "
            "sesión desde una dirección nueva, cambios en su seguridad, cuota casi llena), por correo a la dirección de "
            "su cuenta o por Telegram si lo vinculó (`notifications.telegram.personal_enabled`). Cada una elige en *Mi perfil → "
            "Notificaciones* cuáles y por qué canal. Necesita el correo o Telegram encendidos.",
        label=_l("Personal notifications"),
        page="notifications",
        words="notificaciones personales usuarios correo perfil avisos propios"),
    "notifications.history_keep_days": Field(
        doc=("Cuántos días se guarda el **historial de envíos** de las notificaciones (la pestaña *Avisos*; lo "
             "borra la tarea *Notificaciones*); predeterminado: `30`, `0` = siempre."),
        label=_l("Notification history (days)"),
        page="maintenance",
        words="historial envíos notificaciones avisos días guardar borrar"),
    "notifications.personal_not_offered": Field(
        doc="Los avisos personales que no se ofrecen (sus nombres, como `link_downloaded`): nadie los recibe ni los ve "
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
            "configuración); al menos 16 caracteres. Generado desde la página, se muestra una sola vez; nunca se vuelve a "
            "mostrar.",
        label=_l("Metrics token"),
        page="monitoring",
        words="métricas token prometheus"),
    "metrics.allowed_networks": Field(
        doc="IPs o redes (CIDR) desde las que se puede leer `/metrics` sin token. Sin token ni redes, solo desde el "
            "propio servidor.",
        label=_l("Networks allowed to read the metrics"),
        page="monitoring",
        words="métricas redes permitidas ip prometheus"),
    "metrics.reads_keep_days": Field(
        doc=("Cuántos días se guardan las lecturas de `/metrics` (cuándo, desde qué dirección, cómo entró, lo que "
             "tardó), sumadas por hora: la pestaña *Ahora* de Monitorización. Lo anterior se borra al empezar cada "
             "hora. Predeterminado: `30`; `0` = siempre."),
        label=_l("Metrics reads kept (days)"),
        page="maintenance",
        words="métricas lecturas prometheus historial días guardar metrics reads"),
    "branding.primary_color": Field(
        doc="Color principal de la interfaz (`#rrggbb`). Vacío = el predeterminado.",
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
    "branding.link_art": Field(
        doc=("Fondo de la página que ve quien abre un **enlace para compartir**: una lista de `classic`, `sync`, "
             "`waves`, `mosaic`, `layers` (las ilustraciones del inicio de sesión) y `photo` (su foto propia, "
             "`branding.link_image`, si la hay): con una, siempre esa; con varias, una distinta en cada visita. "
             "Vacía = el mismo fondo que el inicio de sesión; `[\"random\"]` = uno al azar de todos en cada visita."),
        label=_l("Background of the share link page"),
        page="appearance",
        words="enlace compartir página pública fondo imagen ilustración share link background"),
    "branding.link_layout": Field(
        doc=("El texto a la izquierda de la tarjeta en la página de un **enlace para compartir**: `brand` (el nombre "
             "del servidor y por qué el enlace es de fiar: privado, con caducidad, comprobable con su huella), `who` "
             "(quién lo comparte y el nombre de lo compartido, en grande) o `none` (sin texto: la tarjeta en el centro "
             "y el aviso de privacidad debajo)."),
        label=_l("Text of the share link page"),
        page="appearance",
        words="enlace compartir página pública texto diseño marca share link text layout"),
    "branding.link_panel": Field(
        doc=("Cómo se separa del fondo el texto de la página de un **enlace para compartir** (con `branding.link_layout` "
             "`brand` o `who`), para que se lea sobre cualquier imagen: `card` (un panel gemelo de la tarjeta: mismo "
             "fondo, borde y sombra), `band` (una franja oscura a toda la altura, a la izquierda), `fade` (un velo que "
             "oscurece la imagen hacia la izquierda, sin panel), `veil` (un velo más fuerte en toda la imagen, sin "
             "panel) o `blur` (desenfoca lo de detrás, con borde y sombra)."),
        label=_l("Panel of the text of the share link page"),
        page="appearance",
        words="enlace compartir página pública texto panel fondo velo desenfoque franja share link panel"),
    "branding.unsaved_mark": Field(
        doc=("Cómo se marca en los formularios de la administración un campo **cambiado y sin guardar**. Siempre con "
             "el contorno ámbar y, además: `label` (la etiqueta «sin guardar» encima), `dot` (un punto en la esquina), "
             "`pencil` (un lápiz en la esquina), `name` (un punto junto a su nombre), `corner` (la esquina doblada) o "
             "`undo` (un botón ↶ en la esquina que devuelve ese campo a lo guardado)."),
        label=_l("Mark of unsaved changes"),
        page="appearance",
        words="sin guardar cambios cambiado marca formulario contorno punto lápiz deshacer unsaved changes dirty mark"),
    "branding.link_image": Field(
        doc=("Foto propia del fondo de la página de un enlace para compartir: la rellena la subida desde *Sistema → "
             "Apariencia* (`share.jpg`, `share.webp`…). Sale si `branding.link_art` incluye `photo`."),
        label=_l("Share link page photo"),
        page="appearance",
        words="foto imagen fondo enlace compartir página pública share link background photo"),
    "branding.login_image": Field(
        doc="Imagen del lateral del inicio de sesión: la rellena la subida desde *Sistema → Apariencia* "
            "(`login.jpg`, `login.webp`…). Vacío = la ilustración de serie elegida (`branding.login_art`).",
        label=_l("Sign-in image"),
        page="appearance",
        words="imagen fondo inicio sesión login marca branding background image"),
}
