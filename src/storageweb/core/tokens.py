"""Tokens de API personales.

Un token (``sw_…``) actúa como su usuario, con dos alcances: ``read`` (listar y descargar) o
``write`` (además subir, crear carpetas, renombrar y borrar, según los permisos del rol). Nunca da
acceso a la administración ni al perfil. Solo se guarda su SHA-256: se muestra una única vez.

Uno que termina (lo revocan, caduca, se renueva, se elimina su cuenta) no se borra: queda en el histórico con cuándo, quién y
por qué (:func:`ending`), y no vuelve a valer. La tarea ``token_cleanup`` apunta los que caducan y borra los terminados hace
más de ``security.api_token_keep_days`` días.

Uno desactivado (:func:`set_enabled`) no ha terminado: está en pausa. No deja entrar, pero sigue en las listas, cuenta para el
máximo de su dueño y vuelve a valer, con el mismo secreto, al activarlo.
"""
from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta
from math import ceil

from ..db.connection import SYSTEM, write_lock
from ..db.types import Connection, DatabaseError
from ..db.repositories import api_tokens as repo
from . import maintenance, people
from .audit.details import detail_of
from ..i18n import N_, _, _l, format_date, ngettext
from ..settings.errors import UserError
from .alerts import alert, source
from .permissions import is_admin
from ..clock import day_start, iso, iso_ago, iso_in, local_today, now_iso, parse_iso, utcnow, zone_of
from ..text import offered_days, sha256_hex

PREFIX = "sw_"
SCOPES = ("read", "write", "admin")
# Los que puede pedir una aplicación al conectarse desde el navegador (core/connect.py): nunca el de administración
APP_SCOPES = ("read", "write")
SCOPE_LABELS = {"read": _l("Read (list and download)"), "write": _l("Read and write"),
                "admin": _l("Administration (and read and write)")}
# Un token de administración (la API /api/v1/admin) dura como mucho esto, aunque la política general sea más larga
MAX_ADMIN_DAYS = 30
EXPIRY_DAYS = (30, 90, 365, 0)
READ_PERMISSIONS = frozenset({"download"})
NOTE_LENGTH = 500                 # lo más largo del motivo que se escribe al revocar
LABEL_LENGTH = 80
# Por qué terminó uno (``revoke_reason``; ``date`` y ``max_days``: caducó por su fecha o por la política de días). De los
# demás —su dueño o un administrador— lo dice quién lo revocó y su nota
REASON_LABELS = {"rotated": _l("Replaced by a new one when it was renewed"),
                 "reconnected": _l("Replaced when the application connected again"),
                 "account_deleted": _l("The account was deleted"),
                 "date": _l("Its expiry date arrived")}


class TokenError(UserError):
    pass


hash_token = sha256_hex

# La puerta a los tokens guardados (db/repositories/api_tokens): nada fuera de core/tokens lo importa
# (tests/unit/test_data_doors.py). Leer, tal cual; crear, comprobar, rotar y revocar, con sus reglas (abajo)
get_by_id = repo.get_by_id
count_ended = repo.count_ended            # cuántos hay en el histórico
list_all = repo.list_all
list_for_user = repo.list_for_user
unused_for = repo.unused_for
count_valid = repo.count_valid            # cuántos no han caducado (las métricas)
used_since = repo.used_since              # los usados desde una fecha (API y WebDAV → Ahora)


def policy(cfg: dict) -> dict:
    """La política de los tokens de ``cfg`` (API y WebDAV → API), lista para :func:`create`: ``max_days``,
    ``max_scope`` (lo más que pide uno personal o de una aplicación) y ``per_user`` (cuántos vigentes a la vez)."""
    sec = cfg["security"]
    return {"max_days": sec["api_token_max_days"], "max_scope": sec.get("api_token_max_scope", "write"),
            "per_user": sec.get("api_token_max_per_user", 0)}


def scopes_for(max_scope: str) -> tuple[str, ...]:
    """Los alcances que puede pedir un token personal o de una aplicación con ``max_scope``."""
    return ("read",) if max_scope == "read" else APP_SCOPES


# --------------------------------------------------------------------------- política de caducidad

