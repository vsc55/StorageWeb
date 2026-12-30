"""Lo que enseña *Acceso → Enlaces para compartir* además de la tabla y los ajustes: la banda y la pestaña *Ahora*
(solo datos del periodo, de ``share_link_events`` por ``core/links``): los activos, las descargas y las subidas a los
buzones, las contraseñas fallidas, lo de cada columna del gráfico, los que más se usan y lo que ha pasado."""
from __future__ import annotations

from datetime import timedelta, timezone

from ...db.types import Connection
from ...clock import iso, parse_iso, utcnow, zone_of
from ...i18n import _l
from ...text import fold
from .. import links, periods, storage
from ..audit.details import parent_target, split_target

EVENTS_SCAN = 20000          # sucesos que se leen como mucho (una tienda pequeña no llega; una grande, sus últimos)
TOP_SHOWN = 5
STORY_SHOWN = 20
RUN_GAP_MINUTES = 30         # lo mismo con el mismo enlace, seguido: una línea («descargado 5 veces»)
FAILED_ALERT = 3             # contraseñas fallidas seguidas en un enlace en 24 h: la banda en naranja
LINK_WARN_DAYS = 7                # «caducan pronto»
# Cada suceso en su serie del gráfico (y su nombre en la leyenda)
SERIES = {"download": "download", "zip": "download", "opened": "opened", "unlocked": "opened", "upload": "upload",
          "password_failed": "refused", "refused": "refused"}
SERIES_LABELS = {"download": _l("Downloads"), "opened": _l("Opened"), "upload": _l("Uploads to drop boxes"),
                 "refused": _l("Refused or wrong password")}
# La cronología: lo que cuenta y su icono (admin/settings/_timeline.html)
STORY_EVENTS = ("created", "revoked", "download", "zip", "upload", "password_failed", "updated")
ICONS = {"created": "plus", "revoked": "x", "download": "download", "zip": "download", "upload": "upload",
         "password_failed": "lock", "updated": "settings"}


def active(rows) -> list:
    """Los enlaces que funcionan ahora (sin revocar, sin caducar, con descargas)."""
    return [r for r in rows if links.state(r) == "ok"]


def figures(rows) -> dict:
    """De todos los enlaces (``rows``): cuántos funcionan ahora (``active_count``), de esos cuántos caducan en
    :data:`LINK_WARN_DAYS` días (``soon_count``), cuántos no piden contraseña (``open_count``) y cuántos son buzones
    (``box_count``). La banda y el Resumen."""
    on = active(rows)
    soon = iso(utcnow() + timedelta(days=LINK_WARN_DAYS))
    return {"active_count": len(on), "soon_count": sum(1 for r in on if r["expires_at"] and r["expires_at"] <= soon),
            "open_count": sum(1 for r in on if not r["password_hash"]), "box_count": sum(1 for r in on if r["mode"] == "upload")}


BAND_DAYS = 7                   # las descargas que cuenta la banda


def band(cfg: dict, rows, events) -> dict:
    """La banda: cuántos activos, los que caducan en :data:`LINK_WARN_DAYS` días, los buzones, las descargas de 7 días y
    las contraseñas fallidas de hoy; naranja si algún enlace lleva :data:`FAILED_ALERT` o más en 24 horas; gris con
    los enlaces apagados. ``rows``: todos los enlaces; ``events``: los sucesos de, al menos, los últimos 7 días."""
    counts = figures(rows)
    since = iso(utcnow() - timedelta(days=BAND_DAYS))
    failed = _failed_24h(events)
    tone = "off" if not links.enabled(cfg) else ("warn" if any(n >= FAILED_ALERT for n in failed.values()) else "ok")
    return {"tone": tone, "enabled": links.enabled(cfg), "active_count": counts["active_count"],
            "soon": counts["soon_count"],
            "boxes": counts["box_count"],
            "downloads": sum(1 for e in events if e["event"] in ("download", "zip") and e["at"] >= since),
            "failed_24h": sum(failed.values())}


def _failed_24h(events) -> dict[str, int]:
    """Las contraseñas mal de las últimas 24 horas de cada enlace que las tiene (la banda y *Ahora* cuentan lo mismo)."""
    day = iso(utcnow() - timedelta(hours=24))
    failed: dict[str, int] = {}
    for e in events:
        if e["event"] == "password_failed" and e["at"] >= day:
            failed[e["link_uid"]] = failed.get(e["link_uid"], 0) + 1
    return failed


def context(conn: Connection, cfg: dict, period: str, rows) -> tuple[dict, dict]:
    """La banda y *Ahora* (``period``) de una vez: ``rows`` son los enlaces que la página ya leyó para su tabla, y los
    sucesos se leen una sola vez, desde lo más antiguo que pidan las dos (7 días la banda, el periodo *Ahora*)."""
    zone = zone_of(cfg)
    frame = periods.frame(period, zone)
    # En UTC, como se guardan los sucesos: comparar textos ISO con otro desfase correría el corte unas horas
    start = iso(parse_iso(frame.since).astimezone(timezone.utc)) if frame.since else None
    band_since = iso(utcnow() - timedelta(days=BAND_DAYS))
    since = min(band_since, start) if start else None
    events = links.all_events_since(conn, since, EVENTS_SCAN)
    if not start:                                    # con todo, las columnas empiezan en el suceso más antiguo
        frame = periods.frame(period, zone, oldest=events[-1]["at"] if events else None)
    return band(cfg, rows, events), overview(cfg, frame, rows, [e for e in events if not start or e["at"] >= start])


