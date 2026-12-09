"""Lectura, combinación y validación de la configuración.

Capas, de menor a mayor prioridad (cada una gana campo a campo sobre las anteriores):

    DEFAULTS  <  ajustes web (SQLite, solo RUNTIME_SECTIONS)  <  config.json  <  variables de entorno

Un campo fijado en config.json o en el entorno queda **bloqueado**: la web lo muestra pero no lo
puede cambiar. Combinar capas: ``layers.py``; variables de entorno: ``env.py``.
"""
from __future__ import annotations

import copy
import ipaddress
import logging
import json
import os
import re
import urllib.parse
import secrets
import sys
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .. import patterns, uids
from ..i18n import LOCALES, _
from .env import env_config
from .errors import ConfigError
from .layers import CONFIG_ORIGINS, _set, entity_id, merge_overrides
from . import location_types
from . import auth_methods
from . import checks, items, server_paths
from ..audit_levels import LEVELS as AUDIT_LEVELS
from .defaults import BROWSE_COLUMN_KEYS, BROWSE_WIDTH_RANGE, THEMES
from .defaults import (AUDIT_FORMATS, SYSLOG_FACILITIES, DEFAULTS, LISTING_MODES, LOGIN_ART_CHOICES, MFA_POLICIES, PAGE_SIZE_RANGE, PASSWORD_KINDS, PERMISSIONS, RUNTIME_SECTIONS, SHARE_ARTS, SHARE_LAYOUTS, SHARE_PANELS)
from .defaults import (GRAPH_AUTHS, MAIL_METHODS, NOTIFY_CHANNELS, SECRET_MONTHS_MAX, SMTP_SECURITY,
                       TELEGRAM_TOPIC_GROUPS)
from ..fsutil import write_private

_log = logging.getLogger(__name__)

SHARE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# El uid de una ubicación: un UUID (la web lo crea al guardarla; en config.json se escribe uno). Nunca un nombre: así
# una ubicación borrada y otra nueva no comparten nada (su estado, sus avisos, su papelera)
LOCATION_UID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
LOCATION_DESCRIPTION_MAX = 300      # caracteres de la descripción de una ubicación
PROFILE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# Límites de los ajustes numéricos de storage: (mínimo, máximo)
# Qué busca la página Buscar en cada ubicación externa (storage.locations[].search) y los motores (storage.search_engine)
LOCATION_SEARCH = ("off", "names", "content", "hash")
SEARCH_ENGINES = ("live", "index")
STORAGE_RANGES = {"quota_warn_percent": (50, 99), "search_max_results": (10, 5000), "search_seconds": (1, 120),
                  "search_content_max_mb": (1, 200), "search_hash_min_mb": (0, 10240),
                  "search_max_folders": (100, 1_000_000), "upload_stale_hours": (1, 720),
                  "live_seconds": (0, 600), "live_scan_seconds": (0, 3600), "recent_hours": (0, 720)}
PREVIEW_MAX_MB = 20         # preview.max_mb: el visor lee el archivo entero en memoria y lo pinta en la página


PAGE_SIZE_OPTIONS = (1, 12)          # tables.page_sizes: cuántas opciones de «Por página», como mucho
PAGE_SIZE_LIMITS = (1, 1000)         # tables.page_sizes y tables.per_page: cada una


def _tables(value) -> dict:
    """``tables``: ``page_sizes`` (números enteros: una lista o un texto separado por comas o espacios; sin repetir y
    en orden) y ``per_page`` (el de serie)."""
    tables = {**DEFAULTS["tables"], **(value if isinstance(value, dict) else {})}
    items = _str_list(tables["page_sizes"], "tables.page_sizes")
    low, high = PAGE_SIZE_OPTIONS
    if not low <= len(items) <= high:
        raise ConfigError(_("tables.page_sizes must have between %(low)s and %(high)s values", low=low, high=high),
                          "tables.page_sizes")
    sizes = sorted({_int_range(x, *PAGE_SIZE_LIMITS, "tables.page_sizes") for x in items})
    per_page = _int_range(tables["per_page"], *PAGE_SIZE_LIMITS, "tables.per_page")
    if per_page not in sizes:
        raise ConfigError(_("tables.per_page must be one of the «Per page» options (%(values)s)",
                            values=", ".join(map(str, sizes))), "tables.per_page")
    return {"page_sizes": sizes, "per_page": per_page}


def default_config_path() -> Path:
    env = os.environ.get("STORAGEWEB_CONFIG")
    if env:
        return Path(env)
    if sys.platform != "win32":
        system = Path("/etc/storageweb/config.json")
        if system.exists():
            return system
    return Path.cwd() / "config" / "config.json"


def read_config_file(path: str | os.PathLike | None = None) -> tuple[dict, Path]:
    cfg_path = Path(path) if path else default_config_path()
    data: dict = {}
    if cfg_path.exists():
        try:
            with open(cfg_path, encoding="utf-8") as fh:
                data = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ConfigError(_("Invalid JSON in %(path)s: %(error)s", path=cfg_path, error=exc)) from exc
        if not isinstance(data, dict):
            raise ConfigError(_("%(path)s must contain a JSON object", path=cfg_path))
    return data, cfg_path


def _apply_overrides(cfg: dict, overrides: dict) -> dict:
    """Aplica los ajustes web (solo las secciones editables) campo a campo."""
    for section in RUNTIME_SECTIONS:
        if section not in overrides:
            continue
        value = overrides[section]
        if isinstance(DEFAULTS.get(section), dict):
            if not isinstance(value, dict):
                raise ConfigError(_("Setting %(section)s must be an object", section=section))
            cfg[section] = merge_overrides(cfg[section], value, (section,))
        else:
            cfg[section] = value
    return cfg


def _resolve(base_dir: Path, value: str) -> Path:
    r"""La ruta de un ajuste: absoluta, o relativa al config.json. Una ruta de red (``\\equipo\recurso``) se deja
    tal cual en todos los sistemas: fuera de Windows no es absoluta y acabaría siendo una carpeta junto al config.json
    (y saltándose la comprobación de rutas de red)."""
    if server_paths.network_path(value):
        return Path(str(value).strip())
    p = Path(os.path.expanduser(value))
    return p if p.is_absolute() else (base_dir / p)


SCHEDULE_MAX_MINUTES = 43200      # 30 días
SCHEDULE_MIN_MINUTES = 5          # el programador mira cada minuto: menos de 5 sería casi siempre


def _schedule(value) -> dict:
    """``maintenance.schedule``: el nombre de cada tarea con sus minutos (0 = nunca; si no, de 5 a 43200). Las tareas
    no se conocen aquí (son de ``core``): un nombre que no es de ninguna no hace nada."""
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ConfigError(_("maintenance.schedule must be an object: the task name and its minutes"),
                          "maintenance.schedule")
    out = {}
    for name, minutes in value.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", name):
            raise ConfigError(_("maintenance.schedule: %(name)s is not a task name", name=repr(name)),
                              "maintenance.schedule")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not (
                minutes == 0 or SCHEDULE_MIN_MINUTES <= minutes <= SCHEDULE_MAX_MINUTES):
            raise ConfigError(_("maintenance.schedule.%(name)s: minutes from %(min)s to %(max)s, or 0 (never)",
                                name=name, min=SCHEDULE_MIN_MINUTES, max=SCHEDULE_MAX_MINUTES),
                              "maintenance.schedule")
        out[name] = minutes
    return out


def _schedule_at(value) -> dict:
    """``maintenance.schedule_at``: las tareas que van a una hora, por su nombre: «03:00» (todos los días), «1,3,5
    03:00» (esos días de la semana, 1 = lunes), «m1,15 03:00» (esos días del mes); una o varias horas («03:00,15:00»)."""
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ConfigError(_("maintenance.schedule_at must be an object: the task name and its time"),
                          "maintenance.schedule_at")
    out = {}
    for name, at in value.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", name):
            raise ConfigError(_("maintenance.schedule_at: %(name)s is not a task name", name=repr(name)),
                              "maintenance.schedule_at")
        if not isinstance(at, str) or checks.schedule_calendar(at) is None:
            raise ConfigError(_("maintenance.schedule_at.%(name)s: times like 03:00 (or 03:00,15:00), with the days "
                                "of the week in front (1,3,5 03:00; 1 = Monday) or the days of the month (m1,15 "
                                "03:00)", name=name), "maintenance.schedule_at")
        out[name] = at.strip()
    return out


