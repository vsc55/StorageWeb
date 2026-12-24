"""Tokens de administración y ``security.admin_token_allowed_networks``: «valen solo desde esas redes» (docs/referencia/
configuracion.md). ``guards._load_token_user`` lo comprueba para ``Authorization: Bearer``; ``_load_dav_user`` acepta
también el token como contraseña de ``Basic`` (la unidad de red) y por ahí no se comprueba la red."""
import pytest

from tests.helpers import add_user, api_token, basic_auth

NETS = {"security": {"admin_tokens_enabled": True, "admin_token_allowed_networks": ["10.0.0.0/8"]}}   # el cliente de pruebas: 127.0.0.1


def _app(make_app):
    app = make_app(NETS)
    add_user(app, "root", role="admin")
    return app, api_token(app, "root", scope="admin", days=30)


def test_bearer_admin_token_refused_outside_networks(make_app):
    """Control: por ``Bearer`` el token de administración no vale fuera de las redes, ni en la API ni en WebDAV."""
    app, token = _app(make_app)
    client = app.test_client()
    for method, url in (("GET", "/api/v1/roots"), ("PROPFIND", "/dav/")):
        resp = client.open(url, method=method, headers={"Authorization": f"Bearer {token}", "Depth": "0"})
        assert resp.status_code == 403, (url, resp.status_code)
        assert resp.headers["X-StorageWeb-Reason"] == "network_not_allowed"


def test_write_token_basic_still_works(make_app):
    """Control: un token normal (write) por Basic en WebDAV funciona (el acceso legítimo no se rompe)."""
    app, _admin = _app(make_app)
    plain = api_token(app, "root", scope="write")
    resp = app.test_client().open("/dav/", method="PROPFIND", headers={**basic_auth("root", plain), "Depth": "0"})
    assert resp.status_code == 207


def test_basic_admin_token_refused_outside_networks(make_app):
    app, token = _app(make_app)
    client = app.test_client()
    resp = client.open("/dav/", method="PROPFIND", headers={**basic_auth("root", token), "Depth": "0"})
    assert resp.status_code in (401, 403), resp.status_code
    # y tampoco puede escribir con él desde fuera de las redes
    resp = client.open("/dav/home/desde-fuera.txt", method="PUT", data=b"x", headers=basic_auth("root", token))
    assert resp.status_code in (401, 403), resp.status_code
