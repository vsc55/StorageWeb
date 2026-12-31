"""Escribir un archivo con el cuerpo de la petición en una ruta exacta: el ``PUT`` de la unidad de red (WebDAV) y el
de la API (``PUT /api/v1/content/…``).

Quien llama comprueba la ruta y el nombre, y da ``allowed``: lo que depende de lo que haya en el destino (los
permisos, las condiciones de la petición…), que se mira antes de recibirlo y otra vez justo antes de guardar. Aquí: el
tamaño máximo por archivo, el sitio en la cuota (reservado con el ``Content-Length`` y ajustado a lo recibido), el
espacio libre, el temporal junto al destino y guardarlo entero (nadie lo ve a medias), la auditoría y la métrica.
"""
from __future__ import annotations

from collections.abc import Callable

from flask import request

from .. import metrics
from ..core import backends, files, quota
from ..core.audit.details import detail_of
from ..core.uploads import UploadError, check_space
from ..fsutil import COPY_BLOCK
from .context import get_db, settings
from .guards import audit_path, request_via
from .receiving import before_body


class FileTooLarge(Exception):
    """Más grande que ``uploads.max_file_size_mb``."""


class NoSpace(Exception):
    """No cabe en la cuota (``message`` dice por qué) o en el almacenamiento."""

    def __init__(self, message: str | None = None):
        super().__init__(message)
        self.message = message


def _size(entry: backends.Entry | None) -> int:
    return entry.size if entry is not None else 0


def write_body(root: dict, rel: str, entry: backends.Entry | None,
               allowed: Callable[[backends.Entry | None], None]) -> backends.Saved:
    """Guarda el cuerpo de la petición como ``rel`` de ``root``, sustituyendo lo que hubiera (``entry``, o ``None``).
    ``allowed(lo que hay)``, que ya ha dejado pasar a ``entry``, corta la petición si no se puede: si otro cambió el
    archivo mientras se recibía este, se decide con lo que hay ahora. Devuelve lo que había y lo que queda.
    :class:`FileTooLarge`, :class:`NoSpace`, ``files.LockedError`` o ``backends.BackendError``; en todos los
    casos no queda nada a medias."""
    backend = root["backend"]
    files.require_free(get_db(), root, rel, member=entry is None)
    parent = backends.parent_rel(rel)
    length = request.content_length
    limit = settings()["uploads"]["max_file_size_mb"] * 1024 * 1024
    if limit and length and length > limit:
        raise FileTooLarge()
    received = 0
    try:
        with quota.reserve(root, settings(), length or 0, _size(entry)) as room:
            try:
                if length:
                    check_space(backend, parent, length)
            except UploadError as exc:
                raise NoSpace() from exc
            before_body()
            tmp = backend.staging_file(parent)
            try:
                with open(tmp, "wb") as out:
                    while True:
                        block = request.stream.read(COPY_BLOCK)
                        if not block:
                            break
                        received += len(block)
                        if limit and received > limit:
                            raise FileTooLarge()
                        out.write(block)

                def still_allowed(current: backends.Entry | None) -> None:
                    allowed(current)
                    files.require_free(get_db(), root, rel, member=current is None)
                    room.resize(received, _size(current))    # ahora se sabe cuánto es y a qué sustituye
                saved = backend.save(tmp, rel, check=still_allowed)
            finally:
                tmp.unlink(missing_ok=True)
    except quota.QuotaExceeded as exc:
        audit_path("quota_exceeded", root, rel, detail_of(size=max(length or 0, received)))
        raise NoSpace(exc.message) from exc
    audit_path("upload", root, rel, detail_of(size=received))
    metrics.inc("storageweb_upload_bytes_total", received, via=request_via())
    return saved
