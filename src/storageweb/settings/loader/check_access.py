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
    for key in ("enabled", "home_enabled", "counts_quota", "keep_replaced_folders"):
        trash[key] = bool(trash.get(key, DEFAULTS["trash"][key]))
    trash["keep_days"] = _int_range(trash.get("keep_days", 30), 0, 3650, "trash.keep_days")
    trash["max_percent"] = _int_range(trash.get("max_percent", 0), 0, 100, "trash.max_percent")
    trash["max_mb"] = _non_negative_int(trash.get("max_mb", 0) or 0, "trash.max_mb")


def _links(cfg) -> None:
    """Los enlaces para compartir."""
    links = cfg["links"]
    for key in ("enabled", "require_password", "drop_boxes_enabled"):
        links[key] = bool(links.get(key, DEFAULTS["links"][key]))
    links["default_days"] = _int_range(links.get("default_days", 7), 1, 3650, "links.default_days")
    links["max_days"] = _int_range(links.get("max_days", 30), 0, 3650, "links.max_days")
    links["keep_days"] = _int_range(links.get("keep_days", 30), 0, 3650, "links.keep_days")
    links["history_keep_days"] = _int_range(links.get("history_keep_days", 0), 0, 3650, "links.history_keep_days")
    if links["history_keep_days"] and (not links["keep_days"] or links["history_keep_days"] < links["keep_days"]):
        raise ConfigError(_("links.history_keep_days cannot be less than links.keep_days (a link would keep no "
                            "history): 0, or %(num)s or more", num=links["keep_days"] or 1), "links.history_keep_days")
    if links["max_days"] and links["default_days"] > links["max_days"]:
        raise ConfigError(_("links.default_days cannot be more than links.max_days (%(num)s)",
                            num=links["max_days"]), "links.default_days")
