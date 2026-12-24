"""Tokens de API personales.

Un token (``sw_…``) actúa como su usuario, con dos alcances: ``read`` (listar y descargar) o
``write`` (además subir, crear carpetas, renombrar y borrar, según los permisos del rol). Nunca da
acceso a la administración ni al perfil. Solo se guarda su SHA-256: se muestra una única vez.
"""
from __future__ import annotations

import sqlite3
import secrets
from datetime import datetime, timedelta
from sqlite3 import Connection

from ..db.repositories import api_tokens as repo
from . import people
from ..i18n import _, _l, ngettext
from ..settings.errors import UserError
from .alerts import alert, source
from .permissions import is_admin
from ..clock import iso_in, now_iso
from ..text import offered_days, sha256_hex

PREFIX = "sw_"
SCOPES = ("read", "write", "admin")
# Los que puede pedir una aplicación al conectarse desde el navegador (core/connect.py): nunca el de administración
APP_SCOPES = ("read", "write")
SCOPE_LABELS = {"read": _l("Read (list and download)"), "write": _l("Read and write"),
                "admin": _l("Administration (and read and write)")}
# Un token de administración (la API /api/v1/admin) dura como mucho esto, aunque la política general sea más larga
ADMIN_MAX_DAYS = 30
EXPIRY_DAYS = (30, 90, 365, 0)
READ_PERMISSIONS = frozenset({"download"})


class TokenError(UserError):
    pass


hash_token = sha256_hex

# La puerta a los tokens guardados (db/repositories/api_tokens): nada fuera de core/tokens lo importa
# (tests/unit/test_data_doors.py). Leer y borrar, tal cual; crear, comprobar y rotar, con sus reglas (abajo)
get_by_id = repo.get_by_id
delete = repo.delete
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
    label = (label or "").strip()
    if not label or len(label) > 80:
        raise TokenError(_("Give the token a name (up to 80 characters)."))
    if scope not in SCOPES:
        raise TokenError(_("Invalid scope: %(scope)s", scope=scope))
    if scope == "admin":
        if not is_admin(user):
            raise TokenError(_("Only administrators can create administration tokens."))
        max_days = admin_max_days(max_days)
    else:
        if scope not in scopes_for(max_scope):
            raise TokenError(_("Only read tokens can be created (set by the administrator)."))
        if per_user and repo.count_valid_for(conn, user["id"], now_iso()) >= per_user:
            raise TokenError(ngettext("You already have %(num)s token, the most allowed: revoke one first.",
                                      "You already have %(num)s tokens, the most allowed: revoke one first.", per_user))
    if days not in allowed_days(max_days):
        if max_days and (not days or days > max_days):
            raise TokenError(_("Tokens can last at most %(num)s days.", num=max_days))
        raise TokenError(_("Invalid expiry."))
    plain = PREFIX + secrets.token_urlsafe(32)
    expires = None
    if days:
        expires = iso_in(days=days)
    token_id = repo.create(conn, user_id=user["id"], label=label, token_hash=hash_token(plain),
                           prefix=prefix_of(plain), scope=scope, expires_at=expires)
    return plain, token_id


def prefix_of(plain: str) -> str:
    """El principio del token que se guarda para reconocerlo en las listas (``sw_`` y 6 caracteres)."""
    return plain[:len(PREFIX) + 6]


def admin_max_days(max_days: int = 0) -> int:
    """Lo más que dura un token de administración: :data:`ADMIN_MAX_DAYS`, o menos si la política general es más
    corta."""
    return min(max_days, ADMIN_MAX_DAYS) if max_days else ADMIN_MAX_DAYS


def max_days_of(token, max_days: int = 0) -> int:
    """La política de caducidad de ``token``: la general o, si es de administración, :func:`admin_max_days`."""
    return admin_max_days(max_days) if token["scope"] == "admin" else max_days


def expiry(token, max_days: int = 0) -> str | None:
    """Cuándo deja de valer ``token`` de verdad, con la política que le toca (``max_days``, la general, o la de los
    de administración): lo que enseñan las páginas y lo que miran :func:`check` y :func:`valid`."""
    return effective_expiry(token, max_days_of(token, max_days))


