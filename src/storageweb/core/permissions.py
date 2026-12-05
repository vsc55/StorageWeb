"""Roles y permisos.

* ``admin``: todos los permisos sobre archivos + administración (usuarios, ajustes, auditoría).
* ``user``:  los permisos definidos en ``permissions.user`` (configurable desde la web).
"""
from __future__ import annotations

from ..i18n import _l
from . import people
from ..settings.defaults import BY_ROLE_ONLY, PERMISSIONS, ROLES

ADMIN = "admin"
USER = "user"
NONE = "none"       # de serie: ningún permiso (el de las cuentas nuevas, salvo que se elija otro)
ROLE_LABELS = {ADMIN: _l("Administrator"), USER: _l("User"), NONE: _l("No permissions")}
PERMISSION_LABELS = {
    "upload": _l("Upload files"),
    "download": _l("Download"),
    "mkdir": _l("Create folders"),
    "rename": _l("Rename"),
    "delete": _l("Delete"),
    "edit": _l("Edit text files"),
    "share": _l("Share with links"),
    "trash": _l("See the trash"),
    "quarantine": _l("Download what is in quarantine, to analyse it (administrators)"),
}
QUARANTINE = "quarantine"
ADMIN_PERMISSIONS = frozenset(p for p in PERMISSIONS if p not in BY_ROLE_ONLY)   # lo que da ser administrador
assert set(ROLE_LABELS) == set(ROLES) and set(PERMISSION_LABELS) == set(PERMISSIONS)


class WithoutAdmin(dict):
    """Una cuenta de administración tal como actúa con un token de API que no es de administración (lectura o
    escritura): con sus carpetas y sus permisos sobre los archivos, pero sin los poderes de administrador
    (:func:`is_admin` es falso): no ve ni toca lo de los demás (la papelera de todos…). Un token así nunca da la
    administración, aunque su dueño sea administrador; para eso están los de administración, con sus controles."""


def without_admin(user):
    """``user`` sin los poderes de administrador (:class:`WithoutAdmin`); una cuenta que no es de administración, tal
    cual."""
    if user is None or isinstance(user, WithoutAdmin) or user["role"] != ADMIN:
        return user
    return WithoutAdmin(dict(user))


def is_admin(user) -> bool:
    """Si la cuenta tiene los poderes de administrador: rol ``admin`` y no actúa con un token que no es de
    administración (:func:`without_admin`)."""
    return user is not None and user["role"] == ADMIN and not isinstance(user, WithoutAdmin)


def role_permissions(cfg: dict, key: str) -> frozenset[str]:
    """Los permisos de un rol: ``admin``, todos; un rol propio (``cfg["roles"]``, core/roles.py), los suyos;
    ``user`` (y uno que ya no existe), los del ajuste ``permissions.user``."""
    if key == ADMIN:
        return ADMIN_PERMISSIONS
    if key == NONE:
        return frozenset()
    custom = (cfg.get("roles") or {}).get(key)
    if custom is not None:
        return frozenset(p for p in custom["permissions"] if p in PERMISSIONS)
    granted = cfg["permissions"]["user"]
    return frozenset(p for p in PERMISSIONS if granted.get(p))


def roles_of(user, cfg: dict) -> list[str]:
    """Los roles de una persona: el suyo y los que le dan sus grupos (``cfg["group_roles"]``), sin repetir."""
    found = [user["role"]]
    group_roles = cfg.get("group_roles") or {}
    for name in sorted(people.groups_of(user)):
        role = group_roles.get(name.lower())
        if role and role != ADMIN and role not in found:     # un grupo nunca hace administrador
            found.append(role)
    return found


def permissions_for(user, cfg: dict) -> frozenset[str]:
    """Lo que puede hacer con los archivos: todo si es administrador (salvo :data:`BY_ROLE_ONLY`, que le dan los
    roles de sus grupos); si no, lo de su rol más lo de los roles de sus grupos."""
    if user is None:
        return frozenset()
    if user["role"] == ADMIN:   # también con un token que no es de administración: sus archivos, igual
        extra: set[str] = set()
        for key in roles_of(user, cfg)[1:]:
            extra |= role_permissions(cfg, key) & set(BY_ROLE_ONLY)
        return ADMIN_PERMISSIONS | extra
    found: set[str] = set()
    for key in roles_of(user, cfg):
        found |= role_permissions(cfg, key)
    return frozenset(found)


def default_role(cfg: dict) -> str:
    """El rol de las cuentas nuevas (``permissions.default_role``, Acceso → Roles): de serie, Sin permisos (lo
    que puedan hacer se lo dan sus grupos o se les cambia el rol)."""
    return (cfg.get("permissions") or {}).get("default_role") or NONE


def role_label(cfg: dict, key: str) -> str:
    """El nombre de un rol para enseñarlo: los de serie, traducidos; los propios, el suyo; uno que ya no existe,
    su clave."""
    if key in ROLE_LABELS:
        return str(ROLE_LABELS[key])
    custom = (cfg.get("roles") or {}).get(key)
    return custom["label"] if custom else str(key)


def effective_for_root(perms: frozenset[str], root: dict) -> frozenset[str]:
    """En una carpeta de solo lectura únicamente se conservan 'download', 'share' (un enlace para descargar) y
    'quarantine' (descargar para analizar)."""
    return perms & {"download", "share", QUARANTINE} if root.get("read_only") else perms
