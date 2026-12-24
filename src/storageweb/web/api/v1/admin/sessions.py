"""API de administración: las sesiones abiertas de todos (*Seguridad → Sesiones y tokens*).

    GET    /api/v1/admin/sessions                   las sesiones abiertas de todos
    DELETE /api/v1/admin/sessions/{session_id}             cerrar una (la de esta petición, no)

Las de una cuenta concreta, en ``/api/v1/admin/users/{uid}/sessions`` (``users.py``). Mismas funciones que
``web/views/settings/sessions.py``, y misma auditoría.
"""
from __future__ import annotations

from flask import abort, g

from .....core import people, sessions
from .....core.audit.details import detail_of
from .....i18n import _
from ....context import get_db
from ....guards import audit_event
from .common import _session, admin_bp


@admin_bp.route("/sessions")
def sessions_list():
    return {"sessions": [_session(s) for s in sessions.list_all(get_db())]}


@admin_bp.route("/sessions/<session_id>", methods=["DELETE"])
def sessions_close(session_id: str):
    row = sessions.get(get_db(), session_id)
    if row is None:
        abort(404)
    if session_id == g.get("session_id"):
        abort(400, description=_("That is the session you are using."))
    sessions.delete(get_db(), session_id)
    owner = people.get_by_id(get_db(), row["user_id"])
    audit_event("session_closed", owner["username"] if owner else None, detail_of(session_ip=row["ip"]))
    return "", 204
