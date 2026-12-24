"""Tokens de API (core/tokens.py, guards._load_token_user) y la caché de contraseñas de WebDAV (guards._DAV_CACHE)."""
import pytest

from storageweb.db.repositories import users
from storageweb.web.context import get_db

from tests.helpers import PASSWORD, add_user, api_token, basic_auth, signed_in, update_settings


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _sql(app, sql, *args):
    with app.app_context():
        get_db().execute(sql, args)
        get_db().commit()


def test_token_states(app):
    add_user(app, "ana")
    client = app.test_client()
    tok = api_token(app, "ana", scope="write")
    assert client.get("/api/v1/roots", headers=_bearer(tok)).status_code == 200
    # inventado, demasiado largo, sin prefijo
    for bad in ("sw_" + "A" * 43, "sw_" + "A" * 200, "A" * 46, ""):
        resp = client.get("/api/v1/roots", headers=_bearer(bad))
        assert resp.status_code == 401 and resp.headers["X-StorageWeb-Reason"] == "token_invalid", bad
    _sql(app, "UPDATE api_tokens SET expires_at = '2000-01-01T00:00:00+00:00'")
    resp = client.get("/api/v1/roots", headers=_bearer(tok))
    assert resp.status_code == 401 and resp.headers["X-StorageWeb-Reason"] == "token_expired"
    _sql(app, "UPDATE api_tokens SET expires_at = NULL")
    _sql(app, "UPDATE users SET enabled = 0 WHERE username = 'ana'")
    resp = client.get("/api/v1/roots", headers=_bearer(tok))
    assert resp.status_code == 401 and resp.headers["X-StorageWeb-Reason"] == "account_disabled"
    _sql(app, "UPDATE users SET enabled = 1")
    _sql(app, "DELETE FROM api_tokens")
    assert client.get("/api/v1/roots", headers=_bearer(tok)).headers["X-StorageWeb-Reason"] == "token_invalid"


def test_token_policy_max_days_applies_to_old_tokens(app):
    add_user(app, "ana")
    tok = api_token(app, "ana", days=0)
    _sql(app, "UPDATE api_tokens SET created_at = '2020-01-01T00:00:00+00:00'")
    update_settings(app, security={"api_token_max_days": 30})
    resp = app.test_client().get("/api/v1/roots", headers=_bearer(tok))
    assert resp.status_code == 401 and resp.headers["X-StorageWeb-Reason"] == "token_expired"


def test_tokens_disabled_globally(app):
    add_user(app, "ana")
    tok = api_token(app, "ana")
    update_settings(app, security={"api_tokens_enabled": False})
    assert app.test_client().get("/api/v1/roots", headers=_bearer(tok)).status_code == 401
    assert app.test_client().open("/dav/", method="PROPFIND", headers=basic_auth("ana", tok)).status_code == 401


def test_token_never_reaches_web_pages(app):
    """Un token no abre la administración, el perfil ni crea tokens nuevos (solo files/uploads/api/health/dav)."""
    add_user(app, "root", role="admin")
    tok = api_token(app, "root", scope="write")
    client = app.test_client()
    for method, url in (("GET", "/admin/"), ("GET", "/profile/security"), ("POST", "/profile/tokens"),
                        ("GET", "/home"), ("POST", "/logout"), ("GET", "/api/v1/admin/users")):
        resp = client.open(url, method=method, headers=_bearer(tok))
        assert resp.status_code in (401, 403), (url, resp.status_code)


def test_bearer_overrides_session(app):
    """Con la cookie de un admin y el token de otra persona, manda el token (no se mezclan)."""
    admin_client, _ = signed_in(app, "root", role="admin")
    add_user(app, "ana")
    tok = api_token(app, "ana")
    resp = admin_client.get("/api/v1/admin/users", headers=_bearer(tok))
    assert resp.status_code == 403


def test_read_token_cannot_write(app):
    add_user(app, "ana")
    tok = api_token(app, "ana", scope="read")
    client = app.test_client()
    resp = client.put("/api/v1/content/home/x.txt", data=b"x", headers=_bearer(tok))
    assert resp.status_code == 403
    resp = client.open("/dav/home/x.txt", method="PUT", data=b"x", headers=basic_auth("ana", tok))
    assert resp.status_code == 403


def test_dav_basic_token_needs_matching_user(app):
    add_user(app, "ana")
    add_user(app, "beto")
    tok = api_token(app, "beto")
    client = app.test_client()
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", tok)).status_code == 401
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("beto", tok)).status_code == 207


def test_dav_session_cookie_ignored(app):
    client, _ = signed_in(app, "ana")
    assert client.open("/dav/", method="PROPFIND").status_code == 401


# --------------------------------------------------------------------------- caché de contraseñas de WebDAV

@pytest.fixture
def dav_pw(make_app):
    app = make_app({"security": {"webdav_passwords_enabled": True}})
    add_user(app, "ana")
    client = app.test_client()
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD)).status_code == 207   # en caché
    return app, client


def test_dav_cache_password_change(dav_pw):
    from werkzeug.security import generate_password_hash
    app, client = dav_pw
    _sql(app, "UPDATE users SET password_hash = ? WHERE username = 'ana'", generate_password_hash("otra-nueva-segura"))
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD)).status_code == 401
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", "otra-nueva-segura")).status_code == 207


def test_dav_cache_disabled_account_and_setting(dav_pw):
    app, client = dav_pw
    _sql(app, "UPDATE users SET enabled = 0")
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD)).status_code == 401
    _sql(app, "UPDATE users SET enabled = 1")
    update_settings(app, security={"webdav_passwords_enabled": False})
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD)).status_code == 401


def test_dav_cache_local_method_disabled(make_app):
    from storageweb.web import guards
    from tests.sso_helpers import entraid_auth, entraid_cfg
    # Con Entra ID activo (si no, apagar el único método con contraseña no es una configuración válida)
    app = make_app({"security": {"webdav_passwords_enabled": True}, "network": {"public_url": "https://files.ejemplo.com"},
                    "auth": entraid_auth(**entraid_cfg())})
    add_user(app, "ana")
    client = app.test_client()
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD)).status_code == 207
    update_settings(app, auth={"local": {"enabled": False}})
    with app.test_request_context():
        from storageweb.web.context import settings
        assert settings()["auth"]["local"]["enabled"] is False and settings()["security"]["webdav_passwords_enabled"]
    assert guards._DAV_CACHE      # la contraseña quedó en la caché
    resp = client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD))
    assert resp.status_code == 401, resp.status_code


def test_dav_local_method_disabled_without_cache(make_app):
    """Control: sin la caché, con el método local apagado, la contraseña ya no vale."""
    from storageweb.web import guards
    from tests.sso_helpers import entraid_auth, entraid_cfg
    app = make_app({"security": {"webdav_passwords_enabled": True}, "network": {"public_url": "https://files.ejemplo.com"},
                    "auth": {**entraid_auth(**entraid_cfg()), "local": {"enabled": False}}})
    add_user(app, "ana")
    guards._DAV_CACHE.clear()
    resp = app.test_client().open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD))
    assert resp.status_code == 401
