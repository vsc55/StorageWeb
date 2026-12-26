"""Comprobaciones de valores de configuración, para el cargador y para las que declaran los proveedores.

Cada función recibe el valor y la ruta del campo (``auth.pam.allowed_groups``) y devuelve el valor
normalizado o lanza :class:`ConfigError` con esa ruta, para que la web muestre el error en su campo.
"""
from __future__ import annotations

import re
import urllib.parse
from datetime import timezone

from ..clock import parse_iso
from ..i18n import _
from .defaults import ROLES, SYSLOG_PORTS
from .errors import ConfigError

# A una hora (``maintenance.schedule_at``): «[DÍAS ]HORAS». Sin días, todos los días; «1,3,5», esos días de la semana
# (ISO: 1 = lunes, 7 = domingo); «m1,15», esos días del mes (1–31; si el mes no llega, el último). Una o varias horas
# separadas por comas: «03:00», «03:00,15:00». Ejemplos: «03:00», «1,3,5 03:00», «m1 04:30».
# El identificador de un servidor (``server.id``, core/server_id.py): el mismo aunque cambien su dirección o su
# puerto; también el de los servidores que una extensión de VS Code puede usar junto a este (``vscode.allowed_server_ids``)
SERVER_ID_RE = re.compile(r"[A-Za-z0-9._-]{8,64}")
CALENDAR_RE = re.compile(r"(?:(m?\d{1,2}(?:,\d{1,2})*) )?(\d{1,2}:\d{2}(?:,\d{1,2}:\d{2})*)")
CALENDAR_KINDS = ("daily", "weekly", "monthly")


def schedule_calendar(value) -> dict | None:
    """``{"kind": daily|weekly|monthly, "days": [...], "times": [(hora, minuto)...]}`` de una programación a una
    hora («1,3,5 03:00»), o ``None`` si no lo es."""
    found = CALENDAR_RE.fullmatch(re.sub(r"\s*,\s*", ",", str(value or "").strip()))
    if not found:
        return None
    times = []
    for item in found[2].split(","):
        hour, minute = (int(x) for x in item.split(":"))
        if hour > 23 or minute > 59:
            return None
        times.append((hour, minute))
    days, kind, top = found[1] or "", "daily", 0
    if days.startswith("m"):
        kind, top, days = "monthly", 31, days[1:]
    elif days:
        kind, top = "weekly", 7
    numbers = sorted({int(x) for x in days.split(",")}) if days else []
    if any(n < 1 or n > top for n in numbers):
        return None
    if kind == "weekly" and len(numbers) == 7:
        kind, numbers = "daily", []                     # todos los días de la semana: todos los días
    return {"kind": kind, "days": numbers, "times": sorted(set(times))}


def calendar_spec(kind: str, days, times) -> str:
    """Lo contrario de :func:`schedule_calendar`: «1,3,5 03:00,15:00» (``times``: [(hora, minuto)] o «HH:MM»)."""
    text = ",".join(t if isinstance(t, str) else f"{t[0]:02d}:{t[1]:02d}" for t in times)
    if kind == "weekly" and days:
        return f"{','.join(str(d) for d in days)} {text}"
    if kind == "monthly" and days:
        return f"m{','.join(str(d) for d in days)} {text}"
    return text


# ``field`` es lo que se nombra en el mensaje; ``error_field`` (si es otro) el campo junto al que la web enseña el error

def str_list(value, field: str, *, lower: bool = False, error_field: str | None = None) -> list[str]:
    """Lista de textos; admite también un texto separado por comas o espacios."""
    if isinstance(value, str):
        value = [x for x in re.split(r"[,\s]+", value) if x]
    if not isinstance(value, list):
        raise ConfigError(_("%(field)s must be a list", field=field), error_field or field)
    items = [str(x).strip() for x in value if str(x).strip()]
    return [x.lower() for x in items] if lower else items


def _integer(value, field: str, error_field: str | None) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(_("%(field)s must be a whole number", field=field), error_field or field) from exc


def positive_int(value, field: str, error_field: str | None = None) -> int:
    number = _integer(value, field, error_field)
    if number < 1:
        raise ConfigError(_("%(field)s must be greater than 0", field=field), error_field or field)
    return number


