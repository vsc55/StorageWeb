"""API v1: soltar lo que alguien tiene en uso desde la unidad de red (los bloqueos de WebDAV, core/files/locks.py).
Quién lo tiene lo dice ``in_use``, en los datos de cada archivo (files.py).

    DELETE /api/v1/locks/{address}/{path}              soltarlo
"""
from __future__ import annotations

from flask import abort

from ....i18n import _
from ...guards import release_locks, require_write
from .common import _existing, bp


@bp.route("/locks/<address>/<path:path>", methods=["DELETE"])
def release(address, path):
    """Suelta lo que esta persona tiene en uso en ``{path}``; un administrador, lo de cualquiera. ``404`` si no lo
    está."""
    require_write()
    r, rel, _entry_ = _existing(address, path)
    released = release_locks(r, rel)
    if not released:
        abort(404, description=_("It is not in use."))
    return {"address": r["address"], "path": rel, "released": len(released)}
