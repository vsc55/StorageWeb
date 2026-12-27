"""API v1: mover o copiar varios elementos de una vez (las mismas reglas que la web y la unidad de red).

    POST   /api/v1/transfers                        mover o copiar varios ({action, items, destination})
"""
from __future__ import annotations

from flask import abort, g

from ....core import files as files_core
from ....i18n import _
from ...context import get_db, settings
from ...guards import client_ip, require_dir, require_transfer_perms
from .common import _json, _place, _stored, bp


@bp.route("/transfers", methods=["POST"])
def transfers():
    """Mover o copiar varios: ``{"action": "move"|"copy", "items": [{address, path}…], "destination": {address, path}}``.
    Nunca sobrescribe: lo que ya existe en el destino va en ``errors``."""
    data = _json()
    action = data.get("action")
    if action not in ("move", "copy"):
        abort(400, description=_("«action» must be «move» or «copy»."))
    items = data.get("items")
    if not isinstance(items, list) or not items:
        abort(400, description=_("«items» must be a non-empty list."))
    dst_root, dst_dir = _place(data.get("destination"), "destination")
    require_dir(dst_root, dst_dir)
    move = action == "move"
    transferred, errors = [], []
    for item in items:
        src_root, rel = _place(item, "items")
        require_transfer_perms(src_root, dst_root, move)
        try:
            new_rel = files_core.transfer_item(get_db(), settings(), g.user, src_root, rel, dst_root, dst_dir, move=move,
                                               ip=client_ip())
        except files_core.FilesError as exc:
            errors.append({"address": src_root["address"], "path": rel, "error": exc.message})
            continue
        transferred.append(_stored(dst_root, new_rel))
    return {"transferred": transferred, "errors": errors}, (200 if transferred or not errors else 400)