def allowed_days(max_days: int = 0) -> list[int]:
    """Las caducidades que se pueden elegir con la política ``security.api_token_max_days`` (0 = sin límite):
    las de siempre que no la pasan, sin «nunca», y el propio máximo si no está entre ellas."""
    return offered_days(tuple(d for d in EXPIRY_DAYS if d), max_days)


def clamp_days(days: int, max_days: int = 0) -> int:
    """La caducidad recortada a la política: «nunca» o más larga que el máximo pasan a ser el máximo."""
    return max_days if max_days and (not days or days > max_days) else days


def effective_expiry(token, max_days: int = 0) -> str | None:
    """Cuándo deja de valer de verdad: su caducidad o, con política, su creación más ``max_days`` si es antes
    (los tokens creados antes de la política también la cumplen)."""
    expires = token["expires_at"]
    if not max_days:
        return expires
    try:
        limit = (datetime.fromisoformat(token["created_at"]) + timedelta(days=max_days)).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return expires
    return min(expires, limit) if expires else limit


def create(conn: Connection, user, *, label: str, scope: str, days: int, max_days: int = 0, max_scope: str = "write",
           per_user: int = 0) -> tuple[str, int]:
    """Crea un token y devuelve (token en claro, id). El token en claro no se vuelve a poder ver. Con política
    (``max_days``), no se puede crear sin caducidad ni más largo que el máximo; ``max_scope``: lo más que puede pedir
    uno que no es de administración; ``per_user``: cuántos vigentes puede tener cada persona (0 = sin límite)."""
    with write_lock(conn, "tokens"):    # contar los que tiene y crearlo, de una vez: dos a la vez no pasan del máximo
        return _create(conn, user, label=label, scope=scope, days=days, max_days=max_days, max_scope=max_scope,
                       per_user=per_user)


def _create(conn: Connection, user, *, label: str, scope: str, days: int, max_days: int, max_scope: str,
            per_user: int) -> tuple[str, int]:
    label = clean_label(label)
    if scope == "admin":
        if not is_admin(user):
            raise TokenError(_("Only administrators can create administration tokens."))
        max_days = admin_max_days(max_days)
    else:
        check_scope(scope, max_scope)
        _check_count(conn, user, per_user)
    if days not in allowed_days(max_days):
        if max_days and (not days or days > max_days):
            raise TokenError(_("Tokens can last at most %(num)s days.", num=max_days))
        raise TokenError(_("Invalid expiry."))
    return _store(conn, user, label, scope, iso_in(days=days) if days else None)


def issue(conn: Connection, user, cfg: dict, *, label: str, scope: str, expires_at: str | None, locked: bool = False,
          limited: bool = True) -> tuple[str, int]:
    """Como :func:`create`, con el día en que caduca ya decidido por un administrador (:func:`pick_expiry`): el de una
    cuenta de servicio o uno por recoger (``core/token_offers``). Nunca de administración. ``limited``: cuenta para el
    máximo de tokens por persona."""
    with write_lock(conn, "tokens"):
        label = check_new(conn, user, cfg, label=label, scope=scope, limited=limited)
        return _store(conn, user, label, scope, expires_at, locked)


def check_new(conn: Connection, user, cfg: dict, *, label: str, scope: str, limited: bool = True) -> str:
    """:class:`TokenError` si ``user`` no puede tener ese token con la política de ahora (:func:`issue`); si puede, su nombre
    limpio."""
    rules = policy(cfg)
    label = clean_label(label)
    check_scope(scope, rules["max_scope"])
    if limited:
        _check_count(conn, user, rules["per_user"])
    return label


def _store(conn: Connection, user, label: str, scope: str, expires_at: str | None, locked: bool = False) -> tuple[str, int]:
    """El secreto nuevo (en claro, solo esta vez) y su fila."""
    plain = PREFIX + secrets.token_urlsafe(32)
    return plain, repo.create(conn, user=user, label=label, token_hash=hash_token(plain), prefix=prefix_of(plain), scope=scope,
                              expires_at=expires_at, expiry_locked=locked)


def clean_label(label: str) -> str:
    label = (label or "").strip()
    if not label or len(label) > LABEL_LENGTH:
        raise TokenError(_("Give the token a name (up to 80 characters)."), form_field="label")
    return label


