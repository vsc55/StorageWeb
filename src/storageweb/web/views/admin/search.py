"""El buscador de la administración (Ctrl+K): ``GET /admin/search`` (``admin.search``) da JSON al diálogo
(static/js/search.js) o una página de resultados sin JavaScript. Lo que se busca lo dice web/search.py (las páginas de
nav.py, las acciones y los proveedores de cada vista).
"""
from __future__ import annotations

from flask import jsonify, render_template, request

from ... import search as admin_search
from ...context import get_db, settings
from ...guards import admin_required
from . import bp


@bp.route("/search")
@admin_required
def search():
    """Buscador de la administración: JSON para el diálogo (Ctrl+K) o una página de resultados sin JavaScript."""
    query = request.args.get("q", "").strip()
    results = admin_search.find(query, get_db(), settings())
    if request.args.get("format") == "json":
        return jsonify(query=query, results=results)
    return render_template("admin/search.html", query=query, results=results)
