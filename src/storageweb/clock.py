"""Fechas en UTC y en ISO 8601 (con segundos, sin microsegundos): como se guardan en la base de datos, en la
auditoría y en el estado del mantenimiento, y por eso se comparan como texto. Sin dependencias: lo usan ``db``,
``core``, ``settings`` y ``web``."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone


# En desarrollo se puede adelantar el reloj de la aplicación (web/devtools/, «adelantar el reloj» del panel): para
# ver avisos de caducidad sin esperar. Siempre cero fuera de ``serve --dev``
_offset = timedelta(0)


def offset() -> timedelta:
    return _offset


def set_offset(delta: timedelta) -> None:
    global _offset
    _offset = delta


def utcnow() -> datetime:
    return datetime.now(timezone.utc) + _offset


def iso(at: datetime) -> str:
    """``2026-11-22T10:30:00+00:00``."""
    return at.isoformat(timespec="seconds")


def now_iso() -> str:
    return iso(utcnow())


def iso_ago(**delta) -> str:
    """Hace tanto (``days=``, ``hours=``, ``minutes=``…), en ISO: el límite de «lo anterior a»."""
    return iso(utcnow() - timedelta(**delta))


def iso_in(**delta) -> str:
    """Dentro de tanto, en ISO: una caducidad."""
    return iso(utcnow() + timedelta(**delta))


def iso_from_ts(timestamp: float) -> str:
    """Un instante de ``time.time()`` o de ``stat().st_mtime``, en ISO y en UTC."""
    return iso(datetime.fromtimestamp(timestamp, timezone.utc))


def file_stamp() -> str:
    """Para nombres de archivo (copias de seguridad): ``20261122-103000``."""
    return utcnow().strftime("%Y%m%d-%H%M%S")


def zone_of(cfg: dict):
    """La zona horaria de StorageWeb (ajuste ``timezone``, IANA) o, vacía o desconocida, la del sistema (``TZ``):
    para enseñar las fechas y para las tareas que van a una hora."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError  # noqa: PLC0415
    name = str(cfg.get("timezone") or "").strip()
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return datetime.now().astimezone().tzinfo


_FRACTION = re.compile(r"(\.\d+)(?=[+-]\d{2}:?\d{2}$|$)")


def parse_iso(text: str | None) -> datetime | None:
    """Una fecha guardada o recibida en ISO 8601 → ``datetime`` con zona, o ``None`` si no hay o no se entiende. Admite
    lo que ``fromisoformat`` no lee antes de Python 3.11 (StorageWeb se instala desde 3.9): la «Z» del final y las
    fracciones de segundo de cualquier longitud (Microsoft Graph manda «…T10:00:00.1234567Z»). Sin zona = UTC."""
    if not text:
        return None
    value = str(text).strip()
    if value[-1:] in ("Z", "z"):
        value = value[:-1] + "+00:00"
    value = _FRACTION.sub(lambda m: (m.group(1) + "000000")[:7], value)
    try:
        found = datetime.fromisoformat(value)
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


def days_until(at: str | None) -> int | None:
    """Días enteros que faltan hasta ``at`` (ISO; negativos si ya pasó), o ``None`` si no hay fecha o no se
    entiende: lo que le queda a un secreto o a un certificado."""
    end = parse_iso(at)
    return None if end is None else (end - utcnow()).days


def local_today(cfg: dict) -> date:
    """Hoy en la zona horaria de StorageWeb."""
    return utcnow().astimezone(zone_of(cfg)).date()


def day_start(cfg: dict, day: date) -> str:
    """El primer instante de ``day`` (un día en la zona horaria de StorageWeb), en UTC y en ISO: el límite de las
    consultas por fechas, que comparan lo guardado (UTC) como texto."""
    return iso(datetime.combine(day, time(0), zone_of(cfg)).astimezone(timezone.utc))


def tz_offset(cfg: dict) -> str:
    """El desfase de la zona horaria de StorageWeb ahora, para ``date(at, ?)`` de SQLite (``+60 minutes``)."""
    delta = utcnow().astimezone(zone_of(cfg)).utcoffset() or timedelta(0)
    return f"{int(delta.total_seconds() // 60):+d} minutes"


def local_days(cfg: dict, days: int) -> list[str]:
    """Los últimos ``days`` días (el último, hoy) en la zona horaria de StorageWeb, en ISO: las columnas de los
    gráficos por días."""
    today = local_today(cfg)
    return [(today - timedelta(days=n)).isoformat() for n in range(days - 1, -1, -1)]


DATE_FILTERS = ("today", "7", "30", "custom")    # el filtro de fechas: hoy, 7 días, 30 días, entre dos fechas


def date_filter(cfg: dict, date_range: str, start: date | None = None, end: date | None = None) -> tuple[str | None, str | None]:
    """El filtro de fechas de una lista (``date_range``: :data:`DATE_FILTERS`; vacío, cualquier fecha; *Recientes*, la
    papelera) como ``(desde, hasta)`` en UTC: días enteros en la zona horaria de StorageWeb, ``hasta`` sin incluir.
    ``custom``: de ``start`` a ``end`` (los dos incluidos; uno vacío, sin ese límite)."""
    now = local_today(cfg)
    first = {"today": now, "7": now - timedelta(days=6), "30": now - timedelta(days=29)}.get(date_range)
    if first is not None:
        return day_start(cfg, first), None
    if date_range == "custom":
        return (day_start(cfg, start) if start else None), (day_start(cfg, end + timedelta(days=1)) if end else None)
    return None, None
