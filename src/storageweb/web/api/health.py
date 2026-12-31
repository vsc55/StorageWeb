"""Comprobación de salud para Docker, Kubernetes o balanceadores: GET /healthz (sin sesión, así que sin la versión:
servirle a cualquiera la versión le ayuda a buscar vulnerabilidades; está en /metrics y en Sistema → Información).

Barata a propósito (se pide cada pocos segundos): solo que la base de datos contesta. Lo que no se arregla
reiniciando (el disco lleno, una ubicación remota caída) no va aquí: lo avisan el Resumen y /metrics.

Mientras se restaura una copia, ``{"status": "restoring"}`` con un 200 (y sin tocar la base de datos, que se está
escribiendo): el proceso está vivo y no hay que reiniciarlo a mitad (``guards.maintenance_gate`` la deja pasar)."""
from __future__ import annotations

from flask import Blueprint

from ...core import backups
from ...db.types import DatabaseError
from ...db.connection import ping
from ..context import get_db
from . import json_api

bp = Blueprint("health", __name__)
json_api(bp)


@bp.route("/healthz")
def healthz():
    if backups.restoring():
        return {"status": "restoring"}
    try:
        ping(get_db())
    except DatabaseError:
        return {"status": "error", "detail": "database"}, 503
    return {"status": "ok"}
