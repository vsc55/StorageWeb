"""*Resumen → Tendencias*: la actividad de los últimos 7 o 30 días, día a día y comparada con los anteriores, sacada de la
auditoría y de los sucesos de los enlaces.

Un día que ya acabó no cambia, y sumarlo cuesta (con miles de sucesos al día, SQLite lee cada uno): lo de cada uno se
guarda en memoria (:data:`_closed`) y en cada visita solo se cuenta el de hoy. Si cambia lo que hay guardado de un día
(una copia restaurada, la limpieza de la auditoría), su marca (:func:`audit.edges_of`) ya no coincide y se vuelve a contar.
"""
from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta

from ..clock import iso, parse_iso, tz_offset, zone_of
from ..db.types import Connection
from ..db.connection import db_file
from ..i18n import _l
from . import audit, links, periods, vias
from .activity import DOWNLOAD_ACTIONS, UPLOAD_ACTIONS

PERIODS = ("7d", "30d")             # día a día (core/periods)
LAYOUTS = ("one", "each")           # cómo se enseñan: una gráfica grande con la cifra elegida, o cada cifra con la suya
MEASURES = ("logins", "uploads", "downloads", "visits", "failed", "space")
DEFAULT_MEASURE = "uploads"
FILE_ACTIONS = ("upload", "copy", "download", "delete", "rename", "move", "mkdir", "edit")
USE_ACTIONS = (*FILE_ACTIONS, "link_uploaded", "link_downloaded")
SIGN_IN_ACTIONS = ("login", "login_failed", "mfa_failed")
SERIES = {"logins": "series-1", "uploads": "series-2", "downloads": "series-1", "visits": "series-3", "failed": "failed"}
NAMES = {"logins": _l("Sign-ins"), "uploads": _l("Uploads"), "downloads": _l("Downloads"), "visits": _l("Visits"),
         "failed": _l("Failed sign-ins")}
TOP_SHOWN = 5
KEPT_DAYS = 62                      # los que se guardan en memoria: los 30 de ahora, los 30 de antes y algo más


@dataclass
class Day:
    """Lo que pasó en un día."""
    logins: int = 0
    failed: int = 0
    uploads: int = 0
    size: int = 0                                                   # los bytes subidos
    downloads: int = 0
    use: Counter = field(default_factory=Counter)                   # cuánto por cada vía (core/vias)
    names: set = field(default_factory=set)                         # quién inició sesión
    people: dict = field(default_factory=dict)                      # quién trabajó con archivos: (nombre, uid, cuántos)


_closed: dict[tuple[str, str], dict[str, tuple[tuple, Day]]] = {}   # (base de datos, zona) → día → (su marca, lo suyo)
_lock = threading.Lock()


def clear_cache() -> None:
    with _lock:
        _closed.clear()


def _count(conn: Connection, off: str, since: str) -> dict[str, Day]:
    """Lo de cada día desde ``since``, contado de la auditoría."""
    found: dict[str, Day] = {}

    def of(row) -> Day:
        return found.setdefault(row["date"], Day())
    for row in audit.per_day(conn, off, since, SIGN_IN_ACTIONS):
        if row["action"] == "login":
            of(row).logins += row["count"]
        else:
            of(row).failed += row["count"]
    for row in audit.names_per_day(conn, off, since, "login"):
        of(row).names.add(row["username"])
    for row in audit.files_per_day(conn, off, since, USE_ACTIONS):
        day = of(row)
        day.use[row["via"]] += row["count"]
        if row["action"] in UPLOAD_ACTIONS:
            day.uploads += row["count"]
            day.size += row["size"]
        elif row["action"] in DOWNLOAD_ACTIONS:
            day.downloads += row["count"]
    for row in audit.people_per_day(conn, off, since, FILE_ACTIONS):
        of(row).people[row["user_uid"] or row["username"]] = (row["username"], row["user_uid"], row["count"])
    return found


def _days(conn: Connection, off: str, starts: list) -> list[Day]:
    """Lo de cada día que empieza en ``starts`` (el último, hoy: aún cambia y se cuenta siempre)."""
    key = (db_file(conn), off)
    names = [start.date().isoformat() for start in starts]
    marks = [audit.edges_of(conn, iso(start), iso(after)) for start, after in zip(starts, starts[1:], strict=False)]
    with _lock:
        known = dict(_closed.get(key) or {})
    fresh = [name in known and known[name][0] == mark for name, mark in zip(names, marks, strict=False)]
    first = fresh.index(False) if False in fresh else len(marks)
    counted = _count(conn, off, iso(starts[first]))
    out = [known[name][1] for name in names[:first]] + [counted.get(name) or Day() for name in names[first:]]
    with _lock:
        kept = {**known, **{name: (mark, day) for name, mark, day in zip(names, marks, out, strict=False)}}
        _closed[key] = dict(sorted(kept.items())[-KEPT_DAYS:])
    return out


