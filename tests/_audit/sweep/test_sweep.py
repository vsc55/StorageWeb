"""Auditoría: barrido de TODAS las rutas de la aplicación.

1. Sin autenticación: ninguna ruta privada responde 2xx/3xx a un recurso (salvo la lista de rutas públicas).
2. Usuario normal con sesión (y CSRF válido): ninguna ruta de administración responde 2xx, y la BD no cambia.
3. Token de API read/write del usuario normal: ni /api/v1/admin ni la web de administración.
4. Ninguna ruta responde 500 a estas peticiones.
"""
from __future__ import annotations

import hashlib
import re

import pytest

from tests.helpers import S, PASSWORD, add_user, api_token, signed_in, update_settings
from tests.sso_helpers import ENTRAID_KEY

# Rutas que deben poder abrirse sin sesión
PUBLIC = {
    "static", "auth.login", "auth.change_locale", "auth.sso_login", "auth.sso_callback",
    "auth.sso_frontchannel_logout", "auth.logout", "health.healthz", "branding.stylesheet", "branding.favicon",
    "branding.login_image", "branding.logo", "connect.authorize", "connect.token", "connect.desktop",
    "links.public", "links.public_download", "links.public_upload", "links.public_zip", "files.diagram_frame",
    "metrics.metrics_page", "profile.change_theme",
    "mfa.login_verify", "mfa.login_cancel", "mfa.login_enroll", "mfa.login_enroll_passkey",
    "mfa.login_enroll_passkey_options", "mfa.login_passkey", "mfa.login_passkey_options", "mfa.passwordless",
    "mfa.passwordless_options",
}

ADMIN_PREFIXES = ("/admin", "/api/v1/admin")
SKIP_TABLES = {"sessions", "audit_log", "ip_offenses", "maintenance_runs", "maintenance_state", "recent",
               "share_link_events", "alert_snoozes"}


def fill(rule: str, ctx: dict) -> str:
    def sub(m):
        conv, name = m.group(1), m.group(2)
        if conv and conv.startswith("int"):
            return "1"
        if conv and conv.startswith("any"):
            return re.findall(r"[a-z_]+", conv[3:])[0]
        return ctx.get(name, "x")
    return re.sub(r"<(?:([^:>]+(?:\([^)]*\))?):)?([^>]+)>", sub, rule)


def db_fingerprint(app) -> dict:
    from storageweb.web.context import get_db
    out = {}
    with app.app_context():
        conn = get_db()
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            if name in SKIP_TABLES or name.startswith("sqlite_"):
                continue
            rows = conn.execute(f"SELECT * FROM {name}").fetchall()
            out[name] = hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()
    return out


@pytest.fixture
def world(make_app, tmp_path):
    app = make_app({"security": {"admin_tokens_enabled": True, "webdav_enabled": True, "webdav_passwords_enabled": True},
                    "metrics": {"enabled": True}})
    shared = tmp_path / "comun"
    shared.mkdir()
    (shared / "doc.txt").write_text("compartido")
    update_settings(app, storage={"shares": [{"uid": S("comun"), "address": "comun", "path": str(shared), "groups": ["*"]}]})
    add_user(app, "root", role="admin")
    luis_id = add_user(app, "luis")
    add_user(app, "ana")
    from storageweb.db.repositories import groups, users
    from storageweb.web.context import get_db
    with app.app_context():
        conn = get_db()
        luis_uid = users.get_by_id(conn, luis_id)["uid"]
        group_id = groups.create(conn, label="Equipo", description="", source="local", external_id=None)
        guid = conn.execute("SELECT uid FROM groups WHERE id=?", (group_id,)).fetchone()[0]
    ctx = {"address": "home", "user_uid": luis_uid, "group_uid": guid, "key": "user",
           "name": "comun", "token": "abc", "uid": "00000000-0000-4000-8000-000000000000", "upload_id": "u1",
           "job_id": "j1", "method": ENTRAID_KEY, "client": "vscode", "session_id": "s1", "filename": "app.js",
           "path": "x.txt", "task": "link_cleanup", "location_uid": "x", "alert": "x", "ip": "1.2.3.4"}
    return app, ctx


def routes(app):
    for rule in app.url_map.iter_rules():
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            yield rule, method


def _call(client, method, url, headers=None):
    return client.open(url, method=method, headers=headers or {}, data={}, follow_redirects=False)


def test_without_authentication(world):
    app, ctx = world
    client = app.test_client()
    leaks, errors = [], []
    for rule, method in routes(app):
        if rule.endpoint in PUBLIC:
            continue
        url = fill(rule.rule, ctx)
        resp = _call(client, method, url)
        loc = resp.headers.get("Location", "")
        ok = (resp.status_code in (400, 401, 403, 404, 405)
              or (resp.status_code in (301, 302, 303, 307, 308) and "/login" in loc))
        if resp.status_code >= 500:
            errors.append((method, url, resp.status_code))
        elif not ok:
            leaks.append((method, url, rule.endpoint, resp.status_code, loc))
    print("\nSIN SESIÓN — respuestas no denegadas:", *leaks, sep="\n  ")
    print("SIN SESIÓN — 5xx:", *errors, sep="\n  ")
    assert not errors
    assert not leaks


