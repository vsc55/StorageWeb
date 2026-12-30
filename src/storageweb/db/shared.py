"""El archivo de lo que comparten los procesos cuando son varios (``storageweb-shared.db``, junto a la base de datos).

Va aparte porque se escribe mucho y no hay que conservarlo: se hace de nuevo en cada arranque y no se asegura en el
disco (``synchronous=OFF``), así que apuntar algo cuesta 0,06 ms y no 2,5, y nadie espera por ello en la base de datos.
Tampoco va en las copias de seguridad ni cambia al restaurar una."""
from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..databases import file_beside
from .connection import MIGRATIONS_DIR, WAIT_SECONDS, Writer, migrate, prepare

SHARED_MIGRATIONS_DIR = MIGRATIONS_DIR / "shared"
KEPT = 8                             # conexiones abiertas que esperan a otra vez


class _SharedConnection(Writer):
    file = "shared"


def shared_path(db_path: str) -> str:
    """El de la base de datos ``db_path``: ``storageweb.db`` → ``storageweb-shared.db``."""
    path = Path(file_beside(db_path))
    return str(path.with_name(f"{path.stem}-shared{path.suffix}"))


def create(db_path: str) -> None:
    """Lo hace de nuevo, vacío. Antes de que arranque ninguno de los procesos."""
    path = shared_path(db_path)
    for each in (path, f"{path}-wal", f"{path}-shm"):
        Path(each).unlink(missing_ok=True)
    conn = _open(path)
    try:
        migrate(conn, SHARED_MIGRATIONS_DIR)
    finally:
        conn.close()


def _open(path: str) -> _SharedConnection:
    conn = sqlite3.connect(path, timeout=WAIT_SECONDS, factory=_SharedConnection, check_same_thread=False)
    try:
        prepare(conn, "OFF")
    except BaseException:
        conn.close()
        raise
    return conn


class SharedFile:
    """Las conexiones de este proceso con el archivo de ``db_path``."""

    def __init__(self, db_path: str):
        self.path = shared_path(db_path)
        self._lock = threading.Lock()
        self._idle: list[_SharedConnection] = []

    @contextmanager
    def open(self) -> Iterator[_SharedConnection]:
        """Una conexión, para usarla dentro de ``with``."""
        with self._lock:
            conn = self._idle.pop() if self._idle else None
        conn = conn or _open(self.path)
        try:
            yield conn
        finally:
            conn.rollback()
            with self._lock:
                keep = len(self._idle) < KEPT
                if keep:
                    self._idle.append(conn)
            if not keep:
                conn.close()

    def close(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
        for conn in idle:
            conn.close()