def check_scope(scope: str, max_scope: str = "write") -> None:
    """:class:`TokenError` si ``scope`` no puede ser el de un token que no es de administración."""
    if scope not in APP_SCOPES:
        raise TokenError(_("Invalid scope: %(scope)s", scope=scope), form_field="scope")
    if scope not in scopes_for(max_scope):
        raise TokenError(_("Only read tokens can be created (set by the administrator)."), form_field="scope")


def _check_count(conn: Connection, user, per_user: int) -> None:
    if per_user and repo.count_valid_for(conn, user["id"], now_iso()) >= per_user:
        raise TokenError(ngettext("You already have %(num)s token, the most allowed: revoke one first.",
                                  "You already have %(num)s tokens, the most allowed: revoke one first.", per_user))


def prefix_of(plain: str) -> str:
    """El principio del token que se guarda para reconocerlo en las listas (``sw_`` y 6 caracteres)."""
    return plain[:len(PREFIX) + 6]


def audit_detail(token, **pairs) -> str:
    """El detalle de la auditoría de algo que le pasó a ``token``: su nombre, su prefijo —el nombre se puede repetir; con el
    prefijo se sabe cuál es—, de quién es, su alcance y ``pairs`` (como en ``detail_of``)."""
    return detail_of(label=token["label"], prefix=token["prefix"], owner=token["username"], scope=token["scope"], **pairs)


def new_audit_detail(conn: Connection, plain: str, cfg: dict, **pairs) -> str:
    """:func:`audit_detail` de uno recién hecho o renovado (``plain``, en claro), con el último día que vale (``until``)."""
    token = repo.get_by_id(conn, repo.get_by_hash(conn, hash_token(plain))["id"])
    return audit_detail(token, until=day_of(cfg, expiry(token, cfg["security"]["api_token_max_days"])), **pairs)


def admin_max_days(max_days: int = 0) -> int:
    """Lo más que dura un token de administración: :data:`MAX_ADMIN_DAYS`, o menos si la política general es más
    corta."""
    return min(max_days, MAX_ADMIN_DAYS) if max_days else MAX_ADMIN_DAYS


def max_days_of(token, max_days: int = 0) -> int:
    """La política de caducidad de ``token``: la general o, si es de administración, :func:`admin_max_days`."""
    return admin_max_days(max_days) if token["scope"] == "admin" else max_days


def expiry(token, max_days: int = 0) -> str | None:
    """Cuándo deja de valer ``token`` de verdad, con la política que le toca (``max_days``, la general, o la de los
    de administración): lo que enseñan las páginas y lo que miran :func:`check` y :func:`valid`."""
    return effective_expiry(token, max_days_of(token, max_days))


def valid(token, max_days: int = 0, now: str | None = None) -> bool:
    """Si ``token`` sigue valiendo ahora (``now``: el mismo instante para una lista entera): ni revocado ni caducado, por
    su fecha y su política. Los tokens «vigentes» de las páginas (Inicio, *API y WebDAV*), también los desactivados: si deja entrar lo
    dice :func:`working`."""
    return ending(token, max_days, now) is None


def working(token, max_days: int = 0, now: str | None = None) -> bool:
    """Si ``token`` deja entrar ahora: vale y no está desactivado."""
    return not token["disabled_at"] and valid(token, max_days, now)


def ending(token, max_days: int = 0, now: str | None = None) -> dict | None:
    """Cómo terminó ``token``, o ``None`` si sigue valiendo: ``kind`` (``revoked`` o ``expired``), ``at`` (cuándo dejó de
    valer), ``reason`` (``revoke_reason`` o, si caducó, ``date`` o ``max_days``), ``said`` (ese porqué en palabras; vacío si lo
    revocó una persona), ``by`` (quién; vacío si fue el sistema) y ``note`` (el motivo que escribió)."""
    if token["revoked_at"]:
        reason = token["revoke_reason"]
        return {"kind": "revoked", "at": token["revoked_at"], "reason": reason, "said": str(REASON_LABELS.get(reason, "")),
                "by": "" if token["revoked_by"] == SYSTEM else token["revoked_by"], "note": token["revoke_note"] or ""}
    at = token["expired_at"] or expiry(token, max_days)
    if not at or at > (now or now_iso()):
        return None
    if token["expires_at"] and token["expires_at"] <= at:
        reason, said = "date", str(REASON_LABELS["date"])
    else:
        days = (parse_iso(at) - parse_iso(token["created_at"])).days
        reason, said = "max_days", ngettext("It went past the %(num)s day a token can last",
                                            "It went past the %(num)s days a token can last", days)
    return {"kind": "expired", "at": at, "reason": reason, "said": said, "by": "", "note": ""}


