"""Las páginas al día (``storageweb/changes.py``): lo que vigila esta página, avisar de un cambio y volver a mirar
las carpetas (``/_dev/live``).
"""
from __future__ import annotations

from flask import jsonify, request

from .common import bp


def _live_ids() -> list[str]:
    body = request.get_json(silent=True) or {}
    ids = body.get("ids") if request.method == "POST" else request.args.getlist("watch")
    return [str(i) for i in (ids or [])][:8]


@bp.get("/_dev/live")
def live_state():
    """Lo que sabe el contador de lo que vigila la página (``?watch=``): su último cambio y la última mirada por fuera."""
    from ... import changes  # noqa: PLC0415
    return jsonify(changes.inspect(_live_ids()))


@bp.post("/_dev/live/bump")
def live_bump():
    """Simular un cambio en lo que vigila la página: la próxima pregunta la pone al día (o avisa)."""
    from ... import changes  # noqa: PLC0415
    ids = _live_ids()
    changes.bump_ids(ids)
    return jsonify(changes.inspect(ids))


@bp.post("/_dev/live/rescan")
def live_rescan():
    """Que la próxima pregunta mire ya el disco por fuera, sin esperar a ``storage.live_scan_seconds``."""
    from ... import changes  # noqa: PLC0415
    ids = _live_ids()
    changes.rescan(ids)
    return jsonify(changes.inspect(ids))