def valid(token, max_days: int = 0, now: str | None = None) -> bool:
    """Si ``token`` sigue valiendo ahora (``now``: el mismo instante para una lista entera) por su fecha y su
    política: los tokens «vigentes» de las páginas (Inicio, *API y WebDAV*)."""
    expires = expiry(token, max_days)
    return not (expires and expires <= (now or now_iso()))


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


def rotate(conn: Connection, user, token, max_days: int = 0) -> tuple[str, int]:
    """Cambia el secreto de un token: uno nuevo con el mismo nombre, alcance y caducidad (contada desde hoy, y
    recortada a la política si la hay), y el anterior deja de valer. Solo el dueño (el admin no debe ver el
    secreto de otro). Devuelve (en claro, id)."""
    if token is None or token["user_id"] != user["id"]:
        raise TokenError(_("Token not found."))
    plain, token_id = create(conn, user, label=token["label"], scope=token["scope"],
                             days=clamp_days(original_days(token), max_days), max_days=max_days)
    repo.delete(conn, token["id"])
    return plain, token_id


def check(conn: Connection, plain: str, ip: str | None = None, max_days: int = 0, user_agent: str | None = None):
    """``((usuario, token), "")`` si vale; si no, ``(None, motivo)``: ``token_invalid`` (no existe: revocado,
    borrado o inventado), ``token_expired`` (caducó por su fecha o por la política ``max_days``) o
    ``account_disabled`` (su cuenta está desactivada). El motivo se le dice al cliente (cabecera
    ``X-StorageWeb-Reason``): los dos últimos solo los ve quien tiene un token que fue bueno."""
    if not plain or not plain.startswith(PREFIX) or len(plain) > 100:
        return None, "token_invalid"
    token = repo.get_by_hash(conn, hash_token(plain))
    if token is None:
        return None, "token_invalid"
    expires = expiry(token, max_days)
    if expires and expires < now_iso():
        return None, "token_expired"
    user = people.get_by_id(conn, token["user_id"])
    if user is None:
        return None, "token_invalid"
    if not user["enabled"]:
        from .accounts.blocks import lift_if_due  # noqa: PLC0415 (accounts está por encima de tokens)
        user = lift_if_due(conn, user)          # bloqueada y ya pasó su hora: entra sin esperar a la tarea
        if not user["enabled"]:
            return None, "account_disabled"
    repo.touch(conn, token["id"], ip, (user_agent or "")[:200] or None)
    return (user, token), ""


def authenticate(conn: Connection, plain: str, ip: str | None = None, max_days: int = 0):
    """Devuelve (usuario, token) o None si el token no existe, caducó (por su fecha o por la política
    ``max_days``) o su usuario está desactivado (:func:`check` dice cuál)."""
    return check(conn, plain, ip, max_days)[0]


def still_valid(conn: Connection, token_id: int, max_days: int = 0) -> bool:
    """Si un token ya comprobado sigue valiendo (no se ha revocado ni ha caducado): para cortar una descarga en
    curso hecha con él."""
    token = repo.get_by_id(conn, token_id)
    if token is None:
        return False
    expires = expiry(token, max_days)
    return not (expires and expires < now_iso())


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


@source("admin_tokens", order=59)
def _admin_tokens(ctx):
    """Mientras haya tokens de administración que valgan, el Resumen lo dice: con uno de ellos se administra todo."""
    security = ctx.cfg.get("security") or {}
    if not security.get("api_tokens_enabled") or not security.get("admin_tokens_enabled") or not ctx.cfg.get("database"):
        return []
    try:
        with ctx.database() as conn:
            count = repo.count_admin(conn, now_iso())
    except sqlite3.Error:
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
    except sqlite3.Error:
        return []      # sin base de datos todavía: no hay nada que avisar
    if not count:
        return []
    return [alert("info", "tokens_unused",
                  ngettext("%(num)s API token unused for more than %(days)s days",
                           "%(num)s API tokens unused for more than %(days)s days", count, days=days),
                  _("Tokens nobody uses are better revoked: if one leaks, it still works."),
                  "sessions", _("See the tokens"))]
