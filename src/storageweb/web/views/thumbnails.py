"""Las miniaturas de las imágenes (``/thumb/<address>/<path>?v=<mtime>``, ``files.thumbnail``: core/preview/thumbnails),
con el permiso de descarga y sin auditoría (las pide el explorador al verlas, static/js/files/thumbs.js).

Es una ruta del blueprint ``files``: ``files.py`` importa este módulo al final.
"""
from __future__ import annotations

from flask import Response, abort, send_file

from ...core.preview import thumbnails
from ..context import settings
from ..downloads import SANDBOX
from ..guards import login_required
from .files import _file, bp


@bp.route("/thumb/<address>/<path:path>")
@login_required
def thumbnail(address, path):
    """La miniatura de una imagen (``core/preview/thumbnails``) para el explorador. Con permiso de descargar, como el archivo.
    La dirección lleva la fecha del archivo (``?v=``): cambia con él, así que el navegador la puede guardar días.
    No se audita (al abrir una carpeta se piden decenas); si no puede haberla, 404 y el explorador deja el icono."""
    r, rel, entry = _file(address, path)
    try:
        path = thumbnails.get(settings(), r, rel, entry)
    except thumbnails.ThumbnailError as exc:
        if exc.busy:
            return Response(exc.message, 503, mimetype="text/plain", headers={"Retry-After": "5"})
        abort(404)
    rv = send_file(path, mimetype=thumbnails.mimetype(), conditional=True, etag=True, max_age=7 * 86400)
    rv.headers["Cache-Control"] = "private, max-age=604800"
    rv.headers["Content-Security-Policy"] = SANDBOX
    rv.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return rv
