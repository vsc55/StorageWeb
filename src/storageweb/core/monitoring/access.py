"""Quién puede leer ``/metrics``: con el token, desde una red permitida o, si no hay ninguno de los dos configurado,
solo desde el propio servidor (``metrics.token``, ``metrics.allowed_networks``)."""
from __future__ import annotations

import hmac
import ipaddress

# Cómo entró una lectura (core/monitoring/reads.py la guarda así): con el token, por una red permitida o desde el propio
# servidor (sin token ni redes configurados)
WAYS = ("token", "network", "local")


def enabled(cfg: dict) -> bool:
    return bool(cfg.get("metrics", {}).get("enabled"))


def access(cfg: dict, ip: str, bearer: str | None) -> str | None:
    """Cómo entra una lectura desde ``ip`` con ``bearer`` (el token que envía, o None): uno de :data:`WAYS`, o None si
    no puede leerlas."""
    settings = cfg["metrics"]
    if settings["token"] and bearer and hmac.compare_digest(bearer.encode(), settings["token"].encode()):
        return "token"
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if settings["allowed_networks"]:
        return "network" if any(addr in ipaddress.ip_network(net) for net in settings["allowed_networks"]) else None
    return "local" if not settings["token"] and addr.is_loopback else None


def allowed(cfg: dict, ip: str, bearer: str | None) -> bool:
    """Si se pueden leer las métricas (:func:`access`)."""
    return access(cfg, ip, bearer) is not None


def refusal(bearer: str | None) -> str:
    """Por qué se rechazó una lectura: ``token_invalid`` (envió uno que no vale) o ``network_not_allowed``."""
    return "token_invalid" if bearer else "network_not_allowed"


def who_can(cfg: dict) -> str:
    """Quién puede leerlas con lo configurado: ``token_or_networks``, ``token``, ``networks`` o ``local``."""
    settings = cfg["metrics"]
    if settings["token"] and settings["allowed_networks"]:
        return "token_or_networks"
    if settings["token"]:
        return "token"
    return "networks" if settings["allowed_networks"] else "local"
