"""Esperar para escribir en la base de datos (``db/connection.Writer``): con muchos a la vez a todos les llega el turno
pronto, y si no llega, se dice."""
from __future__ import annotations

import threading
import time

import pytest

from storageweb.db import connection
from storageweb.db.connection import BusyDatabaseError, connect

WRITERS = 24


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "s.db")
    conn = connect(path)
    conn.execute("CREATE TABLE notes (writer INTEGER)")
    conn.commit()
    conn.close()
    return path


def _write_for(path: str, writer: int, seconds: float, waits: list[float]) -> None:
    conn = connect(path)
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        started = time.perf_counter()
        conn.execute("INSERT INTO notes VALUES (?)", (writer,))
        waits.append(time.perf_counter() - started)
        time.sleep(0.001)            # lo que se tarda con ella cogida
        conn.commit()
    conn.close()


def test_with_many_at_once_nobody_is_left_behind(db_path):
    """Con la espera de SQLite, alguno pasaba segundos sin que le tocara mientras los demás escribían muchas veces."""
    waits = [[] for _writer in range(WRITERS)]
    threads = [threading.Thread(target=_write_for, args=(db_path, n, 3, waits[n])) for n in range(WRITERS)]
    started = time.monotonic()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    written = sum(len(own) for own in waits)
    # Lo que tarda una vuelta en la que escriben todos: así vale igual con un disco lento o con el equipo ocupado
    around = (time.monotonic() - started) / written * WRITERS
    assert min(len(own) for own in waits) >= 1
    assert max(max(own) for own in waits) < max(5 * around, 1)
    conn = connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == written
    conn.close()


def test_no_turn_in_time_is_said_and_nothing_stays_stuck(db_path):
    holder, other = connect(db_path), connect(db_path)
    other.wait_seconds = 0.2
    holder.execute("INSERT INTO notes VALUES (1)")
    started = time.monotonic()
    with pytest.raises(BusyDatabaseError):
        other.execute("INSERT INTO notes VALUES (2)")
    assert 0.2 <= time.monotonic() - started < 3
    assert other.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 0       # leer no espera a nadie
    holder.commit()
    other.execute("INSERT INTO notes VALUES (2)")
    other.commit()
    assert other.execute("PRAGMA busy_timeout").fetchone()[0] == connection.WAIT_SECONDS * 1000
    holder.close()
    other.close()


def test_whoever_waits_goes_in_as_soon_as_it_is_free(db_path):
    holder = connect(db_path)
    holder.execute("INSERT INTO notes VALUES (0)")
    waits: list[float] = []
    thread = threading.Thread(target=_write_for, args=(db_path, 1, 0.01, waits))
    thread.start()
    time.sleep(0.5)
    assert not waits
    holder.commit()
    thread.join(timeout=5)
    assert not thread.is_alive() and 0.3 < waits[0] < 3
    holder.close()
