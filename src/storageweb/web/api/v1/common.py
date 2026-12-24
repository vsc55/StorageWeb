"""Lo común de la API REST versionada (``/api/v1``): el blueprint ``api_v1``, la autenticación, los errores en JSON y
cómo se describen las carpetas, los archivos y las rutas que llegan en una petición.

No tiene rutas: están en ``files.py``, ``trash.py``, ``links.py`` y ``jobs.py`` (y la administración, con su
propio blueprint, en ``admin/``)."""
from __future__ import annotations

from flask import Blueprint, abort, g, request, url_for

from ....core import backends
from ....core import uploads as uploads_core
from ....clock import iso_from_ts
from ....i18n import _
from ...downloads import etag
from ...guards import (rel_or_404, require_perms, require_write, root_or_404,  # noqa: F401 (require_write: los módulos)
                       stat_or_502)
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

def _root(address: str) -> dict:
    return root_or_404(address, _("Folder not found"))


_rel = rel_or_404           # (guards: los mismos que la web, la unidad de red y los trabajos)
_stat = stat_or_502
_require = require_perms


def _existing(address: str, path: str):
    r = _root(address)
    rel = _rel(path)
    entry = _stat(r, rel)
    if entry is None:
        abort(404)
    return r, rel, entry


def _entry(root: dict, rel: str, name: str, is_dir: bool, size: int, mtime: float, entry=None) -> dict:
    out = {"name": name, "type": "dir" if is_dir else "file", "size": 0 if is_dir else size,
           "modified_at": iso_from_ts(mtime), "address": root["address"], "path": rel}
    if not is_dir and entry is not None:
        out["etag"] = etag(entry)
    return out


def _of_entry(root: dict, rel: str, entry) -> dict:
    return _entry(root, rel, backends.name_of(rel) or str(root["label"]), entry.is_dir, entry.size, entry.mtime, entry)


def _of_child(root: dict, child: dict) -> dict:
    e = backends.Entry(child["name"], child["is_dir"], child["size"], child["mtime"])
    return _entry(root, child["rel"], child["name"], child["is_dir"], child["size"], child["mtime"], e)


def _stored(root: dict, rel: str) -> dict:
    entry = _stat(root, rel)
    if entry is None:            # se borró justo después (otra persona): lo que se sabe
        return {"name": backends.name_of(rel), "address": root["address"], "path": rel}
    return _of_entry(root, rel, entry)


def _created(body: dict, status: int = 201):
    return body, status, {"Location": url_for("api_v1.files", address=body["address"], path=body["path"])}


def _json() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, description=_("The body must be a JSON object."))
    return data


def _place(value, field: str) -> tuple[dict, str]:
    """``{"address": …, "path": …}`` de un cuerpo JSON: la carpeta de StorageWeb y la ruta limpia."""
    if not isinstance(value, dict) or not isinstance(value.get("address"), str):
        abort(400, description=_("«%(field)s» must be an object with «address» and «path».", field=field))
    return _root(value["address"]), _rel(str(value.get("path") or ""))


def _int_arg(name: str, default: int, limit: int) -> int:
    try:
        value = int(request.args.get(name, default))
    except ValueError:
        abort(400, description=_("«%(name)s» must be a number.", name=name))
    return min(max(value, 0), limit)



def _require_dir(root: dict, rel: str) -> None:
    entry = _stat(root, rel)
    if entry is None or not entry.is_dir:
        abort(404, description=_("The destination folder does not exist."))


def _transfer_perms(src_root: dict, dst_root: dict, move: bool) -> None:
    """Como en la web y en la unidad de red: copiar = descargar + subir; mover en la misma = renombrar; mover a
    otra = descargar + eliminar en el origen y subir en el destino."""
    if move and src_root["address"] == dst_root["address"]:
        _require(src_root, "rename")
        return
    _require(src_root, "download", *(("delete",) if move else ()))
    _require(dst_root, "upload")


