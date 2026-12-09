"""Migraciones versionadas de la base de datos."""
import sqlite3

import pytest

from storageweb import uids
from storageweb.db import available_migrations, connect, init_db, migrate, schema_version
from storageweb.db import connection


def test_fresh_database_gets_latest_version(tmp_path):
    db = str(tmp_path / "a.db")
    applied = init_db(db)
    latest = available_migrations()[-1][0]
    assert applied == list(range(1, latest + 1))
    conn = connect(db)
    assert schema_version(conn) == latest
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"users", "audit_log", "settings", "uploads"} <= tables


def test_idempotent(tmp_path):
    db = str(tmp_path / "a.db")
    init_db(db)
    assert init_db(db) == []


def test_initial_schema_has_the_builtin_group_and_public_ids(tmp_path):
    """La base nueva trae el grupo de serie con su uid fijo (migración 025), y el uid de las cuentas es obligatorio."""
    db = str(tmp_path / "a.db")
    init_db(db)
    conn = connect(db)
    row = conn.execute("SELECT builtin, uid FROM groups").fetchone()
    assert (row["builtin"], row["uid"]) == (1, uids.GROUP_ADMINS)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO users (username, source, created_at) VALUES ('ana', 'local', 'x')")


def test_migrations_are_consecutive():
    versions = [v for v, _ in available_migrations()]
    assert versions == list(range(1, len(versions) + 1))


def test_failed_migration_rolls_back(tmp_path, monkeypatch):
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    (mig_dir / "001_ok.sql").write_text("CREATE TABLE a (x INTEGER);", encoding="utf-8")
    (mig_dir / "002_rota.sql").write_text("CREATE TABLE b (x INTEGER); SELECT * FROM no_existe;",
                                          encoding="utf-8")
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", mig_dir)
    conn = connect(str(tmp_path / "x.db"))
    with pytest.raises(sqlite3.Error):
        migrate(conn)
    assert schema_version(conn) == 1
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "a" in tables and "b" not in tables


def test_non_consecutive_migrations_rejected(tmp_path, monkeypatch):
    (tmp_path / "001_a.sql").write_text("", encoding="utf-8")
    (tmp_path / "003_c.sql").write_text("", encoding="utf-8")
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", tmp_path)
    with pytest.raises(RuntimeError):
        available_migrations()


