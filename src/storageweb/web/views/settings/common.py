"""Piezas compartidas por las páginas de ajustes."""
from __future__ import annotations

from flask import g, redirect, request, url_for

from ....core import mfa
from ....i18n import _
from ....settings import ConfigError, merge_overrides, runtime_view
from ...context import get_db, invalidate_settings, network_diagnosis, runtime, settings
from ...forms import back, checked, split_list  # noqa: F401  (las usan los módulos de ajustes)


def form_int(name: str, field: str, label: str) -> int:
    """Número del formulario; :class:`ConfigError` (junto al campo ``field``) si no lo es."""
    if name not in request.form and runtime().lock_of(field):
        return 0  # campo bloqueado (desactivado en el formulario): no se guarda
    try:
        return int(request.form.get(name, ""))
    except ValueError as exc:
        raise ConfigError(_("%(field)s must be a number", field=label), field) from exc


def save_partial(partial_builder, strict: bool = False, actor: str | None = None) -> tuple[dict | None, ConfigError | None]:
    """Combina lo del formulario con los ajustes efectivos, valida y guarda. Devuelve (vista, error).

    Los campos bloqueados (config.json o entorno) no se guardan. Con ``strict`` (cambios hechos por
    código: logo, Entra ID…) intentar cambiar uno es un error en vez de ignorarse. ``actor``: quién lo guarda
    si no es el usuario de la petición (``system`` al entrar con SSO).
    """
    draft = None
    try:
        base = runtime_view(settings())  # lo que había en pantalla: solo se guarda lo que cambia sobre esto
        draft = merge_overrides(base, partial_builder())
        if actor is None:
            _own_second_step(base, draft)
        runtime().save(get_db(), draft, actor or g.user["username"], strict=strict, base=base)
    except ConfigError as exc:
        return draft, exc
    invalidate_settings()
    return draft, None


def _own_second_step(base: dict, draft: dict) -> None:
    """Hacer obligatoria la verificación en dos pasos para quien la guarda, que no la tiene: primero la suya. Si no,
    su sesión se cerraría al momento (``guards._session_over``) y tendría que configurarla al entrar otra vez."""
    policy = (draft.get("security") or {}).get("mfa_required")
    if g.get("user") is None or policy == (base.get("security") or {}).get("mfa_required"):
        return
    if mfa.required({"security": {"mfa_required": policy}}, g.user) and not mfa.enrolled(get_db(), g.user):
        raise ConfigError(_("Set up your own two-step verification first (My profile → Security): this policy would "
                            "require it of you too."), "security.mfa_required")


def network_context(cfg: dict) -> dict:
    return network_diagnosis(cfg)


def to_section(name: str, anchor: str = "", **args):
    """Vuelve a la página de ajustes ``name`` (``#anchor``: una pestaña o un apartado)."""
    return redirect(url_for("settings.section", name=name, **args) + (f"#{anchor}" if anchor else ""))

