"""API v1: el contenido de un archivo: descargarlo (``Range``, ``ETag``) y escribirlo (``If-Match`` /
``If-None-Match: *``, para no pisar el cambio de otro; el mismo paso que el PUT de la unidad de red).

    GET    /api/v1/content/{address}/{path}            descargar (Range, ETag)
    PUT    /api/v1/content/{address}/{path}            escribir el archivo en esa ruta (crea o sustituye)
"""
from flask import abort, request, url_for

from ....core import backends, storage
from ....core.security import safe_filename
from ....i18n import _
from ...context import settings
from ...downloads import etag, send_entry
from ...guards import audit_path, deny, require_unblocked, transfer_guard
from ... import writing
from .common import _existing, _rel, _require, _root, _stat, _stored, bp


@bp.route("/content/<address>/<path:path>", methods=["GET", "PUT"])
def content(address, path):
    if request.method == "PUT":
        return _put(address, path)
    r, rel, entry = _existing(address, path)
    _require(r, "download")
    if entry.is_dir:
        abort(400, description=_("It is a folder: download it with /api/v1/zip."))
    audit_path("download", r, rel, "api")
    return send_entry(r, rel, entry, head=request.method == "HEAD", guard=transfer_guard([(r, rel)]))


def _preconditions(entry) -> None:
    """``If-Match`` (la versión que se conoce) e ``If-None-Match: *`` (solo si no existe): 412 si no se cumplen,
    para no pisar el cambio de otro."""
    current = etag(entry) if entry is not None else None
    wanted = {t.strip().removeprefix("W/").strip('"') for t in (request.headers.get("If-Match") or "").split(",")
              if t.strip()}
    if wanted and (entry is None or ("*" not in wanted and current not in wanted)):
        abort(412, description=_("The file changed (or does not exist): read it again."))
    if request.headers.get("If-None-Match", "").strip() == "*" and entry is not None:
        abort(412, description=_("It already exists."))


def _put(address: str, path: str):
    r = _root(address)
    rel = _rel(path)
    if not rel:
        abort(400, description=_("Give the path of the file."))
    name = backends.name_of(rel)
    try:
        if safe_filename(name) != name:
            raise ValueError(_("Invalid name: %(name)s", name=name))
        storage.check_visible_name(settings(), rel)
    except ValueError as exc:
        abort(400, description=str(exc))
    entry = _stat(r, rel)
    if entry is not None and entry.is_dir:
        abort(409, description=_("There is a folder with that name."))
    _require(r, "upload", *(("delete",) if entry is not None else ()))   # sustituir = eliminar lo de antes
    if entry is not None:
        require_unblocked(r, rel)                   # sobrescribir lo bloqueado por Integridad: no
    _preconditions(entry)
    if not r["backend"].is_dir(backends.parent_rel(rel)):
        abort(409, description=_("The folder does not exist: create it first."))
    try:
        writing.write_body(r, rel, entry.size if entry is not None else 0, "api")
    except writing.TooLarge:
        deny(413, "too_large", _("The file is larger than the maximum allowed."))
    except writing.NoSpace as exc:
        abort(507, description=exc.message or _("There is not enough space."))
    except backends.BackendError as exc:
        abort(502, description=exc.message)
    body = _stored(r, rel)
    headers = {"ETag": f'"{body["etag"]}"'} if body.get("etag") else {}
    if entry is not None:
        return body, 200, headers
    return body, 201, {**headers, "Location": url_for("api_v1.files", address=r["address"], path=rel)}