def overview(cfg: dict, frame: periods.Frame, rows, events) -> dict:
    """*Ahora* del periodo de ``frame`` (:data:`periods.PERIODS`), de ``rows`` (todos los enlaces) y ``events`` (los
    sucesos del periodo): las cuatro cifras, las columnas por serie, los que más se usan y la cronología."""
    zone = zone_of(cfg)
    period = frame.period
    on = active(rows)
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
            # Por archivo (``target``), no por enlace: tres enlaces al mismo archivo son una fila
            target_key = e["target_key"] or ""
            item = used.setdefault(target_key, {"target_key": target_key, "owner": e["owner"], "owner_id": e["owner_id"],
                                                "link_uid": e["link_uid"], "downloads": 0, "uploads": 0, "last_at": e["at"]})
            item["downloads" if series == "download" else "uploads"] += 1
            if series == "download":
                targets_down.add(e["link_uid"])
    items = story(cfg, events)
    return {"period": period, "step": frame.step, "columns": frame.columns(counts), "totals": totals,
            "active_count": len(on), "boxes": sum(1 for r in on if r["mode"] == "upload"),
            "protected": sum(1 for r in on if r["password_hash"]),
            "downloads": totals["download"], "download_links": len(targets_down), "uploads": totals["upload"],
            "password_failed": sum(1 for e in events if e["event"] == "password_failed"),
            "failed_24h": sum(_failed_24h(events).values()), "top": most_used(cfg, rows, used),
            "story": periods.by_day(items, zone)}


def story(cfg: dict, events) -> list[dict]:
    """*Lo que ha pasado*, lo más reciente primero (como mucho :data:`STORY_SHOWN`), como en las demás pestañas *Ahora*: lo
    mismo con el mismo enlace seguido (menos de :data:`RUN_GAP_MINUTES` entre uno y otro) en una línea, con ``count``
    veces y de ``first`` a ``last``; cada una con su archivo (``name``, y ``target`` entero, con la dirección de ahora) y de quién es el enlace."""
    items: list[dict] = []
    for e in events:                                     # lo más reciente primero
        kind = "download" if e["event"] == "zip" else e["event"]
        if kind not in STORY_EVENTS:
            continue
        last = items[-1] if items else None
        if (last and last["kind"] == kind and last["link_uid"] == e["link_uid"]
                and (parse_iso(last["first_at"]) - parse_iso(e["at"])).total_seconds() <= RUN_GAP_MINUTES * 60):
            last["first_at"] = e["at"]
            last["count"] += 1
            if e["ip"] and e["ip"] not in last["ips"]:
                last["ips"].append(e["ip"])
            continue
        if len(items) >= STORY_SHOWN:
            break
        target_key = e["target_key"] or ""
        rel = split_target(target_key)[1] or target_key
        items.append({"kind": kind, "first_at": e["at"], "last_at": e["at"], "count": 1, "link_uid": e["link_uid"],
                      "target": links.shown_target(cfg, target_key),
                      "name": rel.rpartition("/")[2] or rel or target_key, "owner": e["owner"], "owner_id": e["owner_id"],
                      "ips": [e["ip"]] if e["ip"] else []})
    return items


def most_used(cfg: dict, rows, used: dict) -> list[dict]:
    """*Los que más se usan*: un archivo por fila (lo de todos sus enlaces junto), de más a menos usado, hasta
    :data:`TOP_SHOWN`; cada uno con su nombre y su carpeta, si es una carpeta o un buzón, cuántos enlaces tiene y el ancho de
    su barra frente al primero (``download_percent``, ``upload_percent``)."""
    links_of: dict[str, list] = {}
    for r in rows:
        links_of.setdefault(f"{r['root_key']}:/{r['rel']}", []).append(r)
    items = sorted(used.values(), key=lambda u: (-(u["downloads"] + u["uploads"]), u["target_key"]))[:TOP_SHOWN]
    top = max((u["downloads"] + u["uploads"] for u in items), default=0) or 1
    out = []
    for u in items:
        root_key, rel = split_target(u["target_key"])
        address = storage.address_of(cfg, root_key)
        mine = links_of.get(u["target_key"], [])
        name = rel.rpartition("/")[2]
        target = f"{address}:/{rel}"
        out.append({**u, "target": target, "name": name or rel or address, "parent_target": parent_target(target),
                    "total": u["downloads"] + u["uploads"], "links": len(mine) or 1,
                    "is_dir": any(r["is_dir"] for r in mine), "box": any(r["mode"] == "upload" for r in mine),
                    "download_percent": round(u["downloads"] * 100 / top), "upload_percent": round(u["uploads"] * 100 / top)})
    return out


