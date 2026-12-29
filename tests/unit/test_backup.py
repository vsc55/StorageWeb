"""Copias de seguridad y restauración (sin Flask)."""
from __future__ import annotations

import json
import os
import shutil
import tarfile
import time

import pytest

from storageweb.core.backups import archive, retention
from storageweb.db import available_migrations, connect, connection, init_db
from storageweb.db.repositories import finder_index, users
from storageweb.settings import ensure_secret_key, load_config
from tests.helpers import backup_tar


@pytest.fixture
def cfg(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"data_dir": "data", "storage": {"home_template": "h/{username}"}}),
                    encoding="utf-8")
    cfg = load_config(path)
    init_db(cfg["database"])
    ensure_secret_key(cfg)
    conn = connect(cfg["database"])
    users.create(conn, username="ana", source="local", role="admin")
    conn.close()
    return cfg


def _users(cfg):
    conn = connect(cfg["database"])
    try:
        return [r["username"] for r in users.list_all(conn)]
    finally:
        conn.close()


def test_create_contents(cfg, tmp_path):
    path = archive.create(cfg, tmp_path / "copias")
    assert path.name.startswith(archive.PREFIX) and path.name.endswith(archive.SUFFIX)
    with tarfile.open(path) as tar:
        assert set(tar.getnames()) == {"manifest.json", "storageweb.db", "storageweb-finder.db", "config.json",
                                       "secret_key"}
    manifest = archive.read_manifest(path)
    assert manifest["format"] == 1 and manifest["schema_version"] >= 1
    if os.name != "nt":
        assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_backup_while_db_in_use(cfg, tmp_path):
    """La API de backup de SQLite da una copia consistente aunque haya una conexión abierta."""
    conn = connect(cfg["database"])
    users.create(conn, username="beto", source="local")
    path = archive.create(cfg, tmp_path / "copias")
    conn.close()
    restored = dict(cfg, database=str(tmp_path / "otra.db"))
    archive.restore(restored, path)
    assert _users(restored) == ["ana", "beto"]


def test_restore_roundtrip(cfg, tmp_path):
    path = archive.create(cfg, tmp_path / "copias")
    conn = connect(cfg["database"])
    users.create(conn, username="intruso", source="local")
    conn.close()

    with pytest.raises(archive.BackupError, match="--force"):
        archive.restore(cfg, path)
    manifest = archive.restore(cfg, path, force=True, config_to=tmp_path / "config.restaurado.json")
    assert _users(cfg) == ["ana"]
    assert manifest["restored_schema_version"] >= manifest["schema_version"]
    previous = list((tmp_path / "data").glob("storageweb.db.before-restore-*"))
    assert len(previous) == 1
    assert (tmp_path / "config.restaurado.json").read_text(encoding="utf-8").startswith("{")


def test_restore_removes_stale_wal(cfg, tmp_path):
    path = archive.create(cfg, tmp_path / "copias")
    wal = tmp_path / "data" / "storageweb.db-wal"
    wal.write_bytes(b"basura")
    archive.restore(cfg, path, force=True)
    assert _users(cfg) == ["ana"]


def test_restore_secret_key(cfg, tmp_path):
    path = archive.create(cfg, tmp_path / "copias")
    key_file = tmp_path / "data" / "secret_key"
    original = key_file.read_text()
    key_file.unlink()
    archive.restore(cfg, path, force=True)
    assert key_file.read_text() == original


def test_prune_keeps_the_newest_of_the_same_second(cfg, tmp_path):
    out = tmp_path / "copias"
    made = []
    for _ in range(4):
        made.append(archive.create(cfg, out))
        retention.prune(out, retention.Policy((2, 0, 0, 0, 0)), cfg, made=made[-1])
        time.sleep(0.01)
    assert archive.list_backups(out) == made[-2:]  # las dos últimas hechas (aunque sean del mismo segundo)


@pytest.mark.parametrize("members, manifest", [
    ({"storageweb.db": b"x", "../escape": b"x"}, {"format": 1}),       # ruta peligrosa
    ({"storageweb.db": b"x"}, None),                                   # sin manifest
    ({"config.json": b"{}"}, {"format": 1}),                           # sin base de datos
    ({"storageweb.db": b"x"}, {"format": 99}),                         # formato desconocido
])
def test_rejects_invalid_archives(cfg, tmp_path, members, manifest):
    bad = tmp_path / "mala.tar.gz"
    bad.write_bytes(backup_tar(members, manifest))
    with pytest.raises(archive.BackupError):
        archive.restore(cfg, bad, force=True)
    assert _users(cfg) == ["ana"]  # la base de datos no se ha tocado


def test_rejects_newer_schema(cfg, tmp_path):
    bad = tmp_path / "futura.tar.gz"
    bad.write_bytes(backup_tar({"storageweb.db": b"x"}, {"format": 1, "schema_version": 999}))
    with pytest.raises(archive.BackupError, match="más nueva"):
        archive.restore(cfg, bad, force=True)


@pytest.mark.parametrize("made_with, says", [("0.9.0", "versión anterior de StorageWeb (0.9.0)"), ("99.0.0", "más nueva"),
                                             ("", "más nueva")])
