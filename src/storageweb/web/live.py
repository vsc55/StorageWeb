"""Las páginas que se ponen al día solas (el explorador, *Recientes*, la papelera): lo que vigila cada una y la ruta
que les dice si cambió (``GET /changes``). El contador, en ``storageweb/changes.py``; la página, en
``static/js/live.js``."""
from __future__ import annotations

from flask import Blueprint, abort, g, jsonify, request, url_for

from .. import changes
from ..core import backends, processes, storage
from ..core.safe_paths import PathError, is_internal_name
from .context import settings
from .guards import login_required

bp = Blueprint("live", __name__)

MAX_WATCHED = 8          # identificadores que puede preguntar una página


def config(keys, scan: tuple[str, str] | None = None, at_least: int = 0) -> dict | None:
    """Lo que lleva una página para ponerse al día (``#live-config``): los identificadores de lo que mira, su versión
    al pintarse, cada cuánto preguntar y, si es una carpeta, cuál mirar por si se cambia fuera de StorageWeb.
    ``at_least``: los segundos que pasan como poco entre dos preguntas, si pintarla cuesta. ``None`` si
    ``storage.live_seconds`` es 0."""
    st = settings()["storage"]
    if not st["live_seconds"]:
        return None
    ids = [changes.watch_id(key) for key in keys]
    out = {"url": url_for("live.changes_view"), "ids": ids, "version": processes.version(ids),
           "interval_seconds": max(st["live_seconds"], at_least)}
    if scan is not None and st["live_scan_seconds"]:
        out["scan"] = {"address": scan[0], "path": scan[1]}
    return out


def folder(root: dict, rel: str) -> dict | None:
    """Una carpeta del explorador: sus archivos y lo de alrededor (enlaces de todos; lo suyo: favoritos y, en la
    carpeta personal, sus enlaces: changes.around) y cómo se ve (sus columnas, que puede cambiar la administración, y
    lo de serie)."""
    return config([changes.folder_key(root["backend"], rel), changes.around(root["key"], rel),
                   changes.around(root["key"], rel, g.user["id"]), changes.layout_of(g.user["id"]),
                   changes.BROWSE_DEFAULTS], scan=(root["address"], rel))


@bp.after_app_request
def tell_changes(response):
    """Lo que ha cambiado esta petición lo sabe quien pregunte a otro proceso (``core/processes.py``)."""
    processes.tell_changes_soon()
    return response


@bp.get("/changes")
@login_required
def changes_view():
    """La versión de lo que mira una página (``?id=`` las veces que haga falta). Con ``?address=&path=``, antes mira si
    esa carpeta se cambió fuera de StorageWeb (solo disco local, como mucho cada ``storage.live_scan_seconds``)."""
    ids = request.args.getlist("id")[:MAX_WATCHED]
    if not ids:
        abort(400)
    cfg = settings()
    address, path = request.args.get("address"), request.args.get("path")
    if address is not None and cfg["storage"]["live_scan_seconds"]:
        try:
            root = storage.root_at(g.user, cfg, address, connect=False)      # cada pestaña lo pide cada pocos segundos
            rel = backends.clean_rel(path or "")
        except (storage.RootNotFound, PathError):
            abort(404)
        if storage.is_hidden(cfg, rel):
            abort(404)
        changes.scan(root["backend"], rel, cfg["storage"]["live_scan_seconds"], ignore=is_internal_name)
    response = jsonify(version=processes.version(ids))
    response.headers["Cache-Control"] = "no-store"
    return response
