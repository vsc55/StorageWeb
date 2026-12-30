"""Los tokens de API por recoger: un administrador decide el nombre, el alcance y la caducidad del token de una persona, y es ella
quien lo recoge en *Mi perfil → Tokens de API*. El secreto se genera en ese momento y solo lo ve ella: el administrador, nunca.

Hay :data:`OFFER_DAYS` días para recogerlo; pasados, la tarea ``token_cleanup`` lo retira. Mientras tanto lo puede retirar el
administrador (*Personas → Sesiones y tokens → Tokens*) o rechazar su dueño. A una cuenta de servicio, que no entra en la web, no se
le deja nada por recoger: su token lo crea y lo ve el administrador (``tokens.issue``)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..clock import iso_in, now_iso
from ..db.connection import SYSTEM
from ..db.types import Connection
from ..db.repositories import api_token_offers as repo
from ..i18n import _
from . import people, tokens
from .audit.details import detail_of
from .tokens import TokenError

OFFER_DAYS = 7                    # los que hay para recogerlo

get_by_id = repo.get_by_id


@dataclass(frozen=True)
class Given:
    """Lo que queda al dar un token (:func:`give`): el de una cuenta de servicio, hecho, con su ``secret``; el de una persona, por
    recoger (``secret`` vacío). ``audit``: lo que va a la auditoría (acción, objetivo y detalle)."""
    id: int
    secret: str
    audit: tuple[str, str, str]


def give(conn: Connection, owner, cfg: dict, *, label: str, scope: str, days: int | None = None, on: date | None = None,
         locked: bool = False, note: str = "") -> Given:
    """Un administrador da un token a ``owner``. A una persona se lo deja por recoger (:func:`offer`); el de una cuenta de servicio
    se crea ya y lo copia él: no es de nadie más (``locked`` y ``note`` no le hacen falta)."""
    if not people.is_service(owner):
        offer_id, detail = offer(conn, owner, cfg, label=label, scope=scope, days=days, on=on, locked=locked, note=note)
        return Given(offer_id, "", ("api_token_offered", owner["username"], detail))
    check_owner(owner)
    expires = tokens.new_expiry(cfg, days=days, on=on)
    secret, token_id = tokens.issue(conn, owner, cfg, label=label, scope=scope, expires_at=expires, limited=False)
    return Given(token_id, secret, ("api_token_created", tokens.clean_label(label), tokens.new_audit_detail(conn, secret, cfg, flow="service")))


def waiting(conn: Connection, user=None) -> list:
    """Los que están por recoger: los de todos o los de ``user``."""
    return repo.list_waiting(conn, now_iso(), user["id"] if user is not None else None)


def offer(conn: Connection, user, cfg: dict, *, label: str, scope: str, days: int | None = None, on: date | None = None,
          locked: bool = False, note: str = "") -> tuple[int, str]:
    """Deja un token preparado para ``user``: caduca dentro de ``days`` días (0 = nunca) o al acabar el día ``on``, contados desde
    hoy. ``locked``: su dueño no cambia la caducidad al rotarlo. ``note``: lo que se le dice. Devuelve (id, detalle para la
    auditoría)."""
    check_owner(user)
    label = tokens.check_new(conn, user, cfg, label=label, scope=scope, limited=False)
    expires, note = tokens.new_expiry(cfg, days=days, on=on), tokens.clean_note(note)
    if any(row["label"].casefold() == label.casefold() for row in waiting(conn, user)):
        raise TokenError(_("%(name)s already has a token called «%(label)s» to pick up.", name=people.shown_name(user), label=label),
                         form_field="label")
    offer_id = repo.create(conn, user_id=user["id"], label=label, scope=scope, expires_at=expires, expiry_locked=locked, note=note,
                           collect_until=min(iso_in(days=OFFER_DAYS), expires or "9999"))
    return offer_id, detail_of(label=label, owner=user["username"], scope=scope, until=tokens.day_of(cfg, expires), locked=locked or None, note=note)


def check_owner(user) -> None:
    """:class:`TokenError` si a esa cuenta no se le puede dar un token: desactivada, no valdría."""
    if not user["enabled"]:
        raise TokenError(_("That account is disabled: its tokens do not work."), form_field="username")


def collect(conn: Connection, user, offer_id: int, cfg: dict) -> tuple[str, int]:
    """``user`` recoge su token: devuelve (en claro, id). Cuenta para su máximo de tokens; si no puede tener más, sigue por
    recoger."""
    row = next((row for row in waiting(conn, user) if row["id"] == offer_id), None)
    if row is not None:
        tokens.check_new(conn, user, cfg, label=row["label"], scope=row["scope"])
    # Se borra antes de hacerlo: con dos pestañas a la vez, solo una lo recoge
    if row is None or not repo.delete(conn, offer_id):
        raise TokenError(_("That token is no longer there to be picked up."))
    return tokens.issue(conn, user, cfg, label=row["label"], scope=row["scope"], expires_at=row["expires_at"],
                        locked=bool(row["expiry_locked"]))


def withdraw(conn: Connection, row, *, reason: str) -> str | None:
    """Lo retira sin que nadie lo recoja. ``reason``: ``admin``, un administrador; ``owner``, su dueño no lo quiso; ``late``, no lo
    recogió a tiempo. El detalle para la auditoría, o ``None`` si ya no estaba."""
    detail = detail_of(label=row["label"], owner=row["username"], scope=row["scope"], reason=reason)
    return detail if repo.delete(conn, row["id"]) else None


def withdraw_late(conn: Connection) -> int:
    """Retira los que nadie recogió a tiempo y lo apunta en la auditoría. Cuántos."""
    from . import audit  # noqa: PLC0415 (audit está por encima)
    count = 0
    for row in repo.list_late(conn, now_iso()):
        if detail := withdraw(conn, row, reason="late"):
            audit.log(conn, "api_token_offer_withdrawn", row["username"], username=SYSTEM, target_uid=row["user_uid"], detail=detail)
            count += 1
    return count
