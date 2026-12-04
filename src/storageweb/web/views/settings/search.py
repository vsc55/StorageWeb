"""Sistema → Buscador: lo que la página enseña además de sus campos —el estado del índice con su % y sus cifras y, en
*Detalles*, cada carpeta con lo suyo y qué se busca en ella— y vaciar el índice. Los campos los lee
``forms._search``."""
from __future__ import annotations

from flask import url_for

from ....core import backends, finder, maintenance, storage
from ....core.finder import index
from ....i18n import _, _l, duration_since, format_number
from ...context import get_db
from ...guards import admin_required, audit_event
from . import bp
from .common import action_done

MODES = {"off": _l("Nothing"), "names": _l("Names only"), "content": _l("Also what is inside")}


def _place_label(root: dict) -> str:
    if root["name"] == storage.HOME:
        return _("Personal folder of %(name)s", name=root["label"])
    return root.get("label") or root["name"]


def _percent(done: int, total: int) -> int:
    return 100 if total and done >= total else (int(done * 100 / total) if total else 0)


def _mode(cfg: dict, root: dict) -> str:
    if not root.get("location"):
        return "content" if index.text_allowed(cfg, root) else "names"
    loc = backends.find_location(cfg, root["location"]) or {}
    return loc.get("search") or "names"


def context(cfg: dict) -> dict:
    conn = get_db()
    roots = index.index_roots(conn, cfg)
    per_place = index.place_stats(conn)
    places = []
    folders = listed = texts = text_total = 0
    for place, root in roots.items():
        got = per_place.get(place, {"folders": 0, "pending": 0, "files": 0, "text": 0, "text_pending": 0})
        done = got["folders"] - got["pending"]
        folders, listed = folders + got["folders"], listed + done
        keeps = index.text_indexed(cfg, root)
        if keeps:
            texts, text_total = texts + got["text"], text_total + got["text"] + got["text_pending"]
        loc_uid = root.get("location") or ""
        places.append({"label": _place_label(root), "remote": bool(loc_uid), "files": format_number(got["files"]),
                       "percent": _percent(done, got["folders"]), "started": bool(got["folders"]),
                       # Listado entero al menos una vez (lo que dice index.ready), del recuento de arriba: sin otra
                       # consulta por cada carpeta
                       "ready": got["folders"] > 0 and got["pending"] == 0, "keeps_text": keeps,
                       "text_percent": _percent(got["text"], got["text"] + got["text_pending"]) if keeps else None,
                       "mode": _mode(cfg, root),
                       "edit": url_for("locations.edit", uid=loc_uid) if loc_uid else None})
    places.sort(key=lambda p: (p["remote"], p["label"].lower()))
    stats = index.stats(conn)
    task = maintenance.find_task("search_index")
    off = [{"label": loc.get("label") or loc["uid"], "edit": url_for("locations.edit", uid=loc["uid"])}
           for loc in cfg["storage"].get("locations") or [] if (loc.get("search") or "names") == "off"]
    return {
        "index": {"stats": stats, "n": {k: format_number(v) for k, v in stats.items() if isinstance(v, int)},
                  "percent": _percent(listed, folders), "text_percent": _percent(texts, text_total),
                  "places": places, "ready": sum(1 for p in places if p["ready"]), "off": off,
                  "last": duration_since(stats["last"]) if stats["last"] else "",
                  "pdf": finder.content.pdf_available(), "task_minutes": task.interval(cfg) if task else 0,
                  # La tarea en marcha ahora (programada o «Actualizar ahora»): el botón espera y la página se pone
                  # al día cada poco (admin/search-settings.js)
                  "running": maintenance.is_running("search_index")},
        "location_modes": {k: str(v) for k, v in MODES.items()},
    }


@bp.route("/search/index-clear", methods=["POST"])
@admin_required
def search_index_clear():
    """Vaciar el índice: se rehace en las vueltas siguientes de la tarea (mientras, se busca en el momento)."""
    index.clear(get_db())
    audit_event("search_index_cleared", None)
    return action_done("search", "", _("The search index was emptied: it is filled again bit by bit."))
