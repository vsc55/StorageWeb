"""API de administración: las cuentas (*Personas → Usuarios*).

    GET    /api/v1/admin/users[?q=&enabled=&source=&role=&group_uid=&limit=&offset=]   las cuentas, con filtros
    POST   /api/v1/admin/users                     crear una cuenta
    GET    /api/v1/admin/users/{uid}               una cuenta, con sus grupos (``memberships``)
    PATCH  /api/v1/admin/users/{uid}               cambiar lo que se mande (también activar/desactivar)
    DELETE /api/v1/admin/users/{uid}               eliminarla (sus archivos se quedan)
    PUT    /api/v1/admin/users/{uid}/password      ponerle una contraseña nueva (cierra sus sesiones)
    PUT    /api/v1/admin/users/{uid}/blocked       bloquearla un tiempo (o hasta desbloquearla), con un motivo
    DELETE /api/v1/admin/users/{uid}/blocked       desbloquearla
    DELETE /api/v1/admin/users/{uid}/mfa           quitarle la verificación en dos pasos
    GET    /api/v1/admin/users/{uid}/sessions      sus sesiones abiertas
    DELETE /api/v1/admin/users/{uid}/sessions      cerrarlas
    GET    /api/v1/admin/users/{uid}/tokens        sus tokens de API (sin el secreto)

Las mismas funciones y reglas que ``web/views/admin/users.py`` (``core/accounts``: nadie se quita a sí mismo la
administración, siempre queda un administrador activo) y la misma auditoría.
"""
from __future__ import annotations

from flask import abort, g, request, url_for

from .....core import accounts, mfa
from .....core import groups as group_core
from .....core.permissions import default_role
from .....core import tokens
from .....core import people
from .....core import sessions
from .....core.audit.details import detail_of
from .....i18n import _
from .....providers import local
from ....context import get_db, settings
from ....forms import yes_no
from ....guards import audit_event
from ..common import _json
from .common import _flag, _page, _session, _tokens, _user_or_404, admin_bp


def _user(row, *, mfa_ids: set | None = None) -> dict:
    """Una cuenta para la API (``mfa_ids``: las que tienen verificación, leídas de una vez para una lista)."""
    return {"uid": row["uid"], "username": row["username"], "display_name": row["display_name"],
            "email": row["email"], "source": row["source"], "role": row["role"], "enabled": bool(row["enabled"]),
            "disabled_reason": row["disabled_reason"], "blocked_until": row["blocked_until"],
            "blocked_note": row["blocked_note"], "groups": sorted(people.groups_of(row)),
            "home_quota_mb": row["home_quota_mb"], "home_path": row["home_path"], "created_at": row["created_at"],
            "last_login_at": row["last_login_at"],
            "has_mfa": (row["id"] in mfa_ids) if mfa_ids is not None else mfa.enrolled(get_db(), row)}


def _group_names(value) -> list[str] | None:
    if value is not None and not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
        abort(400, description=_("«groups» must be a list of groups (their uid or their name)."))
    return value


@admin_bp.route("/users")
def users_list():
    conn, args = get_db(), request.args
    group_id = None
    if args.get("group_uid"):
        group = group_core.get_by_uid(conn, args["group_uid"])
        group_id = group["id"] if group else -1
    rows = people.list_all(conn, args.get("q", "").strip(), enabled=yes_no("enabled"),
                          source=args.get("source") or None, role=args.get("role") or None, group_id=group_id)
    page, total, offset = _page(list(rows))
    enrolled = mfa.enrolled_ids(conn)
    return {"total": total, "offset": offset, "users": [_user(r, mfa_ids=enrolled) for r in page]}


@admin_bp.route("/users", methods=["POST"])
def users_create():
    data, cfg = _json(), settings()
    source = str(data.get("source") or accounts.default_source())
    role = str(data.get("role") or default_role(cfg))
    try:
        user_id = accounts.create_account(
            get_db(), username=str(data.get("username") or ""), source=source, role=role,
            password=data.get("password"), display_name=data.get("display_name"), email=data.get("email"),
            groups=_group_names(data.get("groups")), home_path=data.get("home_path") or None,
            enabled=_flag(data, "enabled") is not False, password_rules=local.rules(cfg), cfg=cfg)
    except accounts.AccountError as exc:
        abort(400, description=exc.message)
    row = people.get_by_id(get_db(), user_id)
    audit_event("user_created", row["username"], detail_of(source=source, role=role))
    return _user(row), 201, {"Location": url_for("api_v1_admin.users_get", uid=row["uid"])}


@admin_bp.route("/users/<uid>")
def users_get(uid: str):
    row = _user_or_404(uid)
    return {**_user(row), "memberships": [{"uid": m["uid"], "label": group_core.label(m), "origin": m["origin"]}
                                          for m in group_core.memberships(get_db(), row)]}


