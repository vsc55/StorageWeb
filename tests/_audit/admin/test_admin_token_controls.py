"""Controles propios de los tokens de administración fuera de /api/v1/admin: redes permitidas
(``security.admin_token_allowed_networks``: «valen solo desde ahí», docs/referencia/configuracion.md) y lo que el propio token
puede quitarse; y el selector de rutas del disco con carpetas permitidas."""
from __future__ import annotations

import base64
import json

import pytest

from tests._audit.admin.conftest import bearer
from tests.helpers import add_user, api_token, signed_in

A = "/api/v1/admin"


def _basic(user, secret):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()}


@pytest.fixture
def restricted(make_app):
    app = make_app({"security": {"admin_tokens_enabled": True, "webdav_enabled": True, "admin_token_allowed_networks": ["10.20.30.0/24"]}})
    add_user(app, "root", role="admin")
    tok = api_token(app, "root", scope="admin", days=30)
    return app, tok


def test_control_bearer_paths_enforce_networks(restricted):
    app, tok = restricted
    c = app.test_client()
    for url in (A + "/users", "/api/v1/roots", "/f/home/?format=json", "/dav/"):
        resp = c.open(url, method="PROPFIND" if url == "/dav/" else "GET", headers=bearer(tok))
        assert resp.status_code == 403 and resp.headers.get("X-StorageWeb-Reason") == "network_not_allowed", url


def test_admin_token_over_webdav_basic_respects_networks(restricted):
    app, tok = restricted
    c = app.test_client()
    put = c.put("/dav/home/desde-fuera.txt", data=b"escrito con el token de administracion", headers=_basic("root", tok))
    listing = c.open("/dav/", method="PROPFIND", headers={**_basic("root", tok), "Depth": "1"})
    print("PUT:", put.status_code, "PROPFIND:", listing.status_code)
    assert put.status_code in (401, 403) and listing.status_code in (401, 403)


def test_admin_token_cannot_lift_its_own_network_limit(make_app):
    app = make_app({"security": {"admin_tokens_enabled": True, "admin_token_allowed_networks": ["127.0.0.0/8"]}})
    add_user(app, "root", role="admin")
    tok = api_token(app, "root", scope="admin", days=30)
    c = app.test_client()
    resp = c.patch(A + "/settings", headers=bearer(tok), content_type="application/json",
                   data=json.dumps({"security": {"admin_token_allowed_networks": []}}))
    print("PATCH admin_token_allowed_networks=[] con el propio token:", resp.status_code)
    assert resp.status_code in (400, 403)


def test_disk_browser_stays_inside_allowed_folders(make_app, tmp_path):
    allowed = tmp_path / "permitida"
    (allowed / "dentro").mkdir(parents=True)
    (tmp_path / "secreta").mkdir()
    app = make_app({"storage": {"allowed_folders": [str(allowed)], "home_template": str(allowed / "{username}")}})
    root, csrf = signed_in(app, "root", role="admin")
    h = {"X-CSRF-Token": csrf}
    for path in (str(tmp_path), str(allowed) + "\\..", str(allowed) + "/../secreta", "\\\\127.0.0.1\\c$",
                 "//127.0.0.1/c$", "C:\\Windows", "\\\\?\\C:\\Windows", "relativa"):
        body = root.get("/admin/browse", query_string={"scope": "disk", "path": path}, headers=h).get_json()
        names = [e.get("name") for e in body.get("entries", [])] if body else []
        assert "secreta" not in names and "System32" not in names, (path, body)
    assert root.get("/admin/browse", query_string={"scope": "disk", "path": str(allowed)}).status_code == 403