def test_025_names_groups_by_uid(tmp_path, monkeypatch):
    """La 025 pasa a uid lo que nombraba a los grupos por su identificador (accesos de las carpetas y la lista efectiva
    de cada persona), da al de serie su uid fijo, quita la columna ``name`` y pone el uid de ``system``/``cli`` en la
    auditoría."""
    upto = tmp_path / "hasta-024"
    upto.mkdir()
    for f in sorted(connection.MIGRATIONS_DIR.glob("*.sql")):
        if int(f.name[:3]) <= 24:
            (upto / f.name).write_bytes(f.read_bytes())
    real = connection.MIGRATIONS_DIR
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", upto)
    conn = connect(str(tmp_path / "a.db"))
    migrate(conn)
    assert schema_version(conn) == 24
    g = "INSERT INTO groups (uid, name, label, source, external_id, created_at, enabled) VALUES (?, ?, ?, ?, ?, 'x', ?)"
    conn.execute(g, ("11111111-1111-4111-8111-111111111111", "rrhh", "RR. HH.", "local", None, 1))
    conn.execute(g, ("22222222-2222-4222-8222-222222222222", "it", "IT", "entraid", "oid-it", 1))
    conn.execute(g, ("33333333-3333-4333-8333-333333333333", "viejo", "Viejo", "entraid", "oid-viejo", 0))
    u = "INSERT INTO users (uid, username, source, external_groups, groups, created_at) VALUES (?, ?, ?, ?, ?, 'x')"
    conn.execute(u, ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "ana", "entraid", "oid-it,oid-viejo,OID-Suelto",
                     "oid-it,it,rrhh,oid-suelto"))
    conn.execute(u, ("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "beto", "local", "", "viejo"))
    ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM groups")}
    users = {r["username"]: r["id"] for r in conn.execute("SELECT id, username FROM users")}
    m = "INSERT INTO user_groups (user_id, group_id, origin, added_at) VALUES (?, ?, ?, 'x')"
    conn.execute(m, (users["ana"], ids["rrhh"], "manual"))
    conn.execute(m, (users["ana"], ids["it"], "sync"))
    conn.execute(m, (users["beto"], ids["viejo"], "manual"))
    conn.execute("INSERT INTO shares (profile, name, label, path, updated_at) VALUES ('default', 'planos', 'P', '/p', 'x')")
    a = "INSERT INTO share_access (profile, share, kind, ref, level) VALUES ('default', 'planos', ?, ?, ?)"
    conn.execute(a, ("group", "rrhh", "write"))
    conn.execute(a, ("group", "oid-externo", "read"))
    conn.execute(a, ("group", "admins", "write"))
    conn.execute(a, ("user", "rrhh", "read"))                 # una persona que se llama como un grupo: no se toca
    au = "INSERT INTO audit_log (ts, username, action, level) VALUES ('x', ?, 'login', 'info')"
    for who in ("system", "cli", "ana"):
        conn.execute(au, (who,))
    conn.commit()

    monkeypatch.setattr(connection, "MIGRATIONS_DIR", real)
    assert 25 in migrate(conn)
    assert "name" not in {r[1] for r in conn.execute("PRAGMA table_info(groups)")}
    assert conn.execute("SELECT uid FROM groups WHERE builtin = 1").fetchone()[0] == uids.GROUP_ADMINS
    access = {(r["kind"], r["ref"]) for r in conn.execute("SELECT kind, ref FROM share_access")}
    assert access == {("group", "11111111-1111-4111-8111-111111111111"), ("group", "oid-externo"),
                      ("group", uids.GROUP_ADMINS), ("user", "rrhh")}
    eff = {r["username"]: r["groups"] for r in conn.execute("SELECT username, groups FROM users")}
    # Ana: lo de su proveedor (en minúsculas) + los uid de sus grupos, sin el desactivado (por su uid ni su Object ID)
    assert set(eff["ana"].split(",")) == {"oid-it", "oid-suelto", "11111111-1111-4111-8111-111111111111",
                                         "22222222-2222-4222-8222-222222222222"}
    assert eff["beto"] == ""                                  # su único grupo está desactivado
    actors = {r["username"]: r["user_uid"] for r in conn.execute("SELECT username, user_uid FROM audit_log")}
    assert actors == {"system": uids.ACTOR_SYSTEM, "cli": uids.ACTOR_CLI, "ana": None}
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("SELECT count(*) FROM user_groups").fetchone()[0] == 3   # las pertenencias van por el id


def _folder_upto(tmp_path, last: int):
    """Una carpeta con las migraciones de verdad hasta ``last`` (incluida)."""
    folder = tmp_path / f"hasta-{last:03d}"
    if not folder.exists():
        folder.mkdir()
        for f in sorted(connection.MIGRATIONS_DIR.glob("*.sql")):
            if int(f.name[:3]) <= last:
                (folder / f.name).write_bytes(f.read_bytes())
    return folder


def _migrate_upto(conn, tmp_path, monkeypatch, last: int) -> list[int]:
    """Aplica las migraciones que le faltan a ``conn`` hasta ``last``, sin las de después."""
    real = connection.MIGRATIONS_DIR
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", _folder_upto(tmp_path, last))
    try:
        return migrate(conn)
    finally:
        monkeypatch.setattr(connection, "MIGRATIONS_DIR", real)


def _upto(tmp_path, monkeypatch, last: int):
    conn = connect(str(tmp_path / f"db-{last}.db"))
    _migrate_upto(conn, tmp_path, monkeypatch, last)
    return conn


def _sv(conn, path, value, profile="default", secret=0):
    import json
    conn.execute("INSERT INTO settings_values (profile, path, value, secret, updated_at) VALUES (?, ?, ?, ?, 'x')",
                 (profile, path, json.dumps(value), secret))


def test_036_entraid_becomes_a_provider(tmp_path, monkeypatch):
    """La 036: los ajustes de auth.entraid pasan a ser un proveedor de la lista (id «entraid»), con su secreto cifrado
    tal cual, y las cuentas, los grupos, el orden de la página de entrada y los permisos concedidos, a oidc-entraid."""
    import json
    conn = _upto(tmp_path, monkeypatch, 35)
    _sv(conn, "auth.entraid.tenant_id", "t1")
    _sv(conn, "auth.entraid.client_id", "c1")
    _sv(conn, "auth.entraid.client_secret", "enc:v1:abc", secret=1)
    _sv(conn, "auth.entraid.enabled", True)
    _sv(conn, "auth.entraid.role_mappings", {"G1": "admin"})
    _sv(conn, "security.login_order", ["entraid", "local"])
    u = "INSERT INTO users (uid, username, source, external_id, created_at) VALUES (?, ?, ?, ?, 'x')"
    conn.execute(u, ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "ana", "entraid", "oid-ana"))
    conn.execute("INSERT INTO groups (uid, label, source, external_id, created_at) VALUES "
                 "('22222222-2222-4222-8222-222222222222', 'IT', 'entraid', 'g-it', 'x')")
    conn.execute("INSERT INTO settings (key, value, revision, updated_at) VALUES "
                 "('state:signin_scopes:entraid', '{}', 1, 'x')")
    conn.commit()
    assert _migrate_upto(conn, tmp_path, monkeypatch, 36) == [36]
    row = conn.execute("SELECT value, secret FROM settings_values WHERE path = 'auth.oidc.providers'").fetchone()
    items = json.loads(row["value"])
    assert row["secret"] == 1 and items == [{"id": "entraid", "label": "Entra ID", "preset": "entraid", "tenant_id": "t1",
                                             "client_id": "c1", "client_secret": "enc:v1:abc", "enabled": True,
                                             "role_mappings": {"G1": "admin"}}]
    assert not conn.execute("SELECT 1 FROM settings_values WHERE path LIKE 'auth.entraid%'").fetchone()
    assert conn.execute("SELECT source FROM users").fetchone()[0] == "oidc-entraid"
    assert conn.execute("SELECT source FROM groups WHERE label = 'IT'").fetchone()[0] == "oidc-entraid"
    order = conn.execute("SELECT value FROM settings_values WHERE path = 'security.login_order'").fetchone()[0]
    assert json.loads(order) == ["oidc-entraid", "local"]
    assert conn.execute("SELECT key FROM settings WHERE key LIKE 'state:signin_scopes:%'").fetchone()[0] == \
        "state:signin_scopes:oidc-entraid"

    # Y la 037 le da después su uid: el proveedor, sus cuentas, sus grupos, el orden y el estado van con él
    assert 37 in migrate(conn)
    row = conn.execute("SELECT value, secret FROM settings_values WHERE path = 'auth.oidc.providers'").fetchone()
    [item] = json.loads(row["value"])
    key = f"oidc-{item['uid']}"
    assert row["secret"] == 1 and "id" not in item and _is_uuid4(item["uid"])
    assert {k: v for k, v in item.items() if k != "uid"} == {
        "label": "Entra ID", "preset": "entraid", "tenant_id": "t1", "client_id": "c1",
        "client_secret": "enc:v1:abc", "enabled": True, "role_mappings": {"G1": "admin"}}
    assert conn.execute("SELECT source FROM users").fetchone()[0] == key
    assert conn.execute("SELECT source FROM groups WHERE label = 'IT'").fetchone()[0] == key
    order = conn.execute("SELECT value FROM settings_values WHERE path = 'security.login_order'").fetchone()[0]
    assert json.loads(order) == [key, "local"]
    assert conn.execute("SELECT key FROM settings WHERE key LIKE 'state:signin_scopes:%'").fetchone()[0] == \
        f"state:signin_scopes:{key}"


def test_036_uses_the_provider_of_the_same_tenant(tmp_path, monkeypatch):
    """Si ya hay en la lista un Entra ID del mismo tenant (dado de alta para probarlo), las cuentas van a él y los
    ajustes de antes se quitan (los suyos mandan); una cuenta que ya estaba en los dos se queda donde estaba."""
    import json
    conn = _upto(tmp_path, monkeypatch, 35)
    _sv(conn, "auth.entraid.tenant_id", "T1")
    _sv(conn, "auth.entraid.client_id", "viejo")
    mine = [{"id": "google", "preset": "google", "issuer": "https://accounts.google.com"},
            {"id": "contoso", "preset": "entraid", "tenant_id": "t1", "client_id": "nuevo"}]
    _sv(conn, "auth.oidc.providers", mine)
    u = "INSERT INTO users (uid, username, source, external_id, created_at) VALUES (?, ?, ?, ?, 'x')"
    conn.execute(u, ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "ana", "entraid", "oid-ana"))
    conn.execute(u, ("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "beto", "entraid", "oid-beto"))
    conn.execute(u, ("cccccccc-cccc-4ccc-8ccc-cccccccccccc", "beto2", "oidc-contoso", "oid-beto"))
    conn.commit()
    assert _migrate_upto(conn, tmp_path, monkeypatch, 36) == [36]
    assert json.loads(conn.execute("SELECT value FROM settings_values WHERE path = 'auth.oidc.providers'")
                      .fetchone()[0]) == mine
    sources = {r["username"]: r["source"] for r in conn.execute("SELECT username, source FROM users")}
    assert sources == {"ana": "oidc-contoso", "beto": "entraid", "beto2": "oidc-contoso"}


def _is_uuid4(text) -> bool:
    import uuid
    try:
        value = uuid.UUID(text)
    except (TypeError, ValueError):
        return False
    return str(value) == text and value.version == 4 and value.variant == uuid.RFC_4122


def _providers(conn, path, profile="default"):
    import json
    row = conn.execute("SELECT value FROM settings_values WHERE profile = ? AND path = ?", (profile, path)).fetchone()
    return json.loads(row[0])


def test_037_providers_get_a_uid(tmp_path, monkeypatch):
    """La 037: cada proveedor guardado de las listas OIDC y SAML cambia su ``id`` por un ``uid`` (un UUID al azar, uno
    distinto cada uno), en el mismo orden y con sus demás campos tal cual; las cuentas, los grupos, el orden de la
    página de entrada y lo último que se supo de cada uno pasan de ``oidc-<id>``/``saml-<id>`` a su clave nueva. Lo
    que no es de ninguno guardado (otro origen, un proveedor que ya tiene uid) no se toca."""
    import json
    conn = _upto(tmp_path, monkeypatch, 36)
    ready = "0b7a3e8e-7c55-4d0c-9a51-2f0f5e9d1c11"
    oidc = [{"id": "google", "label": "Google", "preset": "google", "issuer": "https://accounts.google.com",
             "enabled": True},
            {"id": "contoso", "label": "Contoso", "preset": "entraid", "tenant_id": "t1", "client_id": "c1",
             "client_secret": "enc:v1:abc", "role_mappings": {"G1": "admin"}},
            {"uid": ready, "label": "Ya tenía uid", "preset": "keycloak"}]
    saml = [{"id": "adfs", "label": "ADFS", "idp_entity_id": "https://adfs.example.com/adfs/services/trust",
             "sp_key": "enc:v1:key"}]
    _sv(conn, "auth.oidc.providers", oidc, secret=1)
    _sv(conn, "auth.saml.providers", saml, secret=1)
    _sv(conn, "security.login_order", ["oidc-contoso", "local", "saml-adfs", "oidc-google", "oidc-otro"])
    u = "INSERT INTO users (uid, username, source, external_id, created_at) VALUES (?, ?, ?, ?, 'x')"
    conn.execute(u, ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "ana", "oidc-contoso", "oid-ana"))
    conn.execute(u, ("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "beto", "saml-adfs", "beto@adfs"))
    conn.execute(u, ("cccccccc-cccc-4ccc-8ccc-cccccccccccc", "carla", "oidc-google", "g-carla"))
    conn.execute(u, ("dddddddd-dddd-4ddd-8ddd-dddddddddddd", "dani", "local", None))
    conn.execute(u, ("eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee", "eva", "oidc-otro", "o-eva"))
    g = "INSERT INTO groups (uid, label, source, external_id, created_at) VALUES (?, ?, ?, ?, 'x')"
    conn.execute(g, ("22222222-2222-4222-8222-222222222222", "IT", "oidc-contoso", "g-it"))
    conn.execute(g, ("33333333-3333-4333-8333-333333333333", "Ventas", "saml-adfs", "ventas"))
    conn.execute(g, ("44444444-4444-4444-8444-444444444444", "RR. HH.", "local", None))
    st = "INSERT INTO settings (key, value, revision, updated_at) VALUES (?, '{}', 1, 'x')"
    for key in ("state:signin_scopes:oidc-contoso", "state:signin_attributes:oidc-contoso",
                "state:signin_attributes:saml-adfs", "state:signin_attributes:oidc-otro"):
        conn.execute(st, (key,))
    conn.commit()
    assert migrate(conn)[0] == 37

    new_oidc = _providers(conn, "auth.oidc.providers")
    new_saml = _providers(conn, "auth.saml.providers")
    # El mismo orden y los mismos campos; un uid en vez del id (el que ya tenía uid, igual que estaba)
    assert [{k: v for k, v in i.items() if k != "uid"} for i in new_oidc] == \
        [{k: v for k, v in i.items() if k not in ("id", "uid")} for i in oidc]
    assert [{k: v for k, v in i.items() if k != "uid"} for i in new_saml] == \
        [{k: v for k, v in i.items() if k != "id"} for i in saml]
    assert new_oidc[2] == oidc[2]
    google, contoso, adfs = new_oidc[0]["uid"], new_oidc[1]["uid"], new_saml[0]["uid"]
    assert all(_is_uuid4(x) for x in (google, contoso, adfs)) and len({google, contoso, adfs, ready}) == 4
    assert conn.execute("SELECT secret FROM settings_values WHERE path = 'auth.oidc.providers'").fetchone()[0] == 1

    sources = {r["username"]: r["source"] for r in conn.execute("SELECT username, source FROM users")}
    assert sources == {"ana": f"oidc-{contoso}", "beto": f"saml-{adfs}", "carla": f"oidc-{google}", "dani": "local",
                       "eva": "oidc-otro"}
    groups = {r["label"]: r["source"] for r in conn.execute("SELECT label, source FROM groups WHERE builtin = 0")}
    assert groups == {"IT": f"oidc-{contoso}", "Ventas": f"saml-{adfs}", "RR. HH.": "local"}
    order = conn.execute("SELECT value FROM settings_values WHERE path = 'security.login_order'").fetchone()[0]
    assert json.loads(order) == [f"oidc-{contoso}", "local", f"saml-{adfs}", f"oidc-{google}", "oidc-otro"]
    keys = {r[0] for r in conn.execute("SELECT key FROM settings WHERE key LIKE 'state:signin_%'")}
    assert keys == {f"state:signin_scopes:oidc-{contoso}", f"state:signin_attributes:oidc-{contoso}",
                    f"state:signin_attributes:saml-{adfs}", "state:signin_attributes:oidc-otro"}
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_037_same_id_in_two_profiles_gets_the_same_uid(tmp_path, monkeypatch):
    """Las cuentas no son de un perfil: un mismo id en dos perfiles recibe el mismo uid (si no, sus cuentas serían de
    uno solo). Un OIDC y un SAML que se llamaban igual son dos proveedores: cada uno el suyo."""
    conn = _upto(tmp_path, monkeypatch, 36)
    _sv(conn, "auth.oidc.providers", [{"id": "contoso", "preset": "entraid", "tenant_id": "t1"}])
    _sv(conn, "auth.oidc.providers", [{"id": "solo-aqui", "preset": "google"},
                                      {"id": "contoso", "preset": "entraid", "tenant_id": "t1", "client_id": "pruebas"}],
        profile="pruebas")
    _sv(conn, "auth.saml.providers", [{"id": "contoso", "label": "Contoso SAML"}])
    conn.execute("INSERT INTO users (uid, username, source, external_id, created_at) VALUES "
                 "('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'ana', 'oidc-contoso', 'oid-ana', 'x')")
    conn.commit()
    assert 37 in migrate(conn)
    [default] = _providers(conn, "auth.oidc.providers")
    alone, other = _providers(conn, "auth.oidc.providers", profile="pruebas")
    [saml] = _providers(conn, "auth.saml.providers")
    assert default["uid"] == other["uid"] and other["client_id"] == "pruebas"
    assert len({default["uid"], alone["uid"], saml["uid"]}) == 3
    assert not any("id" in i for i in (default, alone, other, saml))
    assert conn.execute("SELECT source FROM users").fetchone()[0] == f"oidc-{default['uid']}"
