"""API v1: descargar en un ZIP una carpeta o varios elementos (de carpetas de StorageWeb distintas, si hace falta).

    GET    /api/v1/zip/{address}/{path}                una carpeta en ZIP
    POST   /api/v1/zip                              varios elementos en un ZIP ({items})
"""
from __future__ import annotations

from flask import abort

from ....i18n import _
from ...context import settings
from ...downloads import zip_response
from ...guards import audit_path, transfer_guard
from .common import _json, _place, _rel, _require, _root, _stat, bp
from ....core.audit.details import detail_of


@bp.route("/zip/<address>/", defaults={"path": ""})
@bp.route("/zip/<address>/<path:path>")
def zip_folder(address, path):
    r = _root(address)
    rel = _rel(path)
    if rel and _stat(r, rel) is None:
        abort(404)
    return _zip([(r, rel)])


@bp.route("/zip", methods=["POST"])
def zip_items():
    """Varios en un ZIP: ``{"items": [{address, path}…]}`` (pueden ser de carpetas de StorageWeb distintas)."""
    items = _json().get("items")
    if not isinstance(items, list) or not items:
        abort(400, description=_("«items» must be a non-empty list."))
    chosen = []
    for item in items:
        r, rel = _place(item, "items")
        if not rel or _stat(r, rel) is None:
            where = f"{r['address']}/{rel}"        # fuera de _(): el extractor de textos no admite un f-string dentro
            abort(404, description=_("«%(path)s» does not exist.", path=where))
        chosen.append((r, rel))
    return _zip(chosen)


def _zip(items: list[tuple[dict, str]]):
    for r, _rel_ in items:
        _require(r, "download")
    response = zip_response(settings(), items, guard=transfer_guard(items))
    for r, rel in items:
        audit_path("download", r, rel, detail_of(mode="zip"))
    return response
