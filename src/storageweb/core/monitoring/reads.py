"""Las lecturas de ``/metrics``: cada una se suma a su hora, dirección y forma de entrar (tabla ``metrics_reads``,
la única puerta a su repositorio) y la pestaña *Ahora* de Sistema → Monitorización las cuenta por el periodo elegido:
cuántas, la última, las rechazadas, lo que tarda en responder y quién las lee. Nunca se guarda el token. Lo de más de
``metrics.reads_keep_days`` días se borra al empezar cada hora."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta
from sqlite3 import Connection

from ...clock import iso, parse_iso, utcnow, zone_of
from ...db.repositories import metrics_reads as repo
from ...i18n import _, _l, format_datetime
from .. import alerts, periods
from .access import enabled

MAX_AGENT_CHARS = 120                 # lo que se guarda del User-Agent
WHO_SHOWN = 12                    # direcciones en «Quién las lee»
KEEP_DAYS = 30                       # de serie (metrics.reads_keep_days; 0 = siempre)
SERIES = {"token": "series-1", "network": "series-2", "local": "series-3", "refused": "failed"}   # la clase de cada forma en el gráfico
ACCESS_LABELS = {"token": _l("With the token"), "network": _l("From an allowed network"),
                 "local": _l("From this server"), "refused": _l("Refused")}
REASONS = {"token_invalid": _l("wrong token"), "network_not_allowed": _l("not allowed from there")}

_cleanup_lock = threading.Lock()
_cleaned_hour: str | None = None      # la hora de la última limpieza (una por hora)


def _hour(at: datetime) -> str:
    return iso(at.replace(minute=0, second=0, microsecond=0))


def note(conn: Connection, cfg: dict, ip: str, access_method: str, reason: str, seconds: float, size: int, user_agent: str) -> None:
    """Apunta una lectura (``access_method``: token, network, local o refused, con su ``reason``). Al empezar cada hora borra
    lo de más de ``metrics.reads_keep_days`` días."""
    global _cleaned_hour
    now = utcnow()
    hour = _hour(now)
    repo.add(conn, hour, ip, access_method, reason if access_method == "refused" else "", seconds, size,
             (user_agent or "")[:MAX_AGENT_CHARS], iso(now))
    with _cleanup_lock:
        if _cleaned_hour == hour:
            return
        _cleaned_hour = hour
    days = int(cfg.get("metrics", {}).get("reads_keep_days", KEEP_DAYS) or 0)
    if days:
        repo.delete_before(conn, _hour(now - timedelta(days=days)))


def clear_cache() -> None:
    """Que la próxima lectura vuelva a limpiar (pruebas)."""
    global _cleaned_hour
    with _cleanup_lock:
        _cleaned_hour = None


def overview(conn: Connection, cfg: dict, period: str) -> dict:
    """*Ahora*: el periodo (``period``, ``step``, ``columns`` por forma de entrar, ``made``: cuántas de cada una,
    ``total``, ``refused``), lo que tarda en responder y lo que envía de media (``ms``, ``size``), la última lectura
    que entró y la última rechazada de lo que se guarda (``last``, ``last_refused``, con ``ms``) y quién las lee
    (``who``: por dirección, la más reciente primero)."""
    frame = periods.frame(period, zone_of(cfg), repo.oldest(conn))
    since = _hour(parse_iso(frame.since)) if frame.since else None
    rows = repo.since(conn, since)
    counts = [{access_method: 0 for access_method in SERIES} for _ in frame.starts]
    made = {access_method: 0 for access_method in SERIES}
    seconds = size = taken = 0
    who: dict[str, dict] = {}
    for row in rows:
        at = frame.place(row["hour"])
        if at is not None:
            counts[at][row["access_method"]] = counts[at].get(row["access_method"], 0) + row["reads"]
        made[row["access_method"]] = made.get(row["access_method"], 0) + row["reads"]
        if row["access_method"] != "refused":
            seconds, size, taken = seconds + row["duration_seconds"], size + row["bytes"], taken + row["reads"]
        one = who.setdefault(row["ip"], {"ip": row["ip"], "reads": 0, "refused": 0, "access_methods": set(), "reason": "",
                                         "user_agent": "", "last_at": "", "access_method": ""})
        if row["access_method"] == "refused":
            one["refused"] += row["reads"]
            one["reason"] = row["reason"]
        else:
            one["reads"] += row["reads"]
            one["access_methods"].add(row["access_method"])
        if row["last_at"] >= one["last_at"]:
            one.update(last_at=row["last_at"], user_agent=row["user_agent"], access_method=row["access_method"])
    readers = sorted(who.values(), key=lambda w: w["last_at"], reverse=True)[:WHO_SHOWN]
    for one in readers:
        one["access_methods"] = [ACCESS_LABELS[w] for w in ("token", "network", "local") if w in one["access_methods"]]
        one["reason_label"] = REASONS.get(one["reason"], "")
    return {"period": frame.period, "step": frame.step, "columns": frame.columns(counts), "made": made,
            "total": sum(v for k, v in made.items() if k != "refused"), "refused": made.get("refused", 0),
            "ms": round(seconds * 1000 / taken) if taken else None, "size": round(size / taken) if taken else None,
            "last": _with_ms(repo.latest(conn)), "last_refused": repo.latest(conn, refused=True), "who": readers}


def last_read(conn: Connection) -> dict | None:
    """La última lectura que entró (la banda de la página), con ``ms``."""
    return _with_ms(repo.latest(conn))


def _with_ms(row: dict | None) -> dict | None:
    if row is None:
        return None
    return {**row, "ms": round(row["duration_seconds"] * 1000 / row["reads"]) if row["reads"] else None}


SILENT_MINUTES = 30                     # publicadas y sin lecturas desde hace más: la banda y su aviso


def silent(last: dict | None) -> bool:
    """Si las métricas llevan calladas: alguien las leía (``last``: :func:`last_read`) y nadie desde hace más de
    :data:`SILENT_MINUTES` minutos."""
    return last is not None and (utcnow() - parse_iso(last["last_at"])).total_seconds() > SILENT_MINUTES * 60


@alerts.source("metrics_silent", order=80)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Publicadas y nadie las lee desde hace un rato aunque antes sí (Prometheus parado, un token que cambió…): lo
    mismo que pone en naranja la banda de *Sistema → Monitorización*."""
    import sqlite3  # noqa: PLC0415
    if not ctx.cfg.get("metrics") or not ctx.cfg.get("database") or not enabled(ctx.cfg):
        return []
    try:
        with ctx.database() as conn:
            last = last_read(conn)
    except sqlite3.Error:
        return []
    if not silent(last):
        return []
    return [alerts.alert("info", "metrics_silent", _("Nobody reads the metrics any more"),
                         _("The last read was %(time)s, from %(ip)s.", time=format_datetime(last["last_at"]),
                           ip=last.get("ip") or "?"), "monitoring", _("See it"), mark=True)]
