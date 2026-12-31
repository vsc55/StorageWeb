"""Valores por defecto y constantes de configuración."""
from __future__ import annotations

ROLES = ("admin", "user", "none")
PERMISSIONS = ("upload", "download", "mkdir", "rename", "delete", "edit", "share_links", "view_trash", "download_quarantined")
# Los que un administrador no tiene por serlo: se dan con un rol (a un administrador, por un grupo). «download_quarantined»:
# descargar lo que Integridad tiene en cuarentena, para analizarlo (core/integrity.can_analyze)
BY_ROLE_ONLY = ("download_quarantined",)
# Quién debe tener la verificación en dos pasos (security.mfa_required)
MFA_POLICIES = ("off", "admins", "all")
# Temas de la web (default_theme y el de cada persona): «system» = el del sistema operativo de quien la ve
THEMES = ("system", "light", "dark")
# Cómo se ve una carpeta con más elementos que tables.folder_page_size (tables.listing_mode): cargando más al bajar,
# por páginas, o solo los primeros y el resto buscando con el filtro
LISTING_MODES = ("scroll", "pages", "search")
# Reenvío de la auditoría (audit.*, storageweb/siem.py): formatos del mensaje syslog, facilidades y transportes
AUDIT_FORMATS = ("rfc5424", "json", "cef")
SYSLOG_FACILITIES = {"user": 1, "auth": 4, "authpriv": 10, **{f"local{i}": 16 + i for i in range(8)}}
SYSLOG_PORTS = {"udp": 514, "tcp": 514, "tls": 6514}
PAGE_SIZE_RANGE = (50, 5000)
# ``durability``: lo que se confirma aguanta un corte de luz, o se va más deprisa (storageweb/fsutil.py)
DURABILITIES = ("full", "normal")
# Las columnas del explorador además de Nombre, en su orden de serie (core/browse.BROWSE_COLUMNS les pone título y
# ancho): las claves de tables.browse_columns, tables.browse_widths (más «name») y de lo de cada persona
BROWSE_COLUMN_KEYS = ("type", "size", "mtime", "added_by", "added_at", "edited_by", "edited_at", "downloads",
                      "links", "favorite", "opened", "copies")
BROWSE_WIDTH_RANGE = (50, 1200)
# Ilustraciones de serie del inicio de sesión (web/static/img/login-<clave>.svg)
LOGIN_ARTS = ("classic", "sync", "waves", "mosaic", "layers")
# Valores de branding.login_art: una de ellas o «random» (una distinta en cada carga)
LOGIN_ART_CHOICES = (*LOGIN_ARTS, "random")
# Fondos de la página de un enlace para compartir (branding.link_art): las ilustraciones y «photo», su foto propia
# (branding.link_image); [] = el mismo que el inicio de sesión; ["random"] = uno al azar de todos en cada visita
LINK_ARTS = (*LOGIN_ARTS, "photo")
# El texto de esa página (branding.link_layout): brand (la marca y por qué es de fiar), who (quién lo comparte y qué)
# o none (sin texto: la tarjeta en el centro)
LINK_LAYOUTS = ("brand", "who", "none")
# Cómo se separa ese texto del fondo (branding.link_panel; solo con texto): card (gemela de la tarjeta), band (franja
# lateral a toda la altura), fade (velo que oscurece hacia la izquierda), veil (velo más fuerte en toda la imagen) o
# blur (desenfoque con borde y sombra)
LINK_PANELS = ("card", "band", "fade", "veil", "blur")
# Cómo se marca en los formularios un campo cambiado sin guardar (branding.unsaved_mark): siempre con el contorno
# ámbar, y además label (la etiqueta «sin guardar»), dot (un punto en la esquina), pencil (un lápiz en la esquina),
# name (un punto junto a su nombre), corner (la esquina doblada) o undo (un botón ↶ que lo devuelve a lo guardado)
UNSAVED_MARKS = ("label", "dot", "pencil", "name", "corner", "undo")

# Secciones que se pueden editar desde la web (se guardan en SQLite y prevalecen sobre config.json).
# El resto (server, data_dir, database, secret_key, session) solo se configura en config.json
# porque afectan al arranque.
# Extensiones que abre el visor de serie (preview.extensions): Markdown, HTML y SVG (como código), texto, datos y código
PREVIEW_EXTENSIONS = tuple(sorted({
    "md", "markdown", "mdown", "mkd", "mkdn",
    "html", "htm", "xhtml", "svg",
    "txt", "text", "log", "csv", "tsv", "json", "jsonl", "ndjson", "xml", "yml", "yaml", "toml", "ini", "cfg",
    "conf", "config", "properties", "rst", "adoc", "tex", "srt", "vtt", "diff", "patch", "reg", "nfo",
    "py", "pyw", "js", "mjs", "cjs", "ts", "tsx", "jsx", "css", "scss", "sass", "less", "sh", "bash", "zsh",
    "fish", "ps1", "psm1", "psd1", "bat", "cmd", "vbs", "vb", "c", "h", "cc", "cpp", "hpp", "cs", "java", "kt",
    "kts", "go", "rs", "rb", "php", "pl", "pm", "lua", "r", "swift", "scala", "groovy", "gradle", "sql", "dart",
    "m", "asm", "s", "mk", "cmake", "dockerfile", "gitignore", "gitattributes", "editorconfig",
    "vue", "svelte", "graphql", "proto", "tf", "hcl", "nix", "lock",
}))

