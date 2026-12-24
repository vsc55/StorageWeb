"""Lo que enseña *Sistema → Buscador* además de sus campos y del estado del índice (que calcula su vista): lo que hizo la
tarea del índice en sus últimas vueltas (*Ahora → Lo que hizo la tarea*), la cronología (*Lo que ha pasado*: las
vueltas seguidas juntas, el índice vaciado, los duplicados resueltos, los cambios de estos ajustes), lo más repetido y
qué se busca en cada sitio (*Motor*). Sale del historial de la tarea (``maintenance_runs``: sus últimas ``maintenance.max_history_runs``
vueltas, unos días con la de serie) y de la auditoría; nunca recorre carpetas ni se conecta a una ubicación."""
from __future__ import annotations

from sqlite3 import Connection

from ...clock import parse_iso, zone_of
from ...i18n import _l
from .. import audit, backends, maintenance, periods

TASK = "search_index"
STORY_ITEMS = 12                # y como mucho estas líneas
# Lo que cuenta cada vuelta (``run.figure`` de core/finder/index), en este orden y con el color de su serie
FIGURES = ("changed", "texts", "hashed", "removed")
FIGURE_LABELS = {"changed": _l("Added or changed"), "texts": _l("Text read"), "hashed": _l("Fingerprinted"),
                 "removed": _l("No longer there")}
FIGURE_SERIES = {"changed": "m1", "texts": "m2", "hashed": "m3", "removed": "m4"}
# La cronología dice también los movidos reconocidos sin releer
STORY_LABELS = {**FIGURE_LABELS, "moved": _l("Moved, not read again")}
STORY_ACTIONS = ("search_index_cleared", "duplicates_resolved", "settings_updated")
# Qué se busca en un sitio (``locations[].search``; el disco del servidor, según «Guardar el texto»)
MODES = {"off": _l("Nothing"), "names": _l("Names only"), "content": _l("Also what is inside"),
         "hash": _l("Inside and fingerprint")}
# *Motor*: las dos formas de buscar, con lo bueno (``good``) y lo malo (``bad``) de cada una
ENGINES = (
    {"value": "live", "label": _l("At the moment"), "hint": _l("Every search walks the folders. Nothing to prepare or keep."),
     "good": (_l("Always up to date, with no task or database that grows"),),
     "bad": (_l("Slow in large or remote folders: it stops at the limits"), _l("No fingerprints or duplicates"))},
    {"value": "index", "label": _l("With an index"),
     "hint": _l("A task notes what there is in the database; searching is asking it."),
     "good": (_l("At once, also in large or remote folders"), _l("Fingerprints, duplicates, recognised moves and Integrity")),
     "bad": (_l("What changes outside StorageWeb is seen in the next round of the task"),)},
)
MODE_COST = {"off": _l("Nothing: its folders never appear in a search"),
             "names": _l("Listing its folders; what is inside would have to be downloaded"),
             "content": _l("Reading the files: in a remote location, downloading them"),
             "hash": _l("Reading the files and, of those that share their size, the whole file once")}


def _figures(run: dict) -> dict:
    return {f["key"]: f["value"] for f in (run.get("result") or {}).get("figures", [])}


def task_columns(conn: Connection, cfg: dict, period: str) -> dict:
    """*Lo que hizo la tarea* en el periodo (``core/periods``: por horas, días o semanas, como los otros *Ahora*): las
    columnas (``parts`` por :data:`FIGURES`), los totales (``totals``), los movidos reconocidos sin releer (``moved``),
    cuántas vueltas (``runs``) y si el historial no llega a todo el periodo (``partial``: guarda solo las últimas
    ``maintenance.max_history_runs`` vueltas —0 = todas—; ``kept_since``, desde cuándo)."""
    zone = zone_of(cfg)
    keep = maintenance.max_history_runs(cfg)
    kept = list(reversed(maintenance.history(conn, TASK, keep or -1)))     # la más antigua primero (-1: todas)
    frame = periods.frame(period, zone)
    runs = [r for r in kept if not frame.since or (r["started_at"] or "") >= frame.since]
    if frame.period == "all" and runs:
        frame = periods.frame(period, zone, oldest=runs[0]["started_at"])
    counts = [dict.fromkeys(FIGURES, 0) for _s in frame.starts]
    moved = 0
    for run in runs:
        got = _figures(run)
        moved += int(got.get("moved", 0) or 0)
        at = frame.place(run["started_at"]) if run["started_at"] else None
        if at is not None:
            for k in FIGURES:
                counts[at][k] += int(got.get(k, 0) or 0)
    full = bool(keep) and len(kept) >= keep
    return {"period": frame.period, "step": frame.step, "columns": frame.columns(counts), "run_count": len(runs),
            "totals": {k: sum(c[k] for c in counts) for k in FIGURES}, "moved": moved,
            "partial": bool(full and kept and (not frame.since or kept[0]["started_at"] > frame.since)),
            "kept_since": kept[0]["started_at"] if kept else None}


