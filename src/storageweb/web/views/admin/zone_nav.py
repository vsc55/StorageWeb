"""Plegar o desplegar el menú de cada zona de la administración: ``POST /admin/zone-nav`` (``admin.zone_nav``,
``{"folded": true}``: icono y nombre corto; static/js/admin/zone-nav.js). Se guarda en la cuenta (users.ui_prefs
«zone_nav»), para todas las zonas y la próxima vez.
"""
from __future__ import annotations

from flask import g, jsonify, request

from ....core import people
from ...context import get_db
from ...guards import admin_required
from . import bp


@bp.post("/zone-nav")
@admin_required
def zone_nav():
    """Plegar o desplegar el menú de la zona (``{"folded": true}``: icono y nombre corto; admin/zone-nav.js). Se guarda
    en la cuenta (users.ui_prefs «zone_nav»), para todas las zonas y la próxima vez."""
    folded = bool((request.get_json(silent=True) or {}).get("folded"))
    people.set_ui_pref(get_db(), g.user, "zone_nav", "short" if folded else None)
    return jsonify(ok=True, folded=folded)
