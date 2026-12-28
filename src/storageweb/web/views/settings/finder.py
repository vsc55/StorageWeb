"""Sistema → Buscador: lo que la página enseña además de sus campos —la banda; *Ahora* (el estado del índice con su %,
sus cifras y cada carpeta con lo mirado, el texto leído y lo que tiene huella; lo que hizo la tarea en sus últimas
vueltas, lo más repetido y la cronología: ``core/finder/page``); en *Motor*, qué se busca en cada sitio; y las huellas
(con huella, duplicados, movidos sin releer y lo que da cada carpeta)— y vaciar el índice. Los campos los lee
``system_forms._finder``."""
from __future__ import annotations

from flask import url_for

from ....core import backends, finder, jobs, maintenance, periods, storage
from ....core.finder import duplicates, index
from ....core.finder import page as finder_page
from ....i18n import _, duration_since, format_number, format_size
from ...context import get_db
from ...forms import remembered
from ...guards import admin_required
from . import bp
from .common import action_done

# Lo que da el disco del servidor al listar (las ubicaciones lo dicen en su esquema: LocationSchema)
DISK_CAPS = {"change_token": "date", "stable_id": "yes", "own_hash": "no"}


def _caps(cfg: dict, root: dict) -> dict:
    """Lo que da al listar el almacenamiento de una carpeta: marca de cambio, id y huella propia."""
    if not root.get("location_uid"):
        return {**DISK_CAPS, "kind": _("disk")}
    loc = backends.find_location(cfg, root["location_uid"]) or {}
    try:
        schema = backends.type_of(loc).schema
    except backends.BackendError:
        return {**DISK_CAPS, "change_token": "date", "stable_id": "no", "kind": ""}
    return {"change_token": schema.change_token, "stable_id": schema.stable_id, "own_hash": schema.own_hash,
            "kind": schema.short_label}


def _place_label(root: dict) -> str:
    if root["address"] == storage.HOME:
        return _("Personal folder of %(name)s", name=root["label"])
    return root.get("label") or root["address"]


def _percent(done: int, total: int) -> int:
    return 100 if total and done >= total else (int(done * 100 / total) if total else 0)


def _mode(cfg: dict, root: dict) -> str:
    if not root.get("location_uid"):
        return "content" if index.text_allowed(cfg, root) else "names"
    loc = backends.find_location(cfg, root["location_uid"]) or {}
    return loc.get("search_mode") or "names"