def original_days(token) -> int:
    """La caducidad con la que se creó (la más cercana de EXPIRY_DAYS); 0 = no caduca."""
    if not token["expires_at"]:
        return 0
    try:
        span = datetime.fromisoformat(token["expires_at"]) - datetime.fromisoformat(token["created_at"])
    except (TypeError, ValueError):
        return 90
    days = span.total_seconds() / 86400
    return min((d for d in EXPIRY_DAYS if d), key=lambda d: abs(d - days))


def latest_expiry(token, max_days: int = 0) -> str | None:
    """Lo más tarde que puede caducar ``token``: el máximo de la política que le toca, desde que se creó (``None``: sin
    límite)."""
    return effective_expiry({"created_at": token["created_at"], "expires_at": None}, max_days_of(token, max_days))


def expiry_days(token, max_days: int = 0) -> list[int]:
    """Los plazos (:data:`EXPIRY_DAYS`, desde hoy; 0 = nunca) que se le pueden poner a ``token`` sin pasar de
    :func:`latest_expiry`."""
    latest = latest_expiry(token, max_days)
    return [days for days in EXPIRY_DAYS if latest is None or (days and iso_in(days=days) <= latest)]


def extensions(token, max_days: int = 0) -> list[tuple[int, str | None]]:
    """Los plazos de un clic para ``token``: (días, hasta cuándo valdría), los de :data:`EXPIRY_DAYS` que no pasan de
    :func:`latest_expiry`. Se suman a la caducidad que ya tiene; si no caduca nunca, se cuentan desde ahora. El último,
    nunca (0, ``None``): solo si la política lo permite y el token caduca."""
    ends, latest = expiry(token, max_days), latest_expiry(token, max_days)
    start = parse_iso(ends) or utcnow()
    longer = [(days, iso(start + timedelta(days=days))) for days in EXPIRY_DAYS if days]
    if latest is None:
        return [*longer, (0, None)] if ends else longer
    return [(days, at) for days, at in longer if at <= latest]


def pick_expiry(cfg: dict, *, days: int | None, on: date | None, latest: str | None, allowed: list[int]) -> str | None:
    """Cuándo caduca un token según lo que se elige en un formulario o en la API: al acabar el día ``on`` (en la zona horaria
    de StorageWeb) o dentro de ``days`` días, uno de ``allowed`` (0 = nunca: ``None``). Nunca más tarde que ``latest``."""
    if on is not None:
        if on < local_today(cfg):
            raise TokenError(_("Choose today or a later day."), form_field="expires_on")
        expires = iso(parse_iso(day_start(cfg, on + timedelta(days=1))) - timedelta(seconds=1))
        if latest and expires > latest:
            last_day = parse_iso(latest).astimezone(zone_of(cfg)).date()
            if on > last_day:
                raise TokenError(_("This token can last until %(day)s at most.", day=format_date(last_day.isoformat(), "medium")), form_field="expires_on")
            expires = latest
        return expires
    if days not in allowed:
        raise TokenError(_("Invalid expiry."), form_field="expires_in")
    return iso_in(days=days) if days else None


def new_expiry(cfg: dict, *, days: int | None = None, on: date | None = None) -> str | None:
    """Cuándo caducará uno nuevo que crea un administrador para otro (:func:`pick_expiry`), con la política de días."""
    max_days = cfg["security"]["api_token_max_days"]
    return pick_expiry(cfg, days=days, on=on, latest=iso_in(days=max_days) if max_days else None, allowed=allowed_days(max_days))


def day_of(cfg: dict, at: str | None) -> str:
    """El día en que caduca, para el detalle de la auditoría: en la zona horaria de StorageWeb, o ``never``."""
    return parse_iso(at).astimezone(zone_of(cfg)).date().isoformat() if at else "never"