# Por archivo: cuántos de sus enlaces se ven al desplegarlo (los más recientes; los demás, en la vista de enlaces)
CHILDREN = 5


def by_file(rows, activity: dict) -> list[dict]:
    """La pestaña *Enlaces* agrupada por archivo (?view=files): una fila por archivo o carpeta con lo de sus enlaces
    junto — cuántos (y cuántos funcionan), quién los compartió, descargas, archivos recibidos, visitas, el último
    creado y la última visita — y sus enlaces para el desplegable de la fila (``shown``, los :data:`CHILDREN` más
    recientes; ``more``, cuántos quedan), de más a menos enlaces. ``rows`` son las filas ya filtradas de la tabla y
    ``activity`` las visitas de cada una (``links.activity``)."""
    files: dict[str, dict] = {}
    for r in rows:
        key = f"{r['root_key']}:/{r['rel']}"
        group = (key, r.get("home_owner_uid"))        # «home:/» es de cada uno: un archivo por persona
        f = files.get(group)
        if f is None:
            f = files[group] = {"key": key, "home_owner_uid": r.get("home_owner_uid"), "name": r["name"], "parent_target": r["parent_target"], "root_key": r["root_key"], "rel": r["rel"],
                              "owner_uid": r.get("owner_uid"), "is_dir": False, "box": False,
                              "links": 0, "active_count": 0, "people": [], "downloads": 0, "uploads": 0, "visits": 0,
                              "created_at": "", "last_used_at": "", "rows": []}
        f["rows"].append(r)
        f["links"] += 1
        f["active_count"] += r["state"] == "ok"
        f["is_dir"] = f["is_dir"] or bool(r["is_dir"])
        f["box"] = f["box"] or r["mode"] == "upload"
        if (r["owner"], r["owner_id"]) not in f["people"]:
            f["people"].append((r["owner"], r["owner_id"]))
        f["downloads"] += r["downloads"] or 0
        f["uploads"] += r["uploads"] or 0
        f["visits"] += activity.get(r["uid"], {}).get("visits", 0)
        f["created_at"] = max(f["created_at"], r["created_at"] or "")
        f["last_used_at"] = max(f["last_used_at"], r["last_used_at"] or "")
    for f in files.values():
        f["rows"].sort(key=lambda r: r["created_at"] or "", reverse=True)
        f["shown_rows"], f["more_count"] = f["rows"][:CHILDREN], max(len(f["rows"]) - CHILDREN, 0)
    return sorted(files.values(), key=lambda f: (-f["links"], f["name"].casefold(), f["key"]))


# La tabla de la pestaña *Enlaces* va por páginas: se ordena aquí, entera (?sort=&order=, tables.js
# th[data-sort-server]), no la página en el navegador. Lo que vale cada fila por cada columna; ``None`` o ``""`` (sin
# caducidad, sin visitas aún…), siempre al final, en los dos sentidos
STATE_RANK = {"ok": 0, "used_up": 1, "expired": 2, "revoked": 3, "deleted": 4}
LINK_SORTS = {
    "person": lambda r, ctx: fold(ctx["name_of"](r)),
    "file": lambda r, ctx: fold(r["name"]),
    "folder": lambda r, ctx: fold(r["parent_target"]),
    "kind": lambda r, ctx: (r["mode"], r["has_password"]),
    "state": lambda r, ctx: STATE_RANK.get(r["state"], 9),
    "expires_at": lambda r, ctx: r["expires_at"],
    "downloads": lambda r, ctx: r["downloads"] or 0,
    "created_at": lambda r, ctx: r["created_at"],
    "last_used_at": lambda r, ctx: r["last_used_at"],
    "visits": lambda r, ctx: ctx["activity"].get(r["uid"], {}).get("visits", 0),
}
FILE_SORTS = {
    "file": lambda f, ctx: fold(f["name"]),
    "folder": lambda f, ctx: fold(f["parent_target"]),
    "links": lambda f, ctx: f["links"],
    "person": lambda f, ctx: fold(ctx["name_of"]({"owner": f["people"][0][0], "owner_id": f["people"][0][1]})),
    "downloads": lambda f, ctx: f["downloads"],
    "received": lambda f, ctx: f["uploads"] if f["box"] else None,
    "visits": lambda f, ctx: f["visits"],
    "created_at": lambda f, ctx: f["created_at"],
    "last_used_at": lambda f, ctx: f["last_used_at"],
}


def sort_rows(items: list, sorts: dict, key: str, descending: bool, **ctx) -> list:
    """``items`` (enlaces o archivos) por la columna ``key`` de ``sorts`` (:data:`LINK_SORTS`, :data:`FILE_SORTS`);
    sin una que conozca, como venían. ``ctx``: ``name_of(fila)`` (el nombre que se ve de quien lo compartió) y
    ``activity`` (las visitas de cada enlace). Lo que no tiene valor, al final."""
    value = sorts.get(key)
    if value is None:
        return list(items)
    having, missing = [], []
    for item in items:
        v = value(item, ctx)
        (missing if v is None or v == "" else having).append((v, item))
    having.sort(key=lambda pair: pair[0], reverse=descending)
    return [item for _v, item in having] + [item for _v, item in missing]