def context(cfg: dict) -> dict:
    """Lo que enseña *Sistema → Buscador* además de sus campos: el estado del índice, carpeta por carpeta, y lo que
    ha hecho su tarea."""
    conn = get_db()
    # El periodo de Ahora (24 h, 7 días, 30 días o todo: core/periods), recordado como el de los otros Ahora
    period = remembered("period", "search_period", list(periods.PERIODS), periods.DEFAULT_PERIOD)
    roots = index.index_roots(conn, cfg)
    per_place = index.place_stats(conn)
    hashed = duplicates.place_coverage(conn, cfg, list(roots))
    places = []
    folders = listed = texts = text_total = 0
    for place, root in roots.items():
        got = per_place.get(place, {"folders": 0, "folders_pending": 0, "files": 0, "texts": 0, "texts_pending": 0})
        done = got["folders"] - got["folders_pending"]
        listed_all = got["folders"] > 0 and got["folders_pending"] == 0     # lo que dice index.ready, sin otra consulta
        keeps = index.text_indexed(cfg, root)
        to_read = got["texts"] + got["texts_pending"]
        folders, listed = folders + got["folders"], listed + done
        if keeps:
            texts, text_total = texts + got["texts"], text_total + to_read
        # El texto: sin nada que leer, todo leído (si ya se miraron sus carpetas)
        text_percent = (_percent(got["texts"], to_read) if to_read else (100 if listed_all else 0)) if keeps else None
        loc_uid = root.get("location_uid") or ""
        places.append({"label": _place_label(root), "remote": bool(loc_uid), "files_text": format_number(got["files"]), "file_count": got["files"],
                       "percent": _percent(done, got["folders"]), "started": bool(got["folders"]),
                       "ready": listed_all, "keeps_text": keeps, "text_percent": text_percent,
                       # Lista del todo: sus carpetas miradas y, si guarda el texto, todo él leído
                       "complete": listed_all and (not keeps or got["texts_pending"] == 0),
                       "mode": _mode(cfg, root), "kind": _caps(cfg, root)["kind"],
                       # Lo que tiene huella (de lo que comparte tamaño con otro): None = nada que mirar
                       "hashes": index.hash_allowed(cfg, root), "hash_percent": hashed.get(place),
                       "edit": url_for("locations.edit", uid=loc_uid) if loc_uid else None})
    places.sort(key=lambda p: (p["remote"], p["label"].lower()))
    stats = index.stats(conn)
    caps = []
    for place, root in sorted(roots.items(), key=lambda kv: (bool(kv[1].get("location_uid")), _place_label(kv[1]).lower())):
        loc_uid = root.get("location_uid") or ""
        caps.append({"label": _place_label(root), "remote": bool(loc_uid), **_caps(cfg, root),
                     "hashes": index.hash_allowed(cfg, root), "percent": hashed.get(place),
                     "mode": _mode(cfg, root),
                     "edit": url_for("locations.edit", uid=loc_uid) if loc_uid else None})
    found = duplicates.groups(conn, cfg, list(roots.values())) if index.enabled(cfg) else []
    dup = duplicates.summary(found)
    coverage = duplicates.coverage(conn, cfg, list(roots.values()))
    moved = duplicates.moved_lately(conn)
    task = maintenance.find_task("finder_index")
    task_minutes = task.interval(cfg) if task else 0
    disk = [root for root in roots.values() if not root.get("location_uid")]
    disk_mode = _mode(cfg, disk[0]) if disk else ("content" if cfg["finder"].get("content") else "names")
    off = [{"label": loc.get("label") or loc["uid"], "edit": url_for("locations.edit", uid=loc["uid"])}
           for loc in cfg["storage"].get("locations") or [] if (loc.get("search_mode") or "names") == "off"]
    return {
        "index": {"stats": stats, "stats_text": {k: format_number(v) for k, v in stats.items() if isinstance(v, int)},
                  # Lo indexado: carpetas miradas y textos leídos (de lo que guarda el texto), juntos
                  "percent": _percent(listed + texts, folders + text_total),
                  "places": places, "ready_count": sum(1 for p in places if p["complete"]), "off_locations": off,
                  "listed_text": duration_since(stats["listed_at"]) if stats["listed_at"] else "",
                  "pdf": finder.content.pdf_available(), "task_minutes": task_minutes,
                  # La tarea en marcha ahora (programada o «Actualizar ahora»): el botón espera y la página se pone
                  # al día cada poco (admin/search.js)
                  "running": maintenance.is_running("finder_index") and not index.clearing(),
                  "clearing": index.clearing()},
        # La banda: naranja si el motor es el índice y la tarea que lo rellena está apagada
        "finder_band": {"tone": "warn" if index.enabled(cfg) and not task_minutes else "ok"},
        "search_mode_labels": {k: str(v) for k, v in finder_page.MODES.items()},
        "mode_costs": finder_page.MODE_COST, "engines": finder_page.ENGINES,
        # Ahora: lo que hizo la tarea en sus últimas vueltas, lo más repetido y la cronología; Motor: qué se busca
        "task_chart": finder_page.task_columns(conn, cfg, period), "figure_labels": finder_page.FIGURE_LABELS,
        "figure_series": finder_page.FIGURE_SERIES, "story_labels": finder_page.STORY_LABELS, "top_dups": finder_page.top_duplicates(found),
        "finder_story": finder_page.story(conn, cfg, task_minutes, period),
        "period_labels": periods.PERIOD_LABELS, "history_keep": maintenance.max_history_runs(cfg),
        "where_searched": finder_page.where_searched(cfg, len(disk), disk_mode),
        "fingerprints": {"caps": caps, "coverage": coverage, "min_mb": int(cfg["finder"].get("hash_min_mb") or 0), "hashed": format_number(coverage["hashed"]),
               "candidates": format_number(coverage["candidates"]), "group_count_text": format_number(dup["group_count"]),
               "extra": format_size(dup["extra"]), "moved_count_text": format_number(moved),
               "group_count": dup["group_count"], "moved_count": moved},
    }


@bp.route("/finder/clear-index", methods=["POST"])
@admin_required
def finder_index_clear():
    """Vaciar el índice sin JavaScript (con él, jobs.js usa ``POST /jobs``): el mismo trabajo en segundo plano. No
    mientras la tarea lo está rellenando."""
    from ..jobs import start_index_clear  # noqa: PLC0415 (las vistas de trabajos importan las de ajustes)
    try:
        start_index_clear()
    except jobs.JobError as exc:
        return action_done("finder", "", exc.message, ok=False)
    return action_done("finder", "", _("The search index is being emptied in the background."))
