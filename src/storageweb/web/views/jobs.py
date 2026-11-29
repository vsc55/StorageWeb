"""Tareas de archivos en segundo plano (``core/jobs.py``): eliminar, mover y copiar varios elementos.

``POST /jobs`` (JSON ``action`` delete|move|copy, ``root``, ``items``; mover y copiar, además ``dest_root`` y
``dest_path``; restore|purge con ``items`` de la papelera; empty con ``folder``, o sin él todo lo que se ve)
comprueba los permisos como las rutas de siempre y empieza la tarea (202 con cómo va). ``GET /jobs``
(las de la persona, para el aviso de cualquier página), ``GET /jobs/<id>``, ``POST /jobs/<id>/cancel`` y
``POST /jobs/<id>/dismiss`` (ya se vio el resultado). Solo con sesión (``static/js/jobs.js``).
"""
from __future__ import annotations

import threading

from flask import Blueprint, abort, current_app, g, jsonify, request

from ...core import backends, jobs, storage, trash
from ...core.permissions import PERMISSION_LABELS
from ...core.security import PathError
from ...i18n import _, get_locale
from ..context import boot_config, get_db, settings
from ..guards import client_ip, login_required
from .files import _require, _transfer_perms

bp = Blueprint("jobs", __name__)


def _root(name: str) -> dict:
    try:
        return storage.find_root(g.user, settings(), str(name or ""))
    except storage.RootNotFound as exc:
        abort(404, description=str(exc) or None)


def _dir(root: dict, raw: str) -> str:
    try:
        rel = backends.clean_rel(raw)
    except PathError:
        abort(404)
    if storage.is_hidden(settings(), rel) or not root["backend"].is_dir(rel):
        abort(404, description=_("The destination folder does not exist."))
    return rel


def _label(root: dict, rel: str = "") -> str:
    return str(root["label"]) + (f" / {rel}" if rel else "")


@bp.route("/jobs", methods=["POST"])
@login_required
def start():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    action = str(data.get("action") or "")
    items = [str(i) for i in data.get("items") or [] if isinstance(i, str) and i]
    if action in jobs.TRASH_ACTIONS:
        return _start_trash(action, items)
    if action == "empty":
        try:
            return jsonify(start_empty(str(data.get("folder") or "")).view()), 202
        except jobs.JobError as exc:
            return jsonify(error=exc.message), exc.status
    src = _root(data.get("root"))
    dst, dst_dir = None, ""
    if action == "delete":
        _require(src, "delete")
    elif action in ("move", "copy"):
        dst = _root(data.get("dest_root"))
        dst_dir = _dir(dst, str(data.get("dest_path") or ""))
        _transfer_perms(src, dst, action == "move")
    forever = action == "delete" and data.get("forever") is True
    if forever and not trash.can_skip(settings(), g.user, src):
        abort(403, description=_("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS["trash"]).lower()))
    try:
        job = jobs.create(g.user, action, items, _label(src), _label(dst, dst_dir) if dst else "")
    except jobs.JobError as exc:
        return jsonify(error=exc.message), exc.status
    job.forever = forever
    return _run(job, (job, boot_config()["database"], settings(), src, items, dst, dst_dir, client_ip(), get_locale()))


def launch(job, args: tuple) -> None:
    """La tarea en su hilo (en los tests, de una vez: nada queda corriendo entre un test y otro)."""
    if current_app.config.get("SW_SYNC_JOBS", current_app.testing):
        jobs.run(*args)
    else:
        threading.Thread(target=jobs.run, args=args, name=f"storageweb-{job.action}", daemon=True).start()


def _run(job, args: tuple):
    launch(job, args)
    return jsonify(job.view()), 202


def start_empty(folder: str) -> jobs.Job:
    """Vaciar la papelera (lo que la persona ve; ``folder``: de esa carpeta) en segundo plano.
    :class:`jobs.JobError` si no hay nada o ya tiene demasiadas tareas."""
    cfg = settings()
    if not trash.can_see(cfg, g.user):
        abort(403, description=_("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS["trash"]).lower()))
    found = [f for f in trash.folders(get_db(), cfg, g.user) if not folder or f["key"] == folder]
    label = _("Trash") + (f" / {found[0]['label']}" if folder and found else "")
    job = jobs.create(g.user, "empty", [folder or "*"], label, total=sum(f["count"] for f in found))
    launch(job, (job, boot_config()["database"], cfg, None, [folder or "*"], None, "", client_ip(), get_locale()))
    return job


def _start_trash(action: str, items: list[str]):
    """Restaurar o eliminar para siempre varios de la papelera (``items``: «uid» o «uid/ruta de dentro»). Cada uno se
    vuelve a buscar con lo que la persona ve (``trash.find``) al hacerlo."""
    if not trash.can_see(settings(), g.user):
        abort(403, description=_("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS["trash"]).lower()))
    try:
        job = jobs.create(g.user, action, items, _("Trash"))
    except jobs.JobError as exc:
        return jsonify(error=exc.message), exc.status
    return _run(job, (job, boot_config()["database"], settings(), None, items, None, "", client_ip(), get_locale()))


@bp.route("/jobs")
@login_required
def index():
    return jsonify(jobs=[j.view() for j in jobs.for_user(g.user["id"])])


def _job(job_id: str) -> jobs.Job:
    job = jobs.get(job_id, g.user["id"])
    if job is None:
        abort(404)
    return job


@bp.route("/jobs/<job_id>")
@login_required
def status(job_id: str):
    return jsonify(_job(job_id).view())


@bp.route("/jobs/<job_id>/cancel", methods=["POST"])
@login_required
def cancel(job_id: str):
    _job(job_id)
    return jsonify(jobs.cancel(job_id, g.user["id"]).view())


@bp.route("/jobs/<job_id>/dismiss", methods=["POST"])
@login_required
def dismiss(job_id: str):
    _job(job_id)
    jobs.dismiss(job_id, g.user["id"])
    return jsonify(ok=True)
