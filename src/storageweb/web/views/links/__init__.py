"""Enlaces para compartir (``core/links.py``): un blueprint (``links``) y un módulo por página, con sus rutas.

* ``public.py``   — las páginas públicas, sin sesión: ``/s/<token>`` y su descarga, ZIP y buzón.
* ``manage.py``   — las de su dueño, con sesión: crear, cambiar, quitar, los de un archivo («Compartido») y el QR; y
  ``listing_context`` (las listas de *Mi perfil* y de la administración).
* ``activity.py`` — lo que ha pasado con uno (y su CSV).

Aquí, el blueprint, las cabeceras de las públicas (sin «Referer», sin caché, sin indexar) y lo que comparten.
"""
from __future__ import annotations


from flask import Blueprint, request

from ....core import links
from ...context import get_db
from ...guards import client_ip

bp = Blueprint("links", __name__)


@bp.after_request
def _headers(response):
    if (request.endpoint or "").startswith("links.public"):
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def _record(link, event: str, *, path: str | None = None, detail: str | None = None) -> None:
    """Apunta el suceso con la IP y el navegador de esta petición (la trazabilidad del enlace)."""
    links.record(get_db(), link, event, path=path, ip=client_ip(), user_agent=request.user_agent.string,
                 detail=detail)


from . import activity, manage, public  # noqa: E402,F401  (registran sus rutas)
from .manage import listing_context  # noqa: E402,F401  (profile/common y settings/forms)
