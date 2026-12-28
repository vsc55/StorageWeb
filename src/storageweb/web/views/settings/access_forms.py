"""Lo que se lee de los formularios de las páginas de ajustes de la zona Acceso (carpetas personales, cuotas, enlaces
para compartir): cada uno devuelve el dict parcial que guarda common.save_partial."""
from __future__ import annotations

from flask import request

from ....i18n import _
from .common import checked, form_int


def _homes() -> dict:
    return {"storage": {
        "home_enabled": checked("storage_home_enabled"),
        "home_location": request.form.get("storage_home_location", "").strip(),
        "home_template": request.form.get("storage_home_template", "").strip(),
        "home_location_template": request.form.get("storage_home_location_template", "").strip(),
        "create_home": checked("storage_create_home"),
    }}


def _quotas() -> dict:
    return {"quotas": {
        "home_quota_mb": form_int("quotas_home_quota_mb", "quotas.home_quota_mb", _("Quota of personal folders (MB)")),
        "enforce": checked("quotas_enforce"),
        "warn_percent": form_int("quotas_warn_percent", "quotas.warn_percent", _("Warn from (percent of the quota)")),
    }}


def _links() -> dict:
    return {"links": {
        "enabled": checked("links_enabled"),
        "default_days": form_int("links_default_days", "links.default_days", _("Days a link lasts by default")),
        "max_days": form_int("links_max_days", "links.max_days", _("Days a link can last at most")),
        "require_password": checked("links_require_password"),
        "drop_boxes_enabled": checked("links_drop_boxes_enabled"),
    }}


# Página → lo que se lee de su formulario (forms.PARSERS los junta)
PARSERS = {"homes": _homes, "quotas": _quotas, "links": _links}
