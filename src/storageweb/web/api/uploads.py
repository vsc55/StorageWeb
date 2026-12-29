"""API JSON de subidas por partes (la usa web/static/js/files/upload.js).

    POST   /api/uploads                {address, path, name, size[, subpath]}
                                       -> 201 {upload_id, name, size, received, chunk_size}
                                       (subpath: «a/b», subcarpetas bajo path que se crean si faltan)
    GET    /api/uploads/<id>                                     -> {upload_id, name, size, received, chunk_size}
    PUT    /api/uploads/<id>?offset=N  cuerpo binario (una parte) -> {received}
    POST   /api/uploads/<id>/complete                            -> {name, size}
    DELETE /api/uploads/<id>                                     -> 204
"""
from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from flask import Blueprint, abort, g, request

from ... import metrics

from ...core import backends, files, storage
from ...core import uploads as core
from ...core import quota
from ...core.audit.details import detail_of
from ...core.safe_paths import NameNotAllowed, PathError, safe_filename
from ...i18n import _
from ..errors import storage_failed
from ..context import boot_config, get_db, settings
from ..guards import audit_event, audit_path, request_via, require_available, require_write, root_perms
from ..receiving import before_body, takes_files
from . import json_api

bp = Blueprint("uploads", __name__, url_prefix="/api/uploads")
json_api(bp)


@bp.errorhandler(core.UploadError)
def _upload_error(exc: core.UploadError):
    return {"error": exc.message, **exc.extra}, exc.status


def _failed_target() -> str | None:
    """Qué se estaba subiendo, para la auditoría: la subida de la dirección o lo que dice la petición."""
    upload_id = (request.view_args or {}).get("upload_id")
    if upload_id and g.get("user") is not None:
        row = core.get(get_db(), upload_id)
        if row is not None and row["user_id"] == g.user["id"]:
            return storage.target_of(settings(), row["root_key"], backends.join_rel(row['dir_rel'] or '', row['name']))
    data = request.get_json(silent=True) if request.is_json else None
    if isinstance(data, dict):
        parts = [str(data.get(k) or "") for k in ("path", "subpath", "name")]
        return f"{str(data.get('address') or '')[:64]}:/{'/'.join(p.strip('/') for p in parts if p)}"[:300]
    return None


# Lo que no es un fallo sino el camino normal: reanudar una subida que ya no está (GET 404), «sigue desde aquí» (PUT
# 409 con received), la sesión que terminó (401: lo cuenta guards) y la cuota llena (507: ya es quota_exceeded)
_NORMAL = {("GET", 404), ("PUT", 409)}


@bp.after_request
def _audit_failure(response):
    """Todo lo que la API de subidas rechaza queda en la auditoría (``upload_failed``, aviso): el código y el motivo."""
    status = response.status_code
    if status < 400 or status in (401, 507) or (request.method, status) in _NORMAL or \
            request.endpoint == "uploads.report" or g.get("user") is None:
        return response
    reason = ""
    if response.is_json:
        body = response.get_json(silent=True) or {}
        reason = str(body.get("error") or body.get("message") or "")
    audit_event("upload_failed", _failed_target(), detail_of(status=status, error=reason[:300]))
    return response


