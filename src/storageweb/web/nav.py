"""Mapa de la administración: zonas (barra lateral) y páginas (submenú de cada zona).

Es la única fuente de la navegación: la barra lateral, el submenú, el Resumen y el buscador se
construyen a partir de :data:`ZONES`. Cada página dice de qué tipo es:

- ``config``: un formulario que se aplica al guardar;
- ``op``: acciones que se aplican al momento (cerrar sesiones, bloquear IPs, copias…);
- ``info``: solo lectura.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from flask import request, url_for

from ..i18n import _l, _lp
from ..settings import fields, get_path
from ..settings.defaults import DEFAULTS


@dataclass(frozen=True)
class Page:
    """Una página de la administración: de aquí salen su enlace, su sitio en el menú y cómo la encuentra el buscador."""

    key: str
    label: object
    endpoint: str
    args: dict = field(default_factory=dict)
    kind: str = "config"            # config | op | info
    hint: object = ""               # una línea para el Resumen y el buscador
    also: tuple[str, ...] = ()      # otros endpoints (o prefijos «x.*») que cuentan como esta página
    words: str = ""                 # sinónimos para el buscador (en los dos idiomas)
    # El ajuste que enciende o apaga toda su función («links.enabled»): su interruptor va en la cabecera de la página
    # (admin/settings/_macros.html, page_switch) y, apagado, el menú lo dice. Solo si sin él no queda nada en marcha
    switch: str = ""

    def url(self, **extra) -> str:
        return url_for(self.endpoint, **self.args, **extra)

    @property
    def icon_id(self) -> str:
        """Su icono (de _icons.html): en el menú de la zona y en la cabecera de la página."""
        return PAGE_ICONS.get(self.key) or "settings"

    @property
    def short_label(self):
        """Su nombre en el menú de la zona plegado (icono y nombre corto, :data:`PAGE_SHORT_LABELS`); si no tiene, el de
        siempre."""
        return PAGE_SHORT_LABELS.get(self.key) or self.label

    @property
    def menu_label(self):
        """Su nombre en el menú de la zona: el de siempre si cabe en una línea junto a sus marcas (hasta
        :data:`MENU_CHARS` letras, en el idioma de ahora); si no, el corto (el título de la página no cambia y el
        enlace lleva el nombre entero en ``title``)."""
        return self.label if len(str(self.label)) <= MENU_CHARS else self.short_label

    def matches(self, endpoint: str, view_args: dict) -> bool:
        if endpoint == self.endpoint and all(view_args.get(k) == v for k, v in self.args.items()):
            return True
        return any(endpoint == a or (a.endswith("*") and endpoint.startswith(a[:-1])) for a in self.also)


@dataclass(frozen=True)
class Zone:
    key: str
    label: object
    icon: str
    pages: tuple[Page, ...]

    @property
    def first(self) -> Page:
        return self.pages[0]


def _settings(key: str, label, kind: str = "config", hint="", also: tuple[str, ...] = (), words: str = "",
              switch: str = "") -> Page:
    return Page(key, label, "settings.page", {"page_key":key}, kind, hint, also, words, switch)


OVERVIEW = Page("overview", _l("Overview"), "admin.index", also=("admin.search",))

ZONES: tuple[Zone, ...] = (
    Zone("people", _l("People"), "users", (
        Page("users", _l("Users"), "admin.users_index", kind="op", hint=_l("Accounts, roles and status"),
             also=("admin.user*",), words="usuarios cuentas alta baja importar entra directorio accounts import"),
        Page("groups", _l("Groups"), "groups.index", kind="op", hint=_l("Local and Entra ID groups and their members"),
             also=("groups.list_view", "groups.panel_view", "groups.pending_view", "groups.new", "groups.edit",
                   "groups.import_view"),
             words="grupos miembros members importar clonar desactivar entra directorio import clone disable"),
        _settings("sessions", _l("Sessions and tokens"), "op", _l("Who is signed in and which API tokens exist"),
                  also=("settings.token_expiry", "settings.token_new"), words="sesiones conectados tokens api signed"),
    )),
    Zone("access", _l("Access"), "key", (
        Page("shares", _l("Shared folders"), "access.shares",
             hint=_l("Each folder, who enters and with which permission"),
             also=("access.*",),
             words="carpetas compartidas shares acceso permiso folders matriz accesos grupos matrix"),
        _settings("links", _l("Share links"), hint=_l("Links for people without an account and drop boxes"),
                  words="enlaces compartir fuera público buzón subir link share drop box caducidad",
                  switch="links.enabled"),
        Page("roles", _l("Roles"), "roles.index", kind="op", hint=_l("What each person can do with the files"),
             also=("roles.*",),
             words="roles permisos rol crear nuevo subir descargar borrar renombrar compartir upload delete rename"),
        _settings("homes", _l("Personal folders"), hint=_l("Where personal folders live and how they are created"),
                  words="almacenamiento home carpeta personal plantilla crear storage", switch="storage.home_enabled"),
        _settings("quotas", _l("Quotas"), hint=_l("Space of personal folders, blocking and measuring the usage"),
                  words="cuota cuotas espacio límite bloquear medir uso quota"),
    )),
    Zone("security", _l("Security"), "shield", (
        _settings("security_status", _l("Security status"), "info",
                  _l("Key figures, what is right and what to review, and the latest security events"),
                  words="estado seguridad resumen tablero revisar sucesos dashboard posture"),
        _settings("vulnerabilities", _l("Vulnerabilities"), "op",
                  _l("Known vulnerabilities and new versions of the installed libraries"),
                  also=("settings.vulnerabilities_check*",),
                  words="vulnerabilidades cve osv bibliotecas dependencias versiones nuevas comprobar automático"),
        _settings("integrity", _l("Integrity"), "op",
                  _l("What changed outside StorageWeb, what no longer matches its fingerprint and mass changes"),
                  also=("settings.integrity_*",),
                  words="integridad cambiado fuera ransomware cifrado huella verificar bloquear corrupción integrity"),
        _settings("auth", _l("Sign-in"), hint=_l("Local users, PAM, Microsoft Entra ID and OAuth2 / OIDC"),
                  also=("settings.entraid_*",), words="inicio sesión login entra microsoft pam sso secreto secret"),
        _settings("passwords", _l("Passwords"), hint=_l("Length, kinds of characters and rejected passwords"),
                  words="contraseñas reglas longitud mayúsculas comunes prohibidas filtradas pwned lista password policy"),
        Page("credentials", _l("Credentials"), "credentials.index",
             hint=_l("Users, passwords and keys saved once and used in several places"), also=("credentials.*",),
             words="credenciales credencial almacén vault contraseña clave secreto cuenta de servicio usuario ssh "
                   "access key azure rotar caducar credentials secret"),
        _settings("blocking", _l("Blocking"), hint=_l("Failed sign-ins, blocked addresses and the allow list"),
                  words="bloqueo bloqueos intentos fallidos contraseña ip automático block bloqueadas desbloquear "
                        "ban unban lista permitidas allow"),
        _settings("apps", _l("API and WebDAV"),
                  hint=_l("API tokens, the administration API, WebDAV and other applications"),
                  words="tokens api webdav unidad red rclone scripts aplicaciones network drive"),
        _settings("vscode", _l("VS Code"),
                  hint=_l("What the server sets in the VS Code extension of whoever synchronizes with it"),
                  words="vscode visual studio code extensión sincronizar ajustes exclusiones conflictos fijar "
                        "extension sync settings"),
        _settings("audit", _l("Audit"), hint=_l("Who did what and when, how long it is kept and sending it to a SIEM"),
                  also=("admin.audit_export", "admin.audit_cleanup"),
                  words="auditoría registro eventos log retención nivel debug siem syslog wazuh splunk sentinel "
                        "graylog reenviar"),
    )),
    Zone("system", _l("System"), "settings", (
        _settings("general", _l("General"), hint=_l("Name, default language and time zone"),
                  words="nombre idioma zona horaria región language timezone"),
        _settings("appearance", _l("Appearance"),
                  hint=_l("Theme, logo and color, tables and lists, and the default file browser"),
                  words="apariencia aspecto interfaz tema claro oscuro logo color marca branding tablas listas paginación "
                        "por página explorador columnas carpetas grandes recientes ocultos appearance theme"),
        _settings("network", _l("Network and HTTPS"), hint=_l("Public address, reverse proxy and HTTPS"),
                  words="red https proxy fqdn dominio url pública public certificate"),
        Page("locations", _l("Storage"), "locations.index",
             hint=_l("Where the folders live: the disk of this server and the remote locations"), also=("locations.*",),
             words="almacenamiento externo remoto ubicaciones s3 minio bucket smb cifs samba nas storage remote "
                   "disco servidor carpetas permitidas base raíz restringir examinar allowed folders disk"),
        _settings("files", _l("Files"), hint=_l("Largest file, hidden for everyone, unfinished uploads and live updates"),
                  words="archivos ocultos hidden tamaño máximo subidas al día cambios files"),
        _settings("finder", _l("Finder"), hint=_l("How the Search page searches: at the moment or with an index"),
                  words="buscar búsqueda buscador índice indexar contenido motor rápido límites search index engine"),
        _settings("trash", _l("Trash"), hint=_l("Restoring what is deleted: how long, how much and the quota"),
                  words="papelera borrar recuperar restaurar deshacer eliminados días tamaño cuota recycle bin trash",
                  switch="trash.enabled"),
        _settings("preview", _l("File preview"), hint=_l("Text and Markdown viewer, diagrams and which files open"),
                  words="vista previa visor ver markdown texto diagramas mermaid colores extensiones preview viewer",
                  switch="preview.enabled"),
        _settings("backups", _l("Backups"), hint=_l("Create, restore, automatic and outside the server"),
                  words="copias seguridad backup restaurar automáticas cada horas conservar fuera servidor offsite s3 nas"),
        _settings("maintenance", _l("Maintenance"), hint=_l("Scheduled tasks: how often, run them now, history; the database"),
                  words="mantenimiento tareas programadas programar programación ejecutar ahora historial limpieza "
                        "comprobar papelera huérfanos medir base datos compactar vacuum auditoría"),
        _settings("monitoring", _l("Monitoring"), hint=_l("Metrics for Prometheus"),
                  words="monitorización métricas prometheus grafana metrics token", switch="metrics.enabled"),
        _settings("notifications", _l("Notifications"), hint=_l("Email, Microsoft Teams, Telegram and webhooks: what is notified and to whom"),
                  also=("settings.notifications_*",),
                  words="notificaciones avisos alertas correo email smtp microsoft 365 graph teams telegram bot webhook enviar personales notifications"),
        _settings("about", _l("Information"), "info", _l("Startup settings and where each value comes from"),
                  words="sistema información versión config.json system info"),
    )),
)

PAGES: dict[str, Page] = {p.key: p for z in ZONES for p in z.pages}

# La página de la documentación de cada página de la administración (ruta en docs/, con anclaje si es un apartado): el
# enlace «Ayuda» de su pantalla. La documentación de la administración sigue estas mismas zonas y páginas; una página
# nueva aquí necesita la suya allí (tests/unit/test_docs.py lo comprueba).
DOCS_URL = "https://vsc55.github.io/StorageWeb/"
HELP = {
    "overview": "administracion/index.md",
    "users": "administracion/personas/usuarios.md",
    "groups": "administracion/personas/grupos.md",
    "sessions": "administracion/personas/sesiones.md",
    "shares": "administracion/acceso/carpetas.md",
    "links": "administracion/acceso/enlaces.md",
    "roles": "administracion/personas/roles.md",
    "homes": "administracion/acceso/carpetas-personales.md",
    "quotas": "administracion/acceso/cuotas.md",
    "security_status": "administracion/seguridad/estado.md",
    "vulnerabilities": "administracion/seguridad/vulnerabilidades.md",
    "integrity": "administracion/seguridad/integridad.md",
    "auth": "administracion/seguridad/inicio-sesion.md",
    "passwords": "administracion/seguridad/contrasenas.md",
    "credentials": "administracion/seguridad/credenciales.md",
    "blocking": "administracion/seguridad/intentos.md",
    "apps": "administracion/seguridad/aplicaciones.md",
    "vscode": "administracion/seguridad/vscode.md",
    "audit": "administracion/seguridad/auditoria.md",
    "general": "administracion/sistema/general.md",
    "appearance": "administracion/sistema/apariencia.md",
    "network": "instalacion/https.md",
    "locations": "administracion/sistema/ubicaciones.md",
    "files": "administracion/sistema/archivos.md",
    "finder": "administracion/sistema/buscador.md",
    "trash": "administracion/sistema/papelera.md",
    "preview": "administracion/sistema/vista-previa.md",
    "backups": "administracion/sistema/copias.md",
    "maintenance": "administracion/sistema/mantenimiento.md",
    "monitoring": "administracion/sistema/monitorizacion.md",
    "notifications": "administracion/sistema/notificaciones.md",
    "about": "operacion/solucion-problemas.md",
}


def help_url(key: str) -> str | None:
    """La dirección de la documentación publicada de la página ``key`` (``None`` si no tiene)."""
    doc = HELP.get(key)
    return doc_url(doc) if doc else None


def doc_url(doc: str) -> str:
    """La dirección publicada de una página de ``docs/``: ``x/y.md`` es ``x/y/``, ``x/index.md`` es ``x/``."""
    path, _sep, anchor = doc.partition("#")
    page = path.removesuffix(".md")
    page = page.removesuffix("index") if page.endswith("/index") or page == "index" else page + "/"
    return DOCS_URL + page + (f"#{anchor}" if anchor else "")
ZONE_OF: dict[str, Zone] = {p.key: z for z in ZONES for p in z.pages}
# La ficha del tipo de página en su cabecera: solo «Solo lectura». Las de configuración y operación no la llevan: casi
# todas tienen de las dos cosas (ajustes que se guardan con la barra y acciones que valen al momento), y eso ya lo
# dicen la barra de guardar, que aparece con el primer cambio, y el aviso o la ventana de cada acción
KIND_CHIPS = {"info": (_l("Read only"), "eye")}
# El icono de cada página de ajustes en su cabecera (los de _icons.html); sin él, el de su zona
PAGE_ICONS = {"overview": "gauge", "users": "user", "groups": "users", "shares": "share", "roles": "lock",
              "locations": "nas",
              "sessions": "clock", "links": "link", "homes": "home", "quotas": "gauge",
              "security_status": "shield", "vulnerabilities": "alert", "integrity": "fingerprint", "auth": "login", "passwords": "key", "credentials": "vault",
              "blocking": "ban", "apps": "monitor", "vscode": "vscode", "audit": "audit", "general": "settings",
              "appearance": "eye", "network": "globe", "files": "folder", "finder": "search", "trash": "delete",
              "preview": "file", "backups": "restore", "maintenance": "wrench", "monitoring": "trend",
              "notifications": "bell", "about": "info"}

# El nombre de cada página en el menú de la zona plegado (debajo de su icono, en ~90 px): solo las que no caben
PAGE_SHORT_LABELS = {"sessions": _l("Sessions"), "shares": _l("Folders"), "links": _l("Links"),
                     "homes": _l("Personal"), "security_status": _l("Status"), "vulnerabilities": _l("Vulns."),
                     "auth": _lp("menu", "Sign-in"), "network": _l("Network"),
                     "locations": _l("Storage"), "preview": _l("Preview"),
                     "backups": _lp("menu", "Backups"), "about": _l("Info")}

# Hasta cuántas letras cabe un nombre en una línea del menú de la zona (220 px) con un número o un candado al lado:
# «Matriz de accesos» sí; «Copias de seguridad», «Extensión de VS Code» no (se enseña :data:`PAGE_SHORT_LABELS`)
MENU_CHARS = 18


def page_for_path(field: str) -> str:
    """Clave de la página que edita un campo (``auth.pam.service`` → ``auth``)."""
    return fields.page_of(field)


def current() -> tuple[Zone | None, Page | None]:
    """La zona y la página de esta petición; ``(None, …)`` en el *Resumen*, que no tiene zona, y ``(None, None)`` si
    no es de la administración."""
    endpoint = request.endpoint or ""
    args = request.view_args or {}
    if OVERVIEW.matches(endpoint, args):
        return None, OVERVIEW
    for zone in ZONES:
        for page in zone.pages:
            if page.matches(endpoint, args):
                return zone, page
    return None, None


def turned_off(cfg: dict) -> set[str]:
    """Las páginas cuya función está apagada (su :attr:`Page.switch`), por su clave."""
    return {key for key, page in PAGES.items() if page.switch and not get_path(cfg, page.switch)}


def context(modified_paths, locked: dict[str, str] | None = None, defaults: dict | None = None,
            cfg: dict | None = None) -> dict:
    """Variables de plantilla: zona y página actuales, valores no predeterminados por página, los ajustes
    bloqueados (fijados en config.json o en el entorno) de cada página: ``{página: [{path, label, origin}]}`` y las
    páginas con su función apagada en ``cfg`` (:func:`turned_off`)."""
    zone, page = current()
    defaults = DEFAULTS if defaults is None else defaults
    per_page: dict[str, int] = {}
    for field in modified_paths:
        if field in (locked or {}):
            continue        # bloqueado: su valor web no se usa (manda config.json o el entorno); va en el candado
        if not fields.is_change(field, get_path(defaults, field)):
            continue        # lo guarda StorageWeb, o su valor de serie es vacío: no se cuenta como cambio
        key = page_for_path(field)
        per_page[key] = per_page.get(key, 0) + 1
    locked_fields: dict[str, list[dict]] = {}
    for field, origin in sorted((locked or {}).items()):
        key = page_for_path(field)
        if key in PAGES:
            locked_fields.setdefault(key, []).append({"field": field, "label": fields.label(field), "origin": origin})
    icon = (PAGE_ICONS.get(page.key) if page else None) or (zone.icon if zone else "settings")
    # El menú de la zona, plegado (icono y nombre corto) si la persona lo dejó así (users.ui_prefs «zone_nav»)
    from flask import g  # noqa: PLC0415
    from ..core import people  # noqa: PLC0415
    folded = people.ui_pref(getattr(g, "user", None), "zone_nav") == "short"
    return {"nav_zones": ZONES, "nav_zone": zone, "nav_page": page,
            "nav_changed": per_page, "nav_locked": locked_fields, "nav_off": turned_off(cfg) if cfg else set(),
            "kind_chips": KIND_CHIPS, "nav_page_icon": icon, "nav_folded": folded}
