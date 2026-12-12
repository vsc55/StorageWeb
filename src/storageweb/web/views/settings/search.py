"""Sistema → Buscador: lo que la página enseña además de sus campos —el estado del índice con su % y sus cifras y, en
*Detalles*, cada carpeta con lo suyo y qué se busca en ella; las huellas (diseño H5: con huella, duplicados, movidos
sin releer y lo que da cada carpeta)— y vaciar el índice. Los campos los lee ``system_forms._search``."""
from __future__ import annotations

from flask import url_for

from ....core import backends, finder, jobs, maintenance, storage
from ....core.finder import duplicates, index
from ....i18n import _, _l, duration_since, format_number, format_size
from ...context import get_db
from ...guards import admin_required
from . import bp
from .common import action_done

MODES = {"off": _l("Nothing"), "names": _l("Names only"), "content": _l("Also what is inside"),
         "hash": _l("Inside and fingerprint")}
# Lo que da el disco del servidor al listar (las ubicaciones lo dicen en su esquema: LocationSchema)
DISK_CAPS = {"change_token": "date", "stable_id": "yes", "own_hash": "no"}


def _caps(cfg: dict, root: dict) -> dict:
    """Lo que da al listar el almacenamiento de una carpeta: marca de cambio, id y huella propia."""
    if not root.get("location"):
        return {**DISK_CAPS, "kind": _("disk")}
    loc = backends.find_location(cfg, root["location"]) or {}
    try:
        schema = backends.type_of(loc).schema
    except backends.BackendError:
        return {**DISK_CAPS, "change_token": "date", "stable_id": "no", "kind": ""}
    return {"change_token": schema.change_token, "stable_id": schema.stable_id, "own_hash": schema.own_hash,
            "kind": schema.short_label}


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
        listed_all = got["folders"] > 0 and got["pending"] == 0     # lo que dice index.ready, sin otra consulta
        keeps = index.text_indexed(cfg, root)
        to_read = got["text"] + got["text_pending"]
        folders, listed = folders + got["folders"], listed + done
        if keeps:
            texts, text_total = texts + got["text"], text_total + to_read
        # El texto: sin nada que leer, todo leído (si ya se miraron sus carpetas)
        text_percent = (_percent(got["text"], to_read) if to_read else (100 if listed_all else 0)) if keeps else None
        loc_uid = root.get("location") or ""
        places.append({"label": _place_label(root), "remote": bool(loc_uid), "files": format_number(got["files"]),
                       "percent": _percent(done, got["folders"]), "started": bool(got["folders"]),
                       "ready": listed_all, "keeps_text": keeps, "text_percent": text_percent,
                       # Lista del todo: sus carpetas miradas y, si guarda el texto, todo él leído
                       "complete": listed_all and (not keeps or got["text_pending"] == 0),
                       "mode": _mode(cfg, root),
                       "edit": url_for("locations.edit", uid=loc_uid) if loc_uid else None})
    places.sort(key=lambda p: (p["remote"], p["label"].lower()))
    stats = index.stats(conn)
    hashed = duplicates.place_coverage(conn, cfg, list(roots))
    caps = []
    for place, root in sorted(roots.items(), key=lambda kv: (bool(kv[1].get("location")), _place_label(kv[1]).lower())):
        loc_uid = root.get("location") or ""
        caps.append({"label": _place_label(root), "remote": bool(loc_uid), **_caps(cfg, root),
                     "hashes": index.hash_allowed(cfg, root), "percent": hashed.get(place),
                     "mode": _mode(cfg, root),
                     "edit": url_for("locations.edit", uid=loc_uid) if loc_uid else None})
    found = duplicates.groups(conn, cfg, list(roots.values())) if index.enabled(cfg) else []
    dup = duplicates.summary(found)
    coverage = duplicates.coverage(conn, cfg, list(roots.values()))
    task = maintenance.find_task("search_index")
    off = [{"label": loc.get("label") or loc["uid"], "edit": url_for("locations.edit", uid=loc["uid"])}
           for loc in cfg["storage"].get("locations") or [] if (loc.get("search") or "names") == "off"]
    return {
        "index": {"stats": stats, "n": {k: format_number(v) for k, v in stats.items() if isinstance(v, int)},
                  # Lo indexado: carpetas miradas y textos leídos (de lo que guarda el texto), juntos
                  "percent": _percent(listed + texts, folders + text_total),
                  "places": places, "ready": sum(1 for p in places if p["complete"]), "off": off,
                  "last": duration_since(stats["last"]) if stats["last"] else "",
                  "pdf": finder.content.pdf_available(), "task_minutes": task.interval(cfg) if task else 0,
                  # La tarea en marcha ahora (programada o «Actualizar ahora»): el botón espera y la página se pone
                  # al día cada poco (admin/search-settings.js)
                  "running": maintenance.is_running("search_index") and not index.clearing(),
                  "clearing": index.clearing()},
        "location_modes": {k: str(v) for k, v in MODES.items()},
        "fp": {"caps": caps, "coverage": coverage, "min_mb": int(cfg["storage"].get("search_hash_min_mb") or 0), "hashed": format_number(coverage["hashed"]),
               "candidates": format_number(coverage["candidates"]), "groups": format_number(dup["groups"]),
               "extra": format_size(dup["extra"]), "moved": format_number(duplicates.moved_lately(conn))},
    }


@bp.route("/search/index-clear", methods=["POST"])
@admin_required
def search_index_clear():
    """Vaciar el índice sin JavaScript (con él, jobs.js usa ``POST /jobs``): el mismo trabajo en segundo plano. No
    mientras la tarea lo está rellenando."""
    from ..jobs import start_index_clear  # noqa: PLC0415 (las vistas de trabajos importan las de ajustes)
    try:
        start_index_clear()
    except jobs.JobError as exc:
        return action_done("search", "", exc.message, ok=False)
    return action_done("search", "", _("The search index is being emptied in the background."))
