"""Lo que se ve sin sesión: /metrics, /healthz, el explorador de la API, /diagram-frame, la marca y /connect/desktop."""
import base64
import json

import pytest

from storageweb.web.context import get_db

from tests.sso_helpers import desktop_token, fake_microsoft
from tests.helpers import signed_in, update_settings
from tests.sso_helpers import ENTRAID_KEY


def _tokens(app) -> int:
    with app.app_context():
        return get_db().execute("SELECT COUNT(*) FROM api_tokens WHERE revoked_at IS NULL").fetchone()[0]


# --------------------------------------------------------------------------- /metrics

def test_metrics_off_is_404(app):
    assert app.test_client().get("/metrics").status_code == 404


def test_metrics_access_rules(make_app):
    app = make_app({"metrics": {"enabled": True}})
    client = app.test_client()
    assert client.get("/metrics").status_code == 200                                         # loopback, sin token
    assert client.get("/metrics", environ_base={"REMOTE_ADDR": "203.0.113.9"}).status_code == 403
    update_settings(app, metrics={"enabled": True, "token": "t" * 32})
    assert client.get("/metrics").status_code == 403                                         # con token: ni loopback
    assert client.get("/metrics", headers={"Authorization": "Bearer malo"}).status_code == 403
    ok = client.get("/metrics", headers={"Authorization": "Bearer " + "t" * 32},
                    environ_base={"REMOTE_ADDR": "203.0.113.9"})
    assert ok.status_code == 200
    # el token de métricas no es un token de API ni da sesión
    assert client.get("/api/v1/roots", headers={"Authorization": "Bearer " + "t" * 32}).status_code == 401


def test_forwarded_for_ignored_without_trusted_proxy(make_app):
    """Sin ``server.behind_proxy`` (y sin un proxy de confianza) ``X-Forwarded-For: 127.0.0.1`` no hace pasar por
    el propio equipo."""
    app = make_app({"metrics": {"enabled": True}})
    resp = app.test_client().get("/metrics", headers={"X-Forwarded-For": "127.0.0.1"},
                                 environ_base={"REMOTE_ADDR": "203.0.113.9"})
    assert resp.status_code == 403


def test_forwarded_for_only_from_trusted_proxy(make_app):
    app = make_app({"server": {"behind_proxy": True}, "network": {"trusted_proxies": ["10.0.0.1"]},
                    "metrics": {"enabled": True}})
    client = app.test_client()
    spoof = client.get("/metrics", headers={"X-Forwarded-For": "127.0.0.1"}, environ_base={"REMOTE_ADDR": "203.0.113.9"})
    assert spoof.status_code == 403
    via = client.get("/metrics", headers={"X-Forwarded-For": "203.0.113.9"}, environ_base={"REMOTE_ADDR": "10.0.0.1"})
    assert via.status_code == 403                                   # el cliente real (203.0.113.9) no es loopback


# --------------------------------------------------------------------------- páginas públicas

def test_api_explorer_needs_session(app):
    client = app.test_client()
    for url in ("/api/v1/docs", "/api/v1/openapi.yaml"):
        resp = client.get(url)
        assert resp.status_code == 302 and "/login" in resp.location
    logged, _ = signed_in(app, "ana")
    assert logged.get("/api/v1/docs").status_code == 200


def test_diagram_frame_is_sandboxed(app):
    resp = app.test_client().get("/diagram-frame")
    assert resp.status_code == 200
    csp = resp.headers["Content-Security-Policy"]
    assert csp.startswith("sandbox allow-scripts") and "connect-src 'none'" in csp
    assert resp.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert "csrf-token" not in resp.get_data(as_text=True)


def test_brand_routes_public_and_inert(app):
    client = app.test_client()
    assert client.get("/branding.css").status_code == 200
    svg = client.get("/branding/favicon.svg")
    assert svg.status_code == 200 and "<script" not in svg.get_data(as_text=True)
    assert client.get("/branding/logo").status_code == 404


def test_static_has_no_traversal(app):
    client = app.test_client()
    for url in ("/static/../app.py", "/static/..%2fapp.py", "/static/%2e%2e/app.py", "/static/..\\app.py"):
        assert client.get(url).status_code == 404, url


# --------------------------------------------------------------------------- /connect/desktop

@pytest.fixture
def desktop(entraid_app, monkeypatch):
    fake_microsoft(monkeypatch)
    return entraid_app(desktop_login=True)


def _b64(data) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def _redeem(app, tok):
    return app.test_client().post("/connect/desktop", json={"method": ENTRAID_KEY, "client": "vscode",
                                                             "access_token": tok, "device": "PC"})


def test_desktop_rejects_unsigned_and_hs256(desktop):
    from tests.sso_helpers import desktop_claims
    body = _b64(desktop_claims())
    for head in ({"alg": "none", "kid": "clave-de-prueba"}, {"alg": "HS256", "kid": "clave-de-prueba"},
                 {"alg": "RS256", "kid": "clave-de-prueba"}):
        resp = _redeem(desktop, f"{_b64(head)}.{body}.AAAA")
        assert resp.status_code == 401 and resp.get_json()["error"] == "invalid_token", head
    assert _tokens(desktop) == 0


def test_desktop_rejects_other_audience_and_client(desktop):
    for extra in ({"aud": "otra-aplicacion"}, {"azp": "00000000-0000-0000-0000-000000000000"},
                  {"scp": "User.Read"}, {"ver": "1.0"}, {"tid": "99999999-8888-7777-6666-555555555555"}):
        assert _redeem(desktop, desktop_token(**extra)).status_code in (401, 403), extra
    assert _tokens(desktop) == 0


def test_desktop_token_replay_keeps_one_token(desktop):
    """CORREGIDO (P3): canjear otra vez el mismo token de Microsoft sustituye el token de API anterior."""
    tok = desktop_token()
    assert _redeem(desktop, tok).status_code == 200
    assert _redeem(desktop, tok).status_code == 200
    assert _tokens(desktop) == 1