def _timezone(value) -> str:
    """``timezone``: un nombre IANA («Europe/Madrid») o vacío (la del sistema)."""
    name = str(value or "").strip()
    if name:
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError(_("timezone: %(name)s is not a time zone (like Europe/Madrid)", name=name),
                              "timezone") from exc
    return name


def _field_path(field: str) -> str | None:
    """Ruta completa del ajuste a partir del nombre que usan los mensajes («storage.shares»)."""
    if field.startswith(("storage.", "security.", "auth.", "network.", "server.", "maintenance.", "branding.",
                         "metrics.", "preview.", "audit.", "trash.", "tables.", "notifications.")):
        return field
    return "storage.shares" if "." in field else None


_HOST_RE = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*"
                      r"|\[[0-9A-Fa-f:.]+\])(?::\d{1,5})?$")


def _public_url(value) -> str:
    """Dirección pública normalizada a ``https://fqdn[:puerto][/ruta]`` (sin barra final), o vacío.

    Basta con el FQDN (``files.empresa.es``, ``files.empresa.es/archivos``): se asume HTTPS. Solo si
    se escribe ``http://`` explícitamente se usa HTTP (pruebas en local).
    """
    value = str(value or "").strip().rstrip("/")
    if not value:
        return ""
    if "://" not in value:
        value = "https://" + value
    parts = urllib.parse.urlsplit(value)
    if (parts.scheme not in ("http", "https") or not _HOST_RE.match(parts.netloc or "")
            or parts.query or parts.fragment or " " in parts.path):
        raise ConfigError(_("network.public_url must be a host name like files.example.com (optionally with "
                            "a port or a path, no query)"), "network.public_url")
    return f"{parts.scheme}://{parts.netloc.lower()}{parts.path}"


def _inside_location(value: str, field: str) -> str:
    """Ruta relativa dentro de una ubicación (``a/b``): ni ``..`` ni rutas absolutas o con unidad."""
    parts = [p for p in str(value or "").strip().replace("\\", "/").split("/") if p not in ("", ".")]
    if ".." in parts or (parts and ":" in parts[0]):
        raise ConfigError(_("%(field)s: inside a storage location the path must be relative (for example "
                            "folders/accounting)", field=field), _field_path(field))
    return "/".join(parts)


def _locations(items) -> list[dict]:
    """Valida y normaliza ``storage.locations``: lo común aquí; las opciones, con el esquema de su tipo."""
    if not isinstance(items, list):
        raise ConfigError(_("storage.locations must be a list"), "storage.locations")
    result, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise ConfigError(_("storage.locations must be a list of objects"), "storage.locations")
        uid = str(item.get("uid", "")).strip().lower()
        if not LOCATION_UID_RE.match(uid):
            raise ConfigError(_("Invalid storage location uid %(uid)s: it must be a UUID (for example "
                                "3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19)", uid=repr(uid)), "storage.locations")
        if uid in seen:
            raise ConfigError(_("Duplicate storage location uid: %(uid)s", uid=repr(uid)), "storage.locations")
        seen.add(uid)
        name = str(item.get("label") or "").strip()
        if not name:
            raise ConfigError(_("Storage location %(uid)s: it needs a label (the name people see)", uid=repr(uid)),
                              "storage.locations")
        kind = str(item.get("type", "")).strip().lower()
        schema = location_types.get(kind)
        if schema is None:  # los tipos los declara cada backend (core/backends)
            raise ConfigError(_("Storage location %(name)s: the type must be one of: %(values)s", name=repr(name),
                                values=", ".join(location_types.kinds())), "storage.locations")
        loc = schema.normalize(item, uid)
        # Común a todos los tipos: sus carpetas no tienen cuota (p. ej. un bucket que ya limita el proveedor)
        loc["quota_exempt"] = str(item.get("quota_exempt", False)).strip().lower() in ("1", "true", "yes", "on")
        # Común a todos: qué busca en ella la página Buscar (off: nada; names: nombre, tamaño y fecha; content: también
        # lo de dentro, que es descargar cada archivo: tráfico y coste)
        loc["search"] = str(item.get("search") or "names").strip().lower()
        if loc["search"] not in LOCATION_SEARCH:
            raise ConfigError(_("Storage location %(name)s: search must be one of: %(values)s", name=repr(name),
                                values=", ".join(LOCATION_SEARCH)), "storage.locations")
        # Común a todos: con menos de este % libre, el Resumen avisa (0 = nunca; core/locations/space)
        loc["low_space_percent"] = checks.int_range(item.get("low_space_percent", 10), 0, 99,
                                                    _("Storage location %(name)s: warn with less free space than",
                                                      name=repr(name)), "storage.locations")
        # El servidor es Windows (SFTP, FTP, WebDAV): sus rutas no admiten los nombres especiales de Windows
        loc["windows_server"] = schema.windows_option and str(item.get("windows_server", False)).strip().lower() in (
            "1", "true", "yes", "on")
        # Común a todos: una nota libre para quien administra (para qué es, quién la gestiona…)
        loc["description"] = str(item.get("description") or "").strip()
        if len(loc["description"]) > LOCATION_DESCRIPTION_MAX:
            raise ConfigError(_("Storage location %(name)s: the description is longer than %(max)s characters",
                                name=repr(name), max=LOCATION_DESCRIPTION_MAX), "storage.locations")
        loc["origin"] = item.get("origin", "file")
        result.append(loc)
    return result


def _networks(value, field: str) -> list[str]:
    """Una lista de direcciones IP o redes CIDR, normalizadas (``10.0.0.1`` → ``10.0.0.1/32``)."""
    networks = []
    for item in _str_list(value, field):
        try:
            networks.append(str(ipaddress.ip_network(item, strict=False)))
        except ValueError as exc:
            raise ConfigError(_("%(field)s: %(value)s is not an IP address or network", field=field, value=item),
                              field) from exc
    return networks


def _group_refs(values, field: str) -> list[str]:
    """Grupos escritos en una lista (carpetas compartidas, cuotas): su uid, o el identificador externo de uno que llega
    de un proveedor, en minúsculas. Un uid del rango reservado que no sea uno de los de serie (uids.py) es un error: ni
    se genera ni existe, así que sería un grupo que nunca entra."""
    out = []
    for value in values:
        ref = str(value).strip().lower()
        if uids.unknown_reserved(ref):
            raise ConfigError(_("%(field)s: %(uid)s is a reserved identifier that no group has",
                                field=field, uid=ref), field)
        out.append(ref)
    return out


def _browse(storage: dict) -> None:
    """Lo de serie del explorador: ``browse_columns`` (claves de BROWSE_COLUMN_KEYS, sin repetir, en su orden; una
    lista o un texto separado por comas), ``browse_widths`` ({clave o «name»: píxeles}) y ``browse_details``."""
    columns = []
    for key in _str_list(storage.get("browse_columns") or [], "storage.browse_columns"):
        key = key.strip().lower()
        if key != "name" and key not in BROWSE_COLUMN_KEYS:
            raise ConfigError(_("storage.browse_columns: unknown column «%(key)s» (valid: %(values)s)", key=key,
                                values=", ".join(("name", *BROWSE_COLUMN_KEYS))), "storage.browse_columns")
        if key not in columns:
            columns.append(key)
    if "name" not in columns:                   # Nombre siempre se ve: si no se dice dónde, la primera
        columns.insert(0, "name")
    storage["browse_columns"] = columns
    widths = storage.get("browse_widths") or {}
    if not isinstance(widths, dict):
        raise ConfigError(_("storage.browse_widths must be an object {column: pixels}"), "storage.browse_widths")
    clean = {}
    for key, value in widths.items():
        key = str(key).strip().lower()
        if key != "name" and key not in BROWSE_COLUMN_KEYS:
            raise ConfigError(_("storage.browse_widths: unknown column «%(key)s» (valid: %(values)s)", key=key,
                                values=", ".join(("name", *BROWSE_COLUMN_KEYS))), "storage.browse_widths")
        clean[key] = _int_range(value, *BROWSE_WIDTH_RANGE, "storage.browse_widths")
    storage["browse_widths"] = clean
    storage["browse_details"] = bool(storage.get("browse_details", True))


