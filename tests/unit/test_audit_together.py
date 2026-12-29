"""Los eventos de auditoría que llegan a la vez se guardan juntos (``db/repositories/audit.py``): cada confirmación
espera al disco, y ver una carpeta o descargar algo escribe uno."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.db.connection import StorageConnection, connect
from storageweb.db.repositories import audit, users
from tests.helpers import db_user

AT_ONCE = 8


@pytest.fixture
def path(db_conn):
    return db_conn.db_path


@pytest.fixture
def slow_disk(monkeypatch):
    """Cada confirmación tarda lo que en un disco lento. La lista: una por confirmación, con lo que había sin guardar."""
    commit, done = StorageConnection.commit, []

    def slow(self):
        if self.in_transaction:
            time.sleep(0.05)
            commit(self)
            done.append(self)
    monkeypatch.setattr(StorageConnection, "commit", slow)
    return done


def _log_from(path: str, targets: list[str], **kwargs) -> None:
    conn = connect(path)
    for target in targets:
        audit.log(conn, "download", target, username="ana", **kwargs)
        # Al volver ya está guardado: lo ve cualquier otra conexión
        other = connect(path)
        assert other.execute("SELECT COUNT(*) FROM audit_log WHERE target = ?", (target,)).fetchone()[0] == 1
        other.close()
    conn.close()


def test_the_ones_that_wait_go_together(db_conn, path, slow_disk):
    uid = db_user(db_conn)["uid"]
    slow_disk.clear()
    targets = [[f"home:/{who}-{n}.txt" for n in range(5)] for who in range(AT_ONCE)]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        list(pool.map(lambda own: _log_from(path, own), targets))
    rows = db_conn.execute("SELECT target, username, user_uid FROM audit_log").fetchall()
    assert sorted(row["target"] for row in rows) == sorted(target for own in targets for target in own)
    assert {(row["username"], row["user_uid"]) for row in rows} == {("ana", uid)}
    assert len(slow_disk) <= 5 * AT_ONCE / 2, "casi todos esperaban a la vez"


def test_one_that_cannot_be_saved_does_not_take_the_others(db_conn, path, slow_disk, monkeypatch, caplog):
    """La cuenta se borra justo entre que se mira y se guarda: ese evento se pierde y se dice, los de los demás no."""
    db_user(db_conn)
    account = dict(users.account_of(db_conn, "ana"))
    monkeypatch.setattr(users, "account_of", lambda conn, name: {**account, "id": 9999} if name == "luis" else account)

    def log(n: int) -> None:
        conn = connect(path)
        audit.log(conn, "download", f"home:/{n}.txt", username="luis" if n == 3 else "ana")
        conn.close()
    with ThreadPoolExecutor(AT_ONCE) as pool:
        list(pool.map(log, range(AT_ONCE)))
    saved = {row["target"] for row in db_conn.execute("SELECT target FROM audit_log")}
    assert saved == {f"home:/{n}.txt" for n in range(AT_ONCE) if n != 3}
    assert caplog.text.count("Could not write to audit_log") == 1


def test_with_something_unsaved_it_goes_with_it(db_conn):
    """Lo que quien llama tenía a medias se guarda en la misma confirmación, como siempre."""
    user = db_user(db_conn)
    db_conn.execute("UPDATE users SET email = 'ana@example.com' WHERE id = ?", (user["id"],))
    audit.log(db_conn, "user_updated", "ana", username="ana")
    assert not db_conn.in_transaction
    db_conn.rollback()
    assert users.get_by_id(db_conn, user["id"])["email"] == "ana@example.com"