def change_expiry(conn: Connection, token, cfg: dict, *, days: int | None = None, on: date | None = None, more: int | None = None,
                  locked: bool | None = None, note: str = "") -> str | None:
    """Cambia cuándo caduca ``token``: dentro de ``days`` días (0 = nunca) o al acabar el día ``on`` (en la zona horaria de
    StorageWeb) o uno de los plazos de un clic (``more``: :func:`extensions`), nunca más tarde que :func:`latest_expiry`; sin
    ninguno, se queda como está. ``locked``: su dueño ya no la cambia al renovarlo (:func:`rotate`). ``note``: el motivo.
    Devuelve el detalle para la auditoría, o ``None`` si no cambia nada."""
    max_days = cfg["security"]["api_token_max_days"]
    ended = TokenError(_("This token no longer works: its expiry cannot be changed."))
    if not valid(token, max_days):
        raise ended
    expires = token["expires_at"]
    if more is not None:
        offered = dict(extensions(token, max_days))
        if more not in offered:
            raise TokenError(_("Invalid expiry."), form_field="extend")
        expires = offered[more]
    elif on is not None or days is not None:
        expires = pick_expiry(cfg, days=days, on=on, latest=latest_expiry(token, max_days), allowed=expiry_days(token, max_days))
    was_locked = bool(token["expiry_locked"])
    locked = was_locked if locked is None else locked
    if expires == token["expires_at"] and locked == was_locked:
        return None
    if not repo.set_expiry(conn, token["id"], expires, locked):
        raise ended

    moved = expires != token["expires_at"]
    return audit_detail(token, from_=day_of(cfg, token["expires_at"]) if moved else None, to=day_of(cfg, expires) if moved else None,
                        locked=locked if locked != was_locked else None, note=clean_note(note))


def keep_locked_expiry(conn: Connection, old, token_id: int, max_days: int = 0) -> None:
    """El token ``token_id`` sustituye a ``old``: si un administrador fijó su caducidad, conserva la fecha."""
    if old["expiry_locked"]:
        repo.set_expiry(conn, token_id, expiry(old, max_days), True)


def days_left(conn: Connection, token_id: int, max_days: int = 0) -> int:
    """Los días que le quedan a un token (0 = no caduca), hacia arriba: lo que se dice a la aplicación que lo recibe."""
    until = parse_iso(expiry(repo.get_by_id(conn, token_id), max_days))
    return max(1, ceil((until - utcnow()) / timedelta(days=1))) if until else 0


def rotate(conn: Connection, user, token, max_days: int = 0) -> tuple[str, int]:
    """Cambia el secreto de un token: uno nuevo con el mismo nombre, alcance y caducidad (contada desde hoy, y
    recortada a la política si la hay; la misma fecha, si la fijó un administrador), y el anterior deja de valer. Solo el dueño (el admin no debe ver el
    secreto de otro) y solo si aún vale. Devuelve (en claro, id)."""
    if token is None or token["user_id"] != user["id"] or not valid(token, max_days):
        raise TokenError(_("Token not found."))
    if token["disabled_at"]:                # el nuevo valdría: sería saltarse la pausa
        raise TokenError(_("An administrator disabled this token: it cannot be renewed until it is enabled again."))
    plain, token_id = create(conn, user, label=token["label"], scope=token["scope"],
                             days=clamp_days(original_days(token), max_days), max_days=max_days)
    keep_locked_expiry(conn, token, token_id, max_days)
    repo.revoke(conn, token["id"], "rotated", None)
    return plain, token_id


def set_enabled(conn: Connection, token, enabled: bool, *, max_days: int = 0, note: str = "") -> str | None:
    """Deja ``token`` en pausa, con su motivo (``note``), o lo vuelve a activar: el mismo secreto, sin tocar cuándo caduca, que
    sigue contando. Devuelve el detalle para la auditoría (``api_token_enabled`` o ``api_token_disabled``), o ``None`` si ya
    estaba así. :class:`TokenError` si ya había terminado."""
    if not valid(token, max_days):
        raise TokenError(_("This token no longer works: it cannot be enabled or disabled."))
    note = clean_note(note)
    return audit_detail(token, note=note) if repo.set_disabled(conn, token["id"], not enabled, note) else None


