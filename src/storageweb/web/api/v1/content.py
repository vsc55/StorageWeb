"""API v1: el contenido de un archivo: descargarlo (``Range``, ``ETag``) y escribirlo (``If-Match`` /
``If-None-Match: *``, para no pisar el cambio de otro; el mismo paso que el PUT de la unidad de red).

    GET    /api/v1/content/{address}/{path}            descargar (Range, ETag)
    PUT    /api/v1/content/{address}/{path}            escribir el archivo en esa ruta (crea o sustituye)
"""
from __future__ import annotations

from flask import abort, request, url_for

from ....core import backends, storage
from ....core.safe_paths import NameNotAllowed, safe_filename
from ....i18n import _
from ...errors import storage_failed
from ...context import settings
from ...downloads import send_entry
from ...guards import audit_path, deny, require_preconditions, require_unblocked, transfer_guard
from ... import writing
from .common import _existing, _of_entry, _rel, _require, _root, _stat, _stored, bp


@bp.route("/content/<address>/<path:path>", methods=["GET", "PUT"])
def content(address, path):
    if request.method == "PUT":
        return _put(address, path)
    r, rel, entry = _existing(address, path)
    _require(r, "download")
    if entry.is_dir:
        abort(400, description=_("It is a folder: download it with /api/v1/zip."))
    rv = send_entry(r, rel, entry, headers_only=request.method == "HEAD", guard=transfer_guard([(r, rel)]))
    audit_path("download", r, rel)
    return rv



def _put(address: str, path: str):
    """Escribe el cuerpo en esa ruta: ``201`` si la crea y ``200`` si la sustituye. Sustituir pide también el permiso
    de eliminar. La carpeta tiene que existir (``409``): aquí no se crean."""
    r = _root(address)
    rel = _rel(path)
    if not rel:
        abort(400, description=_("Give the path of the file."))
    name = backends.name_of(rel)
    try:
        if safe_filename(name) != name:
            raise NameNotAllowed(_("Invalid name: %(name)s", name=name))
        storage.check_visible_name(settings(), rel)
    except NameNotAllowed as exc:
        abort(400, description=exc.message)
    entry = _stat(r, rel)

    def allowed(current) -> None:
        if current is not None and current.is_dir:
            abort(409, description=_("There is a folder with that name."))
        _require(r, "upload", *(("delete",) if current is not None else ()))   # sustituir = eliminar lo de antes
        if current is not None:
            require_unblocked(r, rel)                   # sobrescribir lo bloqueado por Integridad: no
        require_preconditions(current)
    allowed(entry)
    if not r["backend"].is_dir(backends.parent_rel(rel)):
        abort(409, description=_("The folder does not exist: create it first."))
    try:
        saved = writing.write_body(r, rel, entry, allowed)
    except writing.FileTooLarge:
        deny(413, "too_large", _("The file is larger than the maximum allowed."))
    except writing.NoSpace as exc:
        abort(507, description=exc.message or _("There is not enough space."))
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    body = _of_entry(r, rel, saved.after) if saved.after is not None else _stored(r, rel)
    headers = {"ETag": f'"{body["etag"]}"'} if body.get("etag") else {}
    if saved.before is not None:
        return body, 200, headers
    return body, 201, {**headers, "Location": url_for("api_v1.files", address=r["address"], path=rel)}
