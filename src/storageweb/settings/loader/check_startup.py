"""Comprobar lo del arranque: el servidor, la sesión, la clave, la carpeta de datos y la base de datos.
"""
from __future__ import annotations


from ...i18n import _
from ..defaults import DEFAULTS
from ..errors import ConfigError
from .. import checks
from .secret_keys import _check_secret_key
from .values import _int_range, _positive_int, _resolve


def _startup(cfg, base_dir) -> None:
    """El arranque: el servidor, la sesión, la clave, la carpeta de datos y la base de datos (rutas relativas al
    config.json)."""
    cfg["server"]["max_upload_mb"] = _positive_int(cfg["server"]["max_upload_mb"], "server.max_upload_mb")
    instance = str(cfg["server"].get("instance_id") or "").strip()
    if instance and not checks.SERVER_ID_RE.fullmatch(instance):
        raise ConfigError(_("server.instance_id must have between 8 and 64 letters, digits, «.», «_» or «-»"),
                          "server.instance_id")
    cfg["server"]["instance_id"] = instance
    cfg["session"]["lifetime_hours"] = _positive_int(cfg["session"]["lifetime_hours"], "session.lifetime_hours")
    cfg["session"]["max_hours"] = _int_range(cfg["session"].get("max_hours", DEFAULTS["session"]["max_hours"]), 0,
                                             8760, "session.max_hours")
    _check_secret_key(cfg.get("secret_key"), "secret_key")
    data_dir = _resolve(base_dir, cfg["data_dir"])
    cfg["data_dir"] = str(data_dir)
    cfg["database"] = str(_resolve(base_dir, cfg.get("database") or str(data_dir / "storageweb.db")))
