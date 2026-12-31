"""Subidas por partes (chunked) y reanudables.

Flujo:
    1. init:     se valida nombre, tamaño y espacio libre; se crea ``.sw-upload-<id>.part`` vacío
    2. append:   se añaden partes en orden; el offset debe coincidir con el tamaño actual del .part
                 (si no, 409 con el offset correcto para que el cliente continúe desde ahí)
    3. finalize: con el tamaño completo se guarda con el nombre final (sin sobrescribir)

El ``.part`` está en la zona local del backend (``Backend.staging_dir``): en el disco del servidor,
junto al destino (al terminar, renombrado atómico); con S3 o SMB, en ``<data_dir>/uploads`` (al
terminar se envía). El progreso real es su tamaño, así que una subida interrumpida (corte de red,
recarga de la página, reinicio del servidor) puede continuar donde se quedó.

Una subida a medias que nadie sigue (más de ``uploads.keep_unused_hours`` sin partes nuevas) se borra en la tarea
``upload_cleanup`` (cada hora) y al empezar otra; las de una persona, también al desactivar o borrar su cuenta.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from ..clock import iso_ago
from ..db.types import Connection
from ..db.repositories import uploads as repo
from ..fsutil import COPY_BLOCK, MB
from ..i18n import N_, _, _l
from . import maintenance
from .safe_paths import UPLOAD_TMP_PREFIX
from .backends import Backend, BackendError, claim, leftovers, staging_dir
from ..settings.errors import UserError

log = logging.getLogger(__name__)

MAX_CHUNK = 32 * MB          # tamaño de parte que usa el navegador
# Subidas a medias de una persona a la vez. El navegador y la extensión suben de una en una; sin tope, alguien podía
# abrir miles y llenar el disco de .part (que no cuentan para la cuota hasta acabar)
MAX_PENDING = 20

WAITING_MINUTES = 10         # la de otra persona cuenta para la cuota mientras sigan llegando partes

# La puerta a las subidas por partes pendientes (db/repositories/uploads): nada fuera de core/uploads lo importa
create = repo.create
get = repo.get
touch = repo.touch
delete = repo.delete
DISK_MARGIN = 64 * MB        # espacio libre mínimo que se deja en el disco


class UploadError(UserError):
    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.status = status
        self.extra = extra


def chunk_size(max_request_mb: int) -> int:
    """Parte más grande posible sin superar el límite por petición (con 1 MB de margen)."""
    return max(MB, min(MAX_CHUNK, max_request_mb * MB - MB))


def part_path(directory: Path, upload_id: str) -> Path:
    return directory / f"{UPLOAD_TMP_PREFIX}{upload_id}.part"


def validate_size(size, max_file_size_mb: int) -> int:
    """El tamaño que dice quien sube, como número. ``UploadError`` si no lo es (400) o pasa del máximo (413;
    ``max_file_size_mb``, 0 = sin límite)."""
    try:
        size = int(size)
    except (TypeError, ValueError) as exc:
        raise UploadError(_("Invalid file size")) from exc
    if size < 0:
        raise UploadError(_("Invalid file size"))
    if max_file_size_mb and size > max_file_size_mb * MB:
        raise UploadError(_("The file exceeds the maximum allowed (%(max)s MB)", max=max_file_size_mb), 413)
    return size


def check_space(backend: Backend, dir_rel: str, size: int) -> None:
    """Espacio para el archivo: en el destino si es el disco del servidor; si no, en la zona local."""
    free = backend.free_space(dir_rel)
    if free is None:
        free = backend.staging_free()
    if free is not None and size + DISK_MARGIN > free:
        raise UploadError(_("Not enough space on the server for this file"), 507)


def received(part: Path) -> int:
    try:
        return part.stat().st_size
    except FileNotFoundError:
        raise UploadError(_("The upload no longer exists; start again"), 404) from None


def append(part: Path, stream: BinaryIO, offset: int, total: int) -> int:
    """Añade el contenido de ``stream`` al .part en ``offset``. Devuelve el nuevo tamaño. La misma parte dos veces a la
    vez (el cliente la reintenta sin que la primera haya terminado) se añade una: la otra recibe un 409."""
    with claim(f"upload|{part}"):
        return _append(part, stream, offset, total)


def expect(part: Path, offset: int, size: int, total: int) -> int:
    """Lo que ya hay en el .part, si le toca una parte de ``size`` bytes en ``offset``. ``UploadError`` si va en otro
    sitio (409) o si trae más de lo que falta (400)."""
    current = received(part)
    if offset != current:
        raise UploadError(_("Wrong offset"), 409, received=current)
    if current + size > total:
        raise UploadError(_("More data received than declared"), 400, received=current)
    return current


def _append(part: Path, stream: BinaryIO, offset: int, total: int) -> int:
    current = expect(part, offset, 0, total)
    written = 0
    with open(part, "ab") as fh:
        while True:
            block = stream.read(COPY_BLOCK)
            if not block:
                break
            written += len(block)
            if current + written > total:
                fh.truncate(current)
                raise UploadError(_("More data received than declared"), 400, received=current)
            fh.write(block)
    return current + written


def finalize(part: Path, backend: Backend, dir_rel: str, name: str, total: int,
             check: Callable[[str], None] | None = None) -> str:
    """Guarda la subida completa como ``name`` (o ``name (1)``…) y devuelve su ruta relativa."""
    with claim(f"upload|{part}"):
        size = received(part)
        if size != total:
            raise UploadError(_("The upload is incomplete"), 409, received=size)
        try:
            return backend.save_new(part, dir_rel, name, check)
        except BackendError as exc:
            raise UploadError(exc.message, exc.status) from exc


def discard(part: Path) -> None:
    try:
        part.unlink()
    except FileNotFoundError:
        pass


def waiting(conn: Connection, root_key: str, user_id: int, *, shared: bool) -> int:
    """Los bytes que se están subiendo a una carpeta y todavía no cuentan en su cuota: los de esa persona y, si es
    ``shared``, los de las demás que siguen en marcha (una subida que alguien dejó a medias no se queda con el sitio de
    todos)."""
    return repo.waiting(conn, root_key, user_id, iso_ago(minutes=WAITING_MINUTES) if shared else None)


def _drop(conn: Connection, rows) -> int:
    for row in rows:
        discard(part_path(Path(row["staging_dir"]), row["id"]))
        repo.delete(conn, row["id"])
    return len(rows)


def _progress(rows) -> list[dict]:
    """Cada subida a medias con cuánto lleva: ``id``, ``user_id``, ``root_key``, ``dir_rel``, ``name``, ``size``,
    ``received``, ``percent``, ``created_at``, ``updated_at``. Las que ya no tienen su ``.part``, fuera (no se pueden
    seguir; la limpieza quitará su fila)."""
    out = []
    for row in rows:
        try:
            got = received(part_path(Path(row["staging_dir"]), row["id"]))
        except UploadError:
            continue
        size = int(row["size"] or 0)
        out.append({"id": row["id"], "user_id": row["user_id"], "root_key": row["root_key"], "dir_rel": row["dir_rel"] or "",
                    "name": row["name"], "size": size, "received": got,
                    "percent": min(100, got * 100 // size) if size else 0,
                    "created_at": row["created_at"], "updated_at": row["updated_at"]})
    return out


def list_for_user(conn: Connection, user_id: int) -> list[dict]:
    """Las subidas a medias de una persona, la más reciente primero, con cuánto llevan (el Inicio: *Subidas a
    medias*; :func:`_progress`)."""
    return sorted(_progress(repo.list_for_user(conn, user_id)), key=lambda u: u["updated_at"] or "", reverse=True)


def list_all(conn: Connection) -> list[dict]:
    """Las subidas a medias de todos (*Sistema → Archivos*), la que lleva más sin avanzar primero (:func:`_progress`)."""
    return _progress(repo.list_all(conn))


def discard_one(conn: Connection, upload_id: str):
    """Descarta una subida a medias (un administrador, en *Sistema → Archivos*): borra su ``.part`` y su fila. Devuelve
    la fila que era, o ``None`` si ya no estaba."""
    row = repo.get(conn, upload_id)
    if row is not None:
        _drop(conn, [row])
    return row


def discard_stale(conn: Connection, max_age_hours: int) -> int:
    """Borra las subidas a medias sin partes nuevas desde hace ``max_age_hours`` (su ``.part`` y su fila)."""
    return _drop(conn, repo.stale(conn, max_age_hours))


def discard_for_user(conn: Connection, user_id: int) -> int:
    """Borra las subidas a medias de una persona (al desactivar o borrar su cuenta: ya no puede seguirlas)."""
    return _drop(conn, repo.list_for_user(conn, user_id))


@maintenance.task("upload_cleanup", minutes=60, order=12, icon="upload", topic="files",
                  label=_l("Unfinished uploads"),
                  hint=_l("Deletes the parts of large uploads that were never finished."))
def _cleanup_task(conn: Connection, cfg: dict, run) -> None:
    hours = int(cfg["uploads"]["keep_unused_hours"])
    removed = discard_stale(conn, hours)
    if removed:
        log.info("Abandoned uploads removed: %s", removed)
    leftovers.clean(staging_dir(cfg), {row["id"] for row in repo.list_all(conn)})
    run.figure("removed", removed, N_("Uploads unfinished for more than %(hours)s hours deleted"), "fixed",
               hours=hours)

