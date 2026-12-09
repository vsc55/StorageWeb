"""Fechas en UTC y en ISO 8601 (con segundos, sin microsegundos): como se guardan en la base de datos, en la
auditoría y en el estado del mantenimiento, y por eso se comparan como texto. Sin dependencias: lo usan ``db``,
``core``, ``settings`` y ``web``."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone


# En desarrollo se puede adelantar el reloj de la aplicación (web/devtools.py, «adelantar el reloj» del panel): para
# ver avisos de caducidad sin esperar. Siempre cero fuera de ``serve --dev``
_offset = timedelta(0)


def offset() -> timedelta:
    return _offset


def set_offset(delta: timedelta) -> None:
    global _offset
    _offset = delta


def utcnow() -> datetime:
    return datetime.now(timezone.utc) + _offset


def iso(when: datetime) -> str:
    """``2026-11-22T10:30:00+00:00``."""
    return when.isoformat(timespec="seconds")


def now_iso() -> str:
    return iso(utcnow())


def iso_ago(**delta) -> str:
    """Hace tanto (``days=``, ``hours=``, ``minutes=``…), en ISO: el límite de «lo anterior a»."""
    return iso(utcnow() - timedelta(**delta))


def iso_in(**delta) -> str:
    """Dentro de tanto, en ISO: una caducidad."""
    return iso(utcnow() + timedelta(**delta))


def iso_from_ts(ts: float) -> str:
    """Un instante de ``time.time()`` o de ``stat().st_mtime``, en ISO y en UTC."""
    return iso(datetime.fromtimestamp(ts, timezone.utc))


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


def days_until(when: str | None) -> int | None:
    """Días enteros que faltan hasta ``when`` (ISO; negativos si ya pasó), o ``None`` si no hay fecha o no se
    entiende: lo que le queda a un secreto o a un certificado."""
    if not when:
        return None
    try:
        end = datetime.fromisoformat(when)
    except (TypeError, ValueError):
        return None
    return (end - utcnow()).days


def local_today(cfg: dict) -> date:
    """Hoy en la zona horaria de StorageWeb."""
    return utcnow().astimezone(zone_of(cfg)).date()


def day_start(cfg: dict, day: date) -> str:
    """El primer instante de ``day`` (un día en la zona horaria de StorageWeb), en UTC y en ISO: el límite de las
    consultas por fechas, que comparan lo guardado (UTC) como texto."""
    return iso(datetime.combine(day, time(0), zone_of(cfg)).astimezone(timezone.utc))


def tz_offset(cfg: dict) -> str:
    """El desfase de la zona horaria de StorageWeb ahora, para ``date(ts, ?)`` de SQLite (``+60 minutes``)."""
    delta = utcnow().astimezone(zone_of(cfg)).utcoffset() or timedelta(0)
    return f"{int(delta.total_seconds() // 60):+d} minutes"


def local_days(cfg: dict, days: int) -> list[str]:
    """Los últimos ``days`` días (el último, hoy) en la zona horaria de StorageWeb, en ISO: las columnas de los
    gráficos por días."""
    today = local_today(cfg)
    return [(today - timedelta(days=n)).isoformat() for n in range(days - 1, -1, -1)]


DATE_FILTERS = ("today", "7", "30", "custom")    # el filtro de fechas: hoy, 7 días, 30 días, entre dos fechas


def date_filter(cfg: dict, when: str, start: date | None = None, end: date | None = None) -> tuple[str | None, str | None]:
    """El filtro de fechas de una lista (``when``: :data:`DATE_FILTERS`; vacío, cualquier fecha; *Recientes*, la
    papelera) como ``(desde, hasta)`` en UTC: días enteros en la zona horaria de StorageWeb, ``hasta`` sin incluir.
    ``custom``: de ``start`` a ``end`` (los dos incluidos; uno vacío, sin ese límite)."""
    now = local_today(cfg)
    first = {"today": now, "7": now - timedelta(days=6), "30": now - timedelta(days=29)}.get(when)
    if first is not None:
        return day_start(cfg, first), None
    if when == "custom":
        return (day_start(cfg, start) if start else None), (day_start(cfg, end + timedelta(days=1)) if end else None)
    return None, None
