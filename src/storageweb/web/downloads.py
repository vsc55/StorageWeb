"""Enviar un archivo de cualquier almacenamiento con soporte de rangos (lo usan el explorador y WebDAV).

En el disco del servidor, ``send_file`` con la ruta. En S3, SMB, SFTP… un fichero remoto con ``seek``
y el tamaño conocido, para que ``Range`` funcione igual (reanudar descargas, vídeo).

Como **adjunto** y con ``Content-Security-Policy: sandbox``: un HTML o un SVG subido por un usuario nunca se
ejecuta en el origen de StorageWeb aunque se abra en el navegador. El visor (``files.inline``) sirve imágenes, PDF,
vídeo y audio **en línea**, pero siempre con el tipo que decide él (``mimetype``), nunca el del archivo.
"""
from __future__ import annotations

import json
import mimetypes
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from urllib.parse import quote

from flask import Response, abort, request, send_file, stream_with_context, url_for

from .. import metrics
from ..core import backends
from ..core import files as files_core
from ..i18n import _l
from ..text import csv_text

SANDBOX = "sandbox"
CHECK_SECONDS = 30.0   # cada cuánto se vuelve a comprobar, mientras se envía, que se puede seguir (ver guarded)


def guarded(body, guard):
    """Los trozos de ``body`` mientras ``guard()`` no diga que hay que parar (lo pregunta cada
    :data:`CHECK_SECONDS`): una descarga de horas no sigue saliendo si a mitad se desactiva la cuenta o se pierde el
    acceso. Al cortar, la conexión se cierra antes de enviar todo lo anunciado (``Content-Length``) y el cliente
    sabe que no la tiene entera. Siempre cierra ``body`` (el archivo)."""
    last = time.monotonic()
    try:
        for chunk in body:
            if time.monotonic() - last >= CHECK_SECONDS:
                last = time.monotonic()
                reason = guard()
                if reason:
                    guard.cut(reason)
                    return
            yield chunk
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()


def send_entry(root: dict, rel: str, entry, *, headers_only: bool = False, mimetype: str | None = None,
               csp: str = SANDBOX, guard=None, analysis: bool = False):
    """Respuesta con el archivo ``rel`` de ``root`` (``entry`` = su ``Entry``). ``headers_only``: solo cabeceras.

    Con ``mimetype``, en línea (no como adjunto) y con ese tipo; ``csp`` es la política de la respuesta. Con
    ``guard`` (``guards.transfer_guard``…), se corta a mitad si deja de poder descargarse (:func:`guarded`). Lo
    bloqueado por Integridad, 423 para todos: todas las descargas pasan por aquí (la web, la unidad de red, la API, los
    enlaces para compartir); ``analysis`` (la descarga de la web) deja pasar a quien puede analizarlo."""
    from .guards import request_via, require_unblocked  # noqa: PLC0415 (guards importa este módulo)
    require_unblocked(root, rel, analysis=analysis)
    local = root["backend"].local_path(rel)
    inline = mimetype is not None
    if local is not None:
        rv = send_file(local, as_attachment=not inline, download_name=local.name, conditional=True, max_age=0,
                       etag=etag(entry), mimetype=mimetype)  # la misma versión que publica WebDAV
    else:
        try:
            fh, size, mtime = root["backend"].open(rel)
        except FileNotFoundError:
            abort(404)
        except backends.BackendError as exc:
            abort(502, description=exc.message)
        rv = send_file(fh, as_attachment=not inline, download_name=entry.name, conditional=False, max_age=0,
                       mimetype=mimetype or mimetypes.guess_type(entry.name)[0] or "application/octet-stream")
        rv.content_length = size  # send_file no sabe el tamaño de un fichero que no está en disco
        rv.last_modified = datetime.fromtimestamp(mtime, timezone.utc) if mtime else None
        rv.set_etag(etag(entry))
        rv = rv.make_conditional(request.environ, accept_ranges=True, complete_length=size)
    rv.headers["Content-Security-Policy"] = csp
    if headers_only:
        rv.response = []
    elif rv.status_code in (200, 206):  # un 304 no manda nada
        metrics.inc("storageweb_download_bytes_total", rv.content_length or 0,
                    via=request_via())
        if guard is not None:
            rv.response = stream_with_context(guarded(rv.response, guard))
    return rv


def etag(entry) -> str:
    """Identificador de versión: cambia si cambian el tamaño o la fecha (en milisegundos)."""
    return f"{int(entry.mtime * 1000)}-{entry.size}"


def attachment(body, mimetype: str, filename: str) -> Response:
    """Una respuesta para guardar (``attachment``): el nombre en ASCII para los navegadores viejos y en UTF-8
    (RFC 5987) para los demás; aislada (``sandbox``) y sin guardar en cachés. ``body``: texto, bytes o un
    generador."""
    fallback = "".join(c if c.isascii() and c.isprintable() and c not in '"\\' else "_" for c in filename)
    rv = Response(body, mimetype=mimetype)
    rv.headers["Content-Disposition"] = f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"
    rv.headers["Content-Security-Policy"] = SANDBOX
    rv.headers["Cache-Control"] = "no-store"
    return rv


def zip_response(cfg: dict, items: list[tuple[dict, str]], guard=None) -> Response:
    """Carpetas y archivos (``(raíz, ruta)``) como un ZIP que se va generando mientras se descarga; con ``guard``,
    se corta a mitad si deja de poder descargarse (:func:`guarded`). Si algo de dentro está bloqueado por Integridad,
    423 (no se descarga a medias)."""
    from .guards import request_via, require_unblocked  # noqa: PLC0415
    for root, rel in items:
        require_unblocked(root, rel, is_dir=True)
    body = files_core.zip_stream(cfg, items)
    if guard is not None:
        body = guarded(body, guard)
    return attachment(stream_with_context(body), "application/zip", files_core.zip_name(items))


def csv_response(header: list[str], rows: Iterable[list], filename: str) -> Response:
    """Una tabla en CSV para descargar, con BOM para que Excel respete los acentos y sin fórmulas
    (``text.csv_text``)."""
    return attachment(csv_text(header, rows), "text/csv; charset=utf-8", filename)


# Los formatos de una tabla para el desplegable «Exportar» (``_ui.export_menu``): CSV y JSON. La nota de JSON la da
# cada lista (qué es cada elemento: «cada regla», «cada suceso»)
EXPORT_FORMATS = ("csv", "json")


def export_options(endpoint: str, json_hint, **args) -> list[dict]:
    """Las opciones del desplegable Exportar de una tabla: ``url_for(endpoint, format=…, **args)`` de cada formato,
    con su nombre y para qué sirve."""
    hints = {"csv": _l("For Excel or a spreadsheet"), "json": json_hint}
    return [{"url": url_for(endpoint, format=fmt, **args), "label": fmt.upper(), "hint": hints[fmt]}
            for fmt in EXPORT_FORMATS]


def table_response(fmt: str, header: list[str] | tuple, rows: Iterable[list], filename: str) -> Response:
    """Una tabla para descargar en ``fmt`` (CSV, o JSON: una lista de objetos con las columnas de ``header``);
    ``filename`` sin la extensión. Un sí o no va como ``true``/``false`` en JSON y como 1/0 en CSV. Un formato desconocido, 404."""
    if fmt == "csv":
        rows = ([int(cell) if isinstance(cell, bool) else cell for cell in row] for row in rows)
        return csv_response(list(header), rows, f"{filename}.csv")
    if fmt == "json":
        body = json.dumps([dict(zip(header, row)) for row in rows], ensure_ascii=False, indent=2)
        return attachment(body, "application/json", f"{filename}.json")
    abort(404)

