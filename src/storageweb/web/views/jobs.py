"""Tareas de archivos en segundo plano (``core/jobs.py``): eliminar, mover y copiar varios elementos.

``POST /jobs`` (JSON ``action`` delete|move|copy, ``address``, ``items``; mover y copiar, además ``dest_address`` y
``dest_path``; restore|purge con ``items`` de la papelera; empty con ``root_key``, o sin él todo lo que se ve;
maintenance con ``task``, solo administradores: «Ejecutar ahora» de *Sistema → Mantenimiento*; orphan_delete con
``location_uid``, ``items`` = [la ruta] y ``confirm`` = su nombre, solo administradores: Almacenamiento externo → Explorar;
dedupe con ``items`` = claves de grupos de duplicados, ``keep_copy`` y ``move_links``/``shortcut``: «Quedarme con una»)
comprueba los permisos como las rutas de siempre y empieza la tarea (202 con cómo va). ``GET /jobs``
(las de la persona, para el aviso de cualquier página), ``GET /jobs/<id>``, ``POST /jobs/<id>/cancel`` y
``POST /jobs/<id>/dismiss`` (ya se vio el resultado). Solo con sesión (``static/js/jobs.js``).
"""
from __future__ import annotations

from flask import Blueprint, abort, g, jsonify, request, url_for

from ...core import backends, jobs, maintenance, processes, storage, trash, workers
from ...core.permissions import PERMISSION_LABELS, is_admin
from ...core.safe_paths import PathError
from ...i18n import _, get_locale
from ..context import boot_config, get_db, settings
from .. import background, nav
from ..guards import client_ip, login_required, require_transfer_perms, root_or_404, root_perms
from ...core import files as files_core, locations as core_locations
from .files import _require

bp = Blueprint("jobs", __name__)


