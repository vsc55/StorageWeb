"""Lo que enseña *Acceso → Enlaces para compartir* además de la tabla y los ajustes: la banda y la pestaña *Ahora*
(solo datos del periodo, de ``share_link_events`` por ``core/links``): los activos, las descargas y las subidas a los
buzones, las contraseñas fallidas, lo de cada columna del gráfico, los que más se usan y lo que ha pasado."""
from __future__ import annotations

from datetime import timedelta
from sqlite3 import Connection

from ..clock import iso, parse_iso, utcnow, zone_of
from ..i18n import _l
from . import links, periods

PERIODS = ("24h", "7d", "30d")
LIMIT = 20000                # sucesos que se leen como mucho (una tienda pequeña no llega; una grande, sus últimos)
TOP = 5
STORY = 14
FAILED_ALERT = 3             # contraseñas fallidas seguidas en un enlace en 24 h: la banda en naranja
SOON_DAYS = 7                # «caducan pronto»
# Cada suceso en su serie del gráfico (y su nombre en la leyenda)
SERIES = {"download": "download", "zip": "download", "opened": "opened", "unlocked": "opened", "upload": "upload",
          "password_failed": "failed", "refused": "failed"}
SERIES_LABELS = {"download": _l("Downloads"), "opened": _l("Opened"), "upload": _l("Uploads to drop boxes"),
                 "failed": _l("Refused or wrong password")}
# La cronología: lo que cuenta y su icono (admin/settings/_timeline.html)
STORY_EVENTS = ("created", "revoked", "download", "zip", "upload", "password_failed", "changed")
ICONS = {"created": "plus", "revoked": "x", "download": "download", "zip": "download", "upload": "upload",
         "password_failed": "lock", "changed": "settings"}


def active(rows) -> list:
    """Los enlaces que funcionan ahora (sin quitar, sin caducar, con descargas)."""
    return [r for r in rows if links.state(r) == "ok"]


def band(conn: Connection, cfg: dict) -> dict:
    """La banda: cuántos activos, los que caducan en :data:`SOON_DAYS` días, los buzones, las descargas de 14 días y
    las contraseñas fallidas de hoy; naranja si algún enlace lleva :data:`FAILED_ALERT` o más en 24 horas; gris con
    los enlaces apagados."""
    rows = links.all_links(conn)
    on = active(rows)
    soon = iso(utcnow() + timedelta(days=SOON_DAYS))
    events = links.all_events_since(conn, iso(utcnow() - timedelta(days=14)), LIMIT)
    day = iso(utcnow() - timedelta(hours=24))
    failed: dict[str, int] = {}
    for e in events:
        if e["event"] == "password_failed" and e["at"] >= day:
            failed[e["link_uid"]] = failed.get(e["link_uid"], 0) + 1
    tone = "off" if not links.enabled(cfg) else ("warn" if any(n >= FAILED_ALERT for n in failed.values()) else "ok")
    return {"tone": tone, "enabled": links.enabled(cfg), "active": len(on),
            "soon": sum(1 for r in on if r["expires_at"] and r["expires_at"] <= soon),
            "boxes": sum(1 for r in on if r["mode"] == "upload"),
            "downloads": sum(1 for e in events if e["event"] in ("download", "zip")),
            "failed_today": sum(failed.values())}


def now(conn: Connection, cfg: dict, period: str) -> dict:
    """*Ahora* del periodo (24 horas, 7 o 30 días): las cuatro cifras, las columnas por serie, los que más se usan y
    la cronología."""
    zone = zone_of(cfg)
    period = period if period in PERIODS else "7d"
    frame = periods.frame(period, zone)
    rows = links.all_links(conn)
    on = active(rows)
    events = links.all_events_since(conn, frame.since, LIMIT)
    counts = [dict.fromkeys(SERIES_LABELS, 0) for _ in frame.starts]
    totals = dict.fromkeys(SERIES_LABELS, 0)
    used: dict[str, dict] = {}
    targets_down: set[str] = set()
    for e in events:
        series = SERIES.get(e["event"])
        if series is None:
            continue
        totals[series] += 1
        at = frame.place(e["at"])
        if at is not None:
            counts[at][series] += 1
        if series in ("download", "upload"):
            item = used.setdefault(e["link_uid"], {"uid": e["link_uid"], "target": e["target"] or "", "owner": e["owner"],
                                                   "owner_id": e["owner_id"], "downloads": 0, "uploads": 0, "last": e["at"]})
            item["downloads" if series == "download" else "uploads"] += 1
            if series == "download":
                targets_down.add(e["link_uid"])
    today = utcnow().astimezone(zone).date()
    failed_today = sum(1 for e in events if e["event"] == "password_failed"
                       and parse_iso(e["at"]).astimezone(zone).date() == today)
    story = [{"kind": e["event"], "first": e["at"], "last": e["at"], "owner": e["owner"], "owner_id": e["owner_id"],
              "target": e["target"] or "", "path": e["path"] or "", "ip": e["ip"] or "", "uid": e["link_uid"]}
             for e in events if e["event"] in STORY_EVENTS][:STORY]
    return {"period": period, "step": frame.step, "columns": frame.columns(counts), "totals": totals,
            "active": len(on), "boxes": sum(1 for r in on if r["mode"] == "upload"),
            "protected": sum(1 for r in on if r["password_hash"]),
            "downloads": totals["download"], "download_links": len(targets_down), "uploads": totals["upload"],
            "failed": sum(1 for e in events if e["event"] == "password_failed"), "failed_today": failed_today,
            "top": sorted(used.values(), key=lambda u: -(u["downloads"] + u["uploads"]))[:TOP],
            "story": periods.by_day(story, zone)}
