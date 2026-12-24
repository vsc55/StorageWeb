"""Comprobar los permisos del rol «user» (y el rol de las cuentas nuevas), la papelera y los enlaces para compartir.
"""
from __future__ import annotations

from ...i18n import _
from .. import checks
from ..defaults import DEFAULTS, PERMISSIONS
from ..errors import ConfigError
from .values import _int_range, _non_negative_int


def _permissions(cfg) -> None:
    """Los permisos del rol «user» y el rol de las cuentas nuevas."""
    user_perms = cfg["permissions"].get("user") or {}
    default_role = str(cfg["permissions"].get("default_role") or "none").strip()
    if not checks.is_role_key(default_role):
        raise ConfigError(_("permissions.default_role: %(role)s is not a role", role=repr(default_role)),
                          "permissions.default_role")
    cfg["permissions"] = {"user": {p: bool(user_perms.get(p, False)) for p in PERMISSIONS},
                          "default_role": default_role}


def _trash(cfg) -> None:
    """La papelera."""
    trash = cfg["trash"]
    for key in ("enabled", "home_enabled", "counts_quota", "replaced_folders"):
        trash[key] = bool(trash.get(key, DEFAULTS["trash"][key]))
    trash["keep_days"] = _int_range(trash.get("keep_days", 30), 0, 3650, "trash.keep_days")
    trash["max_percent"] = _int_range(trash.get("max_percent", 0), 0, 100, "trash.max_percent")
    trash["max_mb"] = _non_negative_int(trash.get("max_mb", 0) or 0, "trash.max_mb")


def _sharing(cfg) -> None:
    """Los enlaces para compartir."""
    sharing = cfg["sharing"]
    for key in ("links_enabled", "require_password", "upload_links_enabled"):
        sharing[key] = bool(sharing.get(key, DEFAULTS["sharing"][key]))
    sharing["default_days"] = _int_range(sharing.get("default_days", 7), 1, 3650, "sharing.default_days")
    sharing["max_days"] = _int_range(sharing.get("max_days", 30), 0, 3650, "sharing.max_days")
    sharing["links_keep_days"] = _int_range(sharing.get("links_keep_days", 30), 0, 3650, "sharing.links_keep_days")
    sharing["history_keep_days"] = _int_range(sharing.get("history_keep_days", 0), 0, 3650, "sharing.history_keep_days")
    if sharing["history_keep_days"] and (not sharing["links_keep_days"] or sharing["history_keep_days"] < sharing["links_keep_days"]):
        raise ConfigError(_("sharing.history_keep_days cannot be less than sharing.links_keep_days (a link would keep no "
                            "history): 0, or %(num)s or more", num=sharing["links_keep_days"] or 1), "sharing.history_keep_days")
    if sharing["max_days"] and sharing["default_days"] > sharing["max_days"]:
        raise ConfigError(_("sharing.default_days cannot be more than sharing.max_days (%(num)s)",
                            num=sharing["max_days"]), "sharing.default_days")
