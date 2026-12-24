"""El acceso de los grupos a las carpetas compartidas: el nivel de cada grupo en cada una, las suyas, si está abierta
a todos y cambiarlo (``apply_access``, la matriz de acceso).
"""
from __future__ import annotations

import copy

from ...i18n import _
from ..permissions import ADMIN
from .common import ACCESS_LEVELS, GroupError


def is_member_by_role(user) -> bool:
    return user["role"] == ADMIN


def _refs(group) -> set[str]:
    refs = {group["uid"]}
    if group["external_id"]:
        refs.add(group["external_id"])
    return refs


def share_level(group, share: dict) -> str:
    """Acceso que da el grupo a la carpeta: ``none``, ``read`` o ``write``."""
    refs = _refs(group)
    matched = refs.intersection(share["groups"])
    if not matched:
        return "none"
    if share["read_only"] or matched <= set(share.get("read_only_groups", [])):
        return "read"
    return "write"


def shares_of(group, shares: list[dict]) -> list[dict]:
    result = []
    for share in shares:
        level = share_level(group, share)
        if level != "none":
            result.append({**share, "access_level": level})
    return result


def open_to_everyone(share: dict) -> bool:
    return "*" in share["users"]


def apply_access(shares: list[dict], group, share_uid: str, level: str) -> list[dict]:
    """Copia de ``shares`` con el acceso del grupo a la carpeta ``share_uid`` cambiado."""
    if level not in ACCESS_LEVELS:
        raise GroupError(_("Invalid access level: %(level)s", level=level))
    refs = _refs(group)
    result = copy.deepcopy(shares)
    for share in result:
        if share["uid"] != share_uid:
            continue
        current = [g for g in share["groups"] if g not in refs]
        read_only = [g for g in share.get("read_only_groups", []) if g not in refs]
        if level != "none":
            current.append(group["uid"])
            if level == "read" and not share["read_only"]:
                read_only.append(group["uid"])
        share["groups"] = current
        share["read_only_groups"] = read_only
    return result
