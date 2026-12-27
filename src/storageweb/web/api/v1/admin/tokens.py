"""API de administración: los tokens de API de todos (*Seguridad → Sesiones y tokens*).

    GET    /api/v1/admin/tokens                     los tokens de API de todos (sin el secreto); con ?history=1, también el histórico
    POST   /api/v1/admin/tokens                     dar uno a ``user``: a una persona, que lo recoge en su perfil (``offer``), o a
                                                    una cuenta de servicio (``token`` y su ``secret``, que no se repite)
    GET    /api/v1/admin/tokens/offers              los que nadie ha recogido todavía
    DELETE /api/v1/admin/tokens/offers/{offer_id}   retirar uno sin recoger
    PATCH  /api/v1/admin/tokens/{token_id}          cambiar cuándo caduca (``days`` o ``expires_on``) y si su dueño puede
                                                    cambiarlo (``expiry_locked``), o dejarlo en pausa y activarlo (``enabled``);
                                                    ``note``: el motivo
    DELETE /api/v1/admin/tokens/{token_id}          revocar uno (``note``: el motivo)

Los de una cuenta concreta, en ``/api/v1/admin/users/{uid}/tokens`` (``users.py``). Mismas funciones que
``web/views/settings/sessions.py``, y misma auditoría.
"""
from __future__ import annotations

from datetime import date

from flask import abort, g, request

from .....core import token_offers, tokens
from .....i18n import _
from ....context import get_db, settings
from ....guards import audit_event
from ..common import _json
from ....guards import require_api_tokens
from .common import _flag, _token, _tokens, _user_ref, admin_bp


@admin_bp.route("/tokens")
def tokens_list():
    return {"tokens": _tokens(lambda ended: tokens.list_all(get_db(), ended=ended))}


def _expiry(data: dict) -> tuple[int | None, date | None]:
    """``days`` y ``expires_on`` de la petición; 400 si no son lo que dicen ser."""
    days, on = data.get("days"), data.get("expires_on")
    if days is not None and (isinstance(days, bool) or not isinstance(days, int)):
        abort(400, description=_("Invalid expiry."))
    try:
        return days, date.fromisoformat(str(on)) if on is not None else None
    except ValueError:
        abort(400, description=_("Invalid expiry."))


def _offer(row) -> dict:
    """Un token por recoger, para la API."""
    return {"id": row["id"], "username": row["username"], "label": row["label"], "scope": row["scope"], "expires_at": row["expires_at"],
            "expiry_locked": bool(row["expiry_locked"]), "note": row["note"], "collect_until": row["collect_until"],
            "created_at": row["created_at"], "created_by": row["created_by"]}


@admin_bp.route("/tokens", methods=["POST"])
def tokens_create():
    require_api_tokens()
    data = _json()
    owner, (days, day) = _user_ref(data.get("user")), _expiry(data)
    try:
        given = token_offers.give(get_db(), owner, settings(), label=str(data.get("label") or ""), scope=str(data.get("scope") or "read"),
                                  days=90 if days is None and day is None else days, on=day,
                                  locked=bool(_flag(data, "expiry_locked")), note=str(data.get("note") or ""))
    except tokens.TokenError as exc:
        abort(400, description=exc.message)
    action, target, detail = given.audit
    audit_event(action, target, detail, target_uid=owner["uid"])
    if given.secret:
        return {"token": _token(tokens.get_by_id(get_db(), given.id), None), "secret": given.secret}, 201
    return {"offer": _offer(token_offers.get_by_id(get_db(), given.id))}, 201


@admin_bp.route("/tokens/offers")
def token_offers_list():
    return {"offers": [_offer(row) for row in token_offers.waiting(get_db())]}


@admin_bp.route("/tokens/offers/<int:offer_id>", methods=["DELETE"])
def token_offers_withdraw(offer_id: int):
    row = token_offers.get_by_id(get_db(), offer_id)
    detail = token_offers.withdraw(get_db(), row, reason="admin") if row is not None else None
    if detail is None:                          # no existe o ya lo recogieron
        abort(404)
    audit_event("api_token_offer_withdrawn", row["username"], detail, target_uid=row["user_uid"])
    return "", 204


@admin_bp.route("/tokens/<int:token_id>", methods=["PATCH"])
def tokens_update(token_id: int):
    row, data = tokens.get_by_id(get_db(), token_id), _json()
    if row is None:
        abort(404)
    (days, day), enabled, note, switched = _expiry(data), _flag(data, "enabled"), str(data.get("note") or ""), None
    try:
        detail = tokens.change_expiry(get_db(), row, settings(), days=days, on=day, locked=_flag(data, "expiry_locked"), note=note)
        if enabled is not None:
            switched = tokens.set_enabled(get_db(), row, enabled, max_days=settings()["security"]["api_token_max_days"], note=note)
    except tokens.TokenError as exc:
        abort(400, description=exc.message)
    if detail:
        audit_event("api_token_expiry_changed", row["username"], detail, target_uid=row["user_uid"])
    if switched:
        audit_event("api_token_enabled" if enabled else "api_token_disabled", row["username"], switched, target_uid=row["user_uid"])
    return _token(tokens.get_by_id(get_db(), token_id), None)


@admin_bp.route("/tokens/<int:token_id>", methods=["DELETE"])
def tokens_revoke(token_id: int):
    row = tokens.get_by_id(get_db(), token_id)
    detail = tokens.revoke(get_db(), row, actor=g.user, note=str(_json().get("note") or "") if request.data else "") if row is not None else None
    if detail is None:                          # no existe o ya había terminado
        abort(404)
    audit_event("api_token_revoked", row["username"], detail, target_uid=row["user_uid"])
    return "", 204
