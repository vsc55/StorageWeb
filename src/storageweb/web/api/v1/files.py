"""API v1: los archivos y las carpetas (``{address}``: ``home`` o una carpeta compartida; ``{path}``: la ruta dentro,
con barras): ver uno o lo que hay en una carpeta, crear, subir, renombrar, mover y eliminar.

    GET    /api/v1/files/{address}/{path}              un archivo, o una carpeta con su contenido (limit, offset)
    POST   /api/v1/files/{address}/{path}              en una carpeta: crear una subcarpeta (JSON {"folder"}) o subir
                                                    archivos (multipart «files», nunca sobrescribe)
    PATCH  /api/v1/files/{address}/{path}              renombrar ({"name"}) o mover ({"destination": {address, path}})
    DELETE /api/v1/files/{address}/{path}[?forever=true]   a la papelera (o para siempre)
"""
from __future__ import annotations

from flask import abort, g, request

from .... import patterns
from ....core import backends, files as files_core, quota, storage, trash
from ....core.audit.details import detail_of, pair
from ....core.files import locks
from ....core.safe_paths import NameNotAllowed, PathError, safe_filename
from ....i18n import _
from ...errors import storage_failed
from ...context import get_db, settings
from ...guards import (audit_path, client_ip, deny, request_via, require_dir, require_transfer_perms, require_unblocked,
                       root_perms)
from ...receiving import before_body, takes_files
from .common import (MAX_LIMIT, _created, _existing, _int_arg, _json, _of_child, _of_entry, _place, _require,
                     _stored, bp)

# ``?sort=``: los nombres de los campos que se devuelven → la clave de ``storage.list_directory``
FILE_SORTS = {"name": "name", "size": "size", "modified_at": "mtime"}


@bp.route("/files/<address>/", defaults={"path": ""}, methods=["GET", "POST", "PATCH", "DELETE"])
@bp.route("/files/<address>/<path:path>", methods=["GET", "POST", "PATCH", "DELETE"])
@takes_files("POST")
def files(address, path):
    """``GET``: los datos de un archivo o, de una carpeta, lo que hay dentro (``sort``, ``order``, ``limit`` y
    ``offset``). Los demás métodos, en su función."""
    if request.method == "POST":
        return _post_into(address, path)
    if request.method == "PATCH":
        return _patch(address, path)
    if request.method == "DELETE":
        return _delete(address, path)
    r, rel, entry = _existing(address, path)
    if not entry.is_dir:
        return _of_entry(r, rel, entry)
    sort = request.args.get("sort", "name")
    if sort not in FILE_SORTS:
        abort(400, description=_("«sort» must be one of: %(keys)s.", keys=", ".join(FILE_SORTS)))
    try:
        children = storage.list_directory(r, rel, settings()["storage"]["show_dotfiles"], FILE_SORTS[sort],
                                          request.args.get("order") == "desc", hidden=patterns.of(settings()))
    except PermissionError:
        abort(403, description=_("The service is not allowed to read this folder."))
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    offset = _int_arg("offset", 0, len(children))
    limit = _int_arg("limit", MAX_LIMIT, MAX_LIMIT)
    audit_path("folder_listed", r, rel)
    space = storage.space_of(r, rel)
    q = quota.status(r)
    locks_of = locks.in_folder(get_db(), r, rel)
    return {**_of_entry(r, rel, entry), "permissions": sorted(root_perms(r)),
            "space": {k: space[k] for k in ("unlimited", "total", "free") if k in space} if space else None,
            "quota": {"used": q["used"], "limit": q["limit"], "size_complete": q["size_complete"]} if q else None,
            "total": len(children), "offset": offset,
            "entries": [_of_child(r, c, locks_of) for c in children[offset:offset + limit]]}


def _post_into(address: str, path: str):
    """En la carpeta ``{path}``: una subcarpeta (JSON ``{"folder": nombre}``) o archivos (multipart ``files``)."""
    r, rel, entry = _existing(address, path)
    if not entry.is_dir:
        abort(400, description=_("It is not a folder."))
    if request.mimetype == "multipart/form-data":
        return _upload_files(r, rel)
    data = _json()
    if not isinstance(data.get("folder"), str):
        abort(400, description=_("Send JSON {\"folder\": name} or the files as multipart/form-data."))
    _require(r, "mkdir")
    try:
        name = safe_filename(data["folder"])
        new_rel = backends.join_rel(rel, name)
        storage.check_visible_name(settings(), new_rel)
        files_core.make_folder(get_db(), r, new_rel)
    except NameNotAllowed as exc:
        abort(400, description=exc.message)
    except FileExistsError:
        abort(409, description=_("An item with that name already exists."))
    except (OSError, backends.BackendError) as exc:
        raise storage_failed(exc, _("Could not create the folder: %(error)s", error=backends.error_text(exc))) from exc
    audit_path("mkdir", r, new_rel)
    return _created(_stored(r, new_rel))


