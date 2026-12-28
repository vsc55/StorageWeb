"""Autenticación contra usuarios del sistema operativo mediante PAM (Linux)."""
from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)

# Simulación para desarrollo: la enciende solo la píldora DEV de ``serve --dev`` (web/devtools/, /_dev/pam), nunca
# la aplicación. Encendida, PAM cuenta como disponible aunque el servidor sea Windows o falte python-pam, y estas
# cuentas responden en vez del sistema: para ver y probar su pestaña, *Probar una cuenta* y la entrada
SIMULATED_ACCOUNTS = {
    "juan": {"password": "demo", "groups": ["users", "developers"]},
    "admin": {"password": "demo", "groups": ["users", "wheel", "sudo"]},
    "invitado": {"password": "demo", "groups": ["guests"]},
}
_simulated = False


def simulate(enabled: bool) -> None:
    """Enciende o apaga la simulación (solo web/devtools/)."""
    global _simulated
    _simulated = bool(enabled)


def simulated() -> bool:
    return _simulated


def _check_simulated(section: dict, username: str, password: str) -> dict:
    account = SIMULATED_ACCOUNTS.get(username)
    if account is None:
        return {"ok": False, "reason": "no_user", "groups": []}
    if password != account["password"]:
        return {"ok": False, "reason": "bad_password", "groups": []}
    groups = sorted(account["groups"])
    allowed = set(section.get("allowed_groups") or [])
    if allowed and not allowed.intersection(groups):
        return {"ok": False, "reason": "not_allowed", "groups": groups}
    return {"ok": True, "reason": "", "groups": groups}


def available() -> bool:
    """Si se puede usar PAM aquí: solo en Linux y con ``python-pam`` instalado (o simulado, en las pruebas y el
    desarrollo)."""
    if _simulated:
        return True
    if sys.platform == "win32":
        return False
    try:
        import pam  # noqa: F401, PLC0415 (python-pam, solo en Linux)
    except ImportError:
        return False
    return True


def check(section: dict, username: str, password: str) -> dict:
    """Comprueba usuario y contraseña con PAM y si está en un grupo permitido, diciendo por qué no:
    ``{"ok", "reason", "groups"}`` con ``reason`` ``unavailable`` (Windows, falta python-pam), ``no_user``,
    ``bad_password`` o ``not_allowed`` (la contraseña vale pero no está en ``allowed_groups``). No mira si PAM está
    encendido: *Probar una cuenta* sirve también antes de encenderlo."""
    if _simulated:
        return _check_simulated(section, username, password)
    if sys.platform == "win32":
        return {"ok": False, "reason": "unavailable", "groups": []}
    try:
        import grp  # noqa: PLC0415 (solo en Linux)
        import pwd  # noqa: PLC0415 (solo en Linux)

        import pam  # noqa: PLC0415 (solo en Linux)
    except ImportError:
        log.error("auth.pam is on but the python-pam package is missing")
        return {"ok": False, "reason": "unavailable", "groups": []}
    try:
        pw = pwd.getpwnam(username)
    except KeyError:
        return {"ok": False, "reason": "no_user", "groups": []}
    if not pam.pam().authenticate(username, password, service=section.get("service", "login")):
        return {"ok": False, "reason": "bad_password", "groups": []}
    groups = {grp.getgrgid(pw.pw_gid).gr_name}
    groups.update(gr.gr_name for gr in grp.getgrall() if username in gr.gr_mem)
    groups = sorted(g.lower() for g in groups)
    allowed = set(section.get("allowed_groups") or [])
    if allowed and not allowed.intersection(groups):
        return {"ok": False, "reason": "not_allowed", "groups": groups}
    return {"ok": True, "reason": "", "groups": groups}


def authenticate(section: dict, username: str, password: str) -> list[str] | None:
    """Devuelve los grupos del SO (en minúsculas) si las credenciales son válidas."""
    if not section.get("enabled"):
        return None
    found = check(section, username, password)
    if found["reason"] == "not_allowed":
        log.warning("Usuario PAM %s no pertenece a allowed_groups", username)
    return found["groups"] if found["ok"] else None


def system_groups() -> list[dict] | None:
    """Los grupos del sistema: ``[{"id", "label", "kind", "count"}]`` (``count`` = cuántas cuentas: las que lo tienen de
    grupo principal y sus miembros), por nombre; ``None`` si no se pueden leer (Windows sin simular)."""
    if _simulated:
        counts: dict[str, int] = {}
        for account in SIMULATED_ACCOUNTS.values():
            for group in account["groups"]:
                counts[group] = counts.get(group, 0) + 1
    else:
        if sys.platform == "win32":
            return None
        import grp  # noqa: PLC0415 (solo en Linux)
        import pwd  # noqa: PLC0415 (solo en Linux)

        by_gid = {}
        for pw in pwd.getpwall():
            by_gid.setdefault(pw.pw_gid, set()).add(pw.pw_name)
        counts = {}
        for gr in grp.getgrall():
            counts[gr.gr_name.lower()] = len(by_gid.get(gr.gr_gid, set()) | set(gr.gr_mem))
    return [{"external_id": name, "label": name, "kind": "group", "count": n} for name, n in sorted(counts.items())]


def system_home(username: str) -> str | None:
    """La carpeta personal de esa cuenta en el sistema, o ``None`` si no existe o no es Linux."""
    if _simulated:                       # (las cuentas de ejemplo no tienen carpeta: la de storage.home_template)
        return None
    if sys.platform == "win32":
        return None
    import pwd  # noqa: PLC0415 (solo en Linux)

    try:
        return pwd.getpwnam(username).pw_dir
    except KeyError:
        return None
