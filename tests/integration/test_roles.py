"""Permisos por rol y alta/rol de usuarios de Entra ID."""
import io

import pytest

from storageweb.db.repositories import users

from tests.helpers import add_user, get_csrf, visible, signed_in, get_user, audit_actions
from tests.sso_helpers import TENANT, entra_cfg, finish_login, start_login, sso_login
from storageweb.web.context import get_db


# --------------------------------------------------------------------------- permisos por defecto

@pytest.fixture
def default_perms_app(make_app):
    return make_app({"permissions": {"user": {"upload": True, "download": True, "mkdir": True,
                                              "rename": False, "delete": False}}})


def test_user_default_permissions(default_perms_app, home):
    app = default_perms_app
    client, token = signed_in(app, "ana")
    resp = client.post("/upload/home/", data={"files": [(io.BytesIO(b"x"), "a.txt")]},
                       headers={"X-CSRF-Token": token, "Accept": "application/json"},
                       content_type="multipart/form-data")
    assert resp.status_code == 200
    assert client.get("/download/home/a.txt").data == b"x"
    html = visible(client.get("/f/home/").get_data(as_text=True))
    assert "Renombrar" not in html and "Eliminar" not in html
    assert client.post("/delete/home/a.txt", data={"_csrf": token}).status_code == 403
    assert client.post("/rename/home/a.txt", data={"_csrf": token, "name": "b"}).status_code == 403
    assert (home / "a.txt").exists()


def test_admin_has_all_permissions(default_perms_app, tmp_path):
    app = default_perms_app
    client, token = signed_in(app, "root", role="admin")
    home = tmp_path / "data" / "homes" / "root"
    (home / "a.txt").write_text("x")
    assert client.post("/delete/home/a.txt", data={"_csrf": token}).status_code == 302
    assert not (home / "a.txt").exists()


def test_download_permission(make_app, home):
    app = make_app({"permissions": {"user": {"download": False}}})
    client, _ = signed_in(app, "ana", csrf_url=None)
    client.get("/f/home/")  # crea la carpeta personal
    (home / "a.txt").write_text("x")
    assert client.get("/download/home/a.txt").status_code == 403
    assert "Descargar" not in visible(client.get("/f/home/").get_data(as_text=True))


# --------------------------------------------------------------------------- Entra: alta y rol

@pytest.fixture
def entra(make_app):
    def _make(**entra_overrides):
        return make_app({"auth": {"entraid": entra_cfg(**entra_overrides)}})
    return _make


def test_auto_provision_default_role(entra, token_endpoint):
    app = entra(default_role="user")
    client = app.test_client()
    assert sso_login(client, token_endpoint).location == "/"
    assert get_user(app, "juan@contoso.com")["role"] == "user"
    assert client.get("/admin/users").status_code == 403


def test_auto_provision_role_mapping_admin(entra, token_endpoint):
    app = entra(role_mappings={"StorageWeb.Admin": "admin"})
    client = app.test_client()
    sso_login(client, token_endpoint, roles=["StorageWeb.Admin"])
    assert get_user(app, "juan@contoso.com")["role"] == "admin"
    assert client.get("/admin/users").status_code == 200


def test_role_sync_on_login(entra, token_endpoint):
    app = entra(role_mappings={"grp-admins": "admin"}, sync_role_on_login=True)
    client = app.test_client()
    sso_login(client, token_endpoint, groups=["GRP-ADMINS"])
    assert get_user(app, "juan@contoso.com")["role"] == "admin"

    client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    sso_login(client, token_endpoint, groups=[])
    assert get_user(app, "juan@contoso.com")["role"] == "none"         # el de las cuentas nuevas


def test_role_not_synced_keeps_manual_role(entra, token_endpoint):
    app = entra(role_mappings={"grp-admins": "admin"}, sync_role_on_login=False)
    client = app.test_client()
    sso_login(client, token_endpoint)
    with app.app_context():
        users.update(get_db(), get_user(app, "juan@contoso.com")["id"], role="admin")  # el admin lo promociona
    client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    sso_login(client, token_endpoint)
    assert get_user(app, "juan@contoso.com")["role"] == "admin"


def test_no_auto_provision_rejects_unknown(entra, token_endpoint):
    app = entra(auto_provision=False)
    client = app.test_client()
    resp = sso_login(client, token_endpoint)
    assert "/login" in resp.location
    assert "no está dada de alta" in client.get("/login").get_data(as_text=True)
    assert get_user(app, "juan@contoso.com") is None


def test_no_auto_provision_links_precreated_user(entra, token_endpoint):
    """Una cuenta dada de alta a mano se vincula en su primer inicio de sesión. Su rol lo decide Entra ID (los App Roles
    mapeados de serie): con StorageWeb.Admin sigue siendo administradora."""
    app = entra(auto_provision=False)
    add_user(app, "juan@contoso.com", password=None, source="entraid", role="admin")
    client = app.test_client()
    assert sso_login(client, token_endpoint, roles=["StorageWeb.Admin"]).location == "/"
    u = get_user(app, "juan@contoso.com")
    assert u["external_id"] == "oid-juan" and u["role"] == "admin"
    # Un segundo usuario de Entra con otro oid no puede reclamar esa cuenta ya vinculada
    other = app.test_client()
    assert "/login" in sso_login(other, token_endpoint, oid="oid-impostor").location


def test_entra_decides_the_role_even_of_an_account_made_by_hand(entra, token_endpoint):
    """Con los mapeos (de serie, los tres App Roles) y «Recalcular el rol al entrar», manda Entra ID: una administradora
    dada de alta a mano que entra sin ningún App Role de StorageWeb queda con el rol por defecto; sin mapeos, su rol
    se conserva."""
    app = entra(auto_provision=False, default_role="none")
    add_user(app, "juan@contoso.com", password=None, source="entraid", role="admin")
    sso_login(app.test_client(), token_endpoint)
    assert get_user(app, "juan@contoso.com")["role"] == "none"
    kept = entra(auto_provision=False, role_mappings={})
    add_user(kept, "ana@contoso.com", password=None, source="entraid", role="admin")
    sso_login(kept.test_client(), token_endpoint, oid="oid-ana", preferred_username="ana@contoso.com")
    assert get_user(kept, "ana@contoso.com")["role"] == "admin"


def test_provisioning_is_audited(entra, token_endpoint):
    from storageweb.db.repositories import audit

    app = entra()
    client = app.test_client()
    sso_login(client, token_endpoint)
    actions = audit_actions(app, 10)
    assert "user_provisioned" in actions and "login" in actions


def test_provisioning_settings_from_web(make_app, token_endpoint):
    """El admin cambia el alta automática y el rol por defecto desde la web."""
    from tests.helpers import settings_form

    app = make_app({"auth": {"entraid": entra_cfg()}})
    admin_client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    data = settings_form(admin_client, "auth")
    data["entraid_default_role"] = ["admin"]
    data["entraid_client_secret"] = [""]
    assert admin_client.post("/admin/settings/auth", data=data).status_code == 302

    client = app.test_client()
    sso_login(client, token_endpoint)
    assert get_user(app, "juan@contoso.com")["role"] == "admin"

    data = settings_form(admin_client, "auth")
    data.pop("entraid_auto_provision", None)
    assert admin_client.post("/admin/settings/auth", data=data).status_code == 302
    token_endpoint.claims_extra = {"oid": "oid-otro", "preferred_username": "otro@contoso.com"}
    other = app.test_client()
    _, q = start_login(other, token_endpoint)
    assert "/login" in finish_login(other, q["state"]).location
    assert get_user(app, "otro@contoso.com") is None
