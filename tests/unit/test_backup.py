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
                     (json.dumps([{"uid": "x", "enabled": True, "secret_expires": when},
                                  {"uid": "y", "provider": "msal", "desktop_sign_in": True, "label": '"provider":"msal"'}]), when))
        conn.execute("INSERT INTO notifications (channel, audience, event, payload) "
                     "VALUES ('email', 'admin', 'login_blocked', ?)",
                     (json.dumps({"event": {"ts": when, "action": "login_blocked", "user": "ana", "user_name": "Ana"},
                                  "by": "root", "expires": when}),))
        conn.execute("INSERT INTO settings (key, value, updated_at) VALUES ('maintenance_state', ?, ?)",
                     (json.dumps({"advisories": {"checked": 2, "vuln_packages": 1,
                                                 "rows": [{"newest": "3.1", "vulns": [{"published": True}]}]},
                                  "storage_space": {"locations": {"n": {"ours": {"used": 3, "complete": False}}}},
                                  "notify_alerts_seen": {"backup": {"level": "warn", "since": when, "sent": when}},
                                  "db_integrity": {"ok": True, "by": "ana", "seconds": 2},
                                  "ipban_prune": when,
                                  "task_results": {"cleanup": {"by": "ana", "error": ""}, "backup": {"error": ""}},
                                  "location_tests": {"n": {"ok": True, "by": "web", "changes": [{"by": "task"}, {}]}}}),
                      when))
        conn.executemany("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)", [
            ("state:location_modes", json.dumps({"n": {"mode": "maintenance", "message": "Discos", "at": when, "by": "ana", "by_id": 7},
                                                  "m": {"mode": "read_only"}}), when),
            ("state:service_closures", json.dumps({"dav": {"reason": "obra", "at": when, "by": "ana"}}), when),
            ("notify_m365_account",
             json.dumps({"account": "avisos@x.es", "tenant": "t", "at": when, "by": "ana", "by_id": 7}), when)])
        conn.execute("INSERT INTO settings_values (profile, path, value, updated_at) VALUES ('default', 'vscode.groups', ?, ?)",
                     (json.dumps([{"group": "g", "locked": {"pollSeconds": 5}, "inherit": False}]), when))
        # Las subidas a medias: la de una cuenta que ya no está no pasa (user_id es ahora una clave ajena)
        conn.execute("INSERT INTO users (id, uid, username, source, created_at, updated_at) "
                     "VALUES (7, 'u-ana', 'ana', 'local', ?, ?)", (when, when))
        conn.executemany("INSERT INTO uploads (id, user_id, root, dir_rel, dir_path, filename, size, created_at, updated_at) "
                         "VALUES (?, ?, 'home', '', '/x', 'a.bin', 3, ?, ?)", [("mia", 7, when, when), ("huerfana", 99, when, when)])
        # Lo que señala algo de una carpeta: su clave, la ruta y el historial de Buscar de cada persona
        conn.execute("UPDATE users SET ui = ? WHERE id = 7", (json.dumps({"search_history": [
            {"q": "acta", "match": "any", "inside": True, "n": 2, "more": True, "found": 5}],
             "browse": {"shown": ["name", "size"], "details": True}}),))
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
        # Una cuenta bloqueada, los bloqueos de direcciones y los enlaces para compartir
        conn.execute("INSERT INTO users (id, uid, username, source, enabled, disabled_reason, disabled_until, disabled_note, "
                     "disabled_at, disabled_by_id, created_at, updated_at) "
                     "VALUES (8, 'u-luis', 'luis', 'local', 0, 'blocked', ?, 'vacaciones', ?, 7, ?, ?)", (when, when, when, when))
        conn.executemany("INSERT INTO settings_values (profile, path, value, updated_at) VALUES ('default', ?, ?, ?)", [
            ("security.ipban_threshold", "9", when), ("security.lockout_minutes", "20", when), ("sharing.links", "false", when),
            ("sharing.keep_days", "90", when), ("branding.share_panel", '"veil"', when), ("permissions.user.share", "true", when),
            ("maintenance.schedule", '{"ipban_prune": 120, "cleanup": 60, "password_list": 1440}', when)])
        conn.executemany("INSERT INTO roles (key, label, permissions, updated_at) VALUES (?, ?, ?, ?)", [
            ("socios", "Socios", "download,share", when), ("solo", "Solo enlaces", "share", when)])
        conn.execute("INSERT INTO maintenance_runs (task, started, finished) VALUES ('ipban_prune', ?, ?)", (when, when))
        conn.executemany("INSERT INTO audit_log (ts, username, action, target, detail) VALUES (?, 'system', ?, 'fase-7', ?)", [
            (when, "maintenance_scheduled", "task=ipban_prune removed=1"), (when, "login_throttle_released", "ip"),
            (when, "settings_updated", "sharing")])
        # Las páginas y las secciones de los ajustes
        conn.execute("UPDATE users SET notify = ? WHERE id = 7", ('{"_via": ["email"]}',))
        conn.executemany("INSERT INTO settings_values (profile, path, value, updated_at) VALUES ('default', ?, ?, ?)", [
            ("storage.search_engine", '"index"', when), ("storage.quota_enforce", "false", when),
            ("storage.browse_details", "false", when), ("storage.max_file_size_mb", "50", when),
            ("storage.show_hidden", "true", when), ("advisories.min_days", "9", when),
            ("maintenance.schedule_at", '{"dependency_check": "03:00"}', when)])
        conn.execute("INSERT INTO maintenance_runs (task, started, finished) VALUES ('dependency_check', ?, ?)", (when, when))
        conn.execute("INSERT INTO notifications (channel, audience, event, payload) VALUES ('email', 'admin', 'alert', ?)",
                     (json.dumps({"kind": "alert", "key": "backup", "page": "system"}),))
        conn.executemany("INSERT INTO audit_log (ts, username, action, target, detail) VALUES (?, 'ana', ?, 'fase-8', ?)", [
            (when, "dependencies_checked", "packages=3"), (when, "settings_updated", "storage"),
            (when, "settings_updated", "security"), (when, "settings_updated", "general"),
            (when, "settings_field_reset", "storage.search_engine"),
            (when, "maintenance_run", "task=dependency_check packages=3")])
        # El inicio de sesión, los proveedores y sus avisos
        conn.execute("UPDATE users SET notify = ? WHERE id = 8", ('{"new_sign_in": ["email"], "_via": ["email"]}',))
        conn.executemany("INSERT INTO settings_values (profile, path, value, updated_at) VALUES ('default', ?, ?, ?)", [
            ("auth.saml.providers", json.dumps([{"uid": "s", "preset": "entraid", "entra_app_id": "app", "entra_tenant_id": "ten",
                                                 "entra_cert_thumbprint": "ab", "desktop_sign_in": True}]), when),
            ("auth.ldap.providers", json.dumps([{"uid": "l", "groups": "memberof", "role_mappings": {"groups": "user"},
                                                "verify_cert": False, "timeout": 5}]), when),
            ("notifications.events", '{"account_locked": ["email"], "admin_sign_in": []}', when),
            ("notifications.personal_off", '["new_sign_in"]', when),
            ("notifications.email.graph_tenant", '"ten"', when)])
        conn.execute("INSERT INTO settings (key, value, updated_at) VALUES ('state:signin_scopes:oidc-x', ?, ?)",
                     (json.dumps({"scopes": ["openid"], "source": "signin"}), when))
        conn.execute("INSERT INTO notifications (channel, audience, event, payload) VALUES ('email', 'admin', 'account_locked', '{}')")
        conn.executemany("INSERT INTO audit_log (ts, username, action, target, detail) VALUES (?, 'fase-9', ?, ?, ?)", [
            (when, "oidc_provider_added", None, "oidc-x:google"), (when, "ldap_provider_removed", None, "ldap-l"),
            (when, "saml_entra_cert_renewed", "app", when), (when, "entra_flow_started", None, "saml-renew"),
            (when, "entra_app_register_failed", None, "saml-renew:no"), (when, "user_enabled", "ana", "oidc-x:signin"),
            (when, "mfa_failed", None, "stage=enrol error=empty"),
            (when, "settings_field_reset", None, "notifications.email.graph_tenant")])
        # Las tareas, la auditoría y los avisos con los verbos de antes
        conn.executemany("INSERT INTO maintenance_runs (task, started, finished) VALUES (?, ?, ?)", [
            ("cleanup", when, when), ("audit_purge", when, when), ("trash_cleanup", when, when)])
        conn.execute("INSERT INTO maintenance_hours (task, hour, runs) VALUES ('cleanup', ?, 2)", (when,))
        conn.execute("INSERT INTO notifications (channel, audience, event, payload) VALUES ('email', 'admin', 'critical', ?)",
                     (json.dumps({"event": {"action": "audit_purged", "detail": "3"}}),))
        conn.executemany("INSERT INTO audit_log (ts, username, action, target, detail) VALUES (?, 'fase-10', ?, NULL, ?)", [
            (when, "audit_purged", "3"), (when, "links_purged", "links=1 events=0"), (when, "webdav_checked", "ok"),
            (when, "telegram_linked", None), (when, "telegram_unlinked", None), (when, "mail_app_unlinked", None),
            (when, "maintenance_run", "task=cleanup closed=1"), (when, "maintenance_failed", "task=audit_purge error=cleanup"),
            (when, "maintenance_run", "task=trash_cleanup")])
        # La papelera, el buscador, las ubicaciones, Integridad y las claves de los avisos
        conn.execute("INSERT INTO trash (uid, root, base, rel, name, deleted_at, state, folder, fold, size) "
                     "VALUES ('t1', 'home', '/b', 'Año.txt', 'Año.txt', ?, 'trash', 'ab/t1', 'ano.txt', 5)", (when,))
        conn.execute("INSERT INTO recent (user_id, root, rel, fold, action, ts) VALUES (7, 'home', 'Á.txt', 'a.txt', 'download', ?)",
                     (when,))
        conn.execute("INSERT INTO search_folders (place, rel, listed_at) VALUES ('p', '', ?)", (when,))
        conn.execute("INSERT INTO search_files (place, rel, parent, name, fold) VALUES ('p', 'Á.txt', '', 'Á.txt', 'a.txt')")
        conn.executemany("INSERT INTO locations (profile, uid, label, type, updated_at) VALUES ('default', ?, ?, ?, ?)", [
            ("l-smb", "NAS", "smb", when), ("l-az", "Azure", "azure", when), ("l-dav", "DAV", "webdav", when)])
        conn.executemany("INSERT INTO location_options (profile, location, name, value) VALUES ('default', ?, ?, ?)", [
            ("l-smb", "server", '"nas"'), ("l-smb", "search", '"names"'), ("l-az", "endpoint", '"https://x"'),
            ("l-dav", "server", '"no es SMB"')])
        conn.executemany("INSERT INTO roles (key, label, permissions, updated_at) VALUES (?, ?, ?, ?)", [
            ("papelera", "Papelera", "download,trash,quarantine", when)])
        conn.executemany("INSERT INTO settings_values (profile, path, value, updated_at) VALUES ('default', ?, ?, ?)", [
            ("permissions.user.trash", "true", when), ("storage.hidden", '["*.tmp"]', when),
            ("trash.replaced_folders", "false", when),
            ("security.credentials", '[{"uid": "c", "kind": "azure", "label": "\\"kind\\":\\"azure\\""}]', when)])
        conn.executemany("INSERT INTO alert_snoozes (user_id, key, until) VALUES (7, ?, ?)", [
            ("offsite_failed", when), ("location_space_l-smb", when), ("backup", when)])
        conn.execute("INSERT INTO maintenance_runs (task, started, finished) VALUES ('search_index', ?, ?)", (when, when))
        conn.executemany("INSERT INTO audit_log (ts, username, action, target, detail) VALUES (?, 'fase-11', ?, NULL, ?)", [
            (when, "search_index_cleared", None), (when, "alert_unsnoozed", "backup"),
            (when, "integrity_mass_change", "files=9"), (when, "settings_updated", "search"),
            (when, "settings_field_reset", "storage.hidden"), (when, "maintenance_run", "task=search_index files=1"),
            (when, "search", "informe")])
        # Los detalles de la auditoría, que no siempre eran pares «clave=valor»
        conn.executemany("INSERT INTO audit_log (ts, username, action, target, detail) VALUES (?, 'fase-12', ?, NULL, ?)", [
            (when, "login", "oidc-x+mfa"), (when, "login_failed", "bad_token via=webdav"), (when, "login_wait", "mfa wait=4"),
            (when, "ip_banned", "manual:obra = ruido services=webdav"), (when, "ip_banned", "auto:trap:admin"),
            (when, "restore", "schema 3->5; safety copia.tar.gz; sessions 2"), (when, "delete", "trash via=webdav token=mi portátil"),
            (when, "share_updated", "ana=read, ventas=write"), (when, "link_download", "link=ab owner=ana 77"),
            (when, "ip_banned", "manual:obra"), (when, "location_tested", "draft: ok"), (when, "location_tested", "draft: no se pudo"),
            (when, "vulnerabilities_checked", "packages=3 vulnerable=1 advisories=1 behind=0"),
            (when, "algo_que_no_existe", "texto libre")])
        # Los ajustes y la tarea de las contraseñas comunes, con sus nombres de antes
        conn.executemany("INSERT INTO settings_values (profile, path, value, updated_at) VALUES ('default', ?, ?, ?)", [
            ("security.password_check", "false", when), ("security.password_blocklist", '["obra"]', when),
            ("security.webdav_networks", '["10.0.0.0/8"]', when), ("audit.tls_verify", "false", when)])
        conn.executemany("INSERT INTO location_options (profile, location, name, value) VALUES ('default', 'l-dav', ?, ?)", [
            ("timeout", "30"), ("verify_tls", "false")])
        conn.execute("INSERT INTO maintenance_runs (task, started, finished) VALUES ('password_list', ?, ?)", (when, when))
        conn.executemany("INSERT INTO audit_log (ts, username, action, target, detail) VALUES (?, 'fase-13', ?, NULL, ?)", [
            (when, "password_list_updated", "source=auto count=9"), (when, "password_list_reset", None),
            (when, "maintenance_run", "task=password_list count=9"), (when, "secrets_key_rotated", "count=1")])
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
        {"uid": "x", "enabled": True, "secret_expires_at": when},
        {"uid": "y", "sso_library": "msal", "desktop_login": True, "label": '"provider":"msal"'}]
    assert json.loads(conn.execute("SELECT payload FROM notifications ORDER BY id").fetchone()["payload"]) == {
        "audit_row": {"at": when, "action": "login_blocked", "username": "ana", "shown_name": "Ana"}, "sent_by": "root",
        "expires_at": when}
    state = json.loads(conn.execute("SELECT value FROM state WHERE key = 'state:maintenance'").fetchone()["value"])
    assert state["notify_alerts_seen"] == {"backup": {"tone": "warn", "alert_since": when, "sent_at": when}}
    # 003: quién lo hizo se llama según su papel y cada identificador dice de qué es
    assert values["vscode.groups"] == [{"group_uid": "g", "required": {"pollSeconds": 5}, "inherit": False}]
    assert state["db_integrity"] == {"ok": True, "checked_by": "ana", "duration_seconds": 2}
    assert state["task_results"] == {"session_cleanup": {"created_by": "ana", "error": ""}, "backup": {"error": ""}}
    assert state["location_tests"] == {"n": {"ok": True, "test_origin": "web", "changes": [{"test_origin": "task"}, {}]}}
    stored = {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT key, value FROM state")
              if r["key"] in ("state:location_modes", "state:service_closures", "state:m365_account")}
    assert stored == {
        "state:location_modes": {"n": {"mode": "maintenance", "note": "Discos", "set_at": when, "set_by": "ana", "set_by_id": 7},
                                 "m": {"mode": "read_only"}},
        "state:service_closures": {"webdav": {"note": "obra", "closed_at": when, "closed_by": "ana"}},
        "state:m365_account": {"account": "avisos@x.es", "tenant_id": "t", "connected_at": when, "connected_by": "ana",
                               "connected_by_id": 7}}
    # 004: la clave de una carpeta es root_key; una ruta dentro, rel; la preparación de una subida, staging_dir
    assert [tuple(r) for r in conn.execute("SELECT id, user_id, root_key, staging_dir FROM uploads")] == [("mia", 7, "home", "/x")]
    assert json.loads(conn.execute("SELECT ui_prefs FROM users WHERE id = 7").fetchone()["ui_prefs"]) == {
        "search_history": [{"q": "acta", "match": "any", "search_content": True, "count": 2, "has_more": True,
                            "result_count": 5}],
        "browse": {"visible_columns": ["name", "size"], "details_open": True}}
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
    assert state["advisories_result"] == {"checked_count": 2, "vulnerable_count": 1,
                                          "rows": [{"published_version": "3.1", "vulns": [{"severity_published": True}]}]}
    assert state["storage_space"]["locations"]["n"]["ours"] == {"used": 3, "size_complete": False}
    assert [r["detail"] for r in conn.execute("SELECT detail FROM audit_log WHERE target = 'home:/a' ORDER BY id")] == [
        'via=webdav token="portatil"', 'nuevo via=vscode token="Visual Studio Code (PC)"', 'via=api token="copias"', None,
        "home:/a via=links"]
    # 007: una cuenta bloqueada, los bloqueos de direcciones, la carpeta compartida y el enlace
    assert tuple(conn.execute("SELECT blocked_until, blocked_note, blocked_at, blocked_by, blocked_by_id FROM users WHERE id = 8")
                 .fetchone()) == (when, "vacaciones", when, "ana", 7)
    assert {k: values.get(k) for k in ("security.ip_ban_threshold", "security.block_minutes", "links.enabled", "links.keep_days",
                                       "branding.link_panel", "permissions.user.share_links", "maintenance.schedule")} == {
        "security.ip_ban_threshold": 9, "security.block_minutes": 20, "links.enabled": False, "links.keep_days": 90,
        "branding.link_panel": "veil", "permissions.user.share_links": True,
        "maintenance.schedule": {"ip_ban_cleanup": 120, "session_cleanup": 60, "common_passwords": 1440}}
    assert dict(tuple(r) for r in conn.execute("SELECT key, permissions FROM roles WHERE key IN ('socios', 'solo')")) == {
        "socios": "download,share_links", "solo": "share_links"}
    assert (state["ip_ban_cleanup"], conn.execute("SELECT task FROM maintenance_runs ORDER BY id").fetchone()["task"]) == (when, "ip_ban_cleanup")
    assert [tuple(r) for r in conn.execute("SELECT action, detail FROM audit_log WHERE target = 'fase-7' ORDER BY id")] == [
        ("maintenance_scheduled", "task=ip_ban_cleanup removed=1"), ("login_throttle_removed", "kind=ip"), ("settings_updated", "section=links")]
    # 008: la clave de cada página y la sección de cada ajuste
    assert json.loads(conn.execute("SELECT notification_choices FROM users WHERE id = 7").fetchone()[0]) == {"_via": ["email"]}
    assert {k: v for k, v in values.items() if k.split(".")[0] in ("storage", "finder", "quotas", "uploads", "tables",
                                                                  "vulnerabilities")} == {
        "finder.engine": "index", "quotas.enforce": False, "tables.browse_details": False, "uploads.max_file_size_mb": 50,
        "storage.show_dotfiles": True, "storage.hidden_patterns": ["*.tmp"], "vulnerabilities.min_days": 9}
    assert values["maintenance.schedule_at"] == {"vulnerability_check": "03:00"}
    assert [r["task"] for r in conn.execute("SELECT task FROM maintenance_runs ORDER BY id")] == [
        "ip_ban_cleanup", "vulnerability_check", "session_cleanup", "audit_cleanup", "trash_cleanup", "finder_index", "common_passwords"]
    assert [json.loads(r["payload"])["page"] for r in conn.execute("SELECT payload FROM notifications WHERE event = 'alert'")] == ["about"]
    assert [tuple(r) for r in conn.execute("SELECT action, detail FROM audit_log WHERE target = 'fase-8' ORDER BY id")] == [
        ("vulnerabilities_checked", "checked_count=3"), ("settings_updated", "section=homes"), ("settings_updated", "section=blocking"),
        ("settings_updated", "section=general"), ("settings_field_reset", "fields=finder.engine"),
        ("maintenance_ran", "task=vulnerability_check packages=3")]
    # 009: el inicio de sesión es login; Entra ID, entraid; y un proveedor es el objeto de lo que se le hace
    assert values["auth.saml.providers"] == [{"uid": "s", "preset": "entraid", "entraid_client_id": "app", "entraid_tenant_id": "ten",
                                              "entraid_cert_thumbprint": "ab", "desktop_login": True}]
    assert values["auth.ldap.providers"] == [{"uid": "l", "group_mode": "memberof", "role_mappings": {"groups": "user"},
                                              "tls_verify": False, "timeout_seconds": 5}]
    assert {k: v for k, v in values.items() if k.startswith("notifications.")} == {
        "notifications.events": {"login_blocked": ["email"], "admin_login": []}, "notifications.personal_not_offered": ["new_login"],
        "notifications.email.graph_tenant_id": "ten"}
    assert json.loads(conn.execute("SELECT notification_choices FROM users WHERE id = 8").fetchone()[0]) == {
        "new_login": ["email"], "_via": ["email"]}
    assert json.loads(conn.execute("SELECT value FROM state WHERE key = 'state:login_scopes:oidc-x'").fetchone()[0]) == {
        "scopes": ["openid"], "source": "login"}
    assert conn.execute("SELECT COUNT(*) FROM notifications WHERE event = 'login_blocked'").fetchone()[0] == 2
    assert [tuple(r) for r in conn.execute("SELECT action, target, detail FROM audit_log WHERE username = 'fase-9' ORDER BY id")] == [
        ("provider_created", "oidc-x", "preset=google"), ("provider_deleted", "ldap-l", None), ("entraid_cert_rotated", "app", when),
        ("entraid_flow_started", None, "section=saml kind=rotate"), ("entraid_app_failed", None, "saml-rotate:no"),
        ("user_enabled", "ana", "source=oidc-x reason=login"), ("mfa_failed", None, "stage=enroll reason=empty"),
        ("settings_field_reset", None, "fields=notifications.email.graph_tenant_id")]
    # 010: limpiar es cleanup y cleaned; conectar, connected; probar, tested
    assert tuple(conn.execute("SELECT task, runs FROM maintenance_hours").fetchone()) == ("session_cleanup", 2)
    payload = conn.execute("SELECT payload FROM notifications WHERE event = 'critical'").fetchone()[0]
    assert json.loads(payload)["audit_row"]["action"] == "audit_cleaned"
    assert [tuple(r) for r in conn.execute("SELECT action, detail FROM audit_log WHERE username = 'fase-10' ORDER BY id")] == [
        ("audit_cleaned", "count=3"), ("link_cleaned", "link_count=1 event_count=0"), ("webdav_tested", "result=ok"), ("telegram_connected", None),
        ("telegram_disconnected", None), ("mail_app_unregistered", None), ("maintenance_ran", "task=session_cleanup closed=1"),
        ("maintenance_failed", "task=audit_cleanup error=cleanup"), ("maintenance_ran", "task=trash_cleanup")]
    # 011: la papelera, el buscador (finder), las ubicaciones y las claves de los avisos (<entidad>_<estado>[:cuál])
    assert tuple(conn.execute("SELECT stored_rel, name_fold FROM trash_items").fetchone()) == ("ab/t1", "ano.txt")
    assert tuple(conn.execute("SELECT items, size FROM trash_usage").fetchone()) == (1, 5)
    assert conn.execute("SELECT rel_fold FROM recent_items").fetchone()[0] == "a.txt"
    assert (conn.execute("SELECT name_fold FROM finder_files").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM finder_folders").fetchone()[0]) == ("a.txt", 1)
    assert [tuple(r) for r in conn.execute("SELECT location_uid, name FROM location_options ORDER BY location_uid, name")] == [
        ("l-az", "endpoint_url"), ("l-dav", "server"), ("l-dav", "timeout_seconds"), ("l-dav", "tls_verify"), ("l-smb", "host"), ("l-smb", "search_mode")]
    assert conn.execute("SELECT permissions FROM roles WHERE key = 'papelera'").fetchone()[0] == \
        "download,view_trash,download_quarantined"
    assert (values["permissions.user.view_trash"], values["storage.hidden_patterns"], values["trash.keep_replaced_folders"]) == (
        True, ["*.tmp"], False)
    assert values["security.credentials"] == [{"uid": "c", "kind": "storage_key", "label": '"kind":"azure"'}]
    assert [r["key"] for r in conn.execute("SELECT key FROM alert_snoozes ORDER BY key")] == [
        "backup", "backup_offsite_failed", "location_space:l-smb"]
    assert [tuple(r) for r in conn.execute("SELECT action, detail FROM audit_log WHERE username = 'fase-11' ORDER BY id")] == [
        ("finder_index_cleared", None), ("alert_woken", "backup"), ("integrity_mass_changed", "files=9"),
        ("settings_updated", "section=finder"), ("settings_field_reset", "fields=storage.hidden_patterns"),
        ("maintenance_ran", "task=finder_index files=1"), ("search", 'query="informe"')]
    # 012: cada detalle de la auditoría, en pares «clave=valor»; lo que no se reconoce, como estaba
    assert [tuple(r) for r in conn.execute("SELECT action, detail FROM audit_log WHERE username = 'fase-12' ORDER BY id")] == [
        ("login", "method=oidc-x mfa=yes"), ("login_failed", "reason=token_invalid via=webdav"),
        ("login_throttled", "stage=mfa wait=4"), ("ip_banned", 'trigger=manual services=webdav note="obra \\u003d ruido"'),
        ("ip_banned", 'trigger=auto reason=trap name="admin"'),
        ("backup_restored", "schema_from=3 schema_to=5 safety=copia.tar.gz sessions_closed=2"),
        ("delete", 'mode=trash via=webdav token="mi portátil"'), ("share_updated", 'access="ana:read, ventas:write"'),
        ("link_downloaded", "link=ab owner=ana size=77"), ("ip_banned", 'trigger=manual note="obra"'),
        ("location_tested", "result=ok draft=yes"), ("location_tested", 'result=failed error="no se pudo" draft=yes'),
        ("vulnerabilities_checked", "checked_count=3 vulnerable_count=1 advisory_count=1 behind_count=0"),
        ("algo_que_no_existe", "texto libre")]
    # 013: los ajustes, por lo que son; y la lista de contraseñas comunes, common_passwords también como tarea
    assert (values["security.password_reject_common"], values["security.password_reject_words"],
            values["security.webdav_allowed_networks"], values["audit.syslog_tls_verify"]) == (False, ["obra"], ["10.0.0.0/8"], False)
    assert [tuple(r) for r in conn.execute("SELECT action, detail FROM audit_log WHERE username = 'fase-13' ORDER BY id")] == [
        ("common_passwords_updated", "source=auto count=9"), ("common_passwords_reset", None),
        ("maintenance_ran", "task=common_passwords count=9"), ("encryption_key_rotated", "count=1")]
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()
