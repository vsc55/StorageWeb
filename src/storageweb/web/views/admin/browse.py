"""El selector de rutas de los campos de la administración (*Examinar* y autocompletado, ``admin/path-picker.js``):
el contenido de una carpeta en JSON. A qué mira lo dice el campo (``scope``); lo resuelve ``core/pathpicker``."""
from __future__ import annotations


from flask import abort, jsonify, request

from ....core import pathpicker, storage
from ...context import runtime, settings
from ...guards import admin_required, csrf_ok, user_or_404
from . import bp


@bp.route("/browse")
@admin_required
def browse():
    """``scope=root`` (``user`` = uid, ``root_key`` = la clave de su carpeta: ``home`` o el uid de una compartida, como la
    guardan los favoritos o Integridad; carpetas y archivos), ``scope=location`` (``location_uid``;
    sin ella, el disco del servidor: ``scope=disk``, con ``start`` como punto de partida) y ``path``."""
    # Una petición GET, pero que recorre carpetas y se conecta a ubicaciones: solo desde el JavaScript de la propia
    # página (lleva el token CSRF en la cabecera). Si no, otra web podría hacer que el navegador de un administrador
    # navegara aquí (la cookie va con SameSite=Lax) y provocar ese trabajo, aunque no pudiera leer la respuesta
    if not csrf_ok(request.headers.get("X-CSRF-Token")):
        abort(403)
    cfg = settings()
    scope = request.args.get("scope", "")
    path = request.args.get("path", "")[:4096]
    if scope == "root":
        user = user_or_404(request.args.get("user_uid", ""))
        root_key = request.args.get("root_key", "")
        root = next((r for r in storage.available_roots(user, cfg) if r["key"] == root_key), None)   # sin crearla
        if root is None:
            abort(404)
        return jsonify(pathpicker.browse_root(cfg, root, path, with_files=request.args.get("files") == "1"))
    if scope == "location" and request.args.get("location_uid"):
        return jsonify(pathpicker.browse_location(cfg, request.args["location_uid"], path))
    if scope == "allowed":
        # Para añadir una carpeta permitida (Sistema → Carpetas del servidor): todo el disco, no solo dentro de las que
        # ya lo están; únicamente mientras la lista se pueda cambiar desde la web (si la fija config.json o el entorno,
        # ampliarla es cosa de quien administra el servidor)
        if runtime().lock_of("storage.allowed_folders"):
            abort(403)
        return jsonify(pathpicker.browse_disk(path, request.args.get("start", "")[:4096]))
    if scope in ("location", "disk"):
        return jsonify(pathpicker.browse_disk(path, request.args.get("start", "")[:4096],
                                              allowed=cfg["storage"]["allowed_folders"]))
    abort(400)