_root = root_or_404       # (guards)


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
    """Empieza una tarea en segundo plano (``action``) y contesta con cómo va: ``202``. Los permisos se comprueban
    aquí, no en el hilo. ``on_conflict`` y ``conflicts`` dicen qué hacer si ya hay algo con ese nombre: en general y
    en cada elemento."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    action = str(data.get("action") or "")
    items = [str(i) for i in data.get("items") or [] if isinstance(i, str) and i]
    if action in jobs.TRASH_ACTIONS:
        return _start_trash(action, items)
    if action == "finder_index_clear":
        try:
            job = start_index_clear()
        except jobs.JobError as exc:
            return jsonify(error=exc.message), exc.status
        return jsonify(view_of(job)), 202
    if action == "dedupe":
        try:
            job = start_dedupe(items, str(data.get("keep_copy") or ""), data.get("move_links") is not False,
                               data.get("shortcut") is True)
        except jobs.JobError as exc:
            return jsonify(error=exc.message), exc.status
        return jsonify(view_of(job)), 202
    if action == "orphan_delete":
        try:
            job = start_orphan_delete(str(data.get("location_uid") or ""), items[0] if items else "",
                                      str(data.get("confirm") or ""))
        except jobs.JobError as exc:
            return jsonify(error=exc.message), exc.status
        return jsonify(view_of(job)), 202
    if action in ("empty", "maintenance"):
        try:
            if action == "empty":
                job = start_empty(str(data.get("root_key") or ""))
            else:
                names = items or ([str(data["task"])] if data.get("task") else [])
                job = start_maintenance(names, everything=data.get("all") is True, location=str(data.get("location") or ""))
            return jsonify(view_of(job)), 202
        except jobs.JobError as exc:
            return jsonify(error=exc.message), exc.status
    src_root = _root(data.get("address"))
    dst_root, dst_dir = None, ""
    if action == "delete":
        _require(src_root, "delete")
    elif action in ("move", "copy"):
        dst_root = _root(data.get("dest_address"))
        dst_dir = _dir(dst_root, str(data.get("dest_path") or ""))
        require_transfer_perms(src_root, dst_root, action == "move")
        # Si ya hay uno con ese nombre: lo de todos (on_conflict) y lo elegido para alguno (conflicts: ruta → elección)
        on_conflict = str(data.get("on_conflict") or "fail")
        chosen = data.get("conflicts") if isinstance(data.get("conflicts"), dict) else {}
        chosen = {str(k): str(v) for k, v in chosen.items()}
        if on_conflict not in files_core.CONFLICTS or any(v not in files_core.CONFLICTS for v in chosen.values()):
            abort(400)
        if "replace" in (on_conflict, *chosen.values()):
            _require(dst_root, "delete")
    forever = action == "delete" and data.get("forever") is True
    if forever and not trash.can_skip(settings(), g.user, src_root):
        abort(403, description=_("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS["view_trash"]).lower()))
    try:
        job = jobs.create(g.user, action, items, _label(src_root), _label(dst_root, dst_dir) if dst_root else "")
    except jobs.JobError as exc:
        return jsonify(error=exc.message), exc.status
    job.forever = forever
    if action in ("move", "copy"):
        job.on_conflict, job.conflicts = on_conflict, chosen
    return _run(job, (job, boot_config()["database"], settings(), src_root, items, dst_root, dst_dir, client_ip(), get_locale()))


def task_links(task) -> tuple[dict | None, dict[str, str]]:
    """Dónde ver lo que encontró una tarea de mantenimiento: su página (``details_page``: ``{label, url}``, o ``None``) y,
    por cifra, la auditoría filtrada por la acción que apunta cada caso (``audit_links``)."""
    page = next((p for zone in nav.ZONES for p in zone.pages if p.key == task.details_page), None) if task.details_page else None
    details = {"label": str(page.label), "url": page.url()} if page else None
    audit = {key: url_for("settings.page", page_key="audit", _anchor="audit-log", action=action) for key, action in task.audit_links.items()}
    return details, audit


def link_figures(result: dict | None, details: dict | None, audit: dict[str, str]) -> dict | None:
    """Las cifras de ``result`` (``maintenance.describe``) que llevan a algún sitio, con su ``url``: la auditoría de
    sus casos o, si piden atención (para revisar, problema), la página del detalle. Las que son 0, no."""
    for figure in (result or {}).get("figures", []):
        if not figure["value"]:
            continue
        url = audit.get(figure["key"]) or (details["url"] if details and figure["kind"] in ("warn", "bad") else None)
        if url:
            figure["url"] = url
    return result


def view_of(job) -> dict:
    """Lo que ve la página de una tarea en segundo plano (``job.view()``) y, en las de mantenimiento, dónde ver lo que
    encontraron: ``result.details`` y la ``url`` de cada cifra; con varias, la de cada línea."""
    data = job.view()
    result = data.get("result")
    if job.action != "maintenance" or not result:
        return data
    found = [maintenance.find_task(run.task) for run in job.runs]
    if len(found) == 1 and found[0] is not None:
        details, audit = task_links(found[0])
        link_figures(result, details, audit)
        result["details"] = details
    for line, task in zip(result.get("tasks", []), found, strict=False):
        if task is not None:
            line["details"] = task_links(task)[0]
    return data


def launch(job, args: tuple) -> None:
    """La tarea, en su hilo, cuando le toque. :class:`jobs.JobError` (503) si ya esperan demasiadas."""
    processes.tell_work()           # ya se puede preguntar por ella a cualquier proceso
    try:
        background.launch(job.action, jobs.run, *args,
                          cancel=(lambda: jobs.ask_to_stop(job)) if job.cancellable else None,
                          turn=background.Turn(workers.JOBS, job.user_id, job))
    except workers.QueueFullError as exc:
        jobs.discard(job)
        raise jobs.JobError(exc.message, 503) from exc


def _run(job, args: tuple):
    try:
        launch(job, args)
    except jobs.JobError as exc:
        return jsonify(error=exc.message), exc.status
    return jsonify(view_of(job)), 202


def start_empty(root_key: str) -> jobs.Job:
    """Vaciar la papelera (lo que la persona ve; ``root_key``: de esa carpeta) en segundo plano.
    :class:`jobs.JobError` si no hay nada o ya tiene demasiadas tareas."""
    cfg = settings()
    if not trash.can_see(cfg, g.user):
        abort(403, description=_("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS["view_trash"]).lower()))
    found = [f for f in trash.folders(get_db(), cfg, g.user) if not root_key or f["root_key"] == root_key]
    label = _("Trash") + (f" / {found[0]['label']}" if root_key and found else "")
    job = jobs.create(g.user, "empty", [root_key or "*"], label, total=sum(f["count"] for f in found))
    launch(job, (job, boot_config()["database"], cfg, None, [root_key or "*"], None, "", client_ip(), get_locale()))
    return job


def start_maintenance(names: list[str], everything: bool = False, location: str = "") -> jobs.Job:
    """«Ejecutar ahora» las tareas de mantenimiento ``names`` (o, con ``everything``, todas las que están activas: las que
    tienen intervalo), una detrás de otra, en segundo plano y en el orden de la página (403 sin ser administrador, 404
    si alguna no existe; :class:`jobs.JobError` si no hay ninguna, alguna ya está en marcha o la persona tiene
    demasiadas tareas). ``location``: el uid de una ubicación, para el índice de búsqueda de esa sola («Indexar ahora» de
    su ficha; 404 si no existe)."""
    if not is_admin(g.user):
        abort(403, description=_("This section is for administrators only."))
    if location and (names != ["finder_index"] or core_locations.find(settings()["storage"]["locations"], location) is None):
        abort(404)
    known = maintenance.tasks()
    if everything:
        cfg = settings()
        chosen = [t for t in known if _active(t, cfg)]
    else:
        wanted = set(names)
        if wanted - {t.name for t in known}:
            abort(404)
        chosen = [t for t in known if t.name in wanted]
    job = jobs.create_maintenance(g.user, chosen, ip=client_ip(), location=location)
    launch(job, (job, boot_config()["database"], settings(), None, [], None, "", client_ip(), get_locale()))
    return job


def start_dedupe(keys: list[str], keep_copy: str, move_links: bool, shortcut: bool) -> jobs.Job:
    """«Quedarme con una» (Buscar → Duplicados): de cada grupo (``keys``: ``tipo:huella``, los que ve esta persona) se
    queda ``keep_copy`` (``raíz:/ruta``; solo con un grupo) o la más antigua, y las demás que puede quitar van a la
    papelera. :class:`jobs.JobError` si no queda ninguna que quitar."""
    from ...core.finder import duplicates  # noqa: PLC0415
    cfg = settings()
    roots = storage.available_roots(g.user, cfg)
    plan = []
    for key in keys[:jobs.MAX_ITEMS]:
        group = duplicates.find(get_db(), cfg, roots, key)
        if group is None:
            continue
        chosen = group.oldest
        if keep_copy and len(keys) == 1:
            chosen = next((c for c in group.copies if c.target == keep_copy), None)
            if chosen is None:
                raise jobs.JobError(_("The copy to keep is not one of them."), 400)
        drop = [[c.root["key"], c.rel] for c in group.copies
                if c is not chosen and "delete" in root_perms(c.root)]
        if drop:
            plan.append({"name": chosen.name, "size": group.size, "keep": [chosen.root["key"], chosen.rel],
                         "drop": drop})
    if not plan:
        raise jobs.JobError(_("There is no copy that you can delete."), 400)
    job = jobs.create_dedupe(g.user, plan, move_links, shortcut)
    launch(job, (job, boot_config()["database"], cfg, None, [], None, "", client_ip(), get_locale()))
    return job


def start_index_clear() -> jobs.Job:
    """Vaciar el índice de búsqueda en segundo plano (solo administradores; :class:`jobs.JobError` 409 si se está
    rellenando o ya se vacía)."""
    if not is_admin(g.user):
        abort(403, description=_("This section is for administrators only."))
    from ...core.finder import index as finder_index  # noqa: PLC0415
    job = jobs.create_index_clear(g.user, finder_index.count_rows(get_db()))
    launch(job, (job, boot_config()["database"], settings(), None, [], None, "", client_ip(), get_locale()))
    return job


def start_orphan_delete(location_uid: str, rel: str, confirm: str) -> jobs.Job:
    """Borrar para siempre una carpeta de una ubicación que no usa nadie (Almacenamiento externo → Explorar), en
    segundo plano. Solo administradores; se comprueba ya (que no la use nadie y que ``confirm`` sea su nombre) y otra
    vez justo antes de borrar. :class:`jobs.JobError` si no vale."""
    from ...core import locations  # noqa: PLC0415
    from ...core.locations import explorer as location_explorer  # noqa: PLC0415
    if not is_admin(g.user):
        abort(403, description=_("This section is for administrators only."))
    cfg = settings()
    loc = locations.find(cfg["storage"].get("locations", []), location_uid)
    if loc is None:
        abort(404)
    try:
        rel = location_explorer.check_orphan(get_db(), cfg, loc, rel, confirm)
    except location_explorer.ExplorerError as exc:
        raise jobs.JobError(exc.message, exc.status) from exc
    except PathError:
        abort(404)
    job = jobs.create_orphan_delete(g.user, loc["uid"], loc.get("label") or loc["uid"], rel, confirm)
    launch(job, (job, boot_config()["database"], cfg, None, [rel], None, "", client_ip(), get_locale()))
    return job


def _active(task, cfg: dict) -> bool:
    try:
        return bool(task.hours(cfg))
    except Exception:  # noqa: BLE001 (unos ajustes raros no rompen nada: esa no cuenta)
        return False


def _start_trash(action: str, items: list[str]):
    """Restaurar o eliminar para siempre varios de la papelera (``items``: «uid» o «uid/ruta de dentro»). Cada uno se
    vuelve a buscar con lo que la persona ve (``trash.find``) al hacerlo."""
    if not trash.can_see(settings(), g.user):
        abort(403, description=_("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS["view_trash"]).lower()))
    try:
        job = jobs.create(g.user, action, items, _("Trash"))
    except jobs.JobError as exc:
        return jsonify(error=exc.message), exc.status
    return _run(job, (job, boot_config()["database"], settings(), None, items, None, "", client_ip(), get_locale()))


@bp.route("/jobs")
@login_required
def index():
    return jsonify(jobs=[view_of(j) for j in jobs.for_user(g.user["id"])])


def _job(job_id: str) -> jobs.Job:
    job = jobs.get(job_id, g.user["id"])
    if job is None:
        abort(404)
    return job


@bp.route("/jobs/<job_id>")
@login_required
def status(job_id: str):
    return jsonify(view_of(_job(job_id)))


@bp.route("/jobs/<job_id>/cancel", methods=["POST"])
@login_required
def cancel(job_id: str):
    _job(job_id)
    return jsonify(view_of(jobs.cancel(job_id, g.user["id"])))


@bp.route("/jobs/<job_id>/dismiss", methods=["POST"])
@login_required
def dismiss(job_id: str):
    _job(job_id)
    jobs.dismiss(job_id, g.user["id"])
    return jsonify(ok=True)
