"""Ajustes de Entra ID en la tarjeta de Inicio de sesión: configurar a mano, probar la conexión y activarlo."""
import pytest

from storageweb.providers.entra import check as entra_check
from tests.helpers import settings_form, signed_in


@pytest.fixture
def admin_client(app):
    return signed_in(app, "root", role="admin", csrf_url="/admin/settings/auth")


@pytest.fixture
def check_ok(monkeypatch):
    calls = []

    def fake(ecfg, redirect_uri, secret_is_new=False, **_kw):
        calls.append((ecfg["tenant_id"], redirect_uri))
        return [{"key": "metadata", "ok": True, "message": "El tenant existe."},
                {"key": "redirect", "ok": False, "message": "La Redirect URI no está registrada."}]
    monkeypatch.setattr(entra_check, "check", fake)
    return calls


def _save_card(client, **fields):
    """Guarda la página Inicio de sesión como el navegador, cambiando los campos de Entra ID que se digan."""
    data = settings_form(client, "auth")
    for name, value in fields.items():
        if value is None:
            data.pop(name, None)
        else:
            data[name] = value if isinstance(value, list) else [value]
    return client.post("/admin/settings/auth", data=data)


def test_manual_setup_in_the_card(app, admin_client, check_ok):
    """Sin asistente: los identificadores se escriben en la tarjeta, se prueba la conexión (con la dirección de vuelta
    calculada, nunca guardada) y se activa con su casilla."""
    from storageweb.web.context import settings

    client, _token = admin_client
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "http://localhost/auth/entra/callback" in html and "/admin/settings/entra/setup" not in html
    resp = _save_card(client, entra_tenant_id="t1", entra_client_id="c1", entra_client_secret="secreto",
                      entra_auto_provision=None, mapping_group=["StorageWeb.Admin", ""], mapping_role=["admin", "user"])
    assert resp.status_code == 302
    resp = client.post("/admin/settings/entra/test", data={"_csrf": _token, "next": "/admin/settings/auth"})
    assert resp.location.endswith("/admin/settings/auth")
    assert check_ok == [("t1", "http://localhost/auth/entra/callback")]
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "La Redirect URI no está registrada." in html
    assert _save_card(client, entra_enabled="on").status_code == 302
    with app.test_request_context():
        en = settings()["auth"]["entra"]
    assert en["enabled"] and not en["auto_provision"] and en["client_secret"] == "secreto"
    assert en["role_mappings"] == {"StorageWeb.Admin": "admin"}
    assert "Iniciar sesión con Microsoft" in app.test_client().get("/login").get_data(as_text=True)


def test_enabling_without_the_secret_is_refused(app, admin_client):
    client, _token = admin_client
    assert _save_card(client, entra_tenant_id="t1", entra_client_id="c1").status_code == 302   # sin activar, vale
    resp = _save_card(client, entra_enabled="on")
    assert resp.status_code == 400 and "client_secret" in resp.get_data(as_text=True)


def test_the_setup_assistant_is_gone(admin_client):
    client, _token = admin_client
    assert client.get("/admin/settings/entra/setup").status_code == 404
    assert "Asistente" not in client.get("/admin/settings/auth").get_data(as_text=True)


def test_test_connection_button(app, admin_client, check_ok):
    client, token = admin_client
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "Sin comprobar todavía" in html
    _save_card(client, entra_tenant_id="t1", entra_client_id="c1", entra_client_secret="x")
    resp = client.post("/admin/settings/entra/test", data={"_csrf": token, "next": "/admin/settings/auth"})
    assert resp.location.endswith("/admin/settings/auth")
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "Problemas en la última comprobación" in html and "La Redirect URI no está registrada." in html


def test_settings_require_admin(logged):
    client, token = logged
    assert client.get("/admin/settings/general").status_code == 403
    assert client.post("/admin/settings/entra/test", data={"_csrf": token}).status_code == 403


def test_new_secret_is_rechecked_automatically(app, admin_client, monkeypatch):
    """Tras guardar un secreto nuevo, la prueba lo comprueba diciendo que es nuevo; si Microsoft todavía no lo acepta,
    la tarjeta lo dice y vuelve a probarlo sola (admin/entra.js envía la prueba): no lo marca como erróneo."""
    seen = []

    def fake(ecfg, redirect_uri, secret_is_new=False, **_kw):
        seen.append(secret_is_new)
        return [{"key": "metadata", "ok": True, "message": "El tenant existe."},
                {"key": "secret", "ok": None, "message": "Activándose.", "pending": True}]
    monkeypatch.setattr(entra_check, "check", fake)
    client, token = admin_client
    with client.session_transaction() as sess:      # lo que hacen Registrar y Renovar secreto (mark_new_secret)
        import time
        sess["entra_secret_at"] = time.time()
    _save_card(client, entra_tenant_id="t1", entra_client_id="c1", entra_client_secret="secreto-nuevo")
    client.post("/admin/settings/entra/test", data={"_csrf": token, "next": "/admin/settings/auth"})
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert seen[-1] is True
    assert 'id="entra-recheck"' in html and "js/admin/entra.js" in html and 'class="pending"' in html
    with client.session_transaction() as sess:      # pasado el margen, ya no se considera nuevo
        sess["entra_secret_at"] = 0
    client.post("/admin/settings/entra/test", data={"_csrf": token, "next": "/admin/settings/auth"})
    assert seen[-1] is False