@admin_bp.route("/users/<uid>", methods=["PATCH"])
def users_update(uid: str):
    """Cambia lo que se mande (lo que no, se queda). ``groups``: los grupos a mano (sustituye los de antes)."""
    conn, cfg = get_db(), settings()
    row, data = _user_or_404(uid), _json()
    enabled = _flag(data, "enabled")
    try:
        if enabled is not None and enabled != bool(row["enabled"]):
            accounts.set_enabled(conn, row, g.user, enabled)
            audit_event("user_enabled" if enabled else "user_disabled", row["username"], detail_of(source=row["source"]))
            row = people.get_by_id(conn, row["id"])
        if {"display_name", "email", "role", "home_path", "home_quota_mb", "groups"} & data.keys():
            groups = _group_names(data.get("groups"))
            quota = data["home_quota_mb"] if "home_quota_mb" in data else accounts.UNSET
            if quota is not accounts.UNSET and quota is not None and (not isinstance(quota, int) or quota < 0):
                abort(400, description=_("«home_quota_mb» must be a whole number of MB (0 = none) or null."))
            role = str(data.get("role") or row["role"])
            accounts.update_account(conn, row, g.user, role=role, enabled=bool(row["enabled"]),
                                    display_name=data.get("display_name", row["display_name"]),
                                    email=data.get("email", row["email"]),
                                    home_path=data.get("home_path", row["home_path"]), groups=groups,
                                    home_quota_mb=quota, cfg=cfg)
            audit_event("user_updated", row["username"], detail_of(role=role, enabled=bool(row["enabled"])))
    except accounts.AccountError as exc:
        abort(400, description=exc.message)
    return _user(people.get_by_id(conn, row["id"]))


@admin_bp.route("/users/<uid>", methods=["DELETE"])
def users_delete(uid: str):
    row = _user_or_404(uid)
    try:
        revoked = accounts.delete_account(get_db(), row, g.user)
    except accounts.AccountError as exc:
        abort(400, description=exc.message)
    for detail in revoked:
        audit_event("api_token_revoked", row["username"], detail, target_uid=row["uid"])
    audit_event("user_deleted", row["username"], target_uid=row["uid"])
    return "", 204


@admin_bp.route("/users/<uid>/password", methods=["PUT"])
def users_password_set(uid: str):
    """Pone una contraseña nueva (cuentas locales): cierra sus sesiones. La propia, en *Mi perfil*."""
    row = _user_or_404(uid)
    try:
        closed = accounts.set_password(get_db(), row, g.user, str(_json().get("password") or ""),
                                       password_rules=local.rules(settings()))
    except accounts.AccountError as exc:
        abort(400, description=exc.message)
    audit_event("password_reset_by_admin", row["username"], detail_of(sessions_closed=closed))
    return {"sessions_closed": closed}


@admin_bp.route("/users/<uid>/blocked", methods=["PUT"])
def users_block(uid: str):
    """Bloquea la cuenta ``minutes`` (0 o sin él = hasta desbloquearla), con un ``note`` que lee al intentar entrar
    (*Seguridad → Bloqueos*): cierra sus sesiones y sus tokens dejan de valer mientras dure."""
    row = _user_or_404(uid)
    data = _json()
    minutes, note = data.get("minutes", 0), str(data.get("note") or "")
    if not isinstance(minutes, int) or minutes < 0:
        abort(400, description=_("«minutes» must be a whole number (0 = until removed)."))
    try:
        accounts.block(get_db(), row, g.user, minutes=minutes, note=note)
    except accounts.AccountError as exc:
        abort(400, description=exc.message)
    audit_event("account_blocked", row["username"], accounts.block_detail(minutes, note))
    return _user(people.get_by_id(get_db(), row["id"]))


@admin_bp.route("/users/<uid>/blocked", methods=["DELETE"])
def users_unblock(uid: str):
    row = _user_or_404(uid)
    if accounts.unblock(get_db(), row):
        audit_event("account_unblocked", row["username"])
    return "", 204


@admin_bp.route("/users/<uid>/mfa", methods=["DELETE"])
def users_mfa_reset(uid: str):
    """Quita la verificación en dos pasos (perdió el móvil y los códigos). La propia, en *Mi perfil*."""
    row = _user_or_404(uid)
    if row["id"] == g.user["id"]:
        abort(400, description=_("Turn off your own two-step verification in My profile."))
    removed = mfa.disable(get_db(), row)
    if removed:
        audit_event("mfa_reset_by_admin", row["username"])
    return {"removed": bool(removed)}


@admin_bp.route("/users/<uid>/sessions")
def users_sessions(uid: str):
    row = _user_or_404(uid)
    return {"sessions": [_session(s) for s in sessions.list_all(get_db(), row["id"])]}


@admin_bp.route("/users/<uid>/sessions", methods=["DELETE"])
def users_sessions_close(uid: str):
    """Todas sus sesiones (si es la cuenta propia, menos la de esta petición)."""
    row = _user_or_404(uid)
    closed = sessions.delete_for_user(get_db(), row["id"],
                                          keep_session_id=g.get("session_id") if row["id"] == g.user["id"] else None)
    audit_event("sessions_closed", row["username"], detail_of(count=closed))
    return {"sessions_closed": closed}


@admin_bp.route("/users/<uid>/tokens")
def users_tokens(uid: str):
    row = _user_or_404(uid)
    return {"tokens": _tokens(lambda ended: tokens.list_for_user(get_db(), row["id"], ended=ended))}