def _change(now: int, before: int, compared: bool) -> int | None:
    """Cuánto ha cambiado, en %; ``None`` si no hay con qué comparar."""
    return round((now - before) * 100 / before) if compared and before else None


def ticks(top: int) -> list[int]:
    """Las líneas de una gráfica que llega a ``top``: de dos a cinco números redondos (1, 2 o 5 y ceros)."""
    if top <= 0:
        return []
    step = 1
    while top // step > 5:
        step = step * 5 // 2 if str(step)[0] == "2" else step * 2
    return list(range(step, top + 1, step))


def _measure(frame: periods.Frame, key: str, now: list[int], before: list[int], compared: bool) -> dict:
    """Una cifra: su total, el de los días de antes, cuánto ha cambiado, sus columnas y, para la gráfica grande, las mismas en la
    escala de las dos (``compared_columns``), la línea de antes (``points``, en un dibujo de 100 × 100) y las líneas de fondo."""
    top = max([*now, *(before if compared else ())], default=0)
    counts = [{key: n} for n in now]
    return {"key": key, "total": sum(now), "previous": sum(before) if compared else None, "worst": max(now, default=0),
            "change": _change(sum(now), sum(before), compared), "series": {key: SERIES[key]}, "names": {key: NAMES[key]},
            "columns": frame.columns(counts), "compared_columns": frame.columns(counts, top),
            "before": before if compared else None,
            "points": " ".join(f"{(i + 0.5) * 100 / len(before):.2f},{100 - n * 100 / top:.2f}" for i, n in enumerate(before))
                      if compared and top else "",
            "ticks": [{"value": n, "y": f"{100 - n * 100 / top:.2f}%"} for n in ticks(top)]}


def trends(conn: Connection, cfg: dict, period: str = periods.DEFAULT_PERIOD) -> dict:
    """La actividad de ``period`` (uno de :data:`PERIODS`) en la zona horaria de StorageWeb: ``measures`` (cada cifra de
    :data:`MEASURES` menos el espacio, que es de los discos: :func:`_measure`), lo que hicieron las visitas a los enlaces
    (``visits``), por dónde se trabaja con archivos (``use``: las vías de ``core/vias``) y quién más lo hace (``top``).
    ``compared``: si la auditoría llega hasta los días de antes; si no, no se compara."""
    frame, off = periods.frame(period, zone_of(cfg)), tz_offset(cfg)
    count = len(frame.starts)
    earlier = [start - timedelta(days=count) for start in frame.starts]
    since = iso(earlier[0])
    oldest = audit.oldest(conn)
    compared = bool(oldest) and parse_iso(oldest) < earlier[1]
    days = _days(conn, off, [*earlier, *frame.starts])
    before, now = days[:count], days[count:]
    visits, opened, opened_before = {"opened": 0, "download": 0, "upload": 0}, [0] * count, [0] * count
    place = {start.date().isoformat(): n for n, start in enumerate([*earlier, *frame.starts])}
    for row in links.events_per_day(conn, off, since):
        event, at = "download" if row["event"] == "zip" else row["event"], place.get(row["date"])
        if event not in visits or at is None:
            continue
        if at >= count:
            visits[event] += row["count"]
        if event == "opened":
            (opened if at >= count else opened_before)[at % count] += row["count"]
    values = {"logins": lambda d: d.logins, "uploads": lambda d: d.uploads, "downloads": lambda d: d.downloads,
              "failed": lambda d: d.failed}
    measures = {key: _measure(frame, key, [of(d) for d in now], [of(d) for d in before], compared) for key, of in values.items()}
    measures["visits"] = _measure(frame, "visits", opened, opened_before, compared)
    size = sum(d.size for d in now)
    # «Subido» se cuenta en bytes: su cambio, también (su gráfica, en archivos)
    measures["uploads"].update(size=size, change=_change(size, sum(d.size for d in before), compared))
    by_via = {via: sum(d.use[via] for d in now) for via in vias.VIAS}
    total = sum(by_via.values())
    return {"days": count, "compared": compared, "since": frame.starts[0], "until": frame.starts[-1], "measures": measures,
            "user_count": len(set().union(*(d.names for d in now))), "visits": visits,
            "use": {"total": total, "by_via": by_via,
                    "percent": {via: round(n * 100 / total) if total else 0 for via, n in by_via.items()}},
            "top": _top(now)}


def _top(days: list[Day]) -> list[dict]:
    """Quién trabajó más con archivos (``count``), con el nombre que tenía la última vez y cuánto es del primero (``percent``)."""
    found: dict[str, dict] = {}
    for day in days:
        for key, (username, uid, count) in day.people.items():
            row = found.setdefault(key, {"count": 0})
            row.update(username=username, user_uid=uid, count=row["count"] + count)
    top = sorted(found.values(), key=lambda r: (-r["count"], r["username"]))[:TOP_SHOWN]
    return [{**row, "percent": round(row["count"] * 100 / top[0]["count"])} for row in top]