def _str_list(value, field: str) -> list[str]:
    return checks.str_list(value, field, field=_field_path(field))


def _lines(value, field: str) -> list[str]:
    """Una lista de textos o un texto con uno por línea (pueden tener espacios), sin vacíos."""
    if isinstance(value, str):
        value = value.splitlines()
    if not isinstance(value, list):
        raise ConfigError(_("%(field)s must be a list", field=field), field)
    return [str(x).strip() for x in value if str(x).strip()]


def _allowed_folders(value, base_dir: Path) -> list[str]:
    """``storage.allowed_folders``: rutas absolutas (las relativas, respecto al config.json), sin repetir. Una lista
    o un texto con una por línea (una ruta puede tener espacios)."""
    field = "storage.allowed_folders"
    found: list[str] = []
    for text in _lines(value, field):
        if re.search(r"[\x00-\x1f\x7f]", text) or "{" in text:
            raise ConfigError(_("%(field)s: %(path)s is not a valid folder", field=field, path=repr(text)), field)
        path = text if server_paths.network_path(text) else str(_resolve(base_dir, text))
        if server_paths.real(path) not in {server_paths.real(p) for p in found}:
            found.append(path)
    return found


def _check_allowed(path: str, allowed: list[str], field: str, what: str) -> None:
    """Una carpeta en el disco del servidor tiene que estar dentro de ``storage.allowed_folders`` (si hay); una ruta
    de red, siempre dentro de una de ellas (:func:`server_paths.permitted`)."""
    if server_paths.permitted(path, allowed):
        return
    if server_paths.network_path(path):
        raise ConfigError(_("%(what)s (%(path)s) is a network path: it is only accepted inside an allowed server "
                            "folder (System → Server folders). For a NAS, use a storage location of type SMB.",
                            what=what[:1].upper() + what[1:], path=path), field)
    raise ConfigError(_("%(what)s (%(path)s) is outside the allowed server folders: %(allowed)s. Change its path "
                        "or add its folder in System → Server folders.",
                        what=what[:1].upper() + what[1:], path=path, allowed=", ".join(allowed)), field)


def password_settings(sec: dict) -> dict:
    """Valida y deja en su forma las reglas de las contraseñas (``security.password_*``), en el sitio. La usan
    :func:`normalize` y el probador de *Seguridad → Contraseñas* (con lo que hay en la página, sin guardar)."""
    sec["password_check"] = bool(sec.get("password_check", True))
    sec["password_min_length"] = _positive_int(sec.get("password_min_length"), "security.password_min_length")
    if not 10 <= sec["password_min_length"] <= 128:
        raise ConfigError(_("security.password_min_length must be between 10 and 128"), "security.password_min_length")
    sec["password_min_distinct"] = _int_range(sec.get("password_min_distinct", 4), 1, 20,
                                              "security.password_min_distinct")
    require = _str_list(sec.get("password_require") or [], "security.password_require")
    unknown = [k for k in require if k not in PASSWORD_KINDS]
    if unknown:
        raise ConfigError(_("security.password_require: %(values)s; only %(allowed)s", values=", ".join(unknown),
                            allowed=", ".join(PASSWORD_KINDS)), "security.password_require")
    sec["password_require"] = [k for k in PASSWORD_KINDS if k in require]
    sec["password_reject_username"] = bool(sec.get("password_reject_username", True))
    sec["password_breach_check"] = bool(sec.get("password_breach_check", False))
    words = []
    for word in _lines(sec.get("password_blocklist") or [], "security.password_blocklist"):
        word = word.lower()
        if len(word) < 4:
            raise ConfigError(_("security.password_blocklist: «%(word)s» is too short (4 characters at least)",
                                word=word), "security.password_blocklist")
        if word not in words:
            words.append(word)
    sec["password_blocklist"] = words
    urls = _lines(sec.get("password_list_urls") or [], "security.password_list_urls")
    for url in urls:
        if not url.lower().startswith("https://") or any(c.isspace() for c in url):
            raise ConfigError(_("security.password_list_urls: %(url)s is not an https:// address", url=url),
                              "security.password_list_urls")
    sec["password_list_urls"] = urls
    return sec


def _check_audit_file(path: str, cfg: dict, cfg_path: Path) -> None:
    r"""``audit.file``: el servidor AÑADE líneas a ese fichero, así que no puede ser cualquiera. Dentro de
    ``storage.allowed_folders`` (si hay); nunca una ruta de red que no esté en ellas (escribir en ``\\equipo\x``
    es conectarse a ese equipo con la cuenta del servicio); nunca en la carpeta de datos ni el config.json
    (añadir líneas a la base de datos o a ``secrets.key`` los estropea)."""
    field = "audit.file"
    allowed = cfg["storage"]["allowed_folders"]
    _check_allowed(path, allowed, field, _("the audit log file"))
    own = server_paths.real(path)
    data = server_paths.real(cfg["data_dir"])
    if own == server_paths.real(str(cfg_path)) or own == data or own.startswith(data.rstrip("/\\") + os.sep):
        raise ConfigError(_("audit.file cannot be in the data folder of StorageWeb (%(data)s) nor be its config.json: "
                            "use a folder for logs.", data=cfg["data_dir"]), field)


EMAIL_RE = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")
EVENT_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
GUID_OR_DOMAIN_RE = re.compile(r"^(?:[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}|[A-Za-z0-9.-]+\.[A-Za-z]{2,})$")
TELEGRAM_TOKEN_RE = re.compile(r"^\d{3,}:[A-Za-z0-9_-]{30,}$")
TELEGRAM_CHAT_RE = re.compile(r"^(?:-?\d{1,20}|@[A-Za-z][A-Za-z0-9_]{3,31})$")


def secretbox_like(value: str) -> bool:
    """Un secreto aún cifrado (``enc:v1:…``): no se valida su forma."""
    return value.startswith("enc:v1:")


def _url(value, field: str, https: bool) -> str:
    """Una dirección http(s):// (``https``: solo https) sin espacios, o vacía."""
    url = str(value or "").strip()
    if not url:
        return ""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in (("https",) if https else ("http", "https")) or not parts.hostname or " " in url:
        raise ConfigError(_("%(field)s must be an address that starts with https://", field=field)
                          if https else _("%(field)s must be an address that starts with https:// or http://",
                                          field=field), field)
    return url


