"""Enviar un archivo de cualquier almacenamiento con soporte de rangos (lo usan el explorador y WebDAV).

De cualquier almacenamiento (el disco del servidor, S3, SMB, SFTP…), un archivo abierto con ``seek`` y el tamaño
conocido, para que ``Range`` funcione igual (reanudar descargas, vídeo). Los del disco los manda Waitress sin ocupar un
hilo (``transfers.py``); los demás, y los ZIP, sí ocupan uno mientras se envían, y piden sitio antes
(:func:`take_place`, ``core/slots.py``) para no dejar a la web sin ninguno.

Como **adjunto** y con ``Content-Security-Policy: sandbox``: un HTML o un SVG subido por un usuario nunca se
ejecuta en el origen de StorageWeb aunque se abra en el navegador. El visor (``files.inline``) sirve imágenes, PDF,
vídeo y audio **en línea**, pero siempre con el tipo que decide él (``mimetype``), nunca el del archivo.
"""
from __future__ import annotations

import json
import mimetypes
import time
import weakref
from collections.abc import Iterable
from datetime import datetime, timezone
from urllib.parse import quote

from flask import Flask, Response, abort, g, request, send_file, stream_with_context, url_for
from werkzeug.exceptions import RequestedRangeNotSatisfiable

from .. import metrics, workload
from ..core import backends, slots
from ..core import files as files_core
from ..i18n import _l
from ..text import csv_text
from . import transfers
from .context import close_db
from .errors import ServerBusy, storage_failed

SANDBOX = "sandbox"
RETRY_SECONDS = 10       # cuándo se le dice que vuelva a quien no encuentra sitio


def init_downloads(app: Flask) -> None:
    """Cuántas descargas lentas y carpetas grandes a la vez (``server.slow_threads`` y ``server.listing_threads``), y
    soltar el sitio de cada descarga al acabar."""
    slots.configure(app.config["SW"]["server"])
    app.before_request(_begin)
    app.teardown_request(_end)


def _begin() -> None:
    g.place = slots.begin(_who)


def _end(_exc: BaseException | None = None) -> None:
    place = g.pop("place", None)
    if place is not None:
        slots.end(place)


def _who() -> str:
    from .guards import client_ip  # noqa: PLC0415 (guards importa este módulo)
    user = g.get("user")
    return f"user {user['id']}" if user else f"ip {client_ip()}"


def take_place() -> None:
    """Aparta sitio para lo que va a ocupar un hilo mientras se envía; 503 si no queda. Se lo queda la respuesta
    (:func:`_keep_place`) o, si no llega a haberla, se suelta al acabar la petición. Pedirlo dos veces es pedirlo una:
    quien cuenta las descargas (un enlace con un máximo) lo aparta antes de contar."""
    place = slots.here()
    if place is None:
        return
    try:
        place.take(long=True)
    except slots.NoSlotError as exc:
        raise ServerBusy(exc.message, retry_after=RETRY_SECONDS) from exc


def take_place_for(root: dict, rel: str) -> None:
    """:func:`take_place` si descargar ese archivo va a ocupar un hilo: no está en el disco del servidor."""
    if root["backend"].local_path(rel) is None:
        take_place()


def _keep_place(rv: Response) -> None:
    """El sitio pasa a ser de ``rv`` y se suelta cuando se ha enviado entera o quien descarga se va. La petición acaba
    antes: Flask la da por terminada al empezar a enviar."""
    place = slots.here()
    slot = place.hand_over() if place is not None else None
    if slot is None:
        return

    def until_sent(body):
        try:
            yield from body
        finally:
            slot.release()
    rv.response = until_sent(rv.response)
    rv.call_on_close(slot.release)                   # si no se llega a empezar a enviar
    weakref.finalize(rv, slot.release)               # o si se descarta por un fallo


def guarded(body, guard):
    """Los trozos de ``body`` mientras ``guard()`` (si lo hay) no diga que hay que parar (lo pregunta cada
    ``transfers.CHECK_SECONDS``): una descarga de horas no sigue saliendo si a mitad se desactiva la cuenta o se
    pierde el acceso. Al cortar, la conexión se cierra antes de enviar todo lo anunciado (``Content-Length``)
    y el cliente sabe que no la tiene entera. Siempre cierra ``body`` (el archivo).

    La conexión con la base de datos se devuelve antes de empezar y después de cada pregunta: con unas pocas descargas
    de horas no quedaría ninguna para los demás."""
    last = time.monotonic()
    try:
        close_db()
        for chunk in body:
            if guard is not None and time.monotonic() - last >= transfers.CHECK_SECONDS:
                last = time.monotonic()
                reason = guard()
                if reason:
                    guard.cut(reason)
                    return
                close_db()
            yield chunk
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()