def timeline(conn: Connection, cfg: dict, interval_minutes: int = 0, period: str = "7d") -> list[dict]:
    """*Lo que ha pasado* en el periodo (``core/periods``), por día: las vueltas programadas seguidas (a menos de
    tres veces su intervalo) juntas en una línea (``runs``: ``count`` y la suma de lo que hicieron, ``figures``), las
    hechas a mano aparte (``hand``, quién), el índice vaciado (``cleared``), los duplicados resueltos (``resolved``)
    y los cambios de los ajustes del Buscador (``settings``)."""
    since = periods.frame(period, zone_of(cfg)).since or ""
    gap = max(1, interval_minutes) * 3 * 60
    items: list[dict] = []
    for run in maintenance.history(conn, TASK, maintenance.max_history_runs(cfg) or -1):     # lo más reciente primero
        when = run["finished_at"] or run["started_at"]
        if not when or when < since:
            continue
        got = _figures(run)
        last = items[-1] if items else None
        if (not run["by_hand"] and last and last["kind"] == "runs"
                and (parse_iso(last["first_at"]) - parse_iso(when)).total_seconds() <= gap):
            last["first_at"] = when
            last["count"] += 1
            for k in (*FIGURES, "moved"):
                last["figures"][k] += int(got.get(k, 0) or 0)
            continue
        items.append({"kind": "hand" if run["by_hand"] else "runs", "first_at": when, "last_at": when, "count": 1,
                      "created_by": run["created_by"], "created_by_id": run["created_by_id"], "figures": {k: int(got.get(k, 0) or 0) for k in (*FIGURES, "moved")}})
    for row in audit.recent(conn, limit=200, actions=STORY_ACTIONS, since=since or None):
        if row["action"] == "settings_updated" and row["detail"] != "search":
            continue
        kind = {"search_index_cleared": "cleared", "duplicates_resolved": "resolved"}.get(row["action"], "settings")
        items.append({"kind": kind, "first_at": row["at"], "last_at": row["at"], "username": row["username"] or "",
                      "user_uid": row["user_uid"], "detail": _detail(row["detail"])})
    items.sort(key=lambda it: it["last_at"], reverse=True)
    for it in items:                    # lo que hicieron las vueltas, solo lo que no es cero (``STORY_LABELS``)
        if "figures" in it:
            it["done"] = [(k, n) for k, n in it["figures"].items() if n]
    return periods.by_day(items[:STORY_ITEMS], zone_of(cfg))


def _detail(text: str | None) -> dict:
    """``groups=3 removed=5 trash=5`` → ``{"groups": 3, …}``; un número suelto (las filas que quitó vaciar), ``count``."""
    out: dict = {}
    for part in (text or "").split():
        key, sep, value = part.partition("=")
        if sep and value.isdigit():
            out[key] = int(value)
        elif not sep and part.isdigit():
            out["count"] = int(part)
    return out


def top_duplicates(found: list, limit: int = 3) -> list[dict]:
    """*Lo más repetido*: los ``limit`` grupos que más ocupan de más (``name``, ``copies``, ``extra`` en bytes)."""
    best = sorted(found, key=lambda g: g.extra, reverse=True)[:limit]
    return [{"name": g.name, "copy_count": len(g.copies), "extra": g.extra} for g in best]


def where_searched(cfg: dict, disk_folders: int, disk_mode: str) -> list[dict]:
    """*Motor → Qué se busca en cada sitio*: el disco del servidor (todas sus carpetas en una fila: ``folders``) y cada
    ubicación, con lo que se busca (``mode``, de :data:`MODES`; el del disco, ``disk_mode``), lo que cuesta y dónde se
    cambia (``edit``: el uid de la ubicación)."""
    rows = [{"label": None, "kind": "disk", "folders": disk_folders, "mode": disk_mode, "edit": None}]
    for loc in cfg["storage"].get("locations") or []:
        try:
            kind = backends.type_of(loc).schema.short_label
        except backends.BackendError:
            kind = loc.get("type") or ""
        rows.append({"label": loc.get("label") or loc["uid"], "kind": kind, "folders": None,
                     "mode": loc.get("search") or "names", "edit": loc["uid"]})
    return rows