def non_negative_int(value, field: str, error_field: str | None = None) -> int:
    number = _integer(value, field, error_field)
    if number < 0:
        raise ConfigError(_("%(field)s cannot be negative", field=field), error_field or field)
    return number


def int_range(value, low: int, high: int, field: str, error_field: str | None = None) -> int:
    """Un entero entre ``low`` y ``high`` (ambos incluidos)."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = None
    if number is None or not low <= number <= high:
        raise ConfigError(_("%(field)s must be a whole number between %(low)s and %(high)s", field=field, low=low,
                            high=high), error_field or field) from None
    return number


# Lo menos y lo más que admite cada número de la retención de las copias de seguridad (``maintenance.*``): al leer los
# ajustes, en sus campos y en la previsión de lo que se está escribiendo
BACKUP_KEEP_LIMITS = {
    **{f"{place}_{key}": limits for place in ("backup", "offsite") for key, limits in {
        "keep_count": (1, 1000), "keep_daily_count": (0, 1000), "keep_weekly_count": (0, 520),
        "keep_monthly_count": (0, 240), "keep_yearly_count": (0, 50)}.items()},
    "backup_max_mb": (0, 100_000_000), "backup_unusable_keep_days": (0, 36500), "backup_safety_keep_days": (0, 36500),
}


def iso_datetime(value, field: str) -> str:
    """Fecha u hora ISO 8601 normalizada (UTC, con zona), o vacío."""
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = parse_iso(text)
    if parsed is None:
        raise ConfigError(_("%(field)s must be a date like 2027-11-13", field=field), field)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def one_of(value, values, field: str):
    if value not in values:
        raise ConfigError(_("%(field)s must be one of: %(values)s", field=field, values=", ".join(values)), field)
    return value


def is_role_key(value) -> bool:
    """Si ``value`` puede ser un rol: uno de serie o la clave de uno propio (core/roles.py; si ya no existe, al
    entrar cuenta como Usuario)."""
    return value in ROLES or bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", str(value or "")))


# Lo que no se ve y a veces llega al copiar de un portal: espacio de ancho cero, BOM, unión de palabras
INVISIBLE = "\u200b\u200c\u200d\u2060\ufeff"


def clean_name(value) -> str:
    """Un nombre (grupo, App Role) sin espacios (también tabuladores y espacios duros) ni caracteres invisibles en los
    extremos."""
    text = str(value)
    while True:
        trimmed = text.strip().strip(INVISIBLE)
        if trimmed == text:
            return text
        text = trimmed


def role_mappings(value, field: str) -> dict[str, str]:
    """``{grupo o App Role: rol}`` como se escribió (limpio de espacios en los extremos: :func:`clean_name`) y con roles
    válidos. Se comparan sin mirar mayúsculas (``accounts.resolve_role``), así que dos claves que solo se distinguen
    por ellas son la misma: error."""
    if not isinstance(value, dict):
        raise ConfigError(_("%(field)s must be an object {group: role}", field=field), field)
    mappings: dict[str, str] = {}
    seen: dict[str, str] = {}
    for key, role in value.items():
        if not is_role_key(role):
            raise ConfigError(_("Invalid role %(role)s in role_mappings (use %(values)s or the key of a role)",
                                role=repr(role), values=", ".join(ROLES)), field)
        name = clean_name(key)
        if not name:
            raise ConfigError(_("A role mapping has no group or App Role."), field)
        if name.lower() in seen:
            raise ConfigError(_("«%(one)s» and «%(other)s» are the same group or App Role (capital letters do not "
                                "count): keep only one.", one=seen[name.lower()], other=name), field)
        seen[name.lower()] = name
        mappings[name] = role
    return mappings


def syslog_target(url: str) -> tuple[str, str, int] | None:
    """``udp://host:514`` → ``("udp", "host", 514)`` (sin puerto, el de serie del esquema); ``None`` si no es un
    destino syslog válido (esquema udp/tcp/tls, un host, sin ruta y un puerto de 1 a 65535)."""
    parts = urllib.parse.urlsplit(str(url or "").strip())
    try:
        port = parts.port
    except ValueError:
        return None
    if (parts.scheme not in SYSLOG_PORTS or not parts.hostname or parts.path not in ("", "/")
            or (port is not None and not 1 <= port <= 65535)):
        return None
    return parts.scheme, parts.hostname, port or SYSLOG_PORTS[parts.scheme]