def _notifications(section: dict) -> dict:
    """``notifications.*``: los canales encendidos tienen que estar completos; la matriz y los personales, claves."""
    out = {**DEFAULTS["notifications"], **(section or {})}
    out["language"] = str(out.get("language") or "").strip()
    if out["language"] and out["language"] not in LOCALES:
        raise ConfigError(_("notifications.language must be empty or one of: %(values)s", values=", ".join(LOCALES)),
                          "notifications.language")
    out["remind_hours"] = _int_range(out.get("remind_hours", 24), 0, 24 * 30, "notifications.remind_hours")
    mail = {**DEFAULTS["notifications"]["email"], **(out.get("email") or {})}
    mail["enabled"], mail["admins"] = bool(mail.get("enabled")), bool(mail.get("admins"))
    mail["tls_verify"] = bool(mail.get("tls_verify", True))
    mail["security"] = str(mail.get("security") or "starttls").strip().lower()
    if mail["security"] not in SMTP_SECURITY:
        raise ConfigError(_("notifications.email.security must be one of: %(values)s",
                            values=", ".join(SMTP_SECURITY)), "notifications.email.security")
    mail["port"] = _int_range(mail.get("port") or SMTP_SECURITY[mail["security"]], 1, 65535,
                              "notifications.email.port")
    for key, values in (("method", MAIL_METHODS), ("graph_auth", GRAPH_AUTHS)):
        mail[key] = str(mail.get(key) or values[0]).strip().lower()
        if mail[key] not in values:
            raise ConfigError(_("notifications.email.%(key)s must be one of: %(values)s", key=key,
                                values=", ".join(values)), f"notifications.email.{key}")
    for key in ("host", "username", "password", "sender", "graph_tenant", "graph_client_id", "graph_client_secret",
                "graph_user_tenant", "graph_user_client_id", "graph_user_app_name"):
        mail[key] = str(mail.get(key) or "").strip()
    mail["graph_secret_expires"] = checks.iso_datetime(mail.get("graph_secret_expires"),
                                                       "notifications.email.graph_secret_expires")
    mail["graph_secret_months"] = _int_range(mail.get("graph_secret_months") or 24, 1, SECRET_MONTHS_MAX,
                                             "notifications.email.graph_secret_months")
    mail["graph_secret_warn_days"] = _int_range(mail.get("graph_secret_warn_days") or 30, 1, 365,
                                                "notifications.email.graph_secret_warn_days")
    for key in ("graph_tenant", "graph_client_id", "graph_user_tenant", "graph_user_client_id"):
        if mail[key] and not GUID_OR_DOMAIN_RE.match(mail[key]):
            raise ConfigError(_("notifications.email.%(key)s must be a GUID (or, the tenant, its domain)", key=key),
                              f"notifications.email.{key}")
    if mail["host"] and not _HOST_RE.match(mail["host"]):
        raise ConfigError(_("notifications.email.host must be a server name or address, without a port"),
                          "notifications.email.host")
    if mail["sender"] and not EMAIL_RE.match(mail["sender"]):
        raise ConfigError(_("notifications.email.sender must be an email address"), "notifications.email.sender")
    to = _str_list(mail.get("to") or [], "notifications.email.to")
    bad = [a for a in to if not EMAIL_RE.match(a)]
    if bad:
        raise ConfigError(_("notifications.email.to: %(value)s is not an email address", value=bad[0]),
                          "notifications.email.to")
    mail["to"] = list(dict.fromkeys(to))
    if mail["enabled"]:
        if mail["method"] == "smtp":
            needed = ("host", "sender")
        elif mail["graph_auth"] == "app":
            needed = ("graph_tenant", "graph_client_id", "graph_client_secret", "sender")
        else:
            needed = ()             # la cuenta conectada: se mira al enviar
        for key in needed:
            if not mail[key]:
                raise ConfigError(_("notifications.email.%(key)s is needed to send email", key=key),
                                  f"notifications.email.{key}")
    out["email"] = mail
    teams = {**DEFAULTS["notifications"]["teams"], **(out.get("teams") or {})}
    teams["enabled"] = bool(teams.get("enabled"))
    teams["url"] = _url(teams.get("url"), "notifications.teams.url", https=True)
    if teams["enabled"] and not teams["url"]:
        raise ConfigError(_("notifications.teams.url is needed to send to Microsoft Teams"), "notifications.teams.url")
    out["teams"] = teams
    bot = {**DEFAULTS["notifications"]["telegram"], **(out.get("telegram") or {})}
    bot["enabled"] = bool(bot.get("enabled"))
    bot["token"] = str(bot.get("token") or "").strip()
    if bot["token"] and not secretbox_like(bot["token"]) and not TELEGRAM_TOKEN_RE.match(bot["token"]):
        raise ConfigError(_("notifications.telegram.token must be the token @BotFather gives (123456:ABC…)"),
                          "notifications.telegram.token")
    chats = _str_list(bot.get("chats") or [], "notifications.telegram.chats")
    bad = [c for c in chats if not TELEGRAM_CHAT_RE.match(c)]
    if bad:
        raise ConfigError(_("notifications.telegram.chats: %(value)s is not a chat (a number like -1001234567890 or "
                            "@channel)", value=bad[0]), "notifications.telegram.chats")
    bot["chats"] = list(dict.fromkeys(chats))
    bot["quiet"] = bool(bot.get("quiet"))
    bot["personal"] = bool(bot.get("personal"))
    topics = bot.get("topics") or {}
    if not isinstance(topics, dict):
        raise ConfigError(_("notifications.telegram.topics must be a dictionary"), "notifications.telegram.topics")
    clean = {}
    for group, topic in topics.items():
        if group not in TELEGRAM_TOPIC_GROUPS:
            raise ConfigError(_("notifications.telegram.topics: %(value)s is not a kind of notice (%(values)s)",
                                value=group, values=", ".join(TELEGRAM_TOPIC_GROUPS)), "notifications.telegram.topics")
        if topic in (None, "", 0):
            continue
        clean[group] = _int_range(topic, 1, 2**31 - 1, "notifications.telegram.topics")
    bot["topics"] = clean
    # Encendido basta con el token: sin chats, los avisos de la administración no van a ninguno, pero los personales sí
    if bot["enabled"] and not bot["token"]:
        raise ConfigError(_("notifications.telegram.token is needed to send to Telegram"),
                          "notifications.telegram.token")
    out["telegram"] = bot
    hook = {**DEFAULTS["notifications"]["webhook"], **(out.get("webhook") or {})}
    hook["enabled"], hook["tls_verify"] = bool(hook.get("enabled")), bool(hook.get("tls_verify", True))
    hook["url"] = _url(hook.get("url"), "notifications.webhook.url", https=False)
    hook["secret"] = str(hook.get("secret") or "").strip()
    if hook["enabled"] and not hook["url"]:
        raise ConfigError(_("notifications.webhook.url is needed to send to a webhook"), "notifications.webhook.url")
    out["webhook"] = hook
    events = out.get("events") or {}
    if not isinstance(events, dict):
        raise ConfigError(_("notifications.events must be an object like {\"ip_banned\": [\"email\"]}"),
                          "notifications.events")
    clean = {}
    for key, value in events.items():
        chosen = _str_list(value if isinstance(value, list) else [value], "notifications.events")
        if not EVENT_KEY_RE.match(str(key)) or any(c not in NOTIFY_CHANNELS for c in chosen):
            raise ConfigError(_("notifications.events: %(key)s → only %(values)s", key=key,
                                values=", ".join(NOTIFY_CHANNELS)), "notifications.events")
        clean[str(key)] = [c for c in NOTIFY_CHANNELS if c in chosen]
    out["events"] = clean
    out["personal"] = bool(out.get("personal"))
    off = _str_list(out.get("personal_off") or [], "notifications.personal_off")
    if any(not EVENT_KEY_RE.match(k) for k in off):
        raise ConfigError(_("notifications.personal_off must be a list of notification names"),
                          "notifications.personal_off")
    out["personal_off"] = sorted(set(off))
    return out


def _non_negative_int(value, field: str) -> int:
    return checks.non_negative_int(value, field, _field_path(field))


_int_range = checks.int_range


def _positive_int(value, field: str) -> int:
    return checks.positive_int(value, field, _field_path(field))


ENTITY_KEYS = ("shares", "locations", "group_quotas")  # storage.<clave>: entidades, no ajustes (tienen tabla)