@bp.route("/report", methods=["POST"])
def report():
    """Una subida que el navegador dio por perdida sin respuesta del servidor (la conexión se cortó): el servidor no
    lo sabe por sí mismo. Se apunta como ``upload_failed`` con el motivo que da el navegador (detalle ``client: …``)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    target = None
    upload_id = str(data.get("upload_id") or "")
    if upload_id:
        row = core.get(get_db(), upload_id)
        if row is not None and row["user_id"] == g.user["id"]:
            target = storage.target_of(settings(), row["root_key"], backends.join_rel(row['dir_rel'] or '', row['name']))
    if target is None:
        parts = [str(data.get(k) or "") for k in ("path", "subpath", "name")]
        target = f"{str(data.get('address') or '')[:64]}:/{'/'.join(p.strip('/') for p in parts if p)}"[:300]
    audit_event("upload_failed", target, detail_of(reason="client", error=str(data.get("reason") or "")[:200]))
    return "", 204


@bp.before_request
def _require_login():
    if g.get("user") is None:
        abort(401, description=_("Not signed in"))


def _chunk_size() -> int:
    return core.chunk_size(boot_config()["server"]["max_request_mb"])


def _writable_dir(root_ref: str, rel: str, *, by_key: bool = False) -> tuple[dict, str]:
    """Comprueba (en cada petición) que el usuario sigue teniendo acceso y permiso de subida. ``root_ref``: la
    dirección de la carpeta (al empezar una subida) o, con ``by_key``, su clave (la que guarda una subida a medias)."""
    cfg = settings()
    try:
        find = storage.root_by_key if by_key else storage.root_at
        root = require_available(find(g.user, cfg, root_ref))
        dir_rel = backends.clean_rel(rel)
        if storage.is_hidden(cfg, dir_rel):
            raise PathError(dir_rel)
        is_dir = root["backend"].is_dir(dir_rel)
    except (storage.RootNotFound, PathError):
        abort(404, description=_("Folder not found"))
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    if not is_dir:
        abort(404, description=_("Folder not found"))
    if "upload" not in root_perms(root):
        abort(403, description=_("You are not allowed to upload files here"))
    return root, dir_rel


MAX_DEPTH = 32   # subcarpetas como mucho en una subida de carpeta


def _make_folders(root: dict, dir_rel: str, subpath: str) -> str:
    """Crea (si faltan) las subcarpetas ``a/b/c`` bajo ``dir_rel`` y devuelve la última. Cada nombre pasa por
    las mismas reglas que una carpeta nueva; hace falta el permiso de crear carpetas."""
    cfg = settings()
    perms = root_perms(root)
    parts = [p for p in subpath.split("/") if p]
    if len(parts) > MAX_DEPTH:
        abort(400, description=_("Too many nested folders."))
    current = dir_rel
    for part in parts:
        try:
            current = backends.join_rel(current, safe_filename(part))
            storage.check_visible_name(cfg, current)
        except NameNotAllowed as exc:
            abort(400, description=exc.message)
        try:
            if root["backend"].is_dir(current):
                continue
            if "mkdir" not in perms:
                abort(403, description=_("You are not allowed to create folders here"))
            try:
                files.make_folder(get_db(), root, current)
            except (FileExistsError, backends.BackendError):
                if not root["backend"].is_dir(current):   # otra subida de la misma carpeta pudo crearla antes
                    raise
            audit_path("mkdir", root, current, detail_of(mode="upload"))
        except backends.BackendError as exc:
            raise storage_failed(exc) from exc
        except FileExistsError:
            abort(409, description=_("«%(name)s» already exists and is not a folder.", name=part))
    return current


def _owned(upload_id: str):
    row = core.get(get_db(), upload_id)
    if row is None or row["user_id"] != g.user["id"]:
        abort(404, description=_("Upload not found"))
    return row


def _load(upload_id: str):
    row = _owned(upload_id)
    root, dir_rel = _writable_dir(row["root_key"], row["dir_rel"], by_key=True)
    return row, root, dir_rel, core.part_path(Path(row["staging_dir"]), upload_id)


@bp.route("", methods=["POST"])
def init():
    """Empieza una subida por partes: comprueba el permiso, el nombre, el tamaño, la cuota y el espacio antes de
    recibir nada, y crea el archivo a medias. ``201`` con su ``upload_id`` y el tamaño de cada parte
    (``chunk_size``); ``429`` si esa persona ya tiene demasiadas a medias."""
    data = request.get_json(silent=True) or {}
    root, dir_rel = _writable_dir(str(data.get("address", "")), str(data.get("path", "")))
    subpath = str(data.get("subpath") or "").strip("/")
    if subpath:   # subir una carpeta entera: las subcarpetas que traiga el archivo se crean si faltan
        dir_rel = _make_folders(root, dir_rel, subpath)
    try:
        name = safe_filename(str(data.get("name", "")))
        storage.check_visible_name(settings(), backends.join_rel(dir_rel, name))
    except NameNotAllowed as exc:
        abort(400, description=exc.message)
    size = core.validate_size(data.get("size"), settings()["uploads"]["max_file_size_mb"])
    core.discard_stale(get_db(), settings()["uploads"]["keep_unused_hours"])
    pending = core.list_for_user(get_db(), g.user["id"])
    if len(pending) >= core.MAX_PENDING:
        raise core.UploadError(_("Too many unfinished uploads: finish or cancel some first."), 429)
    # Lo que ya se está subiendo a esta carpeta también cuenta, para no recibir en vano lo que luego no va a caber
    waiting = core.waiting(get_db(), root["key"], g.user["id"], shared=root["key"] != storage.HOME)
    with _quota_errors(root, backends.join_rel(dir_rel, name), size):
        quota.check(root, settings(), size + waiting)
    core.check_space(root["backend"], dir_rel, size)
    files.require_free(get_db(), root, backends.join_rel(dir_rel, name), member=True)

    upload_id = secrets.token_hex(16)
    staging = root["backend"].staging_dir(dir_rel)  # junto al destino si es local; si no, <data_dir>/uploads
    core.part_path(staging, upload_id).touch(exist_ok=False)
    core.create(get_db(), upload_id=upload_id, user_id=g.user["id"], root_key=root["key"],
                dir_rel=dir_rel, staging_dir=str(staging), name=name, size=size)
    audit_path("upload_started", root, backends.join_rel(dir_rel, name), detail_of(size=size))
    return {"upload_id": upload_id, "name": name, "size": size, "received": 0, "chunk_size": _chunk_size()}, 201


@bp.route("/<upload_id>", methods=["GET"])
def status(upload_id: str):
    row, _root, _dir, part = _load(upload_id)
    return {"upload_id": row["id"], "name": row["name"], "size": row["size"],
            "received": core.received(part), "chunk_size": _chunk_size()}


@bp.route("/<upload_id>", methods=["PUT"])
@takes_files("PUT")
def put_chunk(upload_id: str):
    row, _root, _dir, part = _load(upload_id)
    try:
        offset = int(request.args.get("offset", ""))
    except ValueError:
        abort(400, description=_("The offset parameter is missing"))
    core.expect(part, offset, request.content_length or 0, row["size"])
    before_body()
    new_size = core.append(part, request.stream, offset, row["size"])
    core.touch(get_db(), upload_id)
    return {"received": new_size}


@contextmanager
def _quota_errors(root: dict, rel: str, size: int) -> Iterator[None]:
    """507 (y la auditoría) si lo de dentro dice que ``size`` no cabe en la cuota."""
    try:
        yield
    except quota.QuotaExceeded as exc:
        audit_path("quota_exceeded", root, rel, detail_of(size=size))
        raise core.UploadError(exc.message, 507) from exc


@bp.route("/<upload_id>/complete", methods=["POST"])
def complete(upload_id: str):
    row, root, dir_rel, part = _load(upload_id)
    try:
        # Otra vez al acabar: mientras subía, otras subidas (suyas o de otra persona en una compartida) pudieron llenarla
        with _quota_errors(root, backends.join_rel(dir_rel, row["name"]), row["size"]):
            room = quota.reserve(root, settings(), row["size"])
    except core.UploadError:
        core.discard(part)
        core.delete(get_db(), upload_id)
        raise
    with room:
        final = core.finalize(part, root["backend"], dir_rel, row["name"], row["size"],
                              check=lambda new: files.require_free(get_db(), root, new, member=True))
    metrics.inc("storageweb_upload_bytes_total", row["size"], via=request_via())
    core.delete(get_db(), upload_id)
    audit_path("upload", root, final, detail_of(size=row["size"]))
    return {"name": backends.name_of(final), "size": row["size"]}


@bp.route("/<upload_id>", methods=["DELETE"])
def discard(upload_id: str):
    require_write()          # un token de solo lectura no borra lo que se está subiendo
    row = _owned(upload_id)
    core.discard(core.part_path(Path(row["staging_dir"]), upload_id))
    core.delete(get_db(), upload_id)
    return "", 204
