"""El rol y los grupos de una cuenta según lo que manda su método al entrar (con contraseña o con un proveedor):
``resolve_role`` (los grupos o App Roles que tienen rol, el de las cuentas nuevas, mantener el que tenía) y las
filas de los grupos que trae.
"""
from __future__ import annotations

from sqlite3 import Connection

from ...providers import AuthMethod, Identity
from .. import groups as group_core
from ..alerts import source
from ..permissions import ADMIN, NONE, USER, default_role


def password_role(cfg: dict, method: AuthMethod, identity: Identity, user) -> tuple[str, str, str]:
    """El rol con el que entra alguien con contraseña: ``(rol, de dónde, grupo)``. De dónde: ``method`` (lo dice el
    método), ``groups`` (su grupo ``grupo`` en ``role_mappings`` del método: PAM, como Entra ID), ``default`` (el de las
    cuentas nuevas o el ``default_role`` del método) o ``account`` (el que ya tenía: sin mapeo, o sin
    ``sync_role_on_login``)."""
    if identity.role:
        return identity.role, "method", ""
    section = method.section(cfg)
    if "role_mappings" not in section:
        return (user["role"], "account", "") if user is not None else (default_role(cfg), "default", "")
    groups = identity.groups or []
    role = resolve_role(section, groups, user["role"] if user is not None else None, fallback=default_role(cfg))
    mappings = {str(k).strip().lower(): v for k, v in (section.get("role_mappings") or {}).items()}
    source = next((g for g in groups if mappings.get(str(g).lower()) == role), "")
    if source:
        return role, "groups", source
    if user is not None and role == user["role"] and not (section.get("sync_role_on_login", True) and mappings):
        return role, "account", ""
    return role, "default", ""


def resolve_role(section: dict, groups: list[str] | set[str], current_role: str | None = None,
                 fallback: str = USER) -> str:
    """Rol para un usuario SSO según ``role_mappings`` de su método.

    * Usuario nuevo: rol mapeado (admin gana a user) o ``default_role``.
    * Usuario existente: si ``sync_role_on_login`` y hay mapeos, se recalcula; si no, se mantiene.
    """
    mappings = section.get("role_mappings") or {}
    # Sin mirar mayúsculas: el mapeo se guarda como se escribió («StorageWeb.User») y el proveedor puede traerlo de otra
    # forma (Entra ID manda los grupos y App Roles en minúsculas: identity_from_claims)
    by_name = {str(key).strip().lower(): role for key, role in mappings.items()}
    # El del método (Entra ID: «Rol de los usuarios nuevos»); vacío, el de las cuentas nuevas de StorageWeb
    default = section.get("default_role") or fallback
    matched = {by_name[g] for g in (str(g).strip().lower() for g in groups) if g in by_name}
    # Administrador gana; si no, un rol propio (el primero por nombre, para que no dependa del orden de los grupos);
    # si no, Usuario; y Sin permisos solo si es lo único que trae. Los permisos de los demás llegan igual si esos
    # grupos de StorageWeb tienen rol (groups.role)
    custom = sorted(r for r in matched if r not in (ADMIN, USER, NONE))
    mapped = next((r for r in (ADMIN, *custom, USER, NONE) if r in matched), None)
    if current_role is None:
        return mapped or default
    if section.get("sync_role_on_login", True) and mappings:
        return mapped or default
    return current_role


def _group_rows(conn: Connection, method: str, section: dict, groups: list[str]) -> list[dict]:
    """Los grupos que trajo el proveedor, para *Probar SSO*: ``{ref, label}`` (su nombre si está dado de alta en
    StorageWeb, si no vacío), ``role`` (el que le da ``role_mappings``) y ``allowed`` (está en ``allowed_groups``)."""
    labels = {str(g["external_id"]).lower(): g["label"] for g in group_core.list_all(conn, source=method)
              if g["external_id"]}
    roles = {str(k).strip().lower(): v for k, v in (section.get("role_mappings") or {}).items()}
    allowed = {str(g).strip().lower() for g in section.get("allowed_groups") or []}
    rows = [{"ref": g, "label": labels.get(str(g).lower(), ""), "role": roles.get(str(g).lower(), ""),
             "allowed": str(g).lower() in allowed} for g in groups]
    # Primero los que dan algo (un rol, la entrada) o están dados de alta; luego los demás
    return sorted(rows, key=lambda r: (not (r["role"] or r["allowed"]), not r["label"], str(r["ref"]).lower()))