def _split_entities(overrides: dict | None) -> tuple[dict | None, dict]:
    """Las carpetas, ubicaciones y cuotas de grupo que llegan con los ajustes web son las de la web (las de
    config.json o el entorno que vengan mezcladas, con su ``origin``, se descartan: salen de su fichero)."""
    if not overrides or not isinstance(overrides.get("storage"), dict):
        return overrides, {}
    overrides = copy.deepcopy(overrides)
    web = {key: overrides["storage"].pop(key) for key in ENTITY_KEYS if key in overrides["storage"]}
    for key in ("shares", "locations"):
        if key in web:
            if not isinstance(web[key], list):
                raise ConfigError(_("storage.%(key)s must be a list", key=key), f"storage.{key}")
            web[key] = [item for item in web[key]
                        if not (isinstance(item, dict) and item.get("origin") in CONFIG_ORIGINS)]
    return overrides, web


def _combine_entities(cfg: dict, file_cfg: dict, env_cfg: dict | None, web: dict) -> None:
    """Las de config.json o del entorno (de solo lectura, con su ``origin``) y después las de la web; si un nombre
    está en las dos, manda la de config.json."""
    storage = cfg["storage"]
    for key in ("shares", "locations"):
        origin = "env" if (env_cfg or {}).get("storage", {}).get(key) is not None else "file"
        items = storage.get(key) or []
        if not isinstance(items, list):
            raise ConfigError(_("storage.%(key)s must be a list", key=key), f"storage.{key}")
        config_items = [{**item, "origin": origin} if isinstance(item, dict) else item for item in items]
        names = {entity_id(key, i).lower() for i in config_items if isinstance(i, dict)}
        web_items = [{**item, "origin": "web"} for item in web.get(key, []) if isinstance(item, dict)
                     and entity_id(key, item).lower() not in names]
        storage[key] = config_items + web_items
    config_quotas = storage.get("group_quotas") or {}
    if not isinstance(config_quotas, dict):
        raise ConfigError(_("storage.group_quotas must be an object {group: MB}"), "storage.group_quotas")
    web_quotas = web.get("group_quotas") or {}
    if not isinstance(web_quotas, dict):
        raise ConfigError(_("storage.group_quotas must be an object {group: MB}"), "storage.group_quotas")
    storage["group_quotas"] = {**web_quotas, **config_quotas}


def _without_incomplete(path: str, found: list) -> list:
    """Sin la capa web (el arranque, la CLI, el respaldo si los ajustes web no valen): un proveedor de config.json o
    del entorno **sin su plantilla** (``preset``) no se sabe qué es, porque se completa con la web (en el entorno, por
    ejemplo, solo su secreto). Se deja aparte, con un aviso en el registro, en vez de impedir arrancar; uno que la
    dice se valida como siempre. Con la web (la configuración que se usa), todos."""
    kept = []
    for item in found:
        if isinstance(item, dict) and item.get("uid") and not item.get("preset"):
            _log.warning("%s.%s: sin su plantilla (preset); se completa con los ajustes web", path, item["uid"])
            continue
        kept.append(item)
    return kept


