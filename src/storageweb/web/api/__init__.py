"""API JSON. Los errores se devuelven como ``{"error": "..."}`` en vez de páginas HTML."""
from __future__ import annotations

from flask import Blueprint
from werkzeug.exceptions import HTTPException

from ...core.safe_paths import PathError
from ...core.storage import RootNotFound
from ...i18n import _


def json_api(bp: Blueprint) -> Blueprint:
    """Registra en el blueprint manejadores de error que responden en JSON.

    Se aplican también a errores lanzados antes de la vista (p. ej. CSRF en ``before_request``),
    porque Flask elige el manejador según el blueprint de la URL solicitada.
    """
    @bp.errorhandler(HTTPException)
    def _http_error(exc: HTTPException):
        headers = {k: v for k, v in exc.get_headers() if k == "Retry-After"}
        return {"error": exc.description or exc.name}, exc.code, headers

    @bp.errorhandler(PathError)
    @bp.errorhandler(RootNotFound)
    def _not_found(exc):
        return {"error": _("Not found")}, 404

    return bp
