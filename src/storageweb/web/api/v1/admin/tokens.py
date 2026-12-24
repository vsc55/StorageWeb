"""API de administración: los tokens de API de todos (*Seguridad → Sesiones y tokens*).

    GET    /api/v1/admin/tokens                     los tokens de API de todos (sin el secreto)
    DELETE /api/v1/admin/tokens/{token_id}          revocar uno

Los de una cuenta concreta, en ``/api/v1/admin/users/{uid}/tokens`` (``users.py``). Mismas funciones que
``web/views/settings/sessions.py``, y misma auditoría.
"""
from __future__ import annotations

from flask import abort

from .....core import people, tokens
from .....core.audit.details import detail_of
from ....context import get_db
from ....guards import audit_event
from .common import _token, admin_bp


@admin_bp.route("/tokens")
def tokens_list():
    return {"tokens": [_token(t) for t in tokens.list_all(get_db())]}


@admin_bp.route("/tokens/<int:token_id>", methods=["DELETE"])
def tokens_revoke(token_id: int):
    row = tokens.get_by_id(get_db(), token_id)
    if row is None:
        abort(404)
    tokens.delete(get_db(), token_id)
    owner = people.get_by_id(get_db(), row["user_id"])
    audit_event("api_token_revoked", owner["username"] if owner else None, detail_of(label=row["label"]))
    return "", 204
