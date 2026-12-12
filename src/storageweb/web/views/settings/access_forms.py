"""Lo que se lee de los formularios de las páginas de ajustes de la zona Acceso (carpetas personales, cuotas, enlaces
para compartir): cada uno devuelve el dict parcial que guarda common.save_partial."""
from __future__ import annotations

from flask import request

from ....i18n import _
from .common import checked, form_int


def _storage() -> dict:
    return {"storage": {
        "home_location": request.form.get("home_location", "").strip(),
        "home_template": request.form.get("home_template", "").strip(),
        "home_location_template": request.form.get("home_location_template", "").strip(),
        "create_home": checked("create_home"),
    }}


def _quotas() -> dict:
    return {"storage": {
        "home_quota_mb": form_int("home_quota_mb", "storage.home_quota_mb", _("Quota of personal folders (MB)")),
        "quota_enforce": checked("quota_enforce"),
        "quota_warn_percent": form_int("quota_warn_percent", "storage.quota_warn_percent",
                                       _("Warn from (percent of the quota)")),
    }}


def _sharing() -> dict:
    return {"sharing": {
        "links": checked("sharing_links"),
        "default_days": form_int("sharing_default_days", "sharing.default_days", _("Days a link lasts by default")),
        "max_days": form_int("sharing_max_days", "sharing.max_days", _("Days a link can last at most")),
        "require_password": checked("sharing_require_password"),
        "upload_links": checked("sharing_upload_links"),
        "keep_days": form_int("sharing_keep_days", "sharing.keep_days", _("Keep removed or expired links (days)")),
        "history_days": form_int("sharing_history_days", "sharing.history_days",
                                 _("Keep the history of the links (days)")),
    }}


# Página → lo que se lee de su formulario (forms.PARSERS los junta)
PARSERS = {"storage": _storage, "quotas": _quotas, "sharing": _sharing}
