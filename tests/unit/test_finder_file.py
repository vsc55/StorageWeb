"""El índice de Buscar va en su propio archivo (``db/connection.py``): lo que se escribe en él no hace esperar a los
demás, y si se pierde o se estropea se rehace sin tocar la base de datos."""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from storageweb.db import connect, connection, init_db, schema_version
from storageweb.db.repositories import finder_index, state

PLACE = "local|/x"


@pytest.fixture
def path(tmp_path):
    path = str(tmp_path / "storageweb.db")
    init_db(path)
    return path


@pytest.fixture
def conn(path):
    conn = connect(path)
    yield conn
    conn.close()


def _folders(conn) -> list[str]:
    return [row["rel"] for row in finder_index.next_folders(conn, [PLACE], 10)]


def test_writing_in_the_index_makes_nobody_wait(path, conn):
    """Con la tarea a medias de escribir en el índice, los demás escriben en la base de datos sin esperarla."""
    finder_index.want_folder(conn, PLACE, "a")                       # sin confirmar: nadie más escribe en el índice
    other = connect(path)
    other.execute("PRAGMA busy_timeout = 0")
    try:
        state.put(other, "algo", {"x": 1})
        other.commit()
        assert _folders(other) == []                                  # y lo que aún no está confirmado no se ve
        conn.commit()
        assert _folders(other) == ["a"]
    finally:
        other.close()


def test_the_index_is_written_first(conn):
    """Dos que escriben en los dos archivos en distinto orden se quedarían esperándose: al revés no se deja."""
    connection.begin_immediate(conn)
    with pytest.raises(RuntimeError, match="primero en el índice"):
        finder_index.want_folder(conn, PLACE, "a")
    assert _folders(conn) == []                                       # leer, sí
    conn.rollback()
    finder_index.want_folder(conn, PLACE, "a")
    connection.begin_immediate(conn)
    finder_index.want_folder(conn, PLACE, "b")                       # ya estaba escribiendo en él
    conn.commit()
    assert _folders(conn) == ["a", "b"]


def test_both_are_kept_or_undone_together(path, conn):
    finder_index.want_folder(conn, PLACE, "a")
    conn.rollback()
    assert _folders(conn) == []

    finder_index.want_folder(conn, PLACE, "a")
    conn.execute("PRAGMA defer_foreign_keys = ON")
    conn.execute("INSERT INTO favorites (user_id, root_key, rel) VALUES (999, 'home', 'x')")
    with pytest.raises(sqlite3.IntegrityError):                       # la base de datos no lo admite: el índice tampoco
        conn.commit()
    other = connect(path)
    assert _folders(other) == []
    other.close()
    conn.rollback()
    assert _folders(conn) == []


def test_each_one_with_its_care(conn):
    """La base de datos aguanta un corte de luz; el índice puede perder lo último, que se vuelve a mirar."""
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2      # FULL
    assert conn.finder().execute("PRAGMA synchronous").fetchone()[0] == 1       # NORMAL
    assert connection.journal_mode(conn.finder()) == "WAL"


def _put(path: str, rel: str) -> None:
    conn = connect(path)
    finder_index.want_folder(conn, PLACE, rel)
    state.put(conn, "algo", {"x": 1})
    conn.commit()
    conn.close()


def _kept(path: str) -> tuple[list[str], dict]:
    conn = connect(path)
    try:
        return _folders(conn), state.get(conn, "algo")
    finally:
        conn.close()


def test_without_its_file_it_starts_again(path):
    _put(path, "a")
    Path(connection.finder_path(path)).unlink()
    assert _kept(path) == ([], {"x": 1})


@pytest.mark.parametrize("how, says", [("damaged", "not a database"), ("newer", "newer version")])
def test_an_index_that_cannot_be_used_is_made_again_at_the_start(path, caplog, how, says):
    _put(path, "a")
    index = Path(connection.finder_path(path))
    if how == "damaged":
        index.write_bytes(b"esto no es una base de datos" * 500)
    else:
        raw = sqlite3.connect(index)
        raw.execute("PRAGMA user_version = 99")
        raw.close()
    init_db(path)
    assert _kept(path) == ([], {"x": 1})
    assert says in caplog.text and str(index) in caplog.text


def test_the_check_reads_both_files(path, conn):
    for n in range(3000):
        finder_index.want_folder(conn, PLACE, f"carpeta-{n:05d}")
    conn.commit()
    assert connection.integrity_problems(conn) == []
    before = connection.page_stats(conn)["pages"]
    conn.close()
    index = Path(connection.finder_path(path))
    with open(index, "r+b") as fh:
        fh.seek(index.stat().st_size // 4096 // 2 * 4096)
        fh.write(b"\xff" * 4096)
    again = connect(path)
    problems = connection.integrity_problems(again)
    assert problems and all(text.startswith("storageweb-finder.db: ") for text in problems)
    assert connection.page_stats(again)["pages"] == before > 50
    again.close()


def test_what_was_in_the_database_moves_to_its_file(tmp_path, monkeypatch):
    """Una base de datos de antes de separarlos: el índice pasa entero (huellas y texto) y deja de estar en ella."""
    before = tmp_path / "before"
    before.mkdir()
    for number, file in connection.available_migrations():
        if number < connection.FINDER_OUT:
            shutil.copy(file, before)
    path = str(tmp_path / "old.db")
    with monkeypatch.context() as patch:
        patch.setattr(connection, "MIGRATIONS_DIR", before)
        conn = connect(path)
        connection.migrate(conn)
        conn.executescript(f"""
            INSERT INTO finder_folders (place, rel, listed_at) VALUES ('{PLACE}', '', 'x');
            INSERT INTO finder_files (id, place, rel, parent, name, name_fold, hash, hash_kind)
                VALUES (7, '{PLACE}', 'a.txt', '', 'a.txt', 'a.txt', 'h', 'sha256');
            INSERT INTO finder_text (rowid, body) VALUES (7, 'el presupuesto');
        """)
        conn.close()
    connection.init_db(path)
    conn = connect(path)
    try:
        assert schema_version(conn) == connection.available_migrations()[-1][0]
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'finder%'").fetchall()
        found = conn.finder().execute(
            "SELECT f.hash, f.created_at FROM finder_text t JOIN finder_files f ON f.id = t.rowid "
            "WHERE finder_text MATCH 'presupuesto'").fetchall()
        assert [row["hash"] for row in found] == ["h"] and found[0]["created_at"]
        assert _folders(conn) == [""]
    finally:
        conn.close()
