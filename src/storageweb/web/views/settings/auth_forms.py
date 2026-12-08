"""Página «Inicio de sesión»: una tarjeta por método (``providers.AuthMethod``), sin saber cuáles hay.

Cada método se pinta con ``admin/settings/auth/<método>.html`` (o, si no tiene, con
``_generic.html``, que muestra los campos de su configuración) y su formulario se lee con:

- el lector que registre su módulo web con :func:`form_parser` (Entra ID: ``entra.py``), o
- el genérico, que sale de sus valores por defecto: casillas para los booleanos, listas separadas por
  comas, números y textos (``<método>_<campo>`` en el formulario; un secreto vacío se conserva).

:func:`page_context` añade variables para su tarjeta (estado de la comprobación, caducidad…).
"""
from __future__ import annotations

from collections.abc import Callable

from flask import request

from .... import providers
from ....core.mfa import webauthn
from ....core import mfa, people
from ....i18n import _, _l
from ....settings.errors import ConfigError
from ....providers import AuthMethod
from ....settings.defaults import MFA_POLICIES
from ...context import get_db, settings
from .common import checked, form_int, split_list

_PARSERS: dict[str, Callable[[AuthMethod], dict]] = {}
_CONTEXTS: dict[str, Callable[[dict], dict]] = {}


def form_parser(key: str):
    """Registra ``fn(method) -> dict`` como lector del apartado ``auth.<key>`` del formulario."""
    def decorate(fn):
        _PARSERS[key] = fn
        return fn
    return decorate


def page_context(key: str):
    """Registra ``fn(cfg) -> dict`` con variables para la tarjeta del método."""
    def decorate(fn):
        _CONTEXTS[key] = fn
        return fn
    return decorate


def existing_role(role: str, field: str) -> str:
    """Desde la web, solo roles que existen (los de serie o uno propio de Acceso → Roles). En config.json basta la
    forma de una clave: allí no se pueden mirar (si no existe, al entrar cuenta como Usuario)."""
    from ....core import roles  # noqa: PLC0415
    if not roles.exists(get_db(), role):
        raise ConfigError(_("Invalid role: %(role)s", role=role), field)
    return role


def role_mappings_from_form(key: str, path: str) -> dict:
    """``{grupo: rol}`` de las filas del mapeo de un método (``<key>_mapping_group`` / ``<key>_mapping_role``; Entra
    ID, por compatibilidad, ``mapping_group``/``mapping_role``), solo con roles que existen."""
    prefix = "" if key == "entraid" else f"{key}_"
    f = request.form
    return {grp.strip(): existing_role(role, path)
            for grp, role in zip(f.getlist(f"{prefix}mapping_group"), f.getlist(f"{prefix}mapping_role")) if grp.strip()}


def generic_parser(method: AuthMethod) -> dict:
    """Lee los campos de primer nivel del método a partir del tipo de su valor por defecto. El mapeo de grupos a roles
    (``role_mappings``, como en Entra ID) sale de sus filas; ``default_role``, solo un rol que exista."""
    secrets = set(method.config.secrets)
    out = {}
    for name, default in method.config.defaults.items():
        field = f"{method.key}_{name}"
        if name == "role_mappings" and isinstance(default, dict):
            out[name] = role_mappings_from_form(method.key, f"auth.{method.key}.role_mappings")
            continue
        if name == "default_role" and request.form.get(field, "").strip():
            out[name] = existing_role(request.form.get(field, "").strip(), f"auth.{method.key}.default_role")
            continue
        if isinstance(default, bool):
            out[name] = checked(field)
        elif isinstance(default, list):
            out[name] = split_list(request.form.get(field, ""))
        elif isinstance(default, int):
            out[name] = form_int(field, f"auth.{method.key}.{name}", str(method.config.fields[name].label or name))
        elif isinstance(default, str):
            value = request.form.get(field, "").strip()
            if name in secrets and not value:
                continue  # secreto vacío: se conserva el guardado
            out[name] = value or default
        # los diccionarios y demás no se editan con el formulario genérico
    return out


def _shown(method: AuthMethod, cfg: dict) -> bool:
    """Si su tarjeta tiene campos: no la de un método que no puede funcionar aquí y no está activado."""
    return not (method.unavailable() and not cfg["auth"].get(method.key, {}).get("enabled"))


def parse() -> dict:
    cfg = settings()
    return {"auth": {m.key: _PARSERS.get(m.key, generic_parser)(m) for m in providers.methods() if _shown(m, cfg)},
            # La política de la verificación en dos pasos va en esta página (es del inicio de sesión)
            "security": {"mfa_required": request.form.get("mfa_required", "off"), "passkeys": checked("passkeys"),
                         "passkey_login": checked("passkey_login"),
                         # Formas de entrar: el orden, arrastrando las filas (admin/signin.js); vacío = el de serie
                         "login_order": split_list(request.form.get("login_order", ""))}}


MFA_POLICY_LABELS = dict(zip(MFA_POLICIES, (_l("Nobody: optional for everyone"), _l("Administrators"),
                                            _l("All accounts that sign in with a password"))))


def context(cfg: dict) -> dict:
    password_methods = [m.key for m in providers.methods() if m.password and not m.sso]
    with_password = [u for u in people.list_all(get_db(), status="active") if u["source"] in password_methods]
    enrolled = mfa.enrolled_ids(get_db())
    ctx: dict = {"auth_methods": providers.methods(), "mfa_policies": list(MFA_POLICY_LABELS.items()),
                 "passkey_rp": webauthn.scope_from(cfg["network"].get("public_url", ""))[0],
                 "mfa_counts": {"total": len(with_password),
                                "enrolled": sum(1 for r in with_password if r["id"] in enrolled)}}
    for method in providers.methods():
        if method.key in _CONTEXTS:
            ctx.update(_CONTEXTS[method.key](cfg))
    return ctx
