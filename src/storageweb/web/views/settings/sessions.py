"""Sesiones y tokens de API de cualquier usuario (Personas → Sesiones y tokens, y la ficha del usuario)."""
from __future__ import annotations


from flask import abort, flash, g, request, url_for

from ....core import people
from ....core import sessions
from ....i18n import _, _l, ngettext
from ....core import tokens
from ...context import get_db
from ...guards import admin_required, audit_event, user_or_404
from ... import search
from . import bp
from .common import back, to_page
from ....clock import iso_ago
from ....core.audit.details import detail_of


# --------------------------------------------------------------------------- sesiones

def _close(rows) -> int:
    """Cierra las sesiones de ``rows`` salvo la de quien lo pide; cuántas cerró."""
    closed = 0
    for row in rows:
        if row["id"] != g.get("session_id"):
            sessions.delete(get_db(), row["id"])
            closed += 1
    return closed


def _closed(num: int) -> None:
    flash(ngettext("%(num)s session closed.", "%(num)s sessions closed.", num), "info")


@bp.route("/sessions/close-all", methods=["POST"])
@admin_required
def sessions_close_all():
    """Cierra todas las sesiones salvo la del admin que lo pide."""
    closed = _close(sessions.list_all(get_db()))
    audit_event("sessions_closed", "*", detail_of(count=closed))
    _closed(closed)
    return to_page("sessions")


IDLE_CHOICES = (1, 24, 24 * 7, 24 * 30)  # horas


@bp.route("/sessions/close-selected", methods=["POST"])
@admin_required
def sessions_close_selected():
    """Cierra las sesiones marcadas en la lista (nunca la del admin que lo pide)."""
    closed = _close(row for row in (sessions.get(get_db(), session_id) for session_id in set(request.form.getlist("session_ids")))
                    if row is not None)
    if closed:
        audit_event("sessions_closed", "*", detail_of(count=closed, kind="selected"))
        _closed(closed)
    else:
        flash(_("Select at least one session."), "error")
    return to_page("sessions")


@bp.route("/sessions/close-idle", methods=["POST"])
@admin_required
def sessions_close_idle():
    """Cierra las sesiones sin actividad desde hace más de las horas elegidas."""
    hours = request.form.get("hours", type=int)
    if hours not in IDLE_CHOICES:
        abort(400)
    before = iso_ago(hours=hours)
    closed = _close(row for row in sessions.list_all(get_db()) if row["last_seen_at"] < before)
    audit_event("sessions_closed", "*", detail_of(count=closed, kind="idle", hours=hours))
    _closed(closed)
    return to_page("sessions")


@bp.route("/sessions/<session_id>/close", methods=["POST"])
@admin_required
def session_close(session_id: str):
    row = sessions.get(get_db(), session_id)
    if row is not None:
        sessions.delete(get_db(), session_id)
        user = people.get_by_id(get_db(), row["user_id"])
        audit_event("session_closed", user["username"] if user else None, detail_of(session_ip=row["ip"]))
        flash(_("Session closed."), "info")
    return back(url_for("settings.page", page_key="sessions"))


@bp.route("/sessions/user/<user_uid>/close", methods=["POST"])
@admin_required
def user_sessions_close(user_uid: str):
    user = user_or_404(user_uid)
    keep = g.get("session_id") if user["id"] == g.user["id"] else None
    closed = sessions.delete_for_user(get_db(), user["id"], keep_session_id=keep)
    audit_event("sessions_closed", user["username"], detail_of(count=closed))
    _closed(closed)
    return back(url_for("admin.user_edit", user_uid=user_uid))


@bp.route("/sessions/user/<user_uid>/tokens/<int:token_id>/revoke", methods=["POST"])
@admin_required
def user_token_revoke(user_uid: str, token_id: int):
    user = user_or_404(user_uid)
    token = tokens.get_by_id(get_db(), token_id)
    if token is None or token["user_id"] != user["id"]:
        abort(404)
    tokens.delete(get_db(), token_id)
    audit_event("api_token_revoked", user["username"], detail_of(label=token["label"]))
    flash(_("Token «%(name)s» revoked.", name=token["label"]), "info")
    return back(url_for("admin.user_edit", user_uid=user_uid))


search.action("logout", _l("Close all sessions"), "settings.page", {"page_key":"sessions"},
              words="sesiones cerrar todas logout", order=80)