def test_an_unknown_schema_says_which_version_is_older(made_with, says):
    """El número de esquema no dice cuál es anterior (las migraciones se fundieron y volvió a empezar): lo dice la versión
    de StorageWeb con que se hizo la copia."""
    with pytest.raises(archive.BackupError) as failed:
        archive.check_version({"format": 1, "storageweb_version": made_with, "schema_version": 999})
    assert says in failed.value.message


def test_not_a_tarball(cfg, tmp_path):
    bad = tmp_path / "nada.tar.gz"
    bad.write_bytes(b"no soy un tar")
    with pytest.raises(archive.BackupError):
        archive.read_manifest(bad)


def test_missing_database(tmp_path):
    cfg = load_config(tmp_path / "no-existe.json")
    with pytest.raises(archive.BackupError, match="No existe"):
        archive.create(cfg, tmp_path / "copias")


def test_restores_a_backup_of_an_older_schema(cfg, tmp_path, monkeypatch):
    """Una copia hecha con un esquema anterior se pone al día al restaurarla: se le aplica la migración que le falta, con
    lo que haga con los datos."""
    made = archive.create(cfg, tmp_path / "copias")
    before = archive.read_manifest(made)["schema_version"]
    newer = tmp_path / "migraciones"
    shutil.copytree(connection.MIGRATIONS_DIR, newer)
    (newer / f"{before + 1:03d}_prueba.sql").write_text(
        "ALTER TABLE users ADD COLUMN prueba TEXT; UPDATE users SET prueba = 'era ' || username;", encoding="utf-8")
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", newer)

    manifest = archive.restore_online(cfg, made)
    assert manifest["restored_schema_version"] == before + 1 == available_migrations()[-1][0]
    conn = connect(cfg["database"])
    rows = [tuple(r) for r in conn.execute("SELECT username, prueba FROM users ORDER BY username")]
    conn.close()
    assert rows and all(note == f"era {name}" for name, note in rows)


# --------------------------------------------------------------------------- el índice de Buscar, en su archivo

def _index(cfg, *add: str) -> list[str]:
    """Las carpetas del índice, tras añadir las de ``add``."""
    conn = connect(cfg["database"])
    try:
        for rel in add:
            finder_index.want_folder(conn, "local|/x", rel)
        conn.commit()
        return sorted(row["rel"] for row in finder_index.next_folders(conn, ["local|/x"], 10))
    finally:
        conn.close()


@pytest.mark.parametrize("online", [True, False], ids=["online", "stopped"])
def test_the_search_index_comes_back_with_the_backup(cfg, tmp_path, online):
    """Lleva las huellas con las que compara Integridad: se restaura el de la copia, no se queda el de ahora."""
    _index(cfg, "a")
    made = archive.create(cfg, tmp_path / "copias")
    _index(cfg, "b")
    if online:
        archive.restore_online(cfg, made)
    else:
        archive.restore(cfg, made, force=True)
    assert _index(cfg) == ["a"] and _users(cfg) == ["ana"]


def test_a_damaged_index_does_not_stop_a_backup_nor_a_restore(cfg, tmp_path, caplog):
    _index(cfg, "a")
    path = connection.finder_path(cfg["database"])
    whole = open(path, "rb").read()
    with open(path, "wb") as fh:
        fh.write(b"roto" * 4096)
    made = archive.create(cfg, tmp_path / "copias")
    assert "storageweb-finder.db" not in archive.read_manifest(made)["files"]
    assert "without the search index" in caplog.text
    with open(path, "wb") as fh:
        fh.write(whole)
    archive.restore_online(cfg, made)                                 # sin él, se queda el de aquí
    assert _index(cfg) == ["a"]

    content = {"storageweb.db": _member(made, "storageweb.db"), "storageweb-finder.db": b"roto" * 4096}
    bad = tmp_path / "storageweb-backup-20260101-000000.tar.gz"
    bad.write_bytes(backup_tar(content, archive.read_manifest(made)))
    archive.restore_online(cfg, bad)
    assert _index(cfg) == ["a"] and "is not restored" in caplog.text


def _member(path, name: str) -> bytes:
    with tarfile.open(path) as tar:
        return tar.extractfile(name).read()


def test_a_backup_from_when_it_was_in_the_database(cfg, tmp_path, monkeypatch):
    """La de una versión que aún lo llevaba dentro: el índice es el de la copia, en su archivo."""
    _index(cfg, "now")
    before = tmp_path / "before"
    before.mkdir()
    for number, file in available_migrations():
        if number < connection.FINDER_OUT:
            shutil.copy(file, before)
    old = tmp_path / "old.db"
    with monkeypatch.context() as patch:
        patch.setattr(connection, "MIGRATIONS_DIR", before)
        conn = connect(str(old))
        connection.migrate(conn)
        conn.execute("INSERT INTO finder_folders (place, rel) VALUES ('local|/x', 'then')")
        conn.commit()
        conn.close()
    made = tmp_path / "storageweb-backup-20260101-000000.tar.gz"
    manifest = {"format": 1, "schema_version": connection.FINDER_OUT - 1}
    made.write_bytes(backup_tar({"storageweb.db": old.read_bytes()}, manifest))
    archive.restore_online(cfg, made)
    assert _index(cfg) == ["then"]