# Bloqueadas de serie (preview.blocked_extensions): texto con secretos o claves privadas. `.env` cuenta como `env`
PREVIEW_BLOCKED = ("asc", "env", "key", "pem", "ppk")

RUNTIME_SECTIONS = ("app_name", "default_locale", "default_theme", "timezone", "tables", "branding", "network",
                    "storage", "quotas", "uploads", "finder", "permissions", "auth", "security", "maintenance", "metrics", "preview",
                    "audit", "links", "trash", "notifications", "integrity", "vulnerabilities", "vscode")

# Campos secretos: nunca se muestran en la web; si se guardan vacíos se conserva el valor anterior.
# Los de cada método de inicio de sesión los añade su proveedor (settings/auth_methods.py).
SECRET_FIELDS: list[tuple[str, ...]] = [("metrics", "token"), ("notifications", "email", "password"),
                                        ("notifications", "email", "graph_client_secret"),
                                        ("notifications", "teams", "url"), ("notifications", "telegram", "token"),
                                        ("notifications", "webhook", "url"), ("notifications", "webhook", "secret")]
SECRET_PATHS: set[str] = {".".join(keys) for keys in SECRET_FIELDS}

# Diccionarios que se tratan como un único valor al combinar ajustes web y config.json (no campo a
# campo): vaciarlos en la web debe dejarlos vacíos, no heredar las claves del fichero.
# (Los de los métodos de inicio de sesión, como auth.pam.role_mappings, los añade su proveedor.)
LEAF_PATHS: list[tuple[str, ...]] = [("quotas", "group_quotas"), ("tables", "browse_widths"), ("maintenance", "schedule"),
                                     ("maintenance", "schedule_at"), ("notifications", "events"),
                                     ("notifications", "telegram", "topics"), ("vscode", "proposed"),
                                     ("vscode", "required")]
# Los grupos de avisos de la administración que pueden ir a un tema de Telegram (core/notifications/events.GROUPS)
TELEGRAM_TOPIC_GROUPS = ("security", "accounts", "system", "overview")

# Notificaciones (core/notifications/): los canales, cómo se protege la conexión al servidor de correo y su puerto de serie
NOTIFY_CHANNELS = ("email", "teams", "telegram", "webhook")
SMTP_SECURITY = {"starttls": 587, "tls": 465, "none": 25}
# Cómo se envía el correo: por un servidor SMTP o por Microsoft 365 (Graph), y en ese caso, con qué se entra: una
# aplicación de Entra ID con su secreto (como un buzón) o la cuenta que inició sesión (como ella)
MAIL_METHODS = ("smtp", "graph")
GRAPH_AUTHS = ("app", "user")

# Tipos de caracteres que se pueden exigir en una contraseña (security.password_require)
PASSWORD_KINDS = ("lower", "upper", "digit", "symbol")
# La lista de contraseñas comunes de SecLists (licencia MIT), la misma de la que sale la de serie, en su versión actual
PASSWORD_COMMON_URLS = (
    "https://raw.githubusercontent.com/danielmiessler/SecLists/master/Passwords/Common-Credentials/"
    "Pwdb_top-1000000.txt",
    "https://raw.githubusercontent.com/danielmiessler/SecLists/master/Passwords/Common-Credentials/"
    "Language-Specific/Spanish_Pwdb_common-password-list-top-150.txt",
)
# Los meses que puede durar un secreto de cliente que crea StorageWeb en Entra ID (secret_months de cada Entra ID,
# notifications.email.graph_secret_months y los asistentes de registro). El portal de Entra ofrece hasta 24, pero la
# API de Microsoft Graph acepta más (si las directivas del tenant no lo impiden): solo un tope técnico, 100 años
MAX_SECRET_MONTHS = 1200

