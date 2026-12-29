"""La cuenta de lo que ocupa cada carpeta con cuota (``core/quota.py``, que es quien la usa): la última medida, lo que
hay apartado y lo que se apunta mientras se mide.

Con un solo proceso está en su memoria. Con varios, en el archivo que comparten (``db/shared.py``): mirar si algo cabe
y apartarlo es un solo paso entre todos, y lo que tenía apartado un proceso que muere se devuelve. Los relojes
``*_mono`` valen entre procesos porque en Windows y en Linux cuentan desde que arrancó el equipo, y el archivo se hace
de nuevo en cada arranque."""
from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from ..clock import iso_from_ts, parse_iso
from ..db.connection import write_lock
from ..db.repositories import folder_usage as repo
from . import processes


@dataclass
class Usage:
    """Lo que ocupa una carpeta, según la última medida y lo apuntado desde entonces."""
    measured_mono: float      # time.monotonic() de la medida
    measured_at: float        # time.time() de la medida (para «medido hace X»)
    used: int
    size_complete: bool
    stale: bool = False       # hay que volver a medirla (se usa mientras tanto)
    unknown: bool = False     # todavía no se ha podido medir: ``used`` es solo lo apuntado desde entonces
    retry_mono: float = 0.0   # falló: no se vuelve a probar en segundo plano hasta entonces


@dataclass
class Meanwhile:
    """Lo que se apuntó en una carpeta mientras se medía: puede que la medida lo haya visto y puede que no."""
    added: int = 0
    removed: int = 0
    doubtful: bool = False    # se invalidó: hay que medirla otra vez


@dataclass
class Folder:
    usage: Usage | None = None                                       # ``None``: sin medir
    held: dict[str, int] = field(default_factory=dict)               # lo apartado por cada reserva
    measures: dict[str, Meanwhile] = field(default_factory=dict)     # las medidas en marcha

    def copy(self) -> Folder:
        return Folder(self.usage and replace(self.usage), dict(self.held),
                      {each: replace(seen) for each, seen in self.measures.items()})

    def is_empty(self) -> bool:
        return self.usage is None and not self.held and not self.measures


_folders: dict[str, Folder] = {}
_lock = threading.Lock()


@contextmanager
def change(key: str) -> Iterator[Folder]:
    """La cuenta de una carpeta, para cambiarla: hasta salir de aquí nadie más la toca. Dentro no se espera a nada."""
    if processes.alone():
        with _lock:
            folder = _folders.setdefault(key, Folder())
            try:
                yield folder
            finally:
                if folder.is_empty():
                    del _folders[key]
        return
    with processes.open_shared() as conn, write_lock(conn):
        folder = _read(conn, key)
        before = folder.copy()
        yield folder
        _write(conn, key, before, folder)
        conn.commit()


def look(key: str) -> Folder:
    """Una copia, para mirarla."""
    if processes.alone():
        with _lock:
            folder = _folders.get(key)
            return folder.copy() if folder else Folder()
    with processes.open_shared() as conn:
        return _read(conn, key)


def usages() -> dict[str, Usage]:
    """Lo que ocupa cada una de las que se han medido."""
    if processes.alone():
        with _lock:
            return {key: replace(folder.usage) for key, folder in _folders.items() if folder.usage}
    with processes.open_shared() as conn:
        return {row["folder_key"]: _usage(row) for row in repo.usages(conn)}


def clear() -> None:
    """Olvida las medidas. Lo apartado sigue: alguien lo está guardando."""
    if processes.alone():
        with _lock:
            for key, folder in list(_folders.items()):
                folder.usage = None
                if folder.is_empty():
                    del _folders[key]
        return
    with processes.open_shared() as conn:
        repo.delete_usages(conn)


def _usage(row) -> Usage:
    return Usage(row["measured_mono"], parse_iso(row["measured_at"]).timestamp(), row["used_bytes"],
                 bool(row["size_complete"]), bool(row["is_stale"]), bool(row["is_unknown"]), row["retry_mono"])


def _read(conn, key: str) -> Folder:
    row = repo.usage(conn, key)
    return Folder(_usage(row) if row else None,
                  {each["id"]: each["held_bytes"] for each in repo.reservations(conn, key)},
                  {each["id"]: Meanwhile(each["added_bytes"], each["removed_bytes"], bool(each["is_doubtful"]))
                   for each in repo.measures(conn, key)})


def _write(conn, key: str, before: Folder, now: Folder) -> None:
    """Solo lo que ha cambiado."""
    if now.usage is not None and now.usage != before.usage:
        repo.save_usage(conn, key, used_bytes=now.usage.used, size_complete=now.usage.size_complete,
                        is_stale=now.usage.stale, is_unknown=now.usage.unknown, measured_mono=now.usage.measured_mono,
                        measured_at=iso_from_ts(now.usage.measured_at), retry_mono=now.usage.retry_mono)
    for each, size in now.held.items():
        if before.held.get(each) != size:
            repo.save_reservation(conn, each, key, processes.ID, size)
    for each, seen in now.measures.items():
        if before.measures.get(each) != seen:
            repo.save_measure(conn, each, key, processes.ID, seen.added, seen.removed, seen.doubtful)
    repo.delete_reservations(conn, [each for each in before.held if each not in now.held])
    repo.delete_measures(conn, [each for each in before.measures if each not in now.measures])
