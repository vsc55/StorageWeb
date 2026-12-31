"""Cuentas bloqueadas un tiempo (*Seguridad → Bloqueos → Cuentas*): una cuenta desactivada con
``disabled_reason = blocked``, su hora de vuelta (``blocked_until``; None = hasta desbloquearla) y su motivo
(``blocked_note``, lo que lee al intentar entrar); ``blocked_by`` es quien la bloqueó. Al estar desactivada, no entra por ningún sitio: sus sesiones se
cierran, sus tokens dejan de valer, la unidad de red la rechaza y sus enlaces dejan de abrirse.

Llegada su hora se activa sola: la tarea ``account_unblock`` (cada 5 minutos: cada minuto llenaría la auditoría) y,
si intenta entrar antes (contraseña, unidad de red, SSO, token), :func:`lift_if_due` en el momento. Activarla o desactivarla a mano (la ficha de la persona) borra el bloqueo."""
from __future__ import annotations

from .. import audit, people, sessions, uploads
from ..audit.details import detail_of
from ..maintenance import task
from ...clock import iso_in, now_iso
from ...db.types import Connection
from ...db.connection import write_lock
from ...i18n import N_, _, _l, format_datetime
from .common import AccountError
from .manage import BLOCK_CLEARED, _guard_last_admin


def is_blocked(user) -> bool:
    return not user["enabled"] and user["disabled_reason"] == people.BLOCKED


def block(conn: Connection, user, actor, *, minutes: int = 0, note: str = "") -> None:
    """Bloquea la cuenta ``minutes`` (0 = hasta desbloquearla). ``actor=None`` es la CLI (sin las comprobaciones de
    la propia cuenta ni del último administrador). Ya bloqueada, cambia su hora y su motivo."""
    if actor is not None and user["id"] == actor["id"]:
        raise AccountError(_("You cannot block your own account."))
    if not user["enabled"] and not is_blocked(user):
        raise AccountError(_("%(name)s is already disabled.", name=user["username"]))
    with write_lock(conn, "accounts"):
        if actor is not None:
            _guard_last_admin(conn, user, user["role"], False)
        people.update(conn, user["id"], enabled=False, disabled_reason=people.BLOCKED,
                      blocked_until=iso_in(minutes=minutes) if minutes else None,
                      blocked_note=note.strip()[:200] or None, blocked_at=now_iso(),
                      blocked_by=actor["username"] if actor is not None else "cli",
                      blocked_by_id=actor["id"] if actor is not None else None)
    sessions.delete_for_user(conn, user["id"])
    uploads.discard_for_user(conn, user["id"])


def unblock(conn: Connection, user) -> bool:
    """Desbloquea la cuenta (True si estaba bloqueada; una desactivada por otra cosa, no se toca)."""
    if not is_blocked(user):
        return False
    people.update(conn, user["id"], enabled=True, **BLOCK_CLEARED)
    return True


def detail(minutes: int, note: str) -> str | None:
    """El detalle de auditoría de un bloqueo (``account_blocked``): ``minutes=`` (0 = hasta quitarlo) y ``note=``."""
    return detail_of(minutes=minutes, note=note.strip()[:200])


def message(user) -> str:
    """Lo que lee la persona bloqueada al intentar entrar: hasta cuándo y por qué."""
    text = (_("Your account is blocked until %(time)s.", time=format_datetime(user["blocked_until"]))
            if user["blocked_until"] else _("Your account is blocked."))
    if user["blocked_note"]:
        text += " " + user["blocked_note"].rstrip(".") + "."
    return text


def lift_if_due(conn: Connection, user):
    """La cuenta, desbloqueada si su hora ya pasó (al intentar entrar: no espera a la tarea); si no, tal cual."""
    if is_blocked(user) and user["blocked_until"] and user["blocked_until"] <= now_iso():
        unblock(conn, user)
        audit.log(conn, "account_unblocked", user["username"], username="system", detail=detail_of(reason="expired"))
        return people.get_by_id(conn, user["id"])
    return user


@task("account_unblock", minutes=5, order=16, icon="unlock", topic="access", details_page="blocking",
      label=_l("Blocked accounts"),
      hint=_l("Enables again the accounts whose block has ended."))
def lift_due(conn: Connection, cfg: dict, run=None) -> None:
    """Activa las cuentas bloqueadas cuya hora de vuelta ya pasó."""
    lifted = 0
    for user in people.blocks_due(conn, now_iso()):
        if unblock(conn, user):
            audit.log(conn, "account_unblocked", user["username"], username="system", detail=detail_of(reason="expired"))
            lifted += 1
    if run is not None and (lifted or run.by_hand):     # sin nada que hacer, no deja una ejecución cada 5 minutos
        run.figure("lifted", lifted, N_("Accounts unblocked"), "fixed")
