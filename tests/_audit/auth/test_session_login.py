"""Inicio de sesión con contraseña, sesión y cookie: open redirect, fijación de sesión, cierre, CSRF, cabeceras y
enumeración de usuarios. Todo lo de aquí debe pasar (controles verificados)."""
from urllib.parse import urlsplit

import pytest

from storageweb.db.repositories import sessions as session_repo
from storageweb.web.context import get_db

from tests.helpers import PASSWORD, add_user, get_csrf, login, signed_in
from tests.sso_helpers import ENTRAID_KEY


def _sessions(app) -> int:
    with app.app_context():
        return get_db().execute("SELECT COUNT(*) FROM sessions").fetchone()[0]


@pytest.mark.parametrize("target", ["//evil.example/x", "/\\evil.example", "\\\\evil.example", "/\t/evil.example",
                                    "/\n/evil.example", "https://evil.example", " /f/home/", "/f/home/ ",
                                    "javascript:alert(1)", "/%09/evil.example", "///evil.example"])
def test_next_never_leaves_the_site(app, target):
    add_user(app, "ana")
    client = app.test_client()
    resp = login(client, "ana", next_url=target)
    assert resp.status_code == 302
    loc = urlsplit(resp.location)
    assert not loc.netloc or loc.netloc == "localhost", resp.location
    assert loc.path.startswith("/") and not loc.path.startswith("//"), resp.location
    # ya con sesión, /login?next= y /locale tampoco
    assert not urlsplit(client.get("/login", query_string={"next": target}).location).netloc.endswith("evil.example")
    token = get_csrf(client, "/f/home/")
    resp = client.post("/locale", data={"locale": "en", "next": target, "_csrf": token})
    assert not urlsplit(resp.location).netloc.endswith("evil.example")


def test_session_fixation_and_csrf_rotation(app):
    """El atacante consigue una cookie anónima (con su token CSRF) y la planta en la víctima: al entrar, la sesión
    nueva no le sirve con su copia, y el token CSRF cambia."""
    add_user(app, "ana")
    attacker = app.test_client()
    anon_csrf = get_csrf(attacker)
    planted = attacker.get_cookie("storageweb_session").value
    victim = app.test_client()
    victim.set_cookie("storageweb_session", planted)
    resp = victim.post("/login", data={"username": "ana", "password": PASSWORD, "_csrf": anon_csrf})
    assert resp.status_code == 302 and _sessions(app) == 1
    assert victim.get_cookie("storageweb_session").value != planted
    # la copia del atacante sigue siendo anónima
    assert attacker.get("/f/home/").status_code == 302
    # el token CSRF de antes de entrar ya no vale
    assert victim.post("/logout", data={"_csrf": anon_csrf}).status_code == 400
    assert get_csrf(victim, "/f/home/") != anon_csrf


def test_logout_kills_copied_cookie(app):
    client, token = signed_in(app, "ana")
    stolen = client.get_cookie("storageweb_session").value
    assert client.post("/logout", data={"_csrf": token}).status_code == 302
    assert _sessions(app) == 0
    thief = app.test_client()
    thief.set_cookie("storageweb_session", stolen)
    resp = thief.get("/f/home/")
    assert resp.status_code == 302 and "/login" in resp.location


def test_state_changing_posts_need_csrf(app):
    client, token = signed_in(app, "ana")
    assert client.post("/logout").status_code == 400 and _sessions(app) == 1
    assert client.post("/locale", data={"locale": "en"}).status_code == 400
    assert client.post("/logout", data={"_csrf": "x" * 43}).status_code == 400 and _sessions(app) == 1
    assert client.post("/logout", data={"_csrf": token}).status_code == 302 and _sessions(app) == 0


def test_login_form_needs_csrf(app):
    """Sin CSRF no se puede forzar a un navegador a entrar con la cuenta del atacante (login CSRF)."""
    add_user(app, "ana")
    client = app.test_client()
    resp = client.post("/login", data={"username": "ana", "password": PASSWORD})
    assert resp.status_code == 400 and _sessions(app) == 0


def test_cookie_flags(make_app):
    app = make_app({"session": {"cookie_secure": True}})
    add_user(app, "ana")
    client = app.test_client()
    resp = login(client, "ana")
    cookie = [h for h in resp.headers.getlist("Set-Cookie") if h.startswith("storageweb_session=")][0]
    low = cookie.lower()
    assert "httponly" in low and "samesite=lax" in low and "secure" in low


def test_security_headers_on_public_pages(app):
    for url in ("/login", "/healthz", "/does-not-exist"):
        resp = app.test_client().get(url)
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
        assert resp.headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in resp.headers["Content-Security-Policy"]
        assert "script-src 'self'" in resp.headers["Content-Security-Policy"]
    body = app.test_client().get("/healthz").get_json()
    assert body == {"status": "ok"}          # sin versión


def test_secret_key_is_random_and_private(app, tmp_path):
    key = app.config["SECRET_KEY"]
    assert len(key) >= 64 and key != "dev"


def test_same_message_for_unknown_user_and_wrong_password(app, monkeypatch):
    """Sin enumeración: el mismo mensaje y una sola comprobación de hash (el mismo tiempo) para una cuenta que no
    existe, una contraseña equivocada y una cuenta de SSO."""
    from storageweb.providers import local
    calls = []
    real = local.check_password_hash
    monkeypatch.setattr(local, "check_password_hash", lambda h, p: calls.append(1) or real(h, p))
    add_user(app, "ana")
    add_user(app, "sso-user", password=None, source=ENTRAID_KEY)
    pages = {}
    for name in ("ana", "nadie", "sso-user"):
        client = app.test_client()
        calls.clear()
        resp = login(client, name, "otra-contraseña-mala")
        pages[name] = (resp.status_code, "Usuario o contraseña incorrectos" in resp.get_data(as_text=True),
                       len(calls))
    assert len(set(pages.values())) == 1, pages
    assert pages["ana"] == (200, True, 1)


def test_webdav_same_answer_for_unknown_user(make_app):
    from tests.helpers import basic_auth
    app = make_app({"security": {"webdav_passwords_enabled": True}})
    add_user(app, "ana")
    client = app.test_client()
    a = client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", "mala-mala-mala"))
    b = client.open("/dav/", method="PROPFIND", headers=basic_auth("nadie", "mala-mala-mala"))
    assert (a.status_code, a.headers.get("X-StorageWeb-Reason")) == (b.status_code, b.headers.get("X-StorageWeb-Reason"))
    assert a.status_code == 401


def test_disabled_account_session_ends(app):
    client, _token = signed_in(app, "ana")
    with app.app_context():
        get_db().execute("UPDATE users SET enabled = 0 WHERE username = 'ana'")
        get_db().commit()
    resp = client.get("/f/home/")
    assert resp.status_code == 302 and "/login" in resp.location


def test_session_row_of_other_user_rejected(app):
    """Una cookie cuya ``session_id`` es de otra cuenta no vale (la sesión y la cuenta deben casar)."""
    a, _ = signed_in(app, "ana")
    b, _ = signed_in(app, "beto")
    with app.app_context():
        rows = {r["user_id"]: r["id"] for r in get_db().execute("SELECT id, user_id FROM sessions")}
    with b.session_transaction() as s:
        other = next(session_id for user_id, session_id in rows.items() if user_id != s["user_id"])
        s["session_id"] = other
    assert b.get("/f/home/").status_code == 302


def test_next_is_escaped_on_login_page(app):
    payload = '"><script>alert(1)</script>'
    html = app.test_client().get("/login", query_string={"next": payload, "manual": 1}).get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