def normalize(file_cfg: dict, cfg_path: Path, overrides: dict | None = None, env_cfg: dict | None = None) -> dict:
    """Combina DEFAULTS < ajustes web < config.json < entorno, resuelve rutas y valida.

    Las carpetas compartidas, ubicaciones y cuotas de grupo no se combinan campo a campo: son entidades. Las de
    config.json o del entorno (``origin`` = ``file``/``env``, de solo lectura) van primero y las de la web
    (``origin`` = ``web``, en ``overrides``) después."""
    overrides, web_entities = _split_entities(overrides)
    # Las listas de proveedores (auth.oidc.providers…) no se sustituyen enteras: proveedor a proveedor por su uid y
    # campo a campo (settings/items.py)
    overrides, web_items = items.split(overrides)
    file_rest, file_items = items.split(file_cfg)
    env_rest, env_items = items.split(env_cfg)
    cfg = copy.deepcopy(DEFAULTS)
    if overrides:
        cfg = _apply_overrides(cfg, overrides)
    cfg = merge_overrides(cfg, file_rest)
    if env_rest:
        cfg = merge_overrides(cfg, env_rest)
    for path in items.lists():
        if path in web_items or path in file_items or path in env_items:
            combined = items.combine(web_items.get(path), file_items.get(path), env_items.get(path))
            if overrides is None and isinstance(combined, list):
                combined = _without_incomplete(path, combined)
            _set(cfg, tuple(path.split(".")), combined)
    _combine_entities(cfg, file_cfg, env_cfg, web_entities)
    base_dir = cfg_path.resolve().parent
    cfg["_config_path"] = str(cfg_path)

    # --- rutas (las relativas se resuelven respecto al directorio del config.json)
    cfg["server"]["max_upload_mb"] = _positive_int(cfg["server"]["max_upload_mb"], "server.max_upload_mb")
    instance = str(cfg["server"].get("instance_id") or "").strip()
    if instance and not re.fullmatch(r"[A-Za-z0-9._-]{8,64}", instance):
        raise ConfigError(_("server.instance_id must have between 8 and 64 letters, digits, «.», «_» or «-»"),
                          "server.instance_id")
    cfg["server"]["instance_id"] = instance
    cfg["session"]["lifetime_hours"] = _positive_int(cfg["session"]["lifetime_hours"], "session.lifetime_hours")
    cfg["session"]["max_hours"] = _int_range(cfg["session"].get("max_hours", DEFAULTS["session"]["max_hours"]), 0,
                                             8760, "session.max_hours")
    _check_secret_key(cfg.get("secret_key"), "secret_key")
    data_dir = _resolve(base_dir, cfg["data_dir"])
    cfg["data_dir"] = str(data_dir)
    cfg["database"] = str(_resolve(base_dir, cfg.get("database") or str(data_dir / "storageweb.db")))

    storage = cfg["storage"]
    storage["locations"] = _locations(storage.get("locations", []))
    location_names = {loc["uid"] for loc in storage["locations"]}       # las referencias van por su uid
    storage["home_location"] = str(storage.get("home_location") or "").strip().lower()
    if storage["home_location"] and storage["home_location"] not in location_names:
        raise ConfigError(_("storage.home_location: there is no storage location %(uid)s",
                            uid=repr(storage["home_location"])), "storage.home_location")
    storage["allowed_folders"] = _allowed_folders(storage.get("allowed_folders") or [], base_dir)
    tmpl = str(storage["home_template"]).strip()
    if "{username}" not in tmpl:
        raise ConfigError(_("storage.home_template must contain {username}"), "storage.home_template")
    storage["home_template"] = tmpl = str(_resolve(base_dir, tmpl))
    if not storage["home_location"]:
        _check_allowed(tmpl.split("{username}")[0] or tmpl, storage["allowed_folders"], "storage.home_template",
                       _("the personal folders"))
    inside = str(storage.get("home_location_template") or "").strip()
    if "{username}" not in inside:
        raise ConfigError(_("storage.home_location_template must contain {username}"),
                          "storage.home_location_template")
    storage["home_location_template"] = _inside_location(inside, "storage.home_location_template")
    for key in ("create_home", "create_shares", "show_hidden", "search_content", "search_index_content", "search_hashes",
                "search_service_hashes"):
        storage[key] = bool(storage[key])
    storage["page_size"] = _positive_int(storage.get("page_size"), "storage.page_size")
    low, high = PAGE_SIZE_RANGE
    if not low <= storage["page_size"] <= high:
        raise ConfigError(_("storage.page_size must be between %(low)s and %(high)s", low=low, high=high),
                          "storage.page_size")
    storage["search_engine"] = str(storage.get("search_engine") or "live").strip().lower()
    if storage["search_engine"] not in SEARCH_ENGINES:
        raise ConfigError(_("storage.search_engine must be one of: %(values)s", values=", ".join(SEARCH_ENGINES)),
                          "storage.search_engine")
    storage["listing_mode"] = str(storage.get("listing_mode") or "scroll").strip().lower()
    if storage["listing_mode"] not in LISTING_MODES:
        raise ConfigError(_("storage.listing_mode must be one of: %(values)s", values=", ".join(LISTING_MODES)),
                          "storage.listing_mode")
    _browse(storage)
    try:
        storage["hidden"] = patterns.normalize(_str_list(storage.get("hidden") or [], "storage.hidden"))
    except patterns.PatternError as exc:
        raise ConfigError(str(exc), "storage.hidden") from exc
    storage["max_file_size_mb"] = _non_negative_int(storage["max_file_size_mb"], "storage.max_file_size_mb")
    storage["home_quota_mb"] = _non_negative_int(storage.get("home_quota_mb", 0), "storage.home_quota_mb")
    storage["quota_enforce"] = bool(storage.get("quota_enforce", True))
    for key, (low, high) in STORAGE_RANGES.items():
        storage[key] = _int_range(storage.get(key, DEFAULTS["storage"][key]), low, high, f"storage.{key}")
    group_quotas = storage.get("group_quotas") or {}
    if not isinstance(group_quotas, dict):
        raise ConfigError(_("storage.group_quotas must be an object {group: MB}"), "storage.group_quotas")
    storage["group_quotas"] = {key: _non_negative_int(v, "storage.group_quotas")
                               for key, v in zip(_group_refs(group_quotas, "storage.group_quotas"),
                                                 group_quotas.values()) if key}

    seen = {"home"}
    shares = []
    for share in storage["shares"]:
        name = str(share.get("name", "")).strip()
        if not SHARE_NAME_RE.match(name):
            raise ConfigError(_("Invalid shared folder name %(name)s (letters, digits, _ and -)", name=repr(name)), "storage.shares")
        if name.lower() in seen:
            raise ConfigError(_("Duplicate or reserved shared folder name: %(name)s", name=repr(name)), "storage.shares")
        seen.add(name.lower())
        location = str(share.get("location") or "").strip().lower()
        if location and location not in location_names:
            raise ConfigError(_("Shared folder %(name)s uses the storage location %(location)s, which does not exist",
                                name=repr(name), location=repr(location)), "storage.shares")
        if not share.get("path") and not location:
            raise ConfigError(_("Shared folder %(name)s has no path", name=repr(name)), "storage.shares")
        raw_path = str(share.get("path") or "").strip()
        if not location:
            _check_allowed(str(_resolve(base_dir, raw_path)), storage["allowed_folders"], "storage.shares",
                           _("the shared folder %(name)s", name=name))
        shares.append({
            "name": name,
            "label": str(share.get("label") or name).strip(),
            "location": location,
            # En el disco: ruta absoluta (las relativas, respecto al config.json). En una ubicación: ruta dentro de ella
            "path": _inside_location(raw_path, "storage.shares") if location else str(_resolve(base_dir, raw_path)),
            "read_only": bool(share.get("read_only", False)),
            "quota_mb": _non_negative_int(share.get("quota_mb", 0) or 0, "storage.shares"),
            "trash": bool(share.get("trash", True)),
            "users": [u.lower() for u in _str_list(share.get("users", ["*"]), f"{name}.users")],
            "read_only_users": [u.lower() for u in _str_list(share.get("read_only_users", []),
                                                             f"{name}.read_only_users")],
            "groups": _group_refs(_str_list(share.get("groups", []), f"{name}.groups"), "storage.shares"),
            "read_only_groups": _group_refs(_str_list(share.get("read_only_groups", []), f"{name}.read_only_groups"),
                                            "storage.shares"),
            "origin": share.get("origin", "file"),  # file | env (solo lectura) | web (tabla shares)
        })
    storage["shares"] = shares

    # --- permisos
    user_perms = cfg["permissions"].get("user") or {}
    default_role = str(cfg["permissions"].get("default_role") or "none").strip()
    if not checks.role_key(default_role):
        raise ConfigError(_("permissions.default_role: %(role)s is not a role", role=repr(default_role)),
                          "permissions.default_role")
    cfg["permissions"] = {"user": {p: bool(user_perms.get(p, False)) for p in PERMISSIONS},
                          "default_role": default_role}

    # --- autenticación: cada método valida su apartado (lo declara su proveedor)
    for conf in auth_methods.configs():
        section = cfg["auth"][conf.key]
        if not conf.items:
            section["enabled"] = bool(section["enabled"])
        conf.validate(section, cfg)
    if not any(conf.any_enabled(cfg["auth"][conf.key]) for conf in auth_methods.configs()):
        raise ConfigError(_("At least one sign-in method must be enabled"), "auth")

    # --- red
    net = cfg["network"]
    net["public_url"] = _public_url(net.get("public_url"))
    net["proxy_hops"] = _int_range(net.get("proxy_hops", 1), 1, 10, "network.proxy_hops")
    net["trusted_proxies"] = _networks(net.get("trusted_proxies") or [], "network.trusted_proxies")

    # --- seguridad
    sec = cfg["security"]
    sec["max_login_failures"] = _positive_int(sec["max_login_failures"], "security.max_login_failures")
    sec["admin_tokens"] = bool(sec.get("admin_tokens"))
    sec["api_explorer"] = bool(sec.get("api_explorer"))
    sec["admin_token_networks"] = _networks(sec.get("admin_token_networks") or [], "security.admin_token_networks")
    sec["account_lockout_failures"] = _positive_int(sec["account_lockout_failures"],
                                                    "security.account_lockout_failures")
    sec["account_free_failures"] = _int_range(sec["account_free_failures"], 0, 100, "security.account_free_failures")
    sec["account_max_wait_seconds"] = _int_range(sec["account_max_wait_seconds"], 1, 3600,
                                                 "security.account_max_wait_seconds")
    sec["lockout_minutes"] = _positive_int(sec["lockout_minutes"], "security.lockout_minutes")
    sec["ipban_enabled"] = bool(sec["ipban_enabled"])
    sec["ipban_threshold"] = _positive_int(sec["ipban_threshold"], "security.ipban_threshold")
    sec["ipban_window_minutes"] = _positive_int(sec["ipban_window_minutes"], "security.ipban_window_minutes")
    sec["ipban_minutes"] = _non_negative_int(sec["ipban_minutes"], "security.ipban_minutes")
    sec["ipban_escalate"] = bool(sec.get("ipban_escalate", True))
    sec["ipban_names_threshold"] = _non_negative_int(sec.get("ipban_names_threshold", 10), "security.ipban_names_threshold")
    sec["ipban_names_window_minutes"] = _positive_int(sec.get("ipban_names_window_minutes", 60),
                                                      "security.ipban_names_window_minutes")
    sec["ipban_trap_names"] = list(dict.fromkeys(n.strip().lower() for n in _lines(sec.get("ipban_trap_names") or [],
                                                                                   "security.ipban_trap_names")
                                                 if n.strip()))
    sec["ipban_shared_accounts"] = _non_negative_int(sec.get("ipban_shared_accounts", 3), "security.ipban_shared_accounts")
    sec["api_tokens"] = bool(sec["api_tokens"])
    sec["webdav"] = bool(sec["webdav"])
    sec["webdav_passwords"] = bool(sec["webdav_passwords"])
    sec["webdav_read_only"] = bool(sec.get("webdav_read_only"))
    sec["webdav_networks"] = _networks(sec.get("webdav_networks") or [], "security.webdav_networks")
    sec["app_connect"] = bool(sec.get("app_connect", True))
    sec["api_token_mfa"] = bool(sec.get("api_token_mfa"))
    sec["api_tokens_per_user"] = _int_range(sec.get("api_tokens_per_user", 0), 0, 1000, "security.api_tokens_per_user")
    sec["api_token_max_scope"] = str(sec.get("api_token_max_scope") or "write").strip().lower()
    if sec["api_token_max_scope"] not in ("read", "write"):
        raise ConfigError(_("security.api_token_max_scope must be one of: %(values)s", values="read, write"),
                          "security.api_token_max_scope")
    sec["api_token_max_days"] = _non_negative_int(sec.get("api_token_max_days") or 0, "security.api_token_max_days")
    sec["api_token_unused_days"] = _int_range(sec.get("api_token_unused_days", 90), 0, 3650,
                                              "security.api_token_unused_days")
    if sec["api_token_max_days"] > 3650:
        raise ConfigError(_("security.api_token_max_days cannot be more than %(num)s", num=3650),
                          "security.api_token_max_days")
    sec["passkeys"] = bool(sec.get("passkeys", True))
    sec["passkey_login"] = bool(sec.get("passkey_login", False))
    sec["login_order"] = list(dict.fromkeys(k.lower() for k in _lines(sec.get("login_order") or [], "security.login_order")))
    for key in sec["login_order"]:
        # Claves de método (también de uno que aún no está: se queda en su sitio para cuando llegue)
        if not re.fullmatch(r"[a-z0-9_-]{1,64}", key):        # oidc-<uid>: 41
            raise ConfigError(_("security.login_order: «%(value)s» is not the key of a sign-in method", value=key),
                              "security.login_order")
    password_settings(sec)
    sec["mfa_required"] = str(sec.get("mfa_required") or "off").strip().lower()
    if sec["mfa_required"] not in MFA_POLICIES:
        # Rechazado al guardar: un valor desconocido se leería como «nadie», que falla ABIERTO
        raise ConfigError(_("security.mfa_required must be one of: %(values)s", values=", ".join(MFA_POLICIES)),
                          "security.mfa_required")

    # --- mantenimiento
    maint = cfg["maintenance"]
    maint["audit_retention_days"] = _non_negative_int(maint["audit_retention_days"], "maintenance.audit_retention_days")
    maint["backup_keep"] = _positive_int(maint["backup_keep"], "maintenance.backup_keep")
    maint["offsite_location"] = str(maint.get("offsite_location") or "").strip().lower()
    if maint["offsite_location"] and not any(loc["uid"] == maint["offsite_location"]
                                             for loc in cfg["storage"]["locations"]):
        raise ConfigError(_("maintenance.offsite_location: there is no storage location %(uid)s",
                            uid=repr(maint["offsite_location"])), "maintenance.offsite_location")
    maint["offsite_path"] = _inside_location(maint.get("offsite_path") or "", "maintenance.offsite_path")
    if maint["offsite_location"] and not maint["offsite_path"]:
        raise ConfigError(_("maintenance.offsite_path: choose a folder inside the location for the backups"),
                          "maintenance.offsite_path")
    maint["offsite_keep"] = _positive_int(maint.get("offsite_keep", 14), "maintenance.offsite_keep")
    maint["schedule"] = _schedule(maint.get("schedule"))
    maint["scheduler_seconds"] = _int_range(maint.get("scheduler_seconds", 60), 10, 300, "maintenance.scheduler_seconds")
    maint["schedule_at"] = _schedule_at(maint.get("schedule_at"))

    # --- reenvío de la auditoría (SIEM)
    fwd = cfg["audit"]
    for key, default in (("min_level", "debug"), ("forward_min_level", "info"), ("own_activity_level", "debug")):
        fwd[key] = str(fwd.get(key) or default).strip().lower()
        if fwd[key] not in AUDIT_LEVELS:
            raise ConfigError(_("audit.%(key)s must be one of: %(values)s", key=key, values=", ".join(AUDIT_LEVELS)),
                              f"audit.{key}")
    fwd["syslog"] = str(fwd.get("syslog") or "").strip()
    if fwd["syslog"]:
        if checks.syslog_target(fwd["syslog"]) is None:
            raise ConfigError(_("audit.syslog must look like udp://host:514, tcp://host:514 or tls://host:6514"),
                              "audit.syslog")
    fwd["syslog_format"] = str(fwd.get("syslog_format") or "rfc5424").strip().lower()
    if fwd["syslog_format"] not in AUDIT_FORMATS:
        raise ConfigError(_("audit.syslog_format must be one of: %(values)s", values=", ".join(AUDIT_FORMATS)),
                          "audit.syslog_format")
    fwd["syslog_facility"] = str(fwd.get("syslog_facility") or "local0").strip().lower()
    if fwd["syslog_facility"] not in SYSLOG_FACILITIES:
        raise ConfigError(_("audit.syslog_facility must be one of: %(values)s", values=", ".join(SYSLOG_FACILITIES)),
                          "audit.syslog_facility")
    fwd["tls_verify"] = bool(fwd.get("tls_verify", True))
    fwd["own_activity"] = bool(fwd.get("own_activity", True))
    fwd["syslog_ca"] = str(_resolve(base_dir, fwd["syslog_ca"])) if str(fwd.get("syslog_ca") or "").strip() else ""
    fwd["file"] = str(_resolve(base_dir, fwd["file"])) if str(fwd.get("file") or "").strip() else ""
    if fwd["file"]:
        _check_audit_file(fwd["file"], cfg, cfg_path)

    cfg["notifications"] = _notifications(cfg["notifications"])

    # --- vulnerabilidades
    adv = cfg["advisories"]
    adv["min_days"] = _int_range(adv.get("min_days", DEFAULTS["advisories"]["min_days"]), 0, 365, "advisories.min_days")
    adv["history_days"] = _int_range(adv.get("history_days", DEFAULTS["advisories"]["history_days"]), 0, 3650,
                                     "advisories.history_days")

    # --- integridad
    integ = cfg["integrity"]
    for key in ("watch_outside", "verify", "block", "mass_alert"):
        integ[key] = bool(integ.get(key, DEFAULTS["integrity"][key]))
    integ["mass_files"] = _int_range(integ.get("mass_files", 200), 10, 1_000_000, "integrity.mass_files")
    integ["mass_minutes"] = _int_range(integ.get("mass_minutes", 10), 10, 1440, "integrity.mass_minutes")
    integ["cycle_days"] = _int_range(integ.get("cycle_days", 30), 1, 3650, "integrity.cycle_days")
    integ["run_minutes"] = _int_range(integ.get("run_minutes", 20), 1, 600, "integrity.run_minutes")
    try:
        integ["exclude"] = patterns.normalize(_str_list(integ.get("exclude") or [], "integrity.exclude"))
    except patterns.PatternError as exc:
        raise ConfigError(str(exc), "integrity.exclude") from exc

    # --- papelera
    trash = cfg["trash"]
    for key in ("enabled", "home", "counts_quota", "replaced_folders"):
        trash[key] = bool(trash.get(key, DEFAULTS["trash"][key]))
    trash["keep_days"] = _int_range(trash.get("keep_days", 30), 0, 3650, "trash.keep_days")
    trash["max_percent"] = _int_range(trash.get("max_percent", 0), 0, 100, "trash.max_percent")
    trash["max_mb"] = _non_negative_int(trash.get("max_mb", 0) or 0, "trash.max_mb")

    # --- enlaces para compartir
    sharing = cfg["sharing"]
    for key in ("links", "require_password", "upload_links"):
        sharing[key] = bool(sharing.get(key, DEFAULTS["sharing"][key]))
    sharing["default_days"] = _int_range(sharing.get("default_days", 7), 1, 3650, "sharing.default_days")
    sharing["max_days"] = _int_range(sharing.get("max_days", 30), 0, 3650, "sharing.max_days")
    sharing["keep_days"] = _int_range(sharing.get("keep_days", 30), 0, 3650, "sharing.keep_days")
    sharing["history_days"] = _int_range(sharing.get("history_days", 0), 0, 3650, "sharing.history_days")
    if sharing["history_days"] and (not sharing["keep_days"] or sharing["history_days"] < sharing["keep_days"]):
        raise ConfigError(_("sharing.history_days cannot be less than sharing.keep_days (a link would keep no "
                            "history): 0, or %(num)s or more", num=sharing["keep_days"] or 1), "sharing.history_days")
    if sharing["max_days"] and sharing["default_days"] > sharing["max_days"]:
        raise ConfigError(_("sharing.default_days cannot be more than sharing.max_days (%(num)s)",
                            num=sharing["max_days"]), "sharing.default_days")

    # --- visor
    view = cfg["preview"]
    view["enabled"] = bool(view.get("enabled"))
    view["diagrams"] = bool(view.get("diagrams"))
    view["highlight"] = bool(view.get("highlight", True))
    for key in ("images", "pdf", "video", "audio", "thumbnails"):
        view[key] = bool(view.get(key, True))
    view["thumbnail_max_mb"] = _int_range(view.get("thumbnail_max_mb", 30), 1, 500, "preview.thumbnail_max_mb")
    view["thumbnail_cache_mb"] = _int_range(view.get("thumbnail_cache_mb", 500), 10, 100000,
                                            "preview.thumbnail_cache_mb")
    view["max_mb"] = _positive_int(view.get("max_mb"), "preview.max_mb")
    if view["max_mb"] > PREVIEW_MAX_MB:
        raise ConfigError(_("preview.max_mb cannot be more than %(num)s", num=PREVIEW_MAX_MB), "preview.max_mb")
    for key in ("extensions", "blocked_extensions"):
        exts = [x.lower().lstrip(".") for x in _str_list(view.get(key) or [], f"preview.{key}")]
        bad = [x for x in exts if not re.fullmatch(r"[a-z0-9_+-]{1,16}", x)]
        if bad:
            raise ConfigError(_("preview.%(field)s: %(value)s is not a file extension", field=key, value=bad[0]),
                              f"preview.{key}")
        view[key] = sorted(set(exts))

    # --- métricas
    metrics = cfg["metrics"]
    metrics["enabled"] = bool(metrics.get("enabled"))
    metrics["token"] = str(metrics.get("token") or "").strip()
    if metrics["token"] and len(metrics["token"]) < 16:
        raise ConfigError(_("metrics.token must be at least 16 characters long"), "metrics.token")
    metrics["allowed_networks"] = _networks(metrics.get("allowed_networks") or [], "metrics.allowed_networks")

    # --- marca
    brand = cfg["branding"]
    brand["primary_color"] = str(brand.get("primary_color") or "").strip().lower()
    if brand["primary_color"] and not re.match(r"^#[0-9a-f]{6}$", brand["primary_color"]):
        raise ConfigError(_("branding.primary_color must be a color like #2563eb"), "branding.primary_color")
    brand["login_art"] = str(brand.get("login_art") or "").strip() or DEFAULTS["branding"]["login_art"]
    if brand["login_art"] not in LOGIN_ART_CHOICES:
        raise ConfigError(_("branding.login_art must be one of: %(values)s", values=", ".join(LOGIN_ART_CHOICES)),
                          "branding.login_art")
    arts = _str_list(brand.get("share_art") or [], "branding.share_art")
    wrong = [a for a in arts if a not in SHARE_ARTS] if arts != ["random"] else []
    if wrong:
        raise ConfigError(_("branding.share_art can only have: %(values)s", values=", ".join((*SHARE_ARTS, "random"))),
                          "branding.share_art")
    brand["share_art"] = list(dict.fromkeys(arts))
    brand["share_layout"] = str(brand.get("share_layout") or "").strip() or DEFAULTS["branding"]["share_layout"]
    if brand["share_layout"] not in SHARE_LAYOUTS:
        raise ConfigError(_("branding.share_layout must be one of: %(values)s", values=", ".join(SHARE_LAYOUTS)),
                          "branding.share_layout")
    brand["share_panel"] = str(brand.get("share_panel") or "").strip() or DEFAULTS["branding"]["share_panel"]
    if brand["share_panel"] not in SHARE_PANELS:
        raise ConfigError(_("branding.share_panel must be one of: %(values)s", values=", ".join(SHARE_PANELS)),
                          "branding.share_panel")
    for key, stem in (("logo", "logo"), ("login_image", "login"), ("share_image", "share")):
        brand[key] = str(brand.get(key) or "").strip()
        if brand[key] and not re.match(rf"^{stem}\.(png|jpg|jpeg|webp|svg)$", brand[key]):
            raise ConfigError(_("branding.%(key)s is not valid", key=key), f"branding.{key}")
    cfg["settings_profile"] = str(cfg["settings_profile"] or "default").strip()
    if not PROFILE_RE.match(cfg["settings_profile"]):
        raise ConfigError(_("settings_profile can only contain letters, digits, _ and -"), "settings_profile")
    cfg["app_name"] = str(cfg["app_name"]).strip() or DEFAULTS["app_name"]
    cfg["tables"] = _tables(cfg.get("tables"))
    if cfg["default_locale"] not in LOCALES:
        raise ConfigError(_("default_locale must be one of: %(values)s", values=", ".join(LOCALES)), "default_locale")
    cfg["default_theme"] = str(cfg.get("default_theme") or "system").strip().lower()
    if cfg["default_theme"] not in THEMES:
        raise ConfigError(_("default_theme must be one of: %(values)s", values=", ".join(THEMES)), "default_theme")
    cfg["timezone"] = _timezone(cfg.get("timezone"))
    return cfg