def send_entry(root: dict, rel: str, entry, *, headers_only: bool = False, mimetype: str | None = None,
               csp: str = SANDBOX, guard=None, analysis: bool = False):
    """Respuesta con el archivo ``rel`` de ``root`` (``entry`` = su ``Entry``). ``headers_only``: solo cabeceras.

    Con ``mimetype``, en línea (no como adjunto) y con ese tipo; ``csp`` es la política de la respuesta. Con
    ``guard`` (``guards.transfer_guard``…), se corta a mitad si deja de poder descargarse (:func:`_set_body`). Lo
    bloqueado por Integridad, 423 para todos: todas las descargas pasan por aquí (la web, la unidad de red, la API, los
    enlaces para compartir); ``analysis`` (la descarga de la web) deja pasar a quien puede analizarlo."""
    from .guards import request_via, require_unblocked  # noqa: PLC0415 (guards importa este módulo)
    require_unblocked(root, rel, analysis=analysis)
    if not headers_only and request.method != "HEAD":
        take_place_for(root, rel)
    try:
        fh, size, mtime = root["backend"].open(rel)
    except FileNotFoundError:
        abort(404)
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    rv = send_file(fh, as_attachment=mimetype is None, download_name=entry.name, conditional=False, max_age=0,
                   mimetype=mimetype or mimetypes.guess_file_type(entry.name)[0] or "application/octet-stream")
    rv.content_length = size  # send_file no sabe el tamaño de un archivo ya abierto
    rv.last_modified = datetime.fromtimestamp(mtime, timezone.utc) if mtime else None
    rv.set_etag(etag(entry))                             # la misma versión que publica WebDAV
    try:
        rv = rv.make_conditional(request.environ, accept_ranges=True, complete_length=size)
    except RequestedRangeNotSatisfiable:
        fh.close()
        raise
    rv.headers["Content-Security-Policy"] = csp
    if headers_only or request.method == "HEAD" or rv.status_code not in (200, 206):  # un 304 no manda nada
        fh.close()               # en Windows, un archivo abierto no se puede sustituir
        rv.response = []
        return rv
    metrics.inc("storageweb_download_bytes_total", rv.content_length or 0, via=request_via())
    _set_body(rv, fh, guard, on_disk=root["backend"].local_path(rel) is not None)
    return rv


def _set_body(rv: Response, fh, guard, *, on_disk: bool) -> None:
    """El cuerpo de ``rv`` (``fh``), vigilado con ``guard`` (si lo hay) mientras se envía. Uno del disco, si el servidor
    sabe mandarlo solo (Waitress; el de desarrollo no), se le da entero y el hilo queda libre; los demás se leen aquí,
    trozo a trozo: Waitress los leería en el hilo de la red, y todos esperarían a esa ubicación."""
    wrapper = request.environ.get("wsgi.file_wrapper")
    if not on_disk or wrapper is None:
        workload.only_reads()
        rv.response = stream_with_context(guarded(rv.response, guard))
        rv.direct_passthrough = False                # con él, el servidor no avisa a ``rv`` al acabar
        _keep_place(rv)
        return
    if guard is None:
        return
    if rv.status_code == 206:
        fh.seek(rv.content_range.start)                  # hasta dónde, lo dice Content-Length
    rv.response = wrapper(transfers.watch(fh, guard))
    rv.direct_passthrough = True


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
    from .guards import require_unblocked  # noqa: PLC0415
    for root, rel in items:
        require_unblocked(root, rel, is_dir=True)
    take_place()
    body = guarded(files_core.zip_stream(cfg, items), guard)
    workload.only_reads()
    rv = attachment(stream_with_context(body), "application/zip", files_core.zip_name(items))
    _keep_place(rv)
    return rv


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
        body = json.dumps([dict(zip(header, row, strict=True)) for row in rows], ensure_ascii=False, indent=2)
        return attachment(body, "application/json", f"{filename}.json")
    abort(404)