def _upload_files(r: dict, rel: str):
    """Guarda los archivos del campo ``files``, cada uno por su lado: lo que no se puede va en ``errors`` y los demás
    se suben. ``201`` si se guardó alguno; si no, ``400``."""
    _require(r, "upload")
    before_body()
    cfg = settings()
    saved, errors = [], []
    for item in request.files.getlist("files"):
        if not item or not item.filename:
            continue
        try:
            final, size = files_core.receive(get_db(), cfg, r, rel, item.filename, item.save)
        except files_core.UploadRefused as exc:
            if exc.reason == "quota_exceeded":
                audit_path("quota_exceeded", r, backends.join_rel(rel, exc.name), detail_of(size=exc.size))
            elif exc.reason == "too_large":
                audit_path("upload_failed", r, backends.join_rel(rel, exc.name),
                           detail_of(status=413, error=exc.message))
            errors.append({"name": exc.name, "error": exc.message})
            continue
        audit_path("upload", r, final, detail_of(size=size))
        saved.append(_stored(r, final))
    if not saved and not errors:
        abort(400, description=_("No files: send them as multipart/form-data in «files»."))
    return {"saved": saved, "errors": errors}, (201 if saved else 400)


def _patch(address: str, path: str):
    """Renombrar (``{"name"}``) o mover a otra carpeta (``{"destination": {address, path}}``)."""
    r, rel, _entry_ = _existing(address, path)
    if not rel:
        abort(400, description=_("A folder of StorageWeb cannot be renamed or moved."))
    data = _json()
    if ("name" in data) == ("destination" in data):
        abort(400, description=_("Send «name» (rename) or «destination» (move), one of the two."))
    require_unblocked(r, rel, is_dir=True)          # lo bloqueado por Integridad no se renombra ni se mueve
    if "name" in data:
        _require(r, "rename")
        parent = backends.parent_rel(rel)
        try:
            new_name = safe_filename(str(data["name"]))
            new_rel = backends.join_rel(parent, new_name)
            storage.check_visible_name(settings(), new_rel)
            storage.check_nothing_hidden_inside(settings(), r["backend"], rel)
            with files_core.relocating(get_db(), g.user, r, rel, r, new_rel, move=True):
                r["backend"].rename(rel, new_name)
        except NameNotAllowed as exc:
            abort(400, description=exc.message)
        except FileExistsError:
            abort(409, description=_("An item with that name already exists."))
        except (OSError, backends.BackendError) as exc:
            raise storage_failed(exc, _("Could not rename: %(error)s", error=backends.error_text(exc))) from exc
        audit_path("rename", r, rel, pair("to", new_name))
        return _stored(r, new_rel)
    dst_root, dst_dir = _place(data["destination"], "destination")
    require_dir(dst_root, dst_dir)
    require_transfer_perms(r, dst_root, move=True)
    try:
        new_rel = files_core.transfer_item(get_db(), settings(), g.user, r, rel, dst_root, dst_dir, move=True,
                                           ip=client_ip())
    except files_core.FilesError as exc:
        abort(exc.status, description=exc.message)
    return _stored(dst_root, new_rel)


def _delete(address: str, path: str):
    r, rel, _entry_ = _existing(address, path)
    if not rel:
        abort(400, description=_("A folder of StorageWeb cannot be deleted."))
    _require(r, "delete")
    require_unblocked(r, rel, is_dir=True)
    forever = request.args.get("forever", "").lower() in ("1", "true", "yes")
    if forever and not trash.can_skip(settings(), g.user, r):
        deny(403, "no_permission", _("You are not allowed to delete for good (only who can see the trash)."))
    try:
        to_trash = trash.discard(get_db(), settings(), r, rel, g.user, via=request_via(), forever=forever)
    except (PathError, FileNotFoundError):
        abort(404)
    except (OSError, backends.BackendError) as exc:
        raise storage_failed(exc, _("Could not delete: %(error)s", error=backends.error_text(exc))) from exc
    audit_path("delete", r, rel, detail_of(mode="trash" if to_trash else ("forever" if forever else None)))
    return {"address": r["address"], "path": rel, "trashed": to_trash}