def load_config(path: str | os.PathLike | None = None, overrides: dict | None = None, environ=None) -> dict:
    """Configuración efectiva: config.json + variables de entorno (+ ajustes web si se pasan). Los secretos
    cifrados (``enc:v1:…``) se descifran con la clave de ``secretbox`` si la hay."""
    file_cfg, cfg_path, env_cfg, _key = decrypted_layers(path, environ)
    return normalize(file_cfg, cfg_path, overrides, env_cfg)


def decrypted_layers(path=None, environ=None, *, create_key: bool = False, always_key: bool = False):
    """config.json y el entorno con sus secretos cifrados (``enc:v1:…``) ya descifrados:
    ``(file_cfg, ruta, env_cfg, clave)``. La clave de ``secretbox`` se lee solo si hay algo cifrado, salvo con
    ``always_key`` (el servidor la necesita para lo que guarde); con ``create_key`` se crea si no existe."""
    from . import secretbox  # noqa: PLC0415 (secretbox importa de aquí)
    file_cfg, cfg_path = read_config_file(path)
    env_cfg = env_config(environ)
    key = None
    if always_key or any(secretbox.is_encrypted(v) for v in _all_strings((file_cfg, env_cfg))):
        data_dir = normalize(file_cfg, cfg_path, None, env_cfg)["data_dir"]
        key = secretbox.load_key(data_dir, environ, create=create_key)
        file_cfg = secretbox.decrypt_layer(key, file_cfg, "config.json")
        env_cfg = secretbox.decrypt_layer(key, env_cfg, "STORAGEWEB_*")
    return file_cfg, cfg_path, env_cfg, key


