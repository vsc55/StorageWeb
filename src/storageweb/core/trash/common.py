"""Lo de toda la papelera: ajustes, constantes, errores y dónde está cada cosa dentro de ``.sw-trash``."""
from __future__ import annotations

import logging
import re
import time
from contextlib import nullcontext

from ...fsutil import MB  # noqa: F401 (lo usan limits.py y las pruebas)
from ...settings.errors import UserError
from .. import backends, quota, storage
from ..safe_paths import TRASH_DIR

_log = logging.getLogger("storageweb.core.trash")


HOME = storage.HOME
# Las carpetas de .sw-trash que crea StorageWeb (uuid4().hex): solo esas se recuperan; lo que alguien hubiera
# puesto ahí a mano con otro nombre no se toca (ni se lista, ni caduca)
_UID = re.compile(r"^[0-9a-f]{32}$")
_SHARD = re.compile(r"^[0-9a-f]{2}$")
PREFIXES = tuple(f"{i:02x}" for i in range(256))     # los trozos de .sw-trash (dos caracteres del uid)
PURGE_REASONS = ("user", "days", "size", "missing", "direct", "forever")
MEASURE_SECONDS = 2.0       # medir al borrar (en la petición): lo que falte, la tarea trash_measure
MEASURE_TASK_SECONDS = 600.0    # lo más que se mide cada elemento en segundo plano
TASK_SECONDS = 120.0        # lo que dura como mucho cada pasada de la limpieza, la comprobación y la medición
CHECK_HOURS = 24            # una vuelta completa de la comprobación cada tanto
CHECK_CURSOR_KEY = "trash_check_cursor"     # en state:maintenance: por dónde va la vuelta y cuándo terminó la última
MEASURE_CURSOR_KEY = "trash_measure_cursor"     # en state:maintenance: por dónde va la medición (para no atascarse)
ADOPT_AFTER_SECONDS = 3600          # lo que lleva menos en .sw-trash puede ser un borrado a medias (S3: copiando): no se adopta
LISTING_BATCH = 200

RESTORE_KEEP, RESTORE_REPLACE = "keep", "replace"     # restaurar encima de algo: conservar los dos o reemplazar
NEAR_LIMIT = 90       # % de su límite desde el que se avisa en el Resumen


class TrashError(UserError):
    """No se puede hacer con lo de la papelera (``message`` es para la persona)."""


class TrashConflict(TrashError):
    """Al restaurar, ya hay algo con ese nombre: hay que elegir (``name``)."""

    def __init__(self, message: str, name: str):
        super().__init__(message)
        self.name = name


# --------------------------------------------------------------------------- dónde hay papelera

def section(cfg: dict) -> dict:
    return cfg.get("trash") or {}


def enabled_for(cfg: dict, root: dict) -> bool:
    """Si lo que se borra en ``root`` va a la papelera."""
    opts = section(cfg)
    if not opts.get("enabled", True):
        return False
    return bool(opts.get("home_enabled", True)) if root["key"] == HOME else bool(root.get("trash_enabled", True))


def counts_quota(cfg: dict) -> bool:
    return bool(section(cfg).get("counts_quota"))


def slow(root: dict) -> bool:
    """Mandar a la papelera copia cada archivo (S3, Azure): una carpeta grande tarda."""
    return bool(getattr(root["backend"], "slow_move", False))


def slow_location(cfg: dict, location_uid: str) -> bool:
    """:func:`slow` de una ubicación por su nombre (la ficha de una carpeta compartida, antes de guardarla)."""
    loc = backends.find_location(cfg, location_uid) if location_uid else None
    if loc is None:
        return False
    try:
        return bool(getattr(backends.type_of(loc), "slow_move", False))
    except Exception:  # noqa: BLE001 (un tipo que ya no existe: sin aviso)
        return False


def shard_of(uid: str) -> str:
    """Dónde va lo nuevo dentro de ``.sw-trash``: ``ab/<uid>`` (los dos primeros caracteres del uid)."""
    return f"{uid[:2]}/{uid}"


