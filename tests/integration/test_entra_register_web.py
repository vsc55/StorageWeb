"""Botón «Registrar en Entra ID»: código de dispositivo, sondeo y guardado de los ajustes."""
import pytest

from storageweb.providers.entra import register as er
from tests.helpers import signed_in

JSON = {"Accept": "application/json"}


@pytest.fixture
def admin_client(make_app):
    app = make_app({"network": {"public_url": "files.example.com"}})
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/settings/auth")
    return app, client, token


@pytest.fixture
def microsoft(monkeypatch):
    """Simula Microsoft: el primer sondeo está pendiente, el segundo devuelve el token."""
    state = {"polls": 0, "registered": None}

    def device_start(*args):
        return {"device_code": "dc", "user_code": "WXYZ-9876", "verification_uri": "https://microsoft.com/devicelogin",
                "expires_in": 900, "interval": 5}

    def device_poll(code, *args):
        state["polls"] += 1
        return {"error": "authorization_pending"} if state["polls"] == 1 else {"access_token": "tok"}

    def register_app(token, **options):
        state["registered"] = options
        return {"tenant_id": "tenant-1", "client_id": "client-1", "client_secret": "s3cr3t",
                "secret_expires": "2028-11-13T00:00:00Z", "object_id": "o", "app_roles": options["app_roles"],
                "role_mappings": dict(er.ROLE_MAPPINGS) if options["app_roles"] else {},
                "warnings": ["Aviso de prueba"], "portal_url": "https://entra.microsoft.com/x"}

    monkeypatch.setattr(er, "device_start", device_start)
    monkeypatch.setattr(er, "device_poll", device_poll)
    monkeypatch.setattr(er, "register_app", register_app)
    return state


def test_register_flow_end_to_end(admin_client, microsoft):
    from storageweb.web.context import settings

    app, client, token = admin_client
    html = client.get("/admin/settings/entra/register").get_data(as_text=True)
    assert "https://files.example.com/auth/entraid/callback" in html and "Iniciar sesión con Microsoft y registrar" in html

    assert 'name="secret_months" value="24"' in html             # cuánto dura el secreto: del asistente
    client.post("/admin/settings/entra/register", data={"_csrf": token, "app_name": "Archivos", "app_roles": "on",
                                                        "group_claims": "on", "secret_months": "60"})
    html = client.get("/admin/settings/entra/register").get_data(as_text=True)
    assert 'value="WXYZ-9876"' in html and "microsoft.com/devicelogin" in html

    resp = client.post("/admin/settings/entra/register/poll", headers={**JSON, "X-CSRF-Token": token})
    assert resp.get_json()["status"] == "pending"
    resp = client.post("/admin/settings/entra/register/poll", headers={**JSON, "X-CSRF-Token": token})
    data = resp.get_json()
    assert data["status"] == "complete" and data["redirect"].endswith("/admin/settings/auth")
    assert microsoft["registered"]["redirect_uri"] == "https://files.example.com/auth/entraid/callback"
    assert microsoft["registered"]["name"] == "Archivos" and microsoft["registered"]["group_claims"]
    assert microsoft["registered"]["secret_months"] == 60 and "keep_months" not in microsoft["registered"]

    with app.test_request_context():
        en = settings()["auth"]["entraid"]
    assert (en["tenant_id"], en["client_id"], en["client_secret"]) == ("tenant-1", "client-1", "s3cr3t")
    # Los tres App Roles que crea, asociados a su rol
    assert en["role_mappings"] == {"StorageWeb.Admin": "admin", "StorageWeb.User": "user",
                                   "StorageWeb.None": "none"} and not en["enabled"]
    assert "redirect_uri" not in en            # no se guarda: se calcula de la dirección pública
    assert en["secret_months"] == 60           # la elegida (más de 24: por la API se puede), también para después
    assert "entra_app_registered" in client.get("/admin/settings/audit").get_data(as_text=True)

    # Los avisos del registro y lo siguiente, en el modal (lo creado se ve en el estado de la tarjeta)
    assert "Aviso de prueba" in data["message"] and "marca Activado" in data["message"]
    assert "client-1" in client.get(data["redirect"]).get_data(as_text=True)
    # el código ya se canjeó
    assert client.post("/admin/settings/entra/register/poll", headers={**JSON, "X-CSRF-Token": token}).get_json()["status"] == "expired"


def test_poll_without_javascript_redirects(admin_client, microsoft):
    _app, client, token = admin_client
    client.post("/admin/settings/entra/register", data={"_csrf": token, "app_name": "X"})
    resp = client.post("/admin/settings/entra/register/poll", data={"_csrf": token}, follow_redirects=True)
    assert "todavía no ha confirmado" in resp.get_data(as_text=True)
    resp = client.post("/admin/settings/entra/register/poll", data={"_csrf": token})
    assert resp.location.endswith("/admin/settings/auth")


def test_declined_and_cancel(admin_client, monkeypatch, microsoft):
    _app, client, token = admin_client
    monkeypatch.setattr(er, "device_poll", lambda *a: {"error": "authorization_declined",
                                                         "error_description": "AADSTS70000: declined"})
    client.post("/admin/settings/entra/register", data={"_csrf": token, "app_name": "X"})
    data = client.post("/admin/settings/entra/register/poll", headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert data["status"] == "error" and "declined" in data["message"]
    client.post("/admin/settings/entra/register", data={"_csrf": token, "app_name": "X"})
    client.post("/admin/settings/entra/register/cancel", data={"_csrf": token})
    assert 'value="WXYZ-9876"' not in client.get("/admin/settings/entra/register").get_data(as_text=True)


def test_http_public_name_is_refused(make_app, microsoft):
    app = make_app({"network": {"public_url": "http://files.example.com"}})
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/settings/entra/register")
    html = client.get("/admin/settings/entra/register").get_data(as_text=True)
    assert "solo acepta direcciones de vuelta HTTPS" in html
    client.post("/admin/settings/entra/register", data={"_csrf": token, "app_name": "X"})
    assert 'value="WXYZ-9876"' not in client.get("/admin/settings/entra/register").get_data(as_text=True)


def test_register_requires_admin(logged):
    client, token = logged
    assert client.get("/admin/settings/entra/register").status_code == 403
    assert client.post("/admin/settings/entra/register/poll", data={"_csrf": token}).status_code == 403
