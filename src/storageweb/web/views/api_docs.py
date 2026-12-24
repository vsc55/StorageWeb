"""El explorador de la API, para quien ha iniciado sesión (``security.api_explorer_enabled``; apagado, 404).

    GET /api/v1/docs            la referencia de la API con ejemplos para copiar y «probar» (Scalar, vendorizado)
    GET /api/v1/openapi.yaml    la especificación (``web/api/openapi.yaml``), la que lee el explorador

No son la API (no están en ``openapi.yaml`` ni aceptan tokens): son una página de la web. Lo que se prueba desde ella
va a la API de este mismo servidor con el token que se escriba en el explorador o, sin él, con la propia sesión (el
JavaScript añade ``X-CSRF-Token``): siempre con los permisos de quien prueba.

La página tiene su propia CSP: Scalar mete sus estilos en un ``<style>`` (``style-src 'unsafe-inline'``), pero los
scripts siguen siendo solo los de aquí y las peticiones solo a este servidor (``connect-src 'self'``: ni telemetría,
ni proxy, ni fuentes de fuera, que además se apagan en ``static/js/api-docs.js``).
"""
from __future__ import annotations

from pathlib import Path

from flask import Blueprint, abort, make_response, render_template, send_file

from ..context import settings
from ..guards import login_required

bp = Blueprint("api_docs", __name__)
SPEC = Path(__file__).resolve().parents[1] / "api" / "openapi.yaml"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; frame-ancestors 'none'; "
       "form-action 'self'; base-uri 'self'")


def _enabled() -> None:
    if not settings()["security"]["api_explorer_enabled"]:
        abort(404)


@bp.route("/api/v1/docs")
@login_required
def explorer():
    _enabled()
    rv = make_response(render_template("api_docs.html"))
    rv.headers["Content-Security-Policy"] = CSP
    return rv


@bp.route("/api/v1/openapi.yaml")
@login_required
def spec():
    _enabled()
    rv = send_file(SPEC, mimetype="application/yaml", max_age=0)
    rv.headers["Cache-Control"] = "no-cache"
    return rv
