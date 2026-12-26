"""Copias de seguridad fuera del servidor (``maintenance.offsite_*``).

Cada copia (la automática, la de la web y la de ``storageweb backup-create``) se envía también a una ubicación de
almacenamiento (S3, SMB, SFTP…), a la carpeta ``offsite_path``, que tiene sus propios escalones (``offsite_keep_*``:
``retention.py``; las protegidas aquí tampoco se eliminan allí). Si el servidor se pierde, uno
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
from . import archive, retention
from ..locations import modes as location_modes
from .archive import BackupError
from ...i18n import _
from ...clock import utcnow, zone_of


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
    """Envía la copia ``path`` y elimina las que ya no se guardan allí. Devuelve las eliminadas; :class:`BackupError` si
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
        return _prune(backend, cfg, path)


def _entries(backend: backends.Backend) -> list:
    """Las copias de la ubicación, de la más antigua a la más reciente."""
    found = [e for e in backend.listdir("") if not e.is_dir and _is_backup(e.name)]
    return sorted(found, key=lambda e: (archive.made_at(e.name, e.mtime), archive.stamp_of(e.name)[1], e.name))


def _prune(backend: backends.Backend, cfg: dict, sent: Path) -> list[str]:
    """Elimina las que ya no pide ningún escalón (nunca la que se acaba de enviar)."""
    copies = as_copies(_listed(backend), sent.parent)
    fates = retention.plan(copies, retention.policy(cfg, "offsite"), utcnow(), zone_of(cfg))
    removed = [name for name, fate in fates.items() if not fate.keep and name != sent.name]
    for name in removed:
        backend.delete(name)
    return removed


def as_copies(items: list[dict], folder: Path) -> list[retention.Copy]:
    """Las de la ubicación (:func:`list_remote`) para la retención, con las protegidas en ``folder``, la de este servidor."""
    protected = retention.protected_names(folder)
    return [retention.copy_of(b["name"], b["size"], b["created_at"], marks={retention.PROTECTED: b["name"] in protected})
            for b in items]


def _listed(backend: backends.Backend) -> list[dict]:
    return [{"name": e.name, "size": e.size, "created_at": archive.made_at(e.name, e.mtime)}
            for e in reversed(_entries(backend))]


def list_remote(cfg: dict) -> list[dict]:
    """Las copias de la ubicación, la más reciente primero: ``{name, size, created}``."""
    with _remote():
        return _listed(_backend(cfg))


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
            manifest = archive.check_restorable(tmp)
            tmp.chmod(0o600)                       # contiene hashes de contraseñas y secretos
            tmp.replace(final)
            archive.write_info(final, manifest)    # su fichero de al lado (manifiesto y lo que ocupa), para la página
            return final
    finally:
        tmp.unlink(missing_ok=True)
