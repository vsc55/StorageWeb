"""Cambiar el idioma: ``POST /locale`` (``auth.change_locale``, el selector de idioma de ``base.html``). Se guarda en
la sesión y, con una cuenta, en ella (``guards.select_locale``: la de la cuenta, luego la de la sesión, luego la del
navegador).

Es una ruta del blueprint ``auth``: ``auth.py`` importa este módulo al final.
"""
from __future__ import annotations

from flask import g, redirect, request, session

from ...core import people
from ...core.audit.details import detail_of
from ...i18n import normalize as normalize_locale
from ..context import get_db
from ..guards import audit_event, safe_next
from .auth import bp


@bp.route("/locale", methods=["POST"])
def change_locale():
    """Cambia el idioma: se guarda en la sesión y, si hay usuario, en su cuenta."""
    locale = normalize_locale(request.form.get("locale"))
    if locale:
        session["locale"] = locale
        if g.get("user") is not None:
            people.update(get_db(), g.user["id"], locale=locale)
        audit_event("preferences_updated", None, detail_of(locale=locale))
    return redirect(safe_next(request.form.get("next")))
