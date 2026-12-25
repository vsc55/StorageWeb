"""Escribir un archivo con el cuerpo de la petición en una ruta exacta: el ``PUT`` de la unidad de red (WebDAV) y el
de la API (``PUT /api/v1/content/…``).

Quien llama comprueba la ruta, el nombre y los permisos (subir; y eliminar, si sustituye). Aquí: el tamaño máximo por
archivo, la cuota (antes, con el ``Content-Length``, y al acabar, con lo recibido), el espacio libre, el temporal
junto al destino y ``store`` (nadie ve el archivo a medias), el uso de la cuota, la auditoría y la métrica.
"""
from __future__ import annotations

from flask import request

from .. import metrics
from ..core import backends, quota
from ..core.audit.details import detail_of
from ..core.uploads import UploadError, check_space
from ..fsutil import COPY_BLOCK
from .context import settings
from .guards import audit_path, request_via



class FileTooLarge(Exception):
    """Más grande que ``uploads.max_file_size_mb``."""


class NoSpace(Exception):
    """No cabe en la cuota (``message`` dice por qué) o en el almacenamiento."""

    def __init__(self, message: str | None = None):
        super().__init__(message)
        self.message = message


def _check_quota(root: dict, rel: str, incoming: int, freed: int) -> None:
    try:
        quota.check(root, settings(), incoming, freed)
    except quota.QuotaExceeded as exc:
        audit_path("quota_exceeded", root, rel, detail_of(size=incoming))
        raise NoSpace(exc.message) from exc


def write_body(root: dict, rel: str, old_size: int) -> int:
    """Guarda el cuerpo de la petición como ``rel`` de ``root``, sustituyendo lo que hubiera (``old_size``: lo que
    ocupaba, 0 si no había nada). Devuelve los bytes recibidos. :class:`FileTooLarge`, :class:`NoSpace` o
    ``backends.BackendError``; en todos los casos no queda nada a medias."""
    backend = root["backend"]
    parent = backends.parent_rel(rel)
    length = request.content_length
    limit = settings()["uploads"]["max_file_size_mb"] * 1024 * 1024
    if limit and length and length > limit:
        raise FileTooLarge()
    _check_quota(root, rel, length or 0, old_size)
    try:
        if length:
            check_space(backend, parent, length)
    except UploadError as exc:
        raise NoSpace() from exc
    tmp = backend.staging_file(parent)
    received = 0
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
        # Ahora se sabe cuánto es (sin Content-Length, o si otras subidas a la vez llenaron la carpeta mientras tanto)
        _check_quota(root, rel, received, old_size)
        backend.store(tmp, rel)
    finally:
        tmp.unlink(missing_ok=True)
    audit_path("upload", root, rel, detail_of(size=received))
    quota.record(root, received - old_size)
    metrics.inc("storageweb_upload_bytes_total", received, via=request_via())
    return received
