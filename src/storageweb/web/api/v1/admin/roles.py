"""API de administración: los roles (*Acceso → Roles*).

    GET    /api/v1/admin/roles             los de serie y los propios, y el de las cuentas nuevas (``default``)
    POST   /api/v1/admin/roles             crear uno propio
    GET    /api/v1/admin/roles/{key}       uno
    PATCH  /api/v1/admin/roles/{key}       cambiar uno propio, o los permisos del de serie ``user``
    DELETE /api/v1/admin/roles/{key}       eliminar uno propio (sus personas pasan a ``none``)
    PUT    /api/v1/admin/roles/default     el rol de las cuentas nuevas

Las mismas funciones que ``web/views/roles.py`` (``core/roles``) y la misma auditoría.
"""
from __future__ import annotations

from flask import abort, g, url_for

from .....core import roles as role_core
from .....core.audit.details import detail_of
from .....core.permissions import PERMISSIONS, default_role
from .....i18n import _
from ....context import get_db, settings
from ....guards import audit_event
from ..common import _json
from .common import _save, admin_bp


def _roles() -> list[dict]:
    """Todos, con la misma forma: los de serie no tienen fechas (``null``)."""
    return [{"created_at": None, "updated_at": None, **r} for r in role_core.all_roles(get_db(), settings())]


def _role_or_404(key: str) -> dict:
    found = next((r for r in _roles() if r["key"] == key), None)
    if found is None:
        abort(404, description=_("Role not found"))
    return found


def _permissions(value) -> list[str]:
    if not isinstance(value, list) or any(p not in PERMISSIONS for p in value):
        abort(400, description=_("«permissions» must be a list of: %(names)s.", names=", ".join(PERMISSIONS)))
    return list(value)


@admin_bp.route("/roles")
def roles_list():
    return {"default_role": default_role(settings()), "roles": _roles()}


@admin_bp.route("/roles", methods=["POST"])
def roles_create():
    data = _json()
    perms = _permissions(data.get("permissions", []))
    try:
        key = role_core.create(get_db(), str(data.get("label") or ""), str(data.get("description") or ""), perms,
                               key=str(data.get("key") or ""), username=g.user["username"])
    except role_core.RoleError as exc:
        abort(400, description=exc.message)
    audit_event("role_created", key, detail_of(permissions=list(perms)))
    return _role_or_404(key), 201, {"Location": url_for("api_v1_admin.roles_get", key=key)}


@admin_bp.route("/roles/<key>")
def roles_get(key: str):
    return _role_or_404(key)


@admin_bp.route("/roles/<key>", methods=["PATCH"])
def roles_update(key: str):
    """Un rol propio (``label``, ``description``, ``permissions``) o los permisos del rol ``user`` (un ajuste)."""
    role, data = _role_or_404(key), _json()
    if key == role_core.USER:
        perms = _permissions(data.get("permissions", role["permissions"]))
        failed = _save({"permissions": {"user": {p: p in perms for p in PERMISSIONS}}})
        if failed:
            return failed
    elif role["builtin"]:
        abort(400, description=_("This role comes with StorageWeb and cannot be changed."))
    else:
        perms = _permissions(data.get("permissions", role["permissions"]))
        try:
            role_core.update(get_db(), key, str(data.get("label", role["label"]) or ""),
                             str(data.get("description", role["description"]) or ""), perms,
                             username=g.user["username"])
        except role_core.RoleError as exc:
            abort(400, description=exc.message)
    audit_event("role_updated", key, detail_of(permissions=list(perms)))
    return _role_or_404(key)


@admin_bp.route("/roles/<key>", methods=["DELETE"])
def roles_delete(key: str):
    _role_or_404(key)
    try:
        moved = role_core.delete(get_db(), key, username=g.user["username"])
    except role_core.RoleError as exc:
        abort(400, description=exc.message)
    audit_event("role_deleted", key, detail_of(user_count=moved["user_count"], group_count=moved["group_count"]))
    return {"moved": moved}


@admin_bp.route("/roles/default", methods=["PUT"])
def roles_default_set():
    """El rol de las cuentas nuevas: ``{"key": …}``."""
    key = str(_json().get("key") or "")
    _role_or_404(key)
    failed = _save({"permissions": {"default_role": key}})
    if failed:
        return failed
    audit_event("settings_updated", None, detail_of(section="roles"))
    return {"default_role": key}