def _folder(item) -> str:
    return backends.join_rel(TRASH_DIR, item["stored_rel"])


def _in_trash(item) -> str:
    return backends.join_rel(_folder(item), item["name"])


def _late(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() > deadline


def _deadline(seconds: float | None) -> float | None:
    return time.monotonic() + seconds if seconds else None


def _account(root: dict, delta: int, size_complete: bool = True) -> None:
    """Lo que cambia la cuota: ``delta`` bytes; si no se sabe del todo (una carpeta sin terminar de medir), se vuelve a
    medir en segundo plano."""
    if size_complete:
        quota.record(root, delta)
    else:
        quota.invalidate(root)


def _room(root: dict, cfg: dict, size: int, size_complete: bool, *, counted: bool, freed: int = 0):
    """Para ``with``: el sitio en la cuota de lo que sale de la papelera (``quota.reserve``). ``counted``: ya contaba
    en esa carpeta, así que no hace falta. ``freed``: lo que deja de contar porque se sustituye."""
    if counted:
        return nullcontext()
    room = quota.reserve(root, cfg, size, freed)
    room.uncertain = not size_complete
    return room


def _base(root: dict) -> str:
    """La ruta de la carpeta de StorageWeb (en el disco o dentro de su ubicación), como la da ``storage.make_root``."""
    key = str(root.get("quota_key") or "")
    return key.split(":", 1)[1] if ":" in key else str(root.get("path") or "")


def _ensure_dir(backend, rel: str) -> None:
    if backend.is_dir(rel):
        return
    try:
        backend.mkdir(rel)
    except FileExistsError:
        if not backend.is_dir(rel):
            raise


def _move(backend, rel: str, new_rel: str) -> None:
    """Mueve ``rel`` a ``new_rel``, donde no hay nada; si falla, lo que hubiera llegado vuelve."""
    try:
        backend.move(rel, new_rel)
    except FileExistsError:             # lo que hay allí es de otro
        raise
    except BaseException:
        _put_back(backend, new_rel, rel)
        raise


def _put_back(backend, moved: str, rel: str) -> bool:
    """Devuelve a ``rel`` lo que se movió a ``moved``, entero o la parte que llegara: en S3 y Azure una carpeta se mueve
    archivo a archivo. ``False`` si algo no ha podido volver, y sigue en ``moved``."""
    try:
        there, before = backend.stat(moved), backend.stat(rel)
        if there is None:
            return True
        if before is None:
            backend.move(moved, rel)
            return True
        if there.is_dir != before.is_dir:
            return False
        if there.is_dir:
            back = [_put_back(backend, backends.join_rel(moved, entry.name), backends.join_rel(rel, entry.name))
                    for entry in backend.listdir(moved)]
            if not all(back):
                return False
        elif there.size != before.size:
            return False
        if backend.stat(moved) is not None:         # la carpeta vacía, o el archivo que se copió y no se llegó a quitar
            backend.delete(moved)
        return True
    except Exception:  # noqa: BLE001 (el fallo de verdad es el que se ve; aquí, que no se pierda nada)
        _log.warning("Could not put %s back in its place after a failure: it is still in %s", rel, moved, exc_info=True)
        return False


def _remove_quietly(backend, rel: str) -> None:
    try:
        if backend.stat(rel) is not None:
            backend.delete(rel)
    except Exception:  # noqa: BLE001 (limpieza tras un fallo: el fallo de verdad es el que se ve)
        _log.warning("Could not clean %s after a failed move to the trash", rel, exc_info=True)


kind_of = storage.ext_of            # la columna Tipo, como en el explorador


def _inner(row, sub: str = "") -> str:
    """Dónde está en ``.sw-trash`` lo borrado (``sub``: algo de dentro)."""
    return backends.join_rel(_in_trash(row), sub) if sub else _in_trash(row)
