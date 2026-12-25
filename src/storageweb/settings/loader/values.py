"""Los validadores de un valor, que usan todas las secciones: rutas (relativas al config.json), enteros, listas, líneas,
redes, direcciones, la zona horaria, los horarios de las tareas, referencias a grupos y a ubicaciones, carpetas
permitidas y las tablas.
"""
from __future__ import annotations

import ipaddress
import logging
import os
from pathlib import Path
import re
import urllib.parse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ... import uids
from ...i18n import _
from .. import checks, items, server_paths
from ..defaults import DEFAULTS
from ..errors import ConfigError


_log = logging.getLogger(__name__)


PAGE_SIZE_OPTIONS = (1, 12)          # tables.page_sizes: cuántas opciones de «Por página», como mucho


PAGE_SIZE_LIMITS = (1, 1000)         # tables.page_sizes y tables.per_page: cada una


def _tables(value) -> dict:
    """``tables``: ``page_sizes`` (números enteros: una lista o un texto separado por comas o espacios; sin repetir y
    en orden) y ``per_page`` (el de serie). Lo demás (cómo se ve una carpeta) lo comprueba ``_folder_listing``."""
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
    return {**tables, "page_sizes": sizes, "per_page": per_page}


def _resolve(base_dir: Path, value: str) -> Path:
    r"""La ruta de un ajuste: absoluta, o relativa al config.json. Una ruta de red (``\\equipo\recurso``) se deja
    tal cual en todos los sistemas: fuera de Windows no es absoluta y acabaría siendo una carpeta junto al config.json
    (y saltándose la comprobación de rutas de red)."""
    if server_paths.is_network_path(value):
        return Path(str(value).strip())
    p = Path(os.path.expanduser(value))
    return p if p.is_absolute() else (base_dir / p)


MAX_SCHEDULE_MINUTES = 43200      # 30 días


MIN_SCHEDULE_MINUTES = 5          # el programador mira cada minuto: menos de 5 sería casi siempre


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
                minutes == 0 or MIN_SCHEDULE_MINUTES <= minutes <= MAX_SCHEDULE_MINUTES):
            raise ConfigError(_("maintenance.schedule.%(name)s: minutes from %(min)s to %(max)s, or 0 (never)",
                                name=name, min=MIN_SCHEDULE_MINUTES, max=MAX_SCHEDULE_MINUTES),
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


def _str_list(value, field: str) -> list[str]:
    return checks.str_list(value, field, error_field=_field_path(field))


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
        path = text if server_paths.is_network_path(text) else str(_resolve(base_dir, text))
        if server_paths.real(path) not in {server_paths.real(p) for p in found}:
            found.append(path)
    return found


def _check_allowed(path: str, allowed: list[str], field: str, what: str) -> None:
    """Una carpeta en el disco del servidor tiene que estar dentro de ``storage.allowed_folders`` (si hay); una ruta
    de red, siempre dentro de una de ellas (:func:`server_paths.permitted`)."""
    if server_paths.permitted(path, allowed):
        return
    if server_paths.is_network_path(path):
        raise ConfigError(_("%(what)s (%(path)s) is a network path: it is only accepted inside an allowed server "
                            "folder (System → Storage → Server disk). For a NAS, use a storage location of type SMB.",
                            what=what[:1].upper() + what[1:], path=path), field)
    raise ConfigError(_("%(what)s (%(path)s) is outside the allowed server folders: %(allowed)s. Change its path "
                        "or add its folder in System → Storage → Server disk.",
                        what=what[:1].upper() + what[1:], path=path, allowed=", ".join(allowed)), field)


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


def _non_negative_int(value, field: str) -> int:
    return checks.non_negative_int(value, field, _field_path(field))


_int_range = checks.int_range


def _positive_int(value, field: str) -> int:
    return checks.positive_int(value, field, _field_path(field))
