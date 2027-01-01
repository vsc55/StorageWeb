"""La pestaña *Ahora* de *Sistema → Notificaciones* (solo datos del periodo, de la tabla ``notifications``): cuántas se
enviaron, las que esperan, las que fallaron y las que no hizo falta enviar, lo de cada columna del gráfico, cómo va cada
canal, lo que más se avisa y lo que ha pasado."""
from __future__ import annotations

from collections import Counter
from datetime import timezone

from ...clock import iso, parse_iso, zone_of
from ...db.repositories import notifications as repo
from ...db.types import Connection
from ...i18n import _l
from .. import periods
from ..audit.details import split_target
from . import channels, sent_of
from .delivery import health

ROWS_SCAN = 20000             # envíos que se cuentan como mucho
STORY_SCAN, STORY_SHOWN = 500, 20
RUN_GAP_MINUTES = 30          # el mismo aviso, con el mismo resultado y seguido: una línea
TOP_SHOWN = 5
# Las series del gráfico, su nombre en la leyenda y su color (css/admin/36-now.css); lo que espera no es una serie
SERIES_LABELS = {"sent": _l("Those sent"), "skipped": _l("Those not sent"), "failed": _l("Those that failed")}
SERIES = {"sent": "series-1", "skipped": "series-2", "failed": "failed"}
ICONS = {"sent": "send", "pending": "clock", "skipped": "ban", "failed": "alert"}
TONES = {"pending": "info", "skipped": "info", "failed": "warn"}


def offered_periods(kept_days: int) -> list[str]:
    """Los periodos que se pueden llenar con lo que se guarda (``notifications.history_keep_days``; 0 = siempre)."""
    return [key for key in periods.PERIODS
            if not kept_days or key in ("24h", "7d") or (kept_days >= 30 if key == "30d" else kept_days > 30)]


def overview(conn: Connection, cfg: dict, period: str, maint_state: dict) -> dict:
    """*Ahora* del periodo ``period``, de lo guardado en ``cfg`` y de cómo le fue a cada canal (``maint_state``)."""
    zone = zone_of(cfg)
    frame = periods.frame(period, zone)
    # En UTC, como se guardan: comparar textos ISO con otro desfase correría el corte unas horas
    since = iso(parse_iso(frame.since).astimezone(timezone.utc)) if frame.since else None
    rows = repo.since(conn, since, ROWS_SCAN)
    if not since:                                    # con todo, las columnas empiezan en el envío más antiguo
        frame = periods.frame(period, zone, oldest=rows[-1]["created_at"] if rows else None)
    counts = [dict.fromkeys(SERIES_LABELS, 0) for _ in frame.starts]
    totals = dict.fromkeys(SERIES_LABELS, 0)
    for row in rows:
        if row["state"] not in totals:
            continue
        totals[row["state"]] += 1
        at = frame.place(row["created_at"])
        if at is not None:
            counts[at][row["state"]] += 1
    top = Counter(row["event"] for row in rows if row["state"] != "skipped").most_common(TOP_SHOWN)
    return {"period": frame.period, "step": frame.step, "columns": frame.columns(counts), "totals": totals,
            "total": sum(totals.values()),
            "personal_count": sum(1 for r in rows if r["state"] == "sent" and r["audience"] == "user"),
            "pending_count": sum(num for _, state, num in repo.queue_counts(conn) if state == "pending"),
            "skipped_why": Counter(r["error"] for r in rows if r["state"] == "skipped" and r["error"]).most_common(1),
            "channels": by_channel(cfg, rows, health(maint_state)),
            "top": [{"event": key, "count": num} for key, num in top], "most_top": top[0][1] if top else 1,
            "story": periods.by_day(story(conn, since), zone)}


def by_channel(cfg: dict, rows: list[dict], healths: dict) -> dict:
    """Cada canal encendido o con envíos en el periodo: cuántos salieron y cuántos fallaron, si ahora llega (``health``:
    su último intento) y si está encendido; ``most``: lo del que más envió."""
    sent = Counter(r["channel"] for r in rows if r["state"] == "sent")
    failed = Counter(r["channel"] for r in rows if r["state"] == "failed")
    items = [{"channel": c, "enabled": channels.enabled(cfg, c), "health": healths.get(c), "sent_count": sent[c],
              "failed_count": failed[c]}
             for c in channels.NOTIFY_CHANNELS if channels.enabled(cfg, c) or sent[c] or failed[c]]
    return {"items": items, "most": max((i["sent_count"] for i in items), default=0) or 1}


def _what(payload: dict) -> str:
    """De qué es un aviso, en una palabra: su título (los del Resumen) o, de un suceso de la auditoría, lo que tocó (de
    un archivo, su nombre: nunca la dirección interna)."""
    target = (payload.get("audit_row") or {}).get("target") or ""
    rel = split_target(target)[1]
    return payload.get("title") or (rel.rstrip("/").rpartition("/")[2] if rel else "") or target


def _outcome(states: list[str]) -> str:
    """Cómo acabó un aviso que salió por varios canales: lo peor que le pasó a alguno."""
    return next((s for s in ("failed", "pending", "sent") if s in states), "skipped")


def story(conn: Connection, since: str | None) -> list[dict]:
    """*Lo que ha pasado*, lo más reciente primero (como mucho :data:`STORY_SHOWN`): cada aviso una vez, con los canales
    por los que salió, y el mismo con el mismo resultado, seguido (menos de :data:`RUN_GAP_MINUTES`), en una línea."""
    items: list[dict] = []
    for sent in sent_of(conn, (), limit=STORY_SCAN, rows=repo.history(conn, STORY_SCAN, since=since)):
        rows = sent["channels"]
        kind, at = _outcome([r["state"] for r in rows]), sent["created_at"]
        ways = {r["channel"]: {"channel": r["channel"], "state": r["state"], "error": r["error"]} for r in rows}
        states = {c: w["state"] for c, w in ways.items()}
        last = items[-1] if items else None
        if (last and last["event"] == sent["event"] and last["states"] == states
                and (parse_iso(last["first_at"]) - parse_iso(at)).total_seconds() <= RUN_GAP_MINUTES * 60):
            last.update(first_at=at, count=last["count"] + 1)
            continue
        if len(items) >= STORY_SHOWN:
            break
        items.append({"kind": kind, "event": sent["event"], "first_at": at, "last_at": at, "count": 1,
                      "ways": list(ways.values()), "states": states, "what": _what(sent["payload"]),
                      "username": rows[0]["username"] if rows[0]["audience"] == "user" else None,
                      "user_uid": rows[0]["user_uid"]})
    return items
