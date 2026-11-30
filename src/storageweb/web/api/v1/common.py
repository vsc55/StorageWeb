"""Lo común de la API REST versionada (``/api/v1``): el blueprint ``api_v1``, la autenticación, los errores en JSON y
cómo se describen las carpetas, los archivos y las rutas que llegan en una petición.

No tiene rutas: están en ``files.py`` y ``mine.py`` (y la administración, con su propio blueprint, en ``admin/``)."""
from __future__ import annotations

from flask import Blueprint, abort, g, request, url_for

from ....core import backends, storage
from ....core import uploads as uploads_core
from ....core.permissions import PERMISSION_LABELS
from ....core.security import PathError
from ....clock import iso_from_ts
from ....i18n import _
from ...context import settings
from ...downloads import etag
from ...guards import deny, missing_reason, root_perms
from .. import json_api, uploads

bp = Blueprint("api_v1", __name__, url_prefix="/api/v1")
json_api(bp)
MAX_LIMIT = 10000


@bp.before_request
def _require_login():
    if g.get("user") is None:
        abort(401, description=_("Not signed in"))


@bp.after_request
def _audit_upload_failures(response):
    """Lo que rechazan las subidas por partes queda en la auditoría, como en /api/uploads (``upload_failed``)."""
    if (request.endpoint or "").startswith("api_v1.uploads_"):
        return uploads._audit_failure(response)
    return response


@bp.errorhandler(uploads_core.UploadError)
def _upload_error(exc: uploads_core.UploadError):
    return {"error": exc.message, **exc.extra}, exc.status


# --------------------------------------------------------------------------- utilidades

def require_write() -> None:
    """Lo que cambia algo: con un token, que no sea de solo lectura (``token_read_only``)."""
    token = g.get("api_token")
    if token is not None and token["scope"] == "read":
        deny(403, "token_read_only", _("This API token can only read."))


def _root(name: str) -> dict:
    try:
        return storage.find_root(g.user, settings(), name)
    except storage.RootNotFound:
        abort(404, description=_("Folder not found"))


def _rel(sub: str) -> str:
    try:
        rel = backends.clean_rel(sub)
    except PathError:
        abort(404)
    if storage.is_hidden(settings(), rel):
        abort(404)            # oculto para todos (storage.hidden): como si no existiera
    return rel


def _stat(root: dict, rel: str):
    try:
        return root["backend"].stat(rel)
    except backends.BackendError as exc:
        abort(502, description=exc.message)


def _require(root: dict, *perms: str) -> None:
    missing = [p for p in perms if p not in root_perms(root)]
    if not missing:
        return
    if root["read_only"]:
        deny(403, missing_reason(root, missing), _("This folder is read-only."))
    deny(403, missing_reason(root, missing),
         _("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS[missing[0]]).lower()))


def _existing(root_name: str, sub: str):
    r = _root(root_name)
    rel = _rel(sub)
    entry = _stat(r, rel)
    if entry is None:
        abort(404)
    return r, rel, entry


def _entry(root: dict, rel: str, name: str, is_dir: bool, size: int, ts: float, entry=None) -> dict:
    out = {"name": name, "type": "dir" if is_dir else "file", "size": 0 if is_dir else size,
           "modified": iso_from_ts(ts), "root": root["name"], "path": rel}
    if not is_dir and entry is not None:
        out["etag"] = etag(entry)
    return out


def _of_entry(root: dict, rel: str, entry) -> dict:
    return _entry(root, rel, backends.name_of(rel) or str(root["label"]), entry.is_dir, entry.size, entry.mtime, entry)


def _of_child(root: dict, child: dict) -> dict:
    e = backends.Entry(child["name"], child["is_dir"], child["bytes"], child["ts"])
    return _entry(root, child["rel"], child["name"], child["is_dir"], child["bytes"], child["ts"], e)


def _stored(root: dict, rel: str) -> dict:
    entry = _stat(root, rel)
    if entry is None:            # se borró justo después (otra persona): lo que se sabe
        return {"name": backends.name_of(rel), "root": root["name"], "path": rel}
    return _of_entry(root, rel, entry)


def _created(body: dict, status: int = 201):
    return body, status, {"Location": url_for("api_v1.files", root=body["root"], sub=body["path"])}


def _json() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, description=_("The body must be a JSON object."))
    return data


def _place(value, field: str) -> tuple[dict, str]:
    """``{"root": …, "path": …}`` de un cuerpo JSON: la carpeta de StorageWeb y la ruta limpia."""
    if not isinstance(value, dict) or not isinstance(value.get("root"), str):
        abort(400, description=_("«%(field)s» must be an object with «root» and «path».", field=field))
    return _root(value["root"]), _rel(str(value.get("path") or ""))


def _int_arg(name: str, default: int, top: int) -> int:
    try:
        value = int(request.args.get(name, default))
    except ValueError:
        abort(400, description=_("«%(name)s» must be a number.", name=name))
    return min(max(value, 0), top)



def _require_dir(root: dict, rel: str) -> None:
    entry = _stat(root, rel)
    if entry is None or not entry.is_dir:
        abort(404, description=_("The destination folder does not exist."))


def _transfer_perms(src: dict, dst: dict, move: bool) -> None:
    """Como en la web y en la unidad de red: copiar = descargar + subir; mover en la misma = renombrar; mover a
    otra = descargar + eliminar en el origen y subir en el destino."""
    if move and src["name"] == dst["name"]:
        _require(src, "rename")
        return
    _require(src, "download", *(("delete",) if move else ()))
    _require(dst, "upload")


