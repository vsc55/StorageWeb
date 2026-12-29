"""Comprobar lo del arranque: el servidor, la sesión, la clave, la carpeta de datos y la base de datos.
"""
from __future__ import annotations


from ...i18n import _
from ..defaults import DEFAULTS, DURABILITIES
from ..errors import ConfigError
from .. import checks
from .secret_keys import _check_secret_key
from .values import _int_range, _positive_int, _resolve


def _startup(cfg, base_dir) -> None:
    """El arranque: el servidor, la sesión, la clave, la carpeta de datos y la base de datos (rutas relativas al
    config.json)."""
    cfg["server"]["processes"] = _int_range(cfg["server"]["processes"], 1, 64, "server.processes")
    cfg["server"]["threads"] = _positive_int(cfg["server"]["threads"], "server.threads")
    for key in ("slow_threads", "listing_threads"):
        cfg["server"][key] = _int_range(cfg["server"][key], 0, 1000, f"server.{key}")
    for key in ("jobs_at_once", "searches_at_once"):
        cfg["server"][key] = _int_range(cfg["server"][key], 1, 100, f"server.{key}")
    cfg["server"]["max_request_mb"] = _positive_int(cfg["server"]["max_request_mb"], "server.max_request_mb")
    cfg["server"]["stop_seconds"] = _int_range(cfg["server"]["stop_seconds"], 0, 80, "server.stop_seconds")
    instance = str(cfg["server"].get("id") or "").strip()
    if instance and not checks.SERVER_ID_RE.fullmatch(instance):
        raise ConfigError(_("server.id must have between 8 and 64 letters, digits, «.», «_» or «-»"),
                          "server.id")
    cfg["server"]["id"] = instance
    cfg["session"]["idle_hours"] = _positive_int(cfg["session"]["idle_hours"], "session.idle_hours")
    cfg["session"]["max_hours"] = _int_range(cfg["session"].get("max_hours", DEFAULTS["session"]["max_hours"]), 0,
                                             8760, "session.max_hours")
    _check_secret_key(cfg.get("secret_key"), "secret_key")
    data_dir = _resolve(base_dir, cfg["data_dir"])
    cfg["data_dir"] = str(data_dir)
    if cfg["durability"] not in DURABILITIES:
        raise ConfigError(_("durability must be one of: %(options)s", options=", ".join(DURABILITIES)), "durability")
    cfg["database"] = str(_resolve(base_dir, cfg.get("database") or str(data_dir / "storageweb.db")))