def clean_note(note: str) -> str:
    """El motivo que escribió una persona, sin espacios de sobra, con sus líneas y como mucho :data:`NOTE_LENGTH`."""
    return "\n".join(" ".join(line.split()) for line in (note or "").strip().splitlines())[:NOTE_LENGTH]


def revoke(conn: Connection, token, *, actor=None, note: str = "", reason: str = "", flow: str = "") -> str | None:
    """Deja sin valor ``token`` para siempre: queda en el histórico con quién lo hizo y ``note``, el motivo que escribió
    (:data:`NOTE_LENGTH`). ``reason``: por qué, si no lo decide una persona; de serie, si ``actor`` es su dueño o no.
    ``flow``: cómo entraba la aplicación que lo sustituye. Devuelve el detalle para la auditoría, que guarda su propia
    copia del motivo, o ``None`` si ya había terminado."""
    note = clean_note(note)
    reason = reason or ("owner" if actor is not None and actor["id"] == token["user_id"] else "admin")
    if not repo.revoke(conn, token["id"], reason, note):
        return None
    return audit_detail(token, reason=reason, note=note, flow=flow)


def revoke_for_deleted(conn: Connection, user, max_days: int = 0) -> list[str]:
    """Antes de eliminar la cuenta ``user``: revoca los tokens que aún valen y deja en todos el nombre que tenía. Los
    detalles para la auditoría, uno por token revocado."""
    repo.keep_username(conn, user)
    found = [revoke(conn, token, reason="account_deleted") for token in repo.list_for_user(conn, user["id"])
             if valid(token, max_days)]
    return [detail for detail in found if detail]


def check(conn: Connection, plain: str, ip: str | None = None, max_days: int = 0, user_agent: str | None = None):
    """``((usuario, token), "")`` si vale; si no, ``(None, motivo)``: ``token_invalid`` (no existe: revocado,
    borrado o inventado), ``token_expired`` (caducó por su fecha o por la política ``max_days``),
    ``token_disabled`` (un administrador lo dejó en pausa) o ``account_disabled`` (su cuenta está desactivada). El motivo se le dice al cliente (cabecera
    ``X-StorageWeb-Reason``): los tres últimos solo los ve quien tiene un token que fue bueno."""
    if not plain or not plain.startswith(PREFIX) or len(plain) > 100:
        return None, "token_invalid"
    token = repo.get_by_hash(conn, hash_token(plain))
    end = ending(token, max_days) if token is not None else None
    if token is None or (end and end["kind"] == "revoked"):
        return None, "token_invalid"
    if end:
        return None, "token_expired"
    if token["disabled_at"]:
        return None, "token_disabled"
    user = people.get_by_id(conn, token["user_id"])
    if user is None:
        return None, "token_invalid"
    if not user["enabled"]:
        from .accounts.blocks import lift_if_due  # noqa: PLC0415 (accounts está por encima de tokens)
        user = lift_if_due(conn, user)          # bloqueada y ya pasó su hora: entra sin esperar a la tarea
        if not user["enabled"]:
            return None, "account_disabled"
    _note_use(conn, token, ip, (user_agent or "")[:200] or None)
    return (user, token), ""


def _note_use(conn: Connection, token, ip: str | None, user_agent: str | None) -> None:
    """Apunta el último uso, como en las sesiones: una vez por minuto, o si cambia desde dónde o con qué. La unidad de
    red y la extensión piden cosas sin parar, y cada escritura espera al disco."""
    before = (token["last_used_at"] or "")[:16], token["last_ip"], token["last_user_agent"]
    if before != (now_iso()[:16], ip or None, user_agent or token["last_user_agent"]):
        repo.touch(conn, token["id"], ip, user_agent)


def authenticate(conn: Connection, plain: str, ip: str | None = None, max_days: int = 0):
    """Devuelve (usuario, token) o None si el token no existe, caducó (por su fecha o por la política
    ``max_days``) o su usuario está desactivado (:func:`check` dice cuál)."""
    return check(conn, plain, ip, max_days)[0]


