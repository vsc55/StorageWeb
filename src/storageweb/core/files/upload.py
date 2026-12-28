"""Recibir un archivo subido desde un formulario (el explorador, el buzón de un enlace): su nombre, el tamaño máximo,
la cuota y lo oculto; ``UploadRefused`` dice por qué no (``reason``).
"""
from __future__ import annotations

from ...fsutil import MB
from ...i18n import _, format_size
from .. import backends, quota, storage
from ..safe_paths import NameNotAllowed, safe_filename
from .common import FilesError


class UploadRefused(FilesError):
    """Un archivo subido que no se guarda. ``reason``: ``name`` (nombre no válido u oculto), ``too_large``,
    ``quota_exceeded`` o ``write`` (error al escribir: la excepción original va en ``__cause__``); ``name``: el nombre
    limpio (o el recibido, si no valía); ``size``: lo que ocupa (0 si no se llegó a saber)."""

    def __init__(self, message: str, reason: str, name: str, size: int = 0):
        super().__init__(message)
        self.reason, self.name, self.size = reason, name, size


def receive(cfg: dict, root: dict, rel: str, filename: str, save) -> tuple[str, int]:
    """Guarda en la carpeta ``rel`` de ``root`` un archivo subido en un formulario (el explorador, el buzón de un
    enlace): ``save(ruta)`` lo escribe en un temporal local; se comprueban el nombre (``storage.hidden_patterns``), el tamaño
    (``uploads.max_file_size_mb``, 0 = sin límite) y la cuota, y se guarda **sin sobrescribir**
    (``nombre (1).ext``). Devuelve ``(ruta final, tamaño)``; :class:`UploadRefused` si no se guarda (el temporal se
    borra siempre). Quien llama apunta lo guardado (``quota.record``, auditoría)."""
    try:
        name = safe_filename(filename)
        storage.check_visible_name(cfg, backends.join_rel(rel, name))
    except NameNotAllowed as exc:
        raise UploadRefused(exc.message, "name", filename) from exc
    limit = cfg["uploads"]["max_file_size_mb"] * MB
    backend = root["backend"]
    tmp = backend.staging_file(rel)
    size = 0
    try:
        save(tmp)
        size = tmp.stat().st_size
        if limit and size > limit:
            raise UploadRefused(_("It is larger than %(size)s.", size=format_size(limit)), "too_large", name, size)
        quota.check(root, cfg, size)
        final = backend.unique_rel(rel, name)
        backend.store(tmp, final)
    except UploadRefused:
        tmp.unlink(missing_ok=True)
        raise
    except quota.QuotaExceeded as exc:
        tmp.unlink(missing_ok=True)
        raise UploadRefused(exc.message, "quota_exceeded", name, size) from exc
    except (OSError, backends.BackendError) as exc:
        tmp.unlink(missing_ok=True)
        raise UploadRefused(backends.error_text(exc), "write", name, size) from exc
    return final, size
