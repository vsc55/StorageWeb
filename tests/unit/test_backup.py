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
                     (json.dumps({"event": {"ts": when, "action": "login_blocked", "user": "ana", "user_name": "Ana"},
                                  "by": "root", "expires": when}),))
        conn.execute("INSERT INTO settings (key, value, updated_at) VALUES ('maintenance_state', ?, ?)",
                     (json.dumps({"advisories": {"checked": 2, "vuln_packages": 1, "rows": [{"vulns": [{"published": True}]}]},
                                  "storage_space": {"locations": {"n": {"ours": {"used": 3, "complete": False}}}},
                                  "notify_alerts_seen": {"backup": {"level": "warn", "since": when, "sent": when}},
                                  "db_integrity": {"ok": True, "by": "ana", "seconds": 2},
                                  "task_results": {"cleanup": {"by": "ana", "error": ""}, "backup": {"error": ""}},
                                  "location_tests": {"n": {"ok": True, "by": "web", "changes": [{"by": "task"}, {}]}}}),
                      when))
        conn.executemany("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)", [
            ("state:location_modes", json.dumps({"n": {"mode": "maintenance", "message": "Discos", "at": when, "by": "ana", "by_id": 7},
                                                  "m": {"mode": "read_only"}}), when),
            ("state:service_closures", json.dumps({"dav": {"reason": "obra", "at": when, "by": "ana"}}), when),
            ("notify_m365_account", json.dumps({"account": "avisos@x.es", "at": when, "by": "ana", "by_id": 7}), when)])
        conn.execute("INSERT INTO settings_values (profile, path, value, updated_at) VALUES ('default', 'vscode.groups', ?, ?)",
                     (json.dumps([{"group": "g", "locked": {"pollSeconds": 5}, "inherit": False}]), when))
        # Las subidas a medias: la de una cuenta que ya no está no pasa (user_id es ahora una clave ajena)
        conn.execute("INSERT INTO users (id, uid, username, source, created_at, updated_at) "
                     "VALUES (7, 'u-ana', 'ana', 'local', ?, ?)", (when, when))
        conn.executemany("INSERT INTO uploads (id, user_id, root, dir_rel, dir_path, filename, size, created_at, updated_at) "
                         "VALUES (?, ?, 'home', '', '/x', 'a.bin', 3, ?, ?)", [("mia", 7, when, when), ("huerfana", 99, when, when)])
        # Lo que señala algo de una carpeta: su clave, la ruta y el historial de Buscar de cada persona
        conn.execute("UPDATE users SET ui = ? WHERE id = 7", (json.dumps({"search_history": [
            {"q": "acta", "match": "any", "inside": True, "n": 2, "more": True}], "browse": {"details": True}}),))
        conn.execute("INSERT INTO favorites (user_id, root, rel, is_dir) VALUES (7, 'home', 'Docs/a.txt', 0)")
        conn.execute("INSERT INTO share_link_events (link_uid, owner, event, target, path, at) "
                     "VALUES ('l', 'ana', 'download', 'home:/Docs', 'Docs/a.txt', ?)", (when,))
        # Los nombres y las notas que pone una persona
        conn.execute("INSERT INTO api_tokens (user_id, name, token_hash, prefix, scope, created_at) "
                     "VALUES (7, 'copias', 'h', 'sw_1', 'read', ?)", (when,))
        conn.execute("INSERT INTO ip_rules (kind, network, reason, created_at) VALUES ('ban', '203.0.113.7', 'abuso', ?)", (when,))
        # Las vías, los sí/no y los ajustes que cambian de nombre
        conn.execute("INSERT INTO ip_rules (kind, network, services, created_at) VALUES ('ban', '203.0.113.8', 'dav,api', ?)",
                     (when,))
        conn.executemany("INSERT INTO settings_values (profile, path, value, updated_at) VALUES ('default', ?, ?, ?)", [
            ("security.max_login_failures", "7", when), ("maintenance.audit_retention_days", "30", when),
            ("integrity.block", "true", when)])
        conn.execute("INSERT INTO shares (profile, uid, address, label, path, trash, updated_at) "
                     "VALUES ('default', 's-1', 'docs', 'Docs', '/docs', 0, ?)", (when,))
        conn.execute("INSERT INTO share_access (profile, share, kind, ref, level) VALUES ('default', 's-1', 'all', '*', 'read')")
        conn.executemany("INSERT INTO audit_log (ts, username, action, target, detail) VALUES (?, 'ana', ?, 'home:/a', ?)", [
            (when, "upload", "webdav token=portatil"), (when, "upload", "webdav:nuevo app=vscode token=Visual Studio Code (PC)"),
            (when, "delete", "api token=copias"), (when, "mkdir", ""), (when, "integrity_refused", "link:home:/a")])
        conn.commit()
        conn.close()
        made = archive.create(old, tmp_path / "copias")
        assert archive.read_manifest(made)["schema_version"] == 1

    manifest = archive.restore_online(cfg, made)
    assert manifest["restored_schema_version"] == available_migrations()[-1][0]
    conn = connect(cfg["database"])
    assert conn.execute("SELECT at FROM audit_log WHERE action = 'login'").fetchone()["at"] == when
    values = {r["field"]: json.loads(r["value"]) for r in conn.execute("SELECT field, value FROM settings_values")}
    assert values["auth.oidc.providers"] == [
        {"uid": "x", "enabled": True, "secret_expires_at": when}, {"uid": "y"}]
    assert json.loads(conn.execute("SELECT payload FROM notifications").fetchone()["payload"]) == {
        "event": {"at": when, "action": "login_blocked", "username": "ana", "shown_name": "Ana"}, "sent_by": "root",
        "expires_at": when}
    state = json.loads(conn.execute("SELECT value FROM settings WHERE key = 'maintenance_state'").fetchone()["value"])
    assert state["notify_alerts_seen"] == {"backup": {"tone": "warn", "alert_since": when, "sent_at": when}}
    # 003: quién lo hizo se llama según su papel y cada identificador dice de qué es
    assert values["vscode.groups"] == [{"group_uid": "g", "locked": {"pollSeconds": 5}, "inherit": False}]
    assert state["db_integrity"] == {"ok": True, "checked_by": "ana", "duration_seconds": 2}
    assert state["task_results"] == {"cleanup": {"created_by": "ana", "error": ""}, "backup": {"error": ""}}
    assert state["location_tests"] == {"n": {"ok": True, "test_origin": "web", "changes": [{"test_origin": "task"}, {}]}}
    stored = {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT key, value FROM settings")
              if r["key"] in ("state:location_modes", "state:service_closures", "notify_m365_account")}
    assert stored == {
        "state:location_modes": {"n": {"mode": "maintenance", "note": "Discos", "set_at": when, "set_by": "ana", "set_by_id": 7},
                                 "m": {"mode": "read_only"}},
        "state:service_closures": {"webdav": {"note": "obra", "closed_at": when, "closed_by": "ana"}},
        "notify_m365_account": {"account": "avisos@x.es", "connected_at": when, "connected_by": "ana", "connected_by_id": 7}}
    # 004: la clave de una carpeta es root_key; una ruta dentro, rel; la preparación de una subida, staging_dir
    assert [tuple(r) for r in conn.execute("SELECT id, user_id, root_key, staging_dir FROM uploads")] == [("mia", 7, "home", "/x")]
    assert json.loads(conn.execute("SELECT ui FROM users WHERE id = 7").fetchone()["ui"]) == {
        "search_history": [{"q": "acta", "match": "any", "search_content": True, "count": 2, "has_more": True}], "browse": {"details": True}}
    assert tuple(conn.execute("SELECT root_key, rel FROM favorites").fetchone()) == ("home", "Docs/a.txt")
    assert tuple(conn.execute("SELECT target_key, rel FROM share_link_events").fetchone()) == ("home:/Docs", "Docs/a.txt")
    # 005: el nombre que pone una persona es label; el de un archivo, name; lo que escribe a mano, note (también arriba)
    assert conn.execute("SELECT label FROM api_tokens").fetchone()["label"] == "copias"
    assert conn.execute("SELECT name FROM uploads").fetchone()["name"] == "a.bin"
    assert conn.execute("SELECT note FROM ip_rules").fetchone()["note"] == "abuso"
    # 006: los sí/no, las cantidades, lo que se guarda y las vías
    assert (values["security.ip_max_failures"], values["maintenance.audit_keep_days"], values["integrity.block_enabled"]) == (7, 30, True)
    assert conn.execute("SELECT services FROM ip_rules WHERE network = '203.0.113.8'").fetchone()["services"] == "webdav,api"
    assert conn.execute("SELECT trash_enabled FROM shares").fetchone()["trash_enabled"] == 0
    assert conn.execute("SELECT access_level FROM share_access").fetchone()["access_level"] == "read"
    assert state["advisories"] == {"checked_count": 2, "vulnerable_count": 1, "rows": [{"vulns": [{"severity_published": True}]}]}
    assert state["storage_space"]["locations"]["n"]["ours"] == {"used": 3, "size_complete": False}
    assert [r["detail"] for r in conn.execute("SELECT detail FROM audit_log WHERE target = 'home:/a' ORDER BY id")] == [
        "via=webdav token=portatil", "nuevo via=vscode token=Visual Studio Code (PC)", "via=api token=copias", "",
        "home:/a via=links"]
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()
