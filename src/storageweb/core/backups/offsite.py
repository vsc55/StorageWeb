"""Copias de seguridad fuera del servidor (``maintenance.offsite_*``).

Cada copia (la automática, la de la web y la de ``storageweb backup-create``) se envía también a una ubicación de
almacenamiento (S3, SMB, SFTP…), a la carpeta ``offsite_path``, que conserva las ``offsite_keep_count`` más recientes
con fecha (las de antes de restaurar y las subidas a mano no se borran solas). Si el servidor se pierde, uno
nuevo con la misma ubicación las lista y se trae la que quiera (:func:`fetch`) para restaurarla como cualquier
otra. Se envían tal cual: llevan la base de datos y las claves, así que la ubicación debe ser solo de los
administradores.
"""
from __future__ import annotations

import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .. import backends
from . import archive
from ..locations import modes as location_modes
from .archive import BackupError
from ...i18n import _
from ...clock import iso_from_ts


def enabled(cfg: dict) -> bool:
    return bool((cfg.get("maintenance") or {}).get("offsite_location"))


def _location(cfg: dict) -> dict:
    name = cfg["maintenance"]["offsite_location"]
    loc = backends.find_location(cfg, name)
    if loc is None:
        raise BackupError(_("There is no storage location named %(name)s.", name=name))
    return loc


def where(cfg: dict) -> str:
    """Dirección legible de la carpeta de las copias (``s3://copias/storageweb-backups``)."""
    try:
        return backends.address(_location(cfg), cfg["maintenance"]["offsite_path"])
    except (BackupError, backends.BackendError):
        return cfg["maintenance"]["offsite_location"]


def _backend(cfg: dict, write: bool = False) -> backends.Backend:
    """La carpeta de las copias en la ubicación; en mantenimiento (o en solo lectura, para escribir), ni se conecta:
    :class:`BackupError` con el porqué (la copia del servidor se queda igualmente)."""
    loc = _location(cfg)
    paused = location_modes.of(cfg, loc["uid"])
    if paused and (paused["mode"] == location_modes.MAINTENANCE or write):
        raise BackupError(location_modes.text(paused, loc.get("label") or loc["uid"]))
    return backends.backend_for(backends.connectable(cfg, loc), cfg["maintenance"]["offsite_path"], backends.staging_dir(cfg))


@contextmanager
def _remote() -> Iterator[None]:
    """Lo que se hace con la ubicación: sus errores (y los del disco local al copiar) salen como
    :class:`BackupError`, con un mensaje para la página o la CLI."""
    try:
        yield
    except backends.BackendError as exc:
        raise BackupError(exc.message) from exc
    except OSError as exc:
        raise BackupError(str(exc) or exc.__class__.__name__) from exc


def _is_backup(name: str) -> bool:
    return archive.is_backup_name(name) and backends.is_safe_name(name)


def send(cfg: dict, path: Path) -> list[str]:
    """Envía la copia ``path`` y borra las más antiguas que sobran. Devuelve las borradas; :class:`BackupError` si
    no se pudo enviar."""
    with _remote():
        backend = _backend(cfg, write=True)
        backend.ensure_root()
        tmp = backend.staging_file("")
        try:
            shutil.copyfile(path, tmp)          # store() se queda con el archivo: se envía una copia
            backend.store(tmp, path.name)
        finally:
            tmp.unlink(missing_ok=True)
        return _prune(backend, cfg["maintenance"]["offsite_keep_count"])


def _entries(backend: backends.Backend) -> list:
    """Las copias de la ubicación, de la más antigua a la más reciente."""
    found = [e for e in backend.listdir("") if not e.is_dir and _is_backup(e.name)]
    return sorted(found, key=lambda e: (e.mtime or 0, e.name))


def _prune(backend: backends.Backend, keep: int) -> list[str]:
    dated = [e for e in _entries(backend) if archive._dated(Path(e.name))]   # noqa: SLF001 (misma regla)
    removed = [e.name for e in dated[:-keep]] if keep > 0 else []
    for name in removed:
        backend.delete(name)
    return removed


def list_remote(cfg: dict) -> list[dict]:
    """Las copias de la ubicación, la más reciente primero: ``{name, size, created}``."""
    with _remote():
        entries = _entries(_backend(cfg))
    return [{"name": e.name, "size": e.size,
             "created_at": iso_from_ts(e.mtime)
             if e.mtime else ""} for e in reversed(entries)]


def fetch(cfg: dict, name: str, into: Path) -> Path:
    """Trae una copia de la ubicación a ``into`` (la carpeta de copias de este servidor) para restaurarla. Si ya
    hay una con ese nombre, no la descarga otra vez."""
    if not _is_backup(name):
        raise BackupError(_("The backup %(name)s does not exist.", name=name))
    final = into / name
    if final.exists():
        return final
    into.mkdir(parents=True, exist_ok=True)
    tmp = into / backends.temp_name()
    try:
        with _remote():
            source = _backend(cfg)
            if source.stat(name) is None:
                raise BackupError(_("The backup %(name)s does not exist.", name=name))
            backends.download_to(source, name, tmp)
            archive.check_restorable(tmp)
            tmp.chmod(0o600)                       # contiene hashes de contraseñas y secretos
            tmp.replace(final)
            archive.info(final)                    # su fichero de al lado (manifiesto y lo que ocupa), para la página
            return final
    finally:
        tmp.unlink(missing_ok=True)