DEFAULTS: dict = {
    "app_name": "StorageWeb",
    # Idioma por defecto de la interfaz y de la CLI (en | es)
    "default_locale": "es",
    # Tema de quien no ha elegido uno (también la página de inicio de sesión): system, light o dark (THEMES)
    "default_theme": "system",
    # Zona horaria de StorageWeb (IANA); "" = la del sistema (TZ). La usan las horas fijas de las tareas de
    # mantenimiento
    "timezone": "Europe/Madrid",
    # Tablas y listas por páginas (la auditoría, «Recientes»; web/forms.per_page y _pager.html)
    "tables": {
        # Lo que se puede elegir en «Por página»
        "page_sizes": [10, 25, 50, 100, 250, 500],
        # «Por página» de serie, hasta que cada persona elige otro (se recuerda); si no está en page_sizes, se añade
        "per_page": 25,
        # Elementos de una carpeta que el explorador pinta de una vez, y qué hace con el resto (LISTING_MODES)
        "folder_page_size": 200,
        "listing_mode": "scroll",
        # Cómo ve el explorador quien no lo ha cambiado (o vuelve a lo de serie): las columnas visibles en su orden
        # («name» y BROWSE_COLUMN_KEYS; Nombre siempre se ve: si falta, la primera), su ancho en
        # píxeles por clave (y «name»; las que no estén, el suyo de serie) y el panel de detalles de la derecha abierto. Cada persona lo cambia para sí (users.ui_prefs)
        "browse_columns": ["name", "type", "size", "mtime"],
        "browse_widths": {},
        "browse_details": True,
    },
    "server": {
        "host": "127.0.0.1",
        "port": 8080,
        # Los procesos que atienden peticiones; con más de uno, cada uno con sus hilos (cli/supervisor.py)
        "processes": 1,
        "threads": 8,
        # Cuántos de esos hilos puede ocupar a la vez lo que tarda (los ZIP y las ubicaciones remotas); 0 = la mitad
        "slow_threads": 0,
        # Y cuántos, listando una carpeta de miles de archivos por la unidad de red; 0 = uno de cada cuatro
        "listing_threads": 0,
        # Los trabajos en segundo plano (copiar, mover, borrar, mantenimiento…) y las búsquedas que se hacen a la
        # vez; los demás esperan su turno
        "jobs_at_once": 4,
        "searches_at_once": 4,
        # True si hay un proxy inverso (nginx) delante que envía X-Forwarded-*
        "behind_proxy": True,
        # Tamaño máximo de cada petición HTTP (cada parte de una subida y la subida clásica sin JS)
        "max_request_mb": 2048,
        # Al parar, lo que se espera a que acabe lo que está en marcha (Docker corta a los 10 s)
        "stop_seconds": 7,
        # El identificador de este servidor (core/server_id.py): vacío = uno al azar, guardado en la base de datos
        "id": "",
    },
    # Si se deja vacío se genera y guarda en <data_dir>/secret_key
    "secret_key": "",
    "data_dir": "data",
    # Vacío = <data_dir>/storageweb.db. O la dirección de un servidor (databases.py), con la contraseña aparte
    "database": "",
    "database_password": "",
    # Esperar a que lo que se guarda esté en el disco (full) o no (normal): DURABILITIES
    "durability": "full",
    # Juego de ajustes web que usa esta instancia: varias instancias pueden compartir base de datos
    # con ajustes distintos, como si cada una tuviera su config.json
    "settings_profile": "default",
    # Nombre público (FQDN) con el que entran los usuarios: "files.empresa.es" (se asume HTTPS). Se usa
    # para las URLs externas: la de vuelta de Entra ID y la de salida. Vacío = el host de cada petición.
    "network": {
        "public_url": "",
        # Con server.behind_proxy: número de proxies encadenados delante (nginx = 1; CDN + nginx = 2). Se puede
        # cambiar desde la web sin reiniciar (web/proxy.py lo toma en cada petición)
        "proxy_hops": 1,
        # De quién se aceptan las cabeceras X-Forwarded-* (web/proxy.py): el propio equipo y las redes privadas (donde
        # suele estar el proxy, también en Docker). A quien conecte directamente desde otra dirección se le quitan
        "trusted_proxies": ["127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"],
    },
    "session": {
        "idle_hours": 8,
        # Lo más que dura una sesión desde que se inicia, aunque se use sin parar (0 = sin límite)
        "max_hours": 24,
        # Debe ser True en producción (HTTPS). False solo para pruebas en http://localhost
        "cookie_secure": True,
    },
    "storage": {
        # False = nadie tiene carpeta personal, solo las compartidas; las que hay no se borran y vuelven al encenderlo
        "home_enabled": True,
        # {username} se sustituye por el nombre de usuario (saneado)
        "home_template": "data/homes/{username}",
        "create_home": True,
        # Carpetas del disco del servidor en las que puede haber carpetas compartidas y personales (y lo único que
        # enseña el selector de rutas en el disco). [] = cualquiera (settings/server_paths.py)
        "allowed_folders": [],
        # Crea las carpetas de los shares si no existen (útil en desarrollo)
        "create_shares": False,
        "show_dotfiles": False,
        # Los archivos modificados en las últimas tantas horas llevan la marca «Reciente» (el explorador y Recientes,
        # donde además se marca lo que alguien cambió después de usarlo la persona); 0 = sin marca
        "recent_hours": 24,
        # Patrones (como .gitignore) de lo que no existe para nadie: ni se lista ni se abre ni se crea
        "hidden_patterns": [],
        # Lo que se guarda en «Recientes» de cada persona, en días (la tarea diaria borra lo anterior); 0 = siempre
        "recent_keep_days": 365,
        # Las páginas abiertas (el explorador, Recientes, la papelera) preguntan cada tantos segundos si algo cambió
        # (por la web, la unidad de red, la API…) y se ponen al día solas; 0 = nunca (storageweb/changes.py)
        "live_seconds": 5,
        # … y, en las carpetas de disco local, miran cada tantos segundos si se cambió algo fuera de StorageWeb
        # (directamente en el disco); 0 = nunca
        "live_scan_seconds": 30,
        # [{"uid", "address", "label", "path", "read_only", "trash_enabled", "users": ["*"], "read_only_users": [],
        #   "groups": [], "read_only_groups": []}]: uid = su identidad (UUID); address = su dirección; personas y grupos,
        #   por su uid
        "shares": [],
        # Almacenamientos externos; las carpetas los eligen con «location_uid».
        # [{"uid", "label", "type", <opciones del tipo>}]: cada tipo (S3, SMB…) declara sus opciones
        # en su backend (core/backends/<tipo>.py, settings/location_types.py)
        "locations": [],
        # Cuánto se espera a una ubicación (cada una puede tener lo suyo): a que acepte la conexión y, sin recibir nada,
        # al consultar (ver una carpeta…), al leer y al escribir
        "remote_connect_seconds": 10,
        "remote_query_seconds": 15,
        "remote_read_seconds": 30,
        "remote_write_seconds": 60,
        # Lo que puede durar entera una consulta, aunque vaya contestando
        "remote_total_seconds": 60,
        # Cuántas veces se intenta una petición que falla (S3 y Azure)
        "remote_attempts": 2,
        # Operaciones a la vez en cada una; 0 = las que caben entre todas (server.slow_threads)
        "remote_at_once": 0,
        # Tras tantas veces seguidas sin responder, falla al momento durante tantos segundos
        "remote_cut_after": 3,
        "remote_cut_seconds": 30,
        # Ubicación de las carpetas personales: "" = disco local (con home_template); si no, el uid de una ubicación
        # y home_location_template, la ruta dentro de ella
        "home_location": "",
        "home_location_template": "homes/{username}",
    },
    # Las cuotas de espacio
    "quotas": {
        # Cuota por defecto de las carpetas personales en MB (0 = sin cuota). Cada usuario puede tener la suya
        # (users.home_quota_mb), cada grupo la de sus miembros (group_quotas) y cada carpeta compartida, «quota_mb»
        "home_quota_mb": 0,
        # Cuota de la carpeta personal de los miembros de cada grupo: {"<uid del grupo>": 5120}. Si alguien está en varios,
        # la mayor (0 = sin cuota gana); la del propio usuario manda sobre todas
        "group_quotas": {},
        # True: lo que no quepa en la cuota no se puede subir, copiar ni mover (HTTP 507). False: solo avisa
        "enforce": True,
        # Desde qué porcentaje de la cuota se avisa (barra en ámbar, Resumen)
        "warn_percent": 90,
    },
    # Las subidas de archivos
    "uploads": {
        # Tamaño máximo por archivo en MB (0 = sin límite). Las subidas se hacen por partes,
        # así que no dependen de server.max_request_mb (que limita cada petición).
        "max_file_size_mb": 0,
        # Horas sin actividad tras las que se descarta una subida por partes a medias (y su .part)
        "keep_unused_hours": 24,
    },
    # El buscador: la página Buscar, el índice, las huellas y los duplicados (core/finder/)
    "finder": {
        # La página Buscar (y la API): para al llegar a tantos resultados, segundos o carpetas recorridas
        "max_results": 200,
        "max_seconds": 8,
        "max_folders": 20000,
        # Buscar también dentro de los archivos (texto, Office, OpenDocument y PDF con pypdf), de hasta tantos MB; en
        # las ubicaciones externas, solo en las que lo permiten (search_mode en su ficha: leer es descargar)
        "content": True,
        "content_max_mb": 20,
        # Las mudanzas reconocidas por el índice que se recuerdan (la historia de un archivo), en días; 0 = siempre
        "moves_keep_days": 90,
        # Lo que deja de estar se guarda en el índice tantas horas por si aparece en otro sitio (movido o renombrado)
        "gone_keep_hours": 48,
        # Las búsquedas que recuerda el historial de cada persona (sin contar las fijadas)
        "max_history": 20,
        # Cómo se busca: «live» = en el momento, recorriendo las carpetas; «index» = en el índice, que va en su archivo
        # (core/finder/index.py, la tarea finder_index lo rellena; lo aún no indexado se busca en el momento)
        "engine": "live",
        # El índice guarda también el texto de dentro (más rápido buscar por contenido; el índice ocupa más)
        "index_content": True,
        # Huellas (con el índice): el SHA-256 de los archivos que comparten tamaño con otro, para encontrar duplicados
        # (core/finder/duplicates.py). En el disco del servidor, siempre; en una ubicación externa, solo en «Dentro y
        # huella» (storage.locations[].search_mode = «hash»: calcularla es descargar). Más pequeños que hash_min_mb,
        # no (los vacíos, nunca). service_hashes: aprovechar la del propio servicio (MD5 de S3 o Azure, la de
        # Nextcloud) sin descargar
        "hashes": True,
        "service_hashes": True,
        "hash_min_mb": 0,
    },
    # Permisos del rol "user" (el rol "admin" los tiene todos)
    "permissions": {
        # edit: editar archivos de texto en el navegador (visor → Editar); share_links: enlaces para compartir (/s/…);
        # view_trash: ver la papelera, restaurar y eliminar para siempre lo que uno ve en ella (core/trash/)
        "user": {"upload": True, "download": True, "mkdir": True, "rename": False, "delete": False, "edit": False,
                 "share_links": False, "view_trash": False, "download_quarantined": False},
        # El rol de las cuentas nuevas (alta, CLI, importar y las que crea un método al entrar si el suyo está vacío):
        # «user», «admin» o la clave de un rol propio (core/roles.py)
        "default_role": "none",
    },
    # Vulnerabilidades (Seguridad → Vulnerabilidades, core/advisories/): una versión publicada hace menos de min_days
    # días se enseña como «reciente», y se recomienda la más nueva que ya los cumple (una versión maliciosa suele
    # detectarse y retirarse en los primeros días). 0 = cualquiera. Lo mismo que tools/deps.py y tools/vendor.py
    "vulnerabilities": {
        "min_days": 7,
        "history_keep_days": 365,        # el historial de comprobaciones (pestaña Ahora); 0 = siempre
    },
    # Integridad (Seguridad → Integridad, core/integrity.py, core/finder/integrity.py; necesita el índice de búsqueda):
    # avisar de lo cambiado fuera de StorageWeb, verificar las huellas (la tarea integrity_check, una vuelta completa
    # cada cycle_days, como mucho run_minutes por ejecución), bloquear lo cambiado fuera o dañado hasta que un
    # administrador lo libere, y avisar de un cambio masivo (mass_files archivos en mass_minutes minutos). «exclude»:
    # rutas o patrones (como storage.hidden_patterns; también «<carpeta>/<ruta>») que cambian otros programas a propósito
    "integrity": {
        "watch_outside_enabled": True,
        "verify_enabled": True,
        "block_enabled": True,
        "mass_alert_enabled": True,
        "mass_files": 200,
        "mass_minutes": 10,
        "cycle_days": 30,
        "run_minutes": 20,
        # Lo que se guarda: lo contado por intervalos (la pestaña Ahora) y los casos ya aceptados, en días;
        # 0 = siempre
        "activity_keep_days": 90,
        "closed_keep_days": 365,
        "exclude": [],
    },
    # Papelera (core/trash/): borrar mueve a «.sw-trash/» de la misma carpeta de StorageWeb y se puede deshacer
    "trash": {
        "enabled": True,
        # Las carpetas personales (cada compartida lo dice en storage.shares[].trash_enabled)
        "home_enabled": True,
        # Lo que está en la papelera cuenta para la cuota de la carpeta
        "counts_quota": False,
        # Una carpeta sustituida al mover o copiar encima («Overwrite: T» de WebDAV, «Reemplazar» en VS Code) va a la
        # papelera (se llevaría todo lo de dentro); los archivos sobrescritos nunca
        "keep_replaced_folders": True,
        # Limpieza (tarea trash_cleanup): lo borrado hace más de tantos días, y lo más antiguo mientras la papelera de
        # una carpeta ocupe más de tanto por ciento (de su cuota; sin cuota, del almacenamiento) o de tantos MB.
        # 0 = sin ese límite; todo a 0 = no se borra nada solo
        "keep_days": 30,
        "max_percent": 0,
        "max_mb": 0,
    },
    # Enlaces para compartir un archivo o una carpeta con gente de fuera (core/links/, /s/<token>)
    "links": {
        "enabled": True,
        # Caducidad que se propone y la máxima (días; 0 = sin máximo, y entonces se pueden crear sin caducidad)
        "default_days": 7,
        "max_days": 30,
        # Exigir contraseña a todos los enlaces
        "require_password": False,
        # Buzones: enlaces para que alguien de fuera SUBA archivos a una carpeta (sin ver lo que hay)
        "drop_boxes_enabled": True,
        # Días que se conservan los enlaces revocados o caducados (en la lista, con su filtro) antes de que la limpieza
        # diaria borre su fila; 0 = nunca. Su historial sigue (history_keep_days)
        "keep_days": 30,
        # Días que se conserva el historial de los enlaces (visitas, descargas…); 0 = siempre
        "history_keep_days": 0,
    },
    # Un apartado por método de inicio de sesión (local, pam, entra…): sus valores los declara cada
    # proveedor en providers/<método>/ y se añaden aquí al registrarlo (settings/auth_methods.py)
    "auth": {},
    "security": {
        # Las credenciales guardadas (Seguridad → Credenciales; settings/credentials.py): una lista por uid, campo a
        # campo como los proveedores (settings/items.py); las ubicaciones las nombran por su uid
        "credentials": [],
        # Por IP: fallos antes de bloquearla block_minutes
        "ip_max_failures": 5,
        # Por cuenta: fallos antes de bloquearla (antes, cada uno obliga a esperar más: core/throttle.LoginThrottle)
        "account_max_failures": 20,
        # Por cuenta, antes del bloqueo: fallos sin espera y la espera más larga (segundos; se dobla desde 1 s)
        "account_free_failures": 2,
        "account_max_wait_seconds": 60,
        "block_minutes": 15,
        # Bloqueo de IPs tras muchas infracciones (contraseñas erróneas, CSRF, tokens no válidos)
        "ip_ban_enabled": True,
        "ip_ban_threshold": 20,
        "ip_ban_window_minutes": 10,
        "ip_ban_minutes": 60,
        # Reincidentes: cada bloqueo automático de la misma dirección en 30 días dura más (1 día, 1 semana, siempre)
        "ip_ban_escalate": True,
        # Probar muchos nombres: con tantos nombres que no existen desde una dirección en esos minutos, bloquearla
        # (0 = no)
        "ip_ban_names_threshold": 10,
        "ip_ban_names_window_minutes": 60,
        # Nombres trampa: si no existe una cuenta con ese nombre, quien lo intente queda bloqueado al momento
        "ip_ban_trap_names": ["admin", "administrator", "administrador", "root", "test", "guest", "oracle", "postgres",
                             "ubuntu", "user"],
        # Una dirección desde la que entraron bien tantas personas distintas en 7 días es compartida (una oficina):
        # ni reincidente, ni por probar nombres, ni por nombres trampa (0 = ninguna lo es)
        "ip_ban_shared_accounts": 3,
        # Tokens de API personales (Authorization: Bearer sw_…)
        "api_tokens_enabled": True,
        # El explorador de la API (/api/v1/docs: la referencia con ejemplos y «probar», para quien ha entrado)
        "api_explorer_enabled": True,
        # Tokens de alcance administración (la API /api/v1/admin): apagados de serie; y desde qué redes valen (vacío =
        # desde cualquiera)
        "admin_tokens_enabled": False,
        "admin_token_allowed_networks": [],
        # Días como mucho que puede durar un token; 0 = sin límite (se pueden crear sin caducidad). También se
        # aplica a los que ya existen: dejan de valer al cumplir ese tiempo desde que se crearon
        "api_token_max_days": 0,
        # Aviso del Resumen: tokens que siguen valiendo pero nadie usa desde hace tantos días (0 = sin aviso)
        "api_token_unused_days": 90,
        # Días que siguen en el histórico los tokens revocados o caducados (0 = siempre)
        "api_token_keep_days": 365,
        # Lo más que puede pedir un token personal o de una aplicación: write (lectura y escritura) o read
        "api_token_max_scope": "write",
        # Cuántos tokens vigentes puede tener cada persona (0 = sin límite; los de administración, aparte)
        "api_token_max_per_user": 0,
        # Pedir la verificación en dos pasos (a quien la tiene) para crear o rotar un token personal
        "api_token_mfa": False,
        # Conectar una aplicación desde el navegador (/connect/<app>: la extensión de VS Code)
        "app_connect_enabled": True,
        # Unidad de red (WebDAV en /dav/): se entra con el usuario y un token de API como contraseña
        "webdav_enabled": True,
        # Admitir también la contraseña de la cuenta (usuarios locales y PAM) en WebDAV
        "webdav_passwords_enabled": False,
        # La unidad de red solo para ver y descargar (la web, igual)
        "webdav_read_only": False,
        # Lo más que dura un archivo en uso (LOCK) si el programa no lo renueva: si se cuelga, los demás esperan esto
        "webdav_lock_minutes": 60,
        # Desde qué redes se puede usar la unidad de red (vacío = desde cualquiera)
        "webdav_allowed_networks": [],
        # Quién debe tener la verificación en dos pasos (MFA_POLICIES): off, admins o all. Quien la tenga la usa siempre
        "mfa_required": "off",
        # Passkeys (WebAuthn) como segundo paso, además de la app de códigos. Necesitan network.public_url con un
        # nombre (no una IP) y HTTPS, salvo en localhost
        "passkeys_enabled": True,
        # Entrar solo con una passkey, sin escribir la contraseña (cuentas que guardan aquí su contraseña: las locales).
        # La passkey tiene que verificar a la persona (PIN, huella o cara): vale por los dos pasos
        "passkey_login_enabled": False,
        # El orden de los métodos de inicio de sesión (sus claves) en su página y en Seguridad → Inicio de sesión; los que
        # no están, detrás, en el suyo de serie (vacío = todos en el de serie)
        "login_order": [],
        # Rechazar, al ponerlas, las contraseñas más comunes (una lista local, sin consultar nada fuera: la de serie o
        # la propia de <data_dir>/common_passwords.txt, core/passwords.py)
        "password_reject_common": True,
        # Longitud mínima de una contraseña nueva de las cuentas locales: de 10 (nunca menos) a 128
        "password_min_length": 10,
        # Caracteres distintos como mínimo («aaaaaaaaaa»): de 1 (sin comprobar) a 20
        "password_min_distinct": 4,
        # Tipos de caracteres obligatorios (PASSWORD_KINDS): lower, upper, digit, symbol
        "password_require": [],
        # Rechazar las que contienen el nombre de usuario
        "password_reject_username": True,
        # Palabras propias que no puede contener (el nombre de la empresa, la ciudad…), sin distinguir mayúsculas
        "password_reject_words": [],
        # Rechazar las que aparecen en filtraciones (Have I Been Pwned, k-anonimato): sale a internet
        "password_reject_breached": False,
        # De dónde se descarga la lista propia de contraseñas comunes (Descargar ahora, CLI common-passwords)
        "password_common_urls": list(PASSWORD_COMMON_URLS),
        # Cada cuántas horas se comprueban solas las bibliotecas instaladas contra OSV.dev, PyPI y npm (sale a
        # internet): de serie, una vez al día; 0 = solo con el botón (un servidor sin salida a internet)
    },
    # Visor de archivos en el navegador (/view/…, core/preview/): texto, Markdown, imágenes, PDF, vídeo y audio
    "preview": {
        "enabled": True,
        # Diagramas ```mermaid``` de los .md, dibujados en un marco aislado; desactivado, se ve su código
        "diagrams": True,
        # Colores del código (Python, PHP, JavaScript, SQL…) con highlight.js; desactivado, se ve sin colores
        "highlight": True,
        # Imágenes, PDF, vídeo y audio en el visor (core/preview.MEDIA_TYPES), cada tipo por separado; apagado, se
        # descargan. Sin límite de tamaño: el navegador los pide por partes
        "images": True,
        "pdf": True,
        "video": True,
        "audio": True,
        # Miniaturas de las imágenes en el explorador (core/preview/thumbnails.py, con Pillow): las genera el servidor y las
        # guarda en <data_dir>/thumbnails. De una imagen de hasta thumbnail_max_mb; la caché, hasta
        # thumbnail_cache_mb (las menos usadas se borran)
        "thumbnails": True,
        "thumbnail_max_mb": 30,
        "thumbnail_cache_mb": 500,
        # Una miniatura que nadie ha pedido en tantos días se borra (0 = solo por el tamaño de la caché)
        "thumbnail_keep_unused_days": 60,
        # Tamaño máximo de un texto para verse en el navegador; más grande, se descarga
        "max_mb": 2,
        # Las extensiones (sin el punto) que se abren en el visor: la lista entera, editable. Las de Markdown se
        # ven con formato; html, htm, xhtml y svg, siempre como código
        "extensions": list(PREVIEW_EXTENSIONS),
        # Las que nunca se abren aunque estén en la lista anterior (se descargan): de serie, archivos de texto que
        # suelen guardar secretos o claves
        "blocked_extensions": list(PREVIEW_BLOCKED),
    },
    "maintenance": {
        # 0 = conservar toda la auditoría
        "audit_keep_days": 0,
        # Qué copias de seguridad se quedan (core/backups/retention.py), por escalones: las últimas, y la más nueva de cada
        # día, semana, mes y año de los últimos tantos (0 = ese escalón no cuenta)
        "backup_keep_count": 7,
        "backup_keep_daily_count": 14,
        "backup_keep_weekly_count": 8,
        "backup_keep_monthly_count": 12,
        "backup_keep_yearly_count": 3,
        # Las hechas a mano también entran en los escalones; si no, se quedan hasta que alguien las elimine
        "backup_rotate_manual": False,
        # Lo que pueden ocupar las que se quedan por los escalones, en MB (0 = sin límite)
        "backup_max_mb": 0,
        # Días que se guardan las que ya no se podrán restaurar aquí (0 = se van con la próxima copia) y las de antes de
        # restaurar (0 = siempre)
        "backup_unusable_keep_days": 30,
        "backup_safety_keep_days": 90,
        # Copia fuera del servidor: cada copia se envía también a esta ubicación de almacenamiento ("" = no),
        # a la carpeta offsite_path dentro de ella, que tiene sus propios escalones
        "offsite_location": "",
        "offsite_path": "storageweb-backups",
        "offsite_keep_count": 7,
        "offsite_keep_daily_count": 14,
        "offsite_keep_weekly_count": 8,
        "offsite_keep_monthly_count": 12,
        "offsite_keep_yearly_count": 3,
        # Cada cuánto se ejecuta cada tarea programada, en minutos (0 = nunca, solo a mano), por su nombre
        # ("session_cleanup", "trash_check"…): solo las que se cambian; el resto, cada cuánto de serie (core/maintenance.py)
        "schedule": {},
        # Cada cuántos segundos mira el programador del servicio qué tareas tocan (de 10 a 300)
        "scheduler_seconds": 60,
        # El historial de las tareas: cuántas ejecuciones enteras se guardan de cada una (0 = todas) y cuántos días el
        # resumen por tarea y hora de la pestaña Ahora (0 = siempre)
        "max_history_runs": 200,
        "summary_keep_days": 90,
        # Las historias que guardan las tareas, en días (0 = siempre): el tamaño de la base de datos y el espacio de
        # los discos y las ubicaciones; y las medidas de carpetas del explorador de ubicaciones, por ubicación
        "db_size_keep_days": 90,
        "space_history_keep_days": 120,
        "location_max_sizes": 500,
        # A qué hora va cada tarea que va cada 6 h, 12 h, día o semana, por su nombre: "03:00", o con el día de la
        # semana delante en las semanales ("1 03:00", 1 = lunes). Sin hora: cada cuánto desde la última vez
        "schedule_at": {},
    },
    # Reenvío de la auditoría a un SIEM (storageweb/siem.py): syslog (udp://, tcp:// o tls://host:puerto) y/o un
    # fichero con un evento JSON por línea. Vacíos = no se reenvía (la auditoría sigue en la base de datos)
    "audit": {
        # Niveles (storageweb/audit_levels.py): lo que se guarda (debug = todo) y lo que se reenvía al SIEM
        "min_level": "debug",
        "forward_min_level": "info",
        "syslog": "",
        "syslog_format": "rfc5424",     # rfc5424 | json | cef
        "syslog_facility": "local0",
        "syslog_ca_file": "",           # CA del colector (tls://); vacío = las del sistema
        "syslog_tls_verify": True,
        "file": "",
        # «Mi actividad» en Mi perfil: cada persona ve lo suyo de la auditoría (core/activity)
        "own_activity_enabled": True,
        # …desde ese nivel (debug = todo lo que se guarda de lo suyo)
        "own_activity_level": "debug",
    },
    # Avisos por correo, Microsoft Teams o un webhook (core/notifications/): de lo que pasa en el servidor, a los
    # administradores; y a cada persona de lo suyo, por correo (enlaces, inicios de sesión, cuota…)
    "notifications": {
        # Idioma de los avisos de administración ("" = default_locale); los personales, en el de cada persona
        "language": "",
        # Un aviso del Resumen que sigue pendiente se recuerda cada tantas horas (0 = nunca)
        "remind_hours": 24,
        "email": {
            "enabled": False,
            "method": "smtp",           # MAIL_METHODS: smtp | graph (Microsoft 365)
            # Microsoft 365: graph_auth app (la aplicación de Entra ID y su secreto; envía como «sender») o user (la
            # cuenta con la que se inició sesión en la página; envía como ella)
            "graph_auth": "app",
            "graph_tenant_id": "",
            "graph_client_id": "",
            "graph_user_tenant_id": "",    # con `user`: la aplicación propia SOLO para iniciar sesión (vacía = la de
            "graph_user_client_id": "",  # Microsoft); aparte de la del modo `app`, que se conserva al cambiar
            "graph_user_app_name": "",  # su nombre en Entra ID (lo guarda el registro: solo para enseñarlo)
            "graph_client_secret": "",
            # O una credencial guardada de aplicación (su uid): su secreto, en vez de graph_client_secret
            "graph_credential": "",
            # Caducidad del secreto (ISO 8601; la rellenan registrar, renovar y reparar; vacía = desconocida) y meses que
            # vale uno que crea StorageWeb (Microsoft admite hasta 24; las directivas del tenant pueden pedir menos)
            "graph_secret_expires_at": "",
            "graph_secret_months": 24,  # de serie, lo que ofrece el portal; por la API, más (MAX_SECRET_MONTHS)
            "graph_secret_warn_days": 30,  # días antes de que caduque el secreto en que avisa el Resumen
            # SMTP
            "host": "",
            "port": 587,
            "security": "starttls",     # SMTP_SECURITY: starttls | tls | none
            "username": "",
            "password": "",
            # O una credencial guardada de usuario y contraseña (Seguridad → Credenciales; su uid): manda sobre los dos
            "credential": "",
            "sender": "",               # la dirección del remitente: storageweb@empresa.es
            "to": [],                   # a quién van los avisos de administración
            "to_admins": True,             # y a los administradores que tengan correo en su cuenta
            "tls_verify": True,
        },
        # Microsoft Teams: la dirección del flujo «Publicar en un canal cuando se recibe una solicitud de webhook» de
        # Workflows (Power Automate)
        "teams": {"enabled": False, "url": ""},
        # Telegram: el token del bot (de @BotFather) y a qué chats escribe (personas, grupos o canales: su id numérico
        # o @nombre del canal)
        # quiet: lo que no es urgente, sin sonido; topics: el tema de cada tipo de notificación en un grupo con temas
        # ({grupo de avisos: número}); personal: también los avisos personales, a quien vincule su Telegram
        "telegram": {"enabled": False, "token": "", "chats": [], "quiet": True, "topics": {}, "personal_enabled": True},
        # Un JSON por POST a una dirección propia; con secret, firmado (HMAC-SHA256 en X-StorageWeb-Signature)
        "webhook": {"enabled": False, "url": "", "secret": "", "tls_verify": True},
        # Qué canales reciben cada aviso de administración ({"ip_banned": ["email"]}): solo los que cambian
        "events": {},
        # Avisos personales (solo por correo, a la dirección de cada cuenta), y los que no se ofrecen
        "personal_enabled": True,
        "personal_not_offered": [],
        # El historial de envíos (la pestaña Avisos), en días; 0 = siempre
        "history_keep_days": 30,
    },
    # Métricas para Prometheus en /metrics: con el token (Authorization: Bearer …) o desde las redes permitidas;
    # sin ninguno de los dos, solo desde el propio servidor
    "metrics": {
        "enabled": False,
        "token": "",
        "allowed_networks": [],
        "reads_keep_days": 30,          # las lecturas de /metrics que se guardan, por hora (Ahora); 0 = siempre
    },
    # Lo que el servidor propone (el valor de serie, que cada persona puede cambiar) y obliga a la extensión de VS Code
    # de quien sincroniza con él, ajuste → valor (los de cada carpeta de la extensión, settings/vscode_client.py); lo
    # que no está, lo decide cada persona. ``groups``: lo de algunos grupos, por prioridad (la de más arriba manda):
    # [{group_uid, proposed, required, free: [ajustes que deja a cada persona]}]
    "vscode": {
        "proposed": {},
        "required": {},
        "groups": [],
        # Solo este servidor: la extensión no deja usarlo junto a otros salvo los de ``allowed_server_ids`` (sus IDs,
        # core/server_id.py), si una directiva de la organización no dice qué servidores se usan
        "exclusive": False,
        "allowed_server_ids": [],
    },
    "branding": {
        # Color principal (#rrggbb); vacío = el de serie
        "primary_color": "",
        # Lo pone la subida del logo: logo.png, logo.svg…
        "logo": "",
        # Ilustración de serie del inicio de sesión (LOGIN_ART_CHOICES); una imagen subida manda sobre ella
        "login_art": "classic",
        # Lo pone la subida de la imagen del inicio de sesión: login.jpg, login.webp…; vacío = la ilustración
        "login_image": "",
        # La página de un enlace para compartir: sus fondos (LINK_ARTS; varios = uno al azar en cada visita; ninguno =
        # el del inicio de sesión) y su texto (LINK_LAYOUTS)
        "link_art": [],
        "link_layout": "brand",
        "link_panel": "card",
        # Cómo se marca un campo cambiado sin guardar (UNSAVED_MARKS)
        "unsaved_mark": "label",
        # Lo pone la subida de la foto de la página de un enlace: share.jpg, share.webp…
        "link_image": "",
    },
}


# Descripción de cada opción. Es la fuente de docs/referencia/configuracion.md
# (tools/gen_docs.py); un test comprueba que todas las claves de DEFAULTS están descritas.
# La documentación de cada campo (y su etiqueta, página y sinónimos) está en settings/fields/

# Campos de cada elemento de storage.shares (lista; no aparecen en DEFAULTS)
SHARE_FIELDS = ("uid", "address", "label", "location_uid", "path", "read_only", "quota_mb", "trash_enabled", "users", "read_only_users",
                "groups", "read_only_groups")