def test_a_normal_user_never_reaches_admin(world):
    app, ctx = world
    client, csrf = signed_in(app, "ana", create=False)
    before = db_fingerprint(app)
    leaks, errors = [], []
    for rule, method in routes(app):
        if not rule.rule.startswith(ADMIN_PREFIXES):
            continue
        url = fill(rule.rule, ctx)
        resp = _call(client, method, url, {"X-CSRF-Token": csrf})
        if resp.status_code >= 500:
            errors.append((method, url, resp.status_code))
        elif resp.status_code < 400:
            leaks.append((method, url, rule.endpoint, resp.status_code, resp.headers.get("Location", "")))
    after = db_fingerprint(app)
    changed = [t for t in before if before[t] != after.get(t)]
    print("\nUSUARIO — rutas admin no denegadas:", *leaks, sep="\n  ")
    print("USUARIO — 5xx:", *errors, sep="\n  ")
    print("USUARIO — tablas cambiadas:", changed)
    assert not errors
    assert not leaks
    assert not changed


@pytest.mark.parametrize("scope", ["read", "write"])
def test_a_token_without_admin(world, scope):
    app, ctx = world
    plain = api_token(app, "ana", scope=scope)
    client = app.test_client()
    before = db_fingerprint(app)
    leaks, errors = [], []
    for rule, method in routes(app):
        if rule.endpoint in PUBLIC or rule.endpoint.startswith(("api_v1.", "files.", "uploads.", "dav.", "health.")):
            continue
        url = fill(rule.rule, ctx)
        resp = _call(client, method, url, {"Authorization": f"Bearer {plain}"})
        if resp.status_code >= 500:
            errors.append((method, url, resp.status_code))
        elif resp.status_code < 400:
            leaks.append((method, url, rule.endpoint, resp.status_code))
    after = db_fingerprint(app)
    changed = [t for t in before if before[t] != after.get(t) and t != "api_tokens"]
    print(f"\nTOKEN {scope} — no denegadas:", *leaks, sep="\n  ")
    print(f"TOKEN {scope} — 5xx:", *errors, sep="\n  ")
    print(f"TOKEN {scope} — tablas cambiadas:", changed)
    assert not errors
    assert not leaks
    assert not changed


def test_the_admin_token_of_a_demoted_admin(world):
    """Un token de administración deja de valer en cuanto su dueño deja de ser admin (o se apagan esos tokens)."""
    app, ctx = world
    add_user(app, "jefa", role="admin")
    plain = api_token(app, "root", scope="admin", days=30)
    client = app.test_client()
    hdr = {"Authorization": f"Bearer {plain}"}
    assert client.get("/api/v1/admin/users", headers=hdr).status_code == 200      # control positivo
    from storageweb.web.context import get_db
    with app.app_context():
        get_db().execute("UPDATE users SET role='user' WHERE username='root'")
        get_db().commit()
    leaks = []
    for rule, method in routes(app):
        if not rule.rule.startswith("/api/v1/admin"):
            continue
        resp = _call(client, method, fill(rule.rule, ctx), hdr)
        if resp.status_code < 400:
            leaks.append((method, rule.rule, resp.status_code))
    assert not leaks
    with app.app_context():
        get_db().execute("UPDATE users SET role='admin' WHERE username='root'")
        get_db().commit()
    update_settings(app, security={"admin_tokens_enabled": False})
    assert client.get("/api/v1/admin/users", headers=hdr).status_code == 403


def test_an_admin_gets_in(world):
    """Control positivo: el admin sí abre las páginas GET de administración (el barrido no está roto)."""
    app, ctx = world
    client, _csrf = signed_in(app, "root", create=False)
    ok = 0
    for rule, method in routes(app):
        if method == "GET" and rule.rule.startswith("/admin") and "<" not in rule.rule:
            ok += _call(client, "GET", rule.rule).status_code == 200
    assert ok >= 20         # las páginas sin parámetros que abre (el resto redirigen o piden datos)


def test_the_cookie_value_is_no_webdav_password(world):
    """WebDAV no acepta la cookie de sesión (solo la cabecera Authorization)."""
    app, _ctx = world
    client, _csrf = signed_in(app, "ana", create=False, password=PASSWORD)
    resp = client.open("/dav/", method="PROPFIND", headers={"Depth": "1"})
    assert resp.status_code == 401


@pytest.mark.parametrize("who", ["ana", "root"])
def test_get_changes_nothing(world, who):
    """Ninguna petición GET cambia la base de datos (si lo hiciera, se podría forzar desde otra web: CSRF por GET)."""
    app, ctx = world
    client, _csrf = signed_in(app, who, create=False)
    for path in ("/admin/", "/home", "/f/home/"):      # lo que se guarda al primer uso (vistas recordadas…)
        client.get(path)
    before = db_fingerprint(app)
    changed_by = {}
    for rule, method in routes(app):
        if method != "GET" or rule.endpoint in ("auth.sso_login", "auth.sso_callback", "auth.sso_frontchannel_logout"):
            continue
        url = fill(rule.rule, ctx)
        client.get(url)
        now = db_fingerprint(app)
        diff = [t for t in now if now[t] != before.get(t)]
        if diff:
            changed_by[url] = diff
            before = now
    print(f"\nGET que cambian la BD ({who}):", changed_by)
    allowed = {"users"}     # preferencias de vista recordadas (users.home_widgets…) se comprueban aparte
    # Cada lectura de /metrics se apunta a propósito, sumada por hora (core/monitoring/reads: Monitorización → Ahora)
    by_design = {"/metrics": {"metrics_reads"}}
    assert all(set(t) <= allowed | by_design.get(url, set()) for url, t in changed_by.items()), changed_by
