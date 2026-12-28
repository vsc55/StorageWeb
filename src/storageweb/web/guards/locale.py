"""El idioma de cada petición: el de la cuenta, el de la sesión, el del navegador o el de serie; y la zona horaria.
"""
from __future__ import annotations

from flask import g, request, session

from ...clock import zone_of
from ...i18n import LOCALES, reset_locale, reset_timezone, set_locale, set_timezone
from ...i18n import normalize as normalize_locale
from ..context import settings, static_request


def select_locale() -> None:
    """Idioma de la petición: preferencia del usuario > elegido en la sesión > navegador > por defecto (un fichero de
    static/ no lo necesita)."""
    if static_request():
        return
    user = g.get("user")
    locale = (normalize_locale(user["locale"]) if user is not None else None) \
        or normalize_locale(session.get("locale")) \
        or request.accept_languages.best_match(LOCALES) \
        or settings()["default_locale"]
    g.locale_token = set_locale(locale)
    g.zone_token = set_timezone(zone_of(settings()))     # las fechas, en la zona de StorageWeb


def reset_request_locale(_exc=None) -> None:
    """Al acabar la petición, deja el idioma y la zona horaria del hilo como estaban: el hilo atiende después a otra
    persona."""
    token = g.pop("locale_token", None)
    if token is not None:
        reset_locale(token)
    zone = g.pop("zone_token", None)
    if zone is not None:
        reset_timezone(zone)
