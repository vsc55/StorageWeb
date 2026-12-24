"""Copias de seguridad y restauración (sin Flask)."""
from __future__ import annotations

import json
import os
import shutil
import tarfile
import time

import pytest

from storageweb.core.backups import archive
from storageweb.db import available_migrations, connect, connection, init_db
from storageweb.db.repositories import users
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
        assert set(tar.getnames()) == {"manifest.json", "storageweb.db", "config.json", "secret_key"}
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
    previous = list((tmp_path / "data").glob("storageweb.db.antes-de-restaurar-*"))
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


def test_keep_prunes_old(cfg, tmp_path):
    out = tmp_path / "copias"
    made = []
    for _ in range(4):
        made.append(archive.create(cfg, out, keep=2))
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
    """Una copia hecha con un esquema anterior se pone al día al restaurarla: el esquema y también lo que va dentro
    de un JSON (los ajustes guardados, los avisos en cola)."""
    old_dir = tmp_path / "esquema-1"
    old_dir.mkdir()
    shutil.copy(connection.MIGRATIONS_DIR / "001_initial.sql", old_dir)
    old = dict(cfg, database=str(tmp_path / "vieja.db"))
    when = "2026-12-01T10:00:00+00:00"
    with monkeypatch.context() as patch:
        patch.setattr(connection, "MIGRATIONS_DIR", old_dir)
        init_db(old["database"])
        conn = connect(old["database"])
        conn.execute("INSERT INTO audit_log (ts, username, action, target) VALUES (?, 'ana', 'login', 'ana')", (when,))
        conn.execute("INSERT INTO settings_values (profile, path, value, updated_at) "
                     "VALUES ('default', 'auth.oidc.providers', ?, ?)",
                     (json.dumps([{"uid": "x", "enabled": True, "secret_expires": when}, {"uid": "y"}]), when))
        conn.execute("INSERT INTO notifications (channel, audience, event, payload) "
                     "VALUES ('email', 'admin', 'login_blocked', ?)",
                     (json.dumps({"event": {"ts": when, "action": "login_blocked"}, "expires": when}),))
        conn.execute("INSERT INTO settings (key, value, updated_at) VALUES ('maintenance_state', ?, ?)",
                     (json.dumps({"notify_alerts_seen": {"backup": {"level": "warn", "since": when, "sent": when}}}), when))
        conn.commit()
        conn.close()
        made = archive.create(old, tmp_path / "copias")
        assert archive.read_manifest(made)["schema_version"] == 1

    manifest = archive.restore_online(cfg, made)
    assert manifest["restored_schema_version"] == available_migrations()[-1][0]
    conn = connect(cfg["database"])
    assert conn.execute("SELECT at FROM audit_log WHERE action = 'login'").fetchone()["at"] == when
    assert json.loads(conn.execute("SELECT value FROM settings_values").fetchone()["value"]) == [
        {"uid": "x", "enabled": True, "secret_expires_at": when}, {"uid": "y"}]
    assert json.loads(conn.execute("SELECT payload FROM notifications").fetchone()["payload"]) == {
        "event": {"at": when, "action": "login_blocked"}, "expires_at": when}
    state = json.loads(conn.execute("SELECT value FROM settings WHERE key = 'maintenance_state'").fetchone()["value"])
    assert state["notify_alerts_seen"] == {"backup": {"level": "warn", "alert_since": when, "sent_at": when}}
    conn.close()