def still_valid(conn: Connection, token_id: int, max_days: int = 0) -> bool:
    """Si un token ya comprobado sigue valiendo (no se ha revocado, desactivado ni ha caducado): para cortar una descarga en
    curso hecha con él."""
    token = repo.get_by_id(conn, token_id)
    return token is not None and working(token, max_days)


def administers(cfg: dict, token) -> bool:
    """Si una petición hecha con ``token`` puede actuar como administrador: solo un token de alcance ``admin`` con
    los tokens de administración encendidos (``security.admin_tokens_enabled``; la red ya la miró quien lo comprobó). Con
    cualquier otro, la cuenta actúa sin esos poderes (``permissions.without_admin``)."""
    return token is not None and token["scope"] == "admin" and bool(cfg["security"].get("admin_tokens_enabled"))


def restrict(permissions: frozenset[str], token) -> frozenset[str]:
    """Permisos de una petición hecha con token: los del rol, recortados al alcance del token."""
    if token is None or token["scope"] in ("write", "admin"):
        return permissions
    return permissions & READ_PERMISSIONS


@maintenance.task("token_cleanup", minutes=60, order=11, icon="key", topic="access", details_page="sessions",
                  audit_links={"expired": "api_token_expired"},
                  label=_l("Expired API tokens"),
                  hint=_l("Notes the API tokens that expired, and deletes the ones that ended long ago from the history."))
def _cleanup(conn: Connection, cfg: dict, run: maintenance.Run) -> None:
    """Apunta los que han caducado (en su fila y en la auditoría; dejaron de valer en su momento, sin esperar a esto) y borra
    del histórico los terminados hace más de ``security.api_token_keep_days`` días (0 = nunca)."""
    from . import audit  # noqa: PLC0415 (audit está por encima de tokens)
    max_days, keep, expired = cfg["security"]["api_token_max_days"], cfg["security"]["api_token_keep_days"], 0
    for token in repo.list_all(conn):
        end = ending(token, max_days)
        if end and repo.set_expired(conn, token["id"], end["at"]):
            audit.log(conn, "api_token_expired", token["username"], username=SYSTEM, target_uid=token["user_uid"],
                      detail=audit_detail(token, reason=end["reason"]))
            expired += 1
    run.figure("expired", expired, N_("API tokens that expired"), "info")
    from .token_offers import withdraw_late  # noqa: PLC0415 (usa este módulo)
    run.figure("withdrawn", withdraw_late(conn), N_("API tokens nobody picked up in time"), "info")
    run.figure("removed", repo.delete_ended_before(conn, iso_ago(days=keep)) if keep else 0,
               N_("Old API tokens deleted from the history"), "fixed")


@source("admin_tokens", order=59)
def _admin_tokens(ctx):
    """Mientras haya tokens de administración que valgan, el Resumen lo dice: con uno de ellos se administra todo."""
    security = ctx.cfg.get("security") or {}
    if not security.get("api_tokens_enabled") or not security.get("admin_tokens_enabled") or not ctx.cfg.get("database"):
        return []
    try:
        with ctx.database() as conn:
            count = repo.count_admin(conn, now_iso())
    except DatabaseError:
        return []
    if not count:
        return []
    return [alert("warn", "admin_tokens",
                  ngettext("%(num)s administration API token is valid", "%(num)s administration API tokens are valid",
                           count),
                  _("With one of them, a program can administer everything. Revoke the ones not in use."),
                  "sessions", _("See the tokens"))]


@source("tokens", order=60)
def _unused_tokens(ctx):
    """Tokens que siguen valiendo pero nadie usa desde hace meses: candidatos a revocar."""
    security = ctx.cfg.get("security") or {}
    days = int(security.get("api_token_unused_days", 90) or 0)      # 0 = sin aviso
    if not security.get("api_tokens_enabled") or not days or not ctx.cfg.get("database"):
        return []
    try:
        with ctx.database() as conn:
            count = repo.unused_for(conn, days)
    except DatabaseError:
        return []      # sin base de datos todavía: no hay nada que avisar
    if not count:
        return []
    return [alert("info", "tokens_unused",
                  ngettext("%(num)s API token unused for more than %(days)s days",
                           "%(num)s API tokens unused for more than %(days)s days", count, days=days),
                  _("Tokens nobody uses are better revoked: if one leaks, it still works."),
                  "sessions", _("See the tokens"))]
