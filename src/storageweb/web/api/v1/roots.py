"""API v1: las carpetas de StorageWeb de cada persona (la personal, ``home``, y las compartidas que ve), con
sus permisos.

    GET    /api/v1/roots                            mis carpetas de StorageWeb
"""
from __future__ import annotations

from flask import g

from ....core import storage
from ...context import settings
from ...guards import root_perms
from .common import bp


@bp.route("/roots")
def roots():
    return {"roots": [{"key": r["key"], "address": r["address"], "label": str(r["label"]), "read_only": bool(r["read_only"]),
                       "permissions": sorted(root_perms(r))} for r in storage.available_roots(g.user, settings())]}
