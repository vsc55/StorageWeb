"""API v1: mover o copiar varios elementos de una vez (las mismas reglas que la web y la unidad de red).

    POST   /api/v1/transfers                        mover o copiar varios ({action, items, destination})
"""
from flask import abort, g

from ....core import files as files_core
from ....i18n import _
from ...context import get_db, settings
from ...guards import client_ip
from .common import _json, _place, _require_dir, _stored, _transfer_perms, bp


@bp.route("/transfers", methods=["POST"])
def transfers():
    """Mover o copiar varios: ``{"action": "move"|"copy", "items": [{root, path}…], "destination": {root, path}}``.
    Nunca sobrescribe: lo que ya existe en el destino va en ``errors``."""
    data = _json()
    action = data.get("action")
    if action not in ("move", "copy"):
        abort(400, description=_("«action» must be «move» or «copy»."))
    items = data.get("items")
    if not isinstance(items, list) or not items:
        abort(400, description=_("«items» must be a non-empty list."))
    dst, dst_dir = _place(data.get("destination"), "destination")
    _require_dir(dst, dst_dir)
    move = action == "move"
    done, errors = [], []
    for item in items:
        src, rel = _place(item, "items")
        _transfer_perms(src, dst, move)
        try:
            new_rel = files_core.transfer_item(get_db(), settings(), g.user, src, rel, dst, dst_dir, move=move,
                                               ip=client_ip())
        except files_core.FilesError as exc:
            errors.append({"root": src["address"], "path": rel, "error": str(exc)})
            continue
        done.append(_stored(dst, new_rel))
    return {"done": done, "errors": errors}, (200 if done or not errors else 400)
