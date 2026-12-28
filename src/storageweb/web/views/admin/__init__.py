"""Administración (solo rol admin): un blueprint, un módulo por tema.

* ``overview`` — Resumen (avisos, tarjetas por zona, tareas frecuentes)
* ``features`` — la vista *Funciones* del Resumen: encender y apagar cada una
* ``search``   — el buscador (Ctrl+K)
* ``zone_nav`` — plegar o desplegar el menú de las zonas
* ``users``    — usuarios: lista y paneles, ficha, acciones en bloque
* ``audit``    — auditoría y exportación CSV
* ``pathpicker`` — el selector de rutas de los campos (Examinar y autocompletado)

Los ajustes están en ``views/settings/``, los grupos en ``views/groups.py`` (la matriz de acceso, en
``views/matrix.py``) y las carpetas compartidas en ``views/access.py``.
"""
from __future__ import annotations

from flask import Blueprint

from ....core import accounts
from ....core.permissions import PERMISSION_LABELS


bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.context_processor
def _labels():
    return {"source_labels": accounts.source_labels(),
            "permission_labels": PERMISSION_LABELS}


from . import audit, features, overview, pathpicker, search, users, zone_nav  # noqa: E402,F401  (registran sus rutas)