def _all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _all_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _all_strings(item)


SECRET_KEY_MIN = 32   # caracteres: con una clave corta se podrían adivinar y falsificar las cookies de sesión


def _check_secret_key(key, where: str) -> None:
    """:class:`ConfigError` si ``key`` (no vacía) es demasiado corta para firmar las cookies de sesión."""
    if key and len(str(key)) < SECRET_KEY_MIN:
        raise ConfigError(_("%(where)s: the secret key must have at least %(num)s characters (leave it empty and "
                            "one is generated).", where=where, num=SECRET_KEY_MIN), "secret_key")


def ensure_secret_key(cfg: dict) -> str:
    if cfg.get("secret_key"):
        return cfg["secret_key"]
    data_dir = Path(cfg["data_dir"])
    data_dir.mkdir(parents=True, exist_ok=True)
    key_file = data_dir / "secret_key"
    if key_file.exists():
        key = key_file.read_text(encoding="utf-8").strip()
        _check_secret_key(key, str(key_file))
        return key
    key = secrets.token_hex(32)
    write_private(key_file, key)
    return key


def mask_secrets(cfg: dict, mask: str = "********") -> dict:
    """Copia de ``cfg`` con los secretos (campos y opciones de ubicaciones) tapados con ``mask``: para enseñarla o
    exportarla. Los vacíos se quedan vacíos (así se sigue viendo si hay uno guardado)."""
    from .secretbox import _map  # noqa: PLC0415 (secretbox importa de aquí)
    return _map(cfg, lambda _value: mask)


