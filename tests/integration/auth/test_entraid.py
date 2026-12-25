"""Microsoft Entra ID como proveedor OAuth2 / OIDC: un elemento de ``auth.oidc.providers`` con la plantilla
«entraid» (puede haber varios, uno por tenant). Su inicio de sesión es el de Entra ID (``EntraIDMethod``) y su pestaña
la de Entra ID: configurarlo a mano, probar la conexión y activarlo, y sus asistentes (probar, renovar el secreto,
reparar, desvincular y «Registrar en Entra ID»: código de dispositivo, sondeo y guardado de los ajustes)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from storageweb import providers
from storageweb.providers.entraid import check as entraid_check
from storageweb.providers.entraid import directory as entraid_directory
from storageweb.providers.entraid import register as entraid_register
from storageweb.providers.oidc import method as oidc
from storageweb.settings import secretbox
from storageweb.settings.errors import ConfigError
from storageweb.web.context import get_db
from tests.helpers import P, PASSWORD, U, add_user, get_csrf, settings_form, signed_in, stored_settings, update_settings
from tests.sso_helpers import CLIENT_ID, ENTRAID, ENTRAID_KEY, TENANT, entraid_auth, entraid_cfg, entraid_item, entraid_section


# --------------------------------------------------------------------------- el proveedor y su pestaña

URL = "/admin/settings/auth"
KEY = f"oidc-{P('contoso')}"      # la clave del Entra ID de Contoso: oidc-<uid>


def item(**extra) -> dict:
    return {"uid": P("contoso"), "label": "Contoso", "preset": "entraid", **entraid_cfg(), **extra}


@pytest.fixture
def entraid_item_app(make_app):
    def _make(**extra):
        return make_app({"network": {"public_url": "https://files.ejemplo.com"},
                         "auth": {"oidc": {"providers": [item(**extra)]}}})
    return _make


@pytest.fixture(autouse=True)
def _forget_providers():
    yield
    providers.sync({"auth": {"oidc": {"providers": []}}})


def test_validate_fills_entraid_defaults_and_checks_with_its_path():
    section = {"providers": [{"uid": P("contoso"), "preset": "entraid"}]}
    oidc._validate(section, {})
    found = section["providers"][0]
    assert found["scopes"] == ["User.Read"] and "StorageWeb.Admin" in found["role_mappings"]
    assert found["sso_library"] == "oauth2" and found["secret_months"] == 24 and found["issuer"] == ""
    with pytest.raises(ConfigError) as err:
        oidc._validate({"providers": [{"uid": P("contoso"), "preset": "entraid", "enabled": True,
                                       "client_id": "c", "client_secret": "s"}]}, {})
    assert err.value.field == f"auth.oidc.providers.{P('contoso')}.tenant_id"


def test_two_tenants_at_once():
    cfg = {"auth": {"oidc": {"providers": [item(), item(uid=P("fabrikam"), label="Fabrikam", tenant_id="t2")]}}}
    oidc._validate(cfg["auth"]["oidc"], {})
    providers.sync(cfg)
    one, two = providers.get(KEY), providers.get(f"oidc-{P('fabrikam')}")
    assert one.template == two.template == "oidc_entraid" and one.icon == "microsoft"
    assert one.section(cfg)["tenant_id"] == TENANT and two.section(cfg)["tenant_id"] == "t2"
    assert providers.get("entraid") is None               # ya no hay otro Entra ID aparte
    # Con su nombre: puede haber varios botones de Microsoft en la página de inicio de sesión
    assert one.login_button(one.section(cfg)).label in ("Iniciar sesión con Contoso", "Sign in with Contoso")


def test_sign_in_with_the_entraid_provider(entraid_item_app, token_endpoint):
    app = entraid_item_app()
    client = app.test_client()
    resp = client.get(f"/auth/{KEY}/login")
    assert resp.status_code == 302 and f"login.microsoftonline.com/{TENANT}/" in resp.location
    assert f"redirect_uri=https%3A%2F%2Ffiles.ejemplo.com%2Fauth%2F{KEY}%2Fcallback" in resp.location
    from urllib.parse import parse_qs, urlparse
    q = {k: v[0] for k, v in parse_qs(urlparse(resp.location).query).items()}
    token_endpoint.nonce = q["nonce"]
    done = client.get(f"/auth/{KEY}/callback?code=codigo&state={q['state']}")
    assert done.status_code == 302 and client.get("/home").status_code == 200
    with app.app_context():
        from storageweb.core import people
        user = people.get_by_username(get_db(), "juan@contoso.com")
    assert user["source"] == KEY and user["external_id"] == "oid-juan"


def test_its_tab_has_the_entraid_design_and_wizards(admin, app):
    client, _token = admin
    update_settings(app, auth={"oidc": {"providers": [item(client_secret="s3cr3t-entra", enabled=False)]}})
    html = client.get(URL).get_data(as_text=True)
    assert f'id="p-{KEY}"' in html and f'id="entraid-state-{KEY}"' in html
    assert f'name="{KEY}_tenant_id"' in html and f'id="entraid-test-form-{KEY}"' in html
    assert f'id="entraid-rotate-form-{KEY}"' in html and f'name="provider_uid" value="{P("contoso")}"' in html
    assert f'id="group-picker-config-{KEY}"' in html and "s3cr3t-entra" not in html
    # Los sí/no, como filas con interruptor (data-switch: no son un ajuste cada uno, pero se ven como los de siempre)
    assert f'name="{KEY}_auto_provision" data-switch' in html


def test_add_an_entraid_provider(admin, app):
    client, token = admin
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "entraid", "label": "Contoso",
                                                  "tenant_id": TENANT, "client_id": CLIENT_ID, "client_secret": "s"})
    stored = stored_settings(app)["auth"]["oidc"]["providers"][0]
    assert resp.location.endswith(f"#p-oidc-{stored['uid']}")                  # su uid, el que le dio la web
    assert stored["preset"] == "entraid" and stored["tenant_id"] == TENANT and stored["scopes"] == ["User.Read"]
    assert "StorageWeb.Admin" in stored["role_mappings"] and secretbox.is_encrypted(stored["client_secret"])


def test_save_its_tab(admin, app):
    from tests.helpers import settings_form
    client, _token = admin
    update_settings(app, auth={"oidc": {"providers": [item(enabled=False, logout_url="https://login.example.us/salir")]}})
    data = settings_form(client, "auth")
    assert f"{KEY}_authorize_url" not in data and f"{KEY}_timeout_seconds" in data   # sin los endpoints propios
    assert f"{KEY}_scopes" not in data and f"{KEY}_username_claim" not in data    # ni los de serie de Entra
    data.update({f"{KEY}_enabled": "on", f"{KEY}_label": "Contoso SA",
                 f"{KEY}_mapping_group": ["StorageWeb.Admin"], f"{KEY}_mapping_role": ["admin"],
                 f"{KEY}_desktop_login": "on"})
    data.pop(f"{KEY}_client_secret", None)
    assert client.post(URL, data=data).status_code == 302
    with app.test_request_context():
        from storageweb.web.context import settings
        found = settings()["auth"]["oidc"]["providers"][0]
    assert found["enabled"] and found["label"] == "Contoso SA" and found["client_secret"] == "secreto"
    assert found["role_mappings"] == {"StorageWeb.Admin": "admin"} and found["desktop_login"]
    assert found["logout_url"] == "https://login.example.us/salir"                          # el que tenía, se queda


@pytest.fixture
def entraid_item_admin(make_app, monkeypatch):
    app = make_app({"auth": {"oidc": {"providers": [item(enabled=False, secret_expires_at="2000-01-01")]}}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    monkeypatch.setattr(entraid_register, "device_start", lambda *a: {
        "device_code": "dc", "user_code": "CODE-1", "verification_uri": "https://microsoft.com/devicelogin"})
    monkeypatch.setattr(entraid_register, "device_poll", lambda *a: {"access_token": "tok"})
    return app, client, get_csrf(client, URL)


def test_test_and_rotate_go_to_its_provider(entraid_item_admin, monkeypatch):
    from storageweb.web.context import settings
    app, client, token = entraid_item_admin
    seen = []
    monkeypatch.setattr(entraid_check, "check", lambda section, uri, secret_is_new=False, **_kw: seen.append((section, uri)) or [
        {"key": "secret", "ok": True, "message": "ok"}])
    got = client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, "provider_uid": P("contoso")},
                      headers={"Accept": "application/json"}).get_json()
    assert got["ok"] and seen[0][0]["tenant_id"] == TENANT and seen[0][1].endswith(f"/auth/{KEY}/callback")
    html = client.get(URL).get_data(as_text=True)
    assert f"entraid-check-details-{KEY}" in html

    # El aviso del secreto caducado, con el ancla de su pestaña
    assert "El secreto de Entra ID ha caducado" in client.get("/f/home/").get_data(as_text=True)
    monkeypatch.setattr(entraid_register, "rotate_secret", lambda tok, cid, **kw: {
        "client_secret": "nuevo", "secret_expires_at": "2099-01-01T00:00:00+00:00"})
    client.post("/admin/settings/auth/entraid/rotate", data={"_csrf": token, "provider_uid": P("contoso")})
    resp = client.post("/admin/settings/auth/entraid/register/poll", data={"_csrf": token})
    assert resp.location.endswith(f"#p-{KEY}")
    with app.test_request_context():
        found = settings()["auth"]["oidc"]["providers"][0]
    assert found["client_secret"] == "nuevo" and found["secret_expires_at"].startswith("2099")
    assert secretbox.is_encrypted(stored_settings(app)["auth"]["oidc"]["providers"][0]["client_secret"])


def test_register_fills_its_provider(entraid_item_admin, monkeypatch):
    from storageweb.web.context import settings
    app, client, token = entraid_item_admin
    update_settings(app, auth={"oidc": {"providers": [item(enabled=False, tenant_id="", client_id="",
                                                           client_secret="")]}})
    monkeypatch.setattr(entraid_register, "register_app", lambda tok, **kw: {
        "tenant_id": "t-nuevo", "client_id": "c-nuevo", "client_secret": "s-nuevo",
        "secret_expires_at": "2099-01-01T00:00:00+00:00", "role_mappings": {}, "warnings": [], "steps": []})
    monkeypatch.setattr(entraid_check, "check", lambda *a, **kw: [])
    client.post("/admin/settings/auth/entraid/register", data={"_csrf": token, "provider_uid": P("contoso"), "app_name": "SW"})
    client.post("/admin/settings/auth/entraid/register/poll", data={"_csrf": token})
    with app.test_request_context():
        found = settings()["auth"]["oidc"]["providers"][0]
    assert (found["tenant_id"], found["client_id"], found["client_secret"]) == ("t-nuevo", "c-nuevo", "s-nuevo")


def test_unknown_provider_is_404(entraid_item_admin):
    _app, client, token = entraid_item_admin
    assert client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, "provider_uid": "nada"}).status_code == 404
    assert client.post("/admin/settings/auth/entraid/test", data={"_csrf": token}).status_code == 404
    # El asistente sin un Entra ID: a dar de alta uno
    assert client.get("/admin/settings/auth/entraid/register").location.endswith("/admin/settings/auth#p-oidc-new")


def test_no_unlink_any_more(entraid_item_admin):
    """Sin «Desvincular la aplicación»: para usar otra se cambian sus datos."""
    app, client, token = entraid_item_admin
    assert client.post("/admin/settings/auth/entraid/unlink", data={"_csrf": token, "provider_uid": P("contoso")}).status_code == 404
    assert "entraid-unlink-form" not in client.get(URL).get_data(as_text=True)
    assert add_user  # (importado para otras pruebas)


def test_add_and_register_right_away(admin, app):
    """«Regístrala por mí» (entraid_way, la marcada): lo da de alta sin lo escrito en los campos de «Ya la tengo» y lleva a
    su asistente de registro (inicia sesión con Microsoft y StorageWeb crea la aplicación); «Ya la tengo», con sus
    datos y a su pestaña; con otra plantilla, entraid_way no cuenta."""
    client, token = admin
    html = client.get(URL).get_data(as_text=True)
    assert 'name="entraid_way" value="register" form="oidc-add-form" checked' in html
    assert 'data-for-kind="entraid" data-way="register" hidden><svg' in html          # su botón, solo con Entra ID
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "entraid", "label": "Contoso",
                                                  "entraid_way": "register", "client_id": "olvidado"})
    contoso = stored_settings(app)["auth"]["oidc"]["providers"][0]["uid"]          # su uid, el que le dio la web
    assert resp.location.endswith(f"/admin/settings/auth/entraid/register?provider_uid={contoso}")
    page = client.get(resp.location).get_data(as_text=True)
    assert f'name="provider_uid" value="{contoso}"' in page and 'name="app_name"' in page
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "entraid", "label": "Fabrikam",
                                                  "entraid_way": "own", "tenant_id": "t-fab", "client_id": "c-fab"})
    items = {i["label"]: i for i in stored_settings(app)["auth"]["oidc"]["providers"]}
    assert resp.location.endswith(f"#p-oidc-{items['Fabrikam']['uid']}")
    assert items["Contoso"].get("client_id", "") == ""                                 # lo rellena el asistente
    assert items["Fabrikam"]["tenant_id"] == "t-fab" and items["Fabrikam"]["client_id"] == "c-fab"
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "google", "label": "Google",
                                                  "entraid_way": "register"})
    google = next(i for i in stored_settings(app)["auth"]["oidc"]["providers"] if i["label"] == "Google")
    assert resp.location.endswith(f"#p-oidc-{google['uid']}")


def test_presets_and_providers_show_their_logo(admin, app):
    client, _token = admin
    update_settings(app, auth={"oidc": {"providers": [
        item(enabled=False), {"uid": P("keycloak"), "label": "Keycloak", "preset": "keycloak",
                              "issuer": "https://sso.example.com/realms/x"}]}})
    html = client.get(URL).get_data(as_text=True)
    for icon in ("microsoft", "google", "github", "keycloak", "authentik", "okta", "auth0", "gitlab"):
        assert f'href="#i-{icon}"' in html
    assert 'class="icon-box is-big provider-icon provider-brand"' in html and "oidc-logo" not in html


def test_saving_its_tab_keeps_what_it_does_not_show(entraid_item_admin):
    """Su pestaña no tiene el claim del nombre de usuario ni los permisos de más (con Entra ID, los de serie): guardarla
    los deja como estaban (uno puesto en config.json o el entorno, o de antes)."""
    from tests.helpers import settings_form, update_settings
    app, client, _token = entraid_item_admin
    update_settings(app, auth={"oidc": {"providers": [item(username_claim="email", scopes=["User.Read", "Files.Read"])]}})
    data = settings_form(client, "auth")
    assert f"{KEY}_username_claim" not in data and f"{KEY}_scopes" not in data
    data[f"{KEY}_button_label"] = "Entrar"
    assert client.post(URL, data=data).status_code == 302
    stored = stored_settings(app)["auth"]["oidc"]["providers"][0]
    assert stored["button_label"] == "Entrar"
    assert stored["username_claim"] == "email" and stored["scopes"] == ["User.Read", "Files.Read"]


# --------------------------------------------------------------------------- configurarlo a mano y probarlo

# Probar la conexión de su Entra ID (el campo «provider», su id) desde Inicio de sesión
TEST = {"provider_uid": ENTRAID, "next": "/admin/settings/auth"}


@pytest.fixture
def blank_app(make_app):
    """Un Entra ID en la lista de proveedores OAuth2 / OIDC, todavía sin aplicación (lo que deja «Añadir»)."""
    return make_app({"auth": entraid_auth()})


@pytest.fixture
def blank_client(blank_app):
    return signed_in(blank_app, "root", role="admin", csrf_url="/admin/settings/auth")


@pytest.fixture
def check_ok(monkeypatch):
    calls = []

    def fake(section, redirect_uri, secret_is_new=False, **_kw):
        calls.append((section["tenant_id"], redirect_uri))
        return [{"key": "metadata", "ok": True, "message": "El tenant existe."},
                {"key": "redirect", "ok": False, "message": "La dirección de vuelta no está registrada."}]
    monkeypatch.setattr(entraid_check, "check", fake)
    return calls


def _save_card(client, **fields):
    """Guarda la página Inicio de sesión como el navegador, cambiando los campos de la pestaña de Entra ID que se
    digan (``tenant_id="t1"`` → ``oidc-<uid>_tenant_id``)."""
    data = settings_form(client, "auth")
    for name, value in fields.items():
        name = f"{ENTRAID_KEY}_{name}"
        if value is None:
            data.pop(name, None)
        else:
            data[name] = value if isinstance(value, list) else [value]
    return client.post("/admin/settings/auth", data=data)


def test_manual_setup_in_the_card(blank_app, blank_client, check_ok):
    """Sin asistente: los identificadores se escriben en la tarjeta, se prueba la conexión (con la dirección de vuelta
    calculada, nunca guardada) y se activa con su casilla."""
    from storageweb.web.context import settings

    client, _token = blank_client
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert f"http://localhost/auth/{ENTRAID_KEY}/callback" in html and "/admin/settings/auth/entraid/setup" not in html
    resp = _save_card(client, tenant_id="t1", client_id="c1", client_secret="secreto",
                      auto_provision=None, mapping_group=["StorageWeb.Admin", ""], mapping_role=["admin", "user"])
    assert resp.status_code == 302
    resp = client.post("/admin/settings/auth/entraid/test", data={"_csrf": _token, **TEST})
    assert resp.location.endswith("/admin/settings/auth")
    assert check_ok == [("t1", f"http://localhost/auth/{ENTRAID_KEY}/callback")]
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "La dirección de vuelta no está registrada." in html
    assert _save_card(client, enabled="on").status_code == 302
    with blank_app.test_request_context():
        en = entraid_section(settings())
    assert en["enabled"] and not en["auto_provision"] and en["client_secret"] == "secreto"
    assert en["role_mappings"] == {"StorageWeb.Admin": "admin"}
    assert "Iniciar sesión con Entra ID" in blank_app.test_client().get("/login").get_data(as_text=True)


def test_enabling_without_the_secret_is_refused(blank_app, blank_client):
    client, _token = blank_client
    assert _save_card(client, tenant_id="t1", client_id="c1").status_code == 302   # sin activar, vale
    resp = _save_card(client, enabled="on")
    assert resp.status_code == 400 and "client_secret" in resp.get_data(as_text=True)


def test_the_setup_assistant_is_gone(blank_client):
    client, _token = blank_client
    assert client.get("/admin/settings/auth/entraid/setup").status_code == 404
    assert "Asistente" not in client.get("/admin/settings/auth").get_data(as_text=True)


def test_test_connection_button(blank_app, blank_client, check_ok):
    client, token = blank_client
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert f'form="entraid-test-form-{ENTRAID_KEY}"' not in html        # sin tenant, nada que probar: primero registrar
    _save_card(client, tenant_id="t1", client_id="c1", client_secret="x")
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "Sin comprobar todavía" in html and f'form="entraid-test-form-{ENTRAID_KEY}"' in html   # en el panel de estado
    resp = client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, **TEST})
    assert resp.location.endswith("/admin/settings/auth")
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    # Una línea con el resultado y el detalle en su modal («Ver detalles»), como en el correo
    assert "problema en la prueba de conexión" in html and "La dirección de vuelta no está registrada." in html
    assert f'data-open-dialog="entraid-check-details-{ENTRAID_KEY}"' in html
    assert f'id="entraid-check-details-{ENTRAID_KEY}"' in html


def test_settings_require_admin(logged):
    client, token = logged
    assert client.get("/admin/settings/general").status_code == 403
    assert client.post("/admin/settings/auth/entraid/test", data={"_csrf": token}).status_code == 403


def test_new_secret_is_rechecked_automatically(blank_app, blank_client, monkeypatch):
    """Tras guardar un secreto nuevo, la prueba lo comprueba diciendo que es nuevo; si Microsoft todavía no lo acepta,
    la tarjeta lo dice y vuelve a probarlo sola (admin/device-flow.js vuelve a enviar la prueba): no lo marca como erróneo."""
    seen = []

    def fake(section, redirect_uri, secret_is_new=False, **_kw):
        seen.append(secret_is_new)
        return [{"key": "metadata", "ok": True, "message": "El tenant existe."},
                {"key": "secret", "ok": None, "message": "Activándose.", "pending": True}]
    monkeypatch.setattr(entraid_check, "check", fake)
    client, token = blank_client
    with client.session_transaction() as sess:      # lo que hacen Registrar y Renovar secreto (mark_new_secret)
        import time
        sess[f"new_secret:{ENTRAID_KEY}"] = time.time()
    _save_card(client, tenant_id="t1", client_id="c1", client_secret="secreto-nuevo")
    client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, **TEST})
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert seen[-1] is True
    # El aviso repite su prueba (el formulario de ese Entra ID) a los pocos segundos: admin/device-flow.js
    assert f'data-recheck-form="entraid-test-form-{ENTRAID_KEY}"' in html and 'class="pending"' in html
    with client.session_transaction() as sess:      # pasado el margen, ya no se considera nuevo
        sess[f"new_secret:{ENTRAID_KEY}"] = 0
    client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, **TEST})
    assert seen[-1] is False


def test_register_only_without_an_application(blank_app, blank_client, check_ok):
    """Con una aplicación configurada, «Registrar» no sale. Sin «Desvincular la aplicación»: para empezar con otra se
    cambian sus datos (o se registra de nuevo tras vaciarlos)."""
    client, token = blank_client
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert f'data-device-setup="entraid-register-setup-{ENTRAID_KEY}"' in html
    _save_card(client, tenant_id="t1", client_id="c1", client_secret="x")
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert f'data-device-setup="entraid-register-setup-{ENTRAID_KEY}"' not in html and "entraid-unlink-form" not in html
    assert client.post("/admin/settings/auth/entraid/unlink", data={"_csrf": token, "provider_uid": ENTRAID}).status_code == 404


# --------------------------------------------------------------------------- Registrar en Entra ID

JSON = {"Accept": "application/json"}
# El Entra ID (aún sin aplicación) al que va el asistente: su id, en el campo «provider»
REGISTER = f"/admin/settings/auth/entraid/register?provider_uid={ENTRAID}"


@pytest.fixture
def register_client(make_app):
    app = make_app({"network": {"public_url": "files.example.com"}, "auth": entraid_auth()})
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
                "secret_expires_at": "2028-11-13T00:00:00Z", "object_id": "o", "app_roles": options["app_roles"],
                "role_mappings": dict(entraid_register.ROLE_MAPPINGS) if options["app_roles"] else {},
                "warnings": ["Aviso de prueba"], "portal_url": "https://entra.microsoft.com/x"}

    monkeypatch.setattr(entraid_register, "device_start", device_start)
    monkeypatch.setattr(entraid_register, "device_poll", device_poll)
    monkeypatch.setattr(entraid_register, "register_app", register_app)
    return state


def test_register_flow_end_to_end(register_client, microsoft):
    from storageweb.web.context import settings

    app, client, token = register_client
    html = client.get(REGISTER).get_data(as_text=True)
    assert f"https://files.example.com/auth/{ENTRAID_KEY}/callback" in html and "Iniciar sesión con Microsoft y registrar" in html

    assert 'name="secret_months" value="24"' in html             # cuánto dura el secreto: del asistente
    client.post("/admin/settings/auth/entraid/register", data={"_csrf": token, "provider_uid": ENTRAID, "app_name": "Archivos",
                                                        "app_roles": "on", "group_claims": "on", "secret_months": "60"})
    html = client.get(REGISTER).get_data(as_text=True)
    assert 'value="WXYZ-9876"' in html and "microsoft.com/devicelogin" in html

    resp = client.post("/admin/settings/auth/entraid/register/poll", headers={**JSON, "X-CSRF-Token": token})
    assert resp.get_json()["state"] == "pending"
    resp = client.post("/admin/settings/auth/entraid/register/poll", headers={**JSON, "X-CSRF-Token": token})
    data = resp.get_json()
    assert data["state"] == "done" and data["redirect"].endswith(f"/admin/settings/auth#p-{ENTRAID_KEY}")
    assert microsoft["registered"]["redirect_uri"] == f"https://files.example.com/auth/{ENTRAID_KEY}/callback"
    assert microsoft["registered"]["name"] == "Archivos" and microsoft["registered"]["group_claims"]
    assert microsoft["registered"]["secret_months"] == 60 and "keep_months" not in microsoft["registered"]

    with app.test_request_context():
        en = entraid_section(settings())
    assert (en["tenant_id"], en["client_id"], en["client_secret"]) == ("tenant-1", "client-1", "s3cr3t")
    # Los tres App Roles que crea, asociados a su rol
    assert en["role_mappings"] == {"StorageWeb.Admin": "admin", "StorageWeb.User": "user",
                                   "StorageWeb.None": "none"} and not en["enabled"]
    assert "redirect_uri" not in en            # no se guarda: se calcula de la dirección pública
    assert en["secret_months"] == 60           # la elegida (más de 24: por la API se puede), también para después
    assert "entraid_app_registered" in client.get("/admin/settings/audit").get_data(as_text=True)

    # Los avisos del registro y lo siguiente, en el modal (lo creado se ve en el estado de la tarjeta)
    assert "Aviso de prueba" in data["message"] and "marca Activado" in data["message"]
    assert "client-1" in client.get(data["redirect"]).get_data(as_text=True)
    # el código ya se canjeó
    assert client.post("/admin/settings/auth/entraid/register/poll", headers={**JSON, "X-CSRF-Token": token}).get_json()["state"] == "expired"


def test_poll_without_javascript_redirects(register_client, microsoft):
    _app, client, token = register_client
    client.post("/admin/settings/auth/entraid/register", data={"_csrf": token, "provider_uid": ENTRAID, "app_name": "X"})
    resp = client.post("/admin/settings/auth/entraid/register/poll", data={"_csrf": token}, follow_redirects=True)
    assert "todavía no ha confirmado" in resp.get_data(as_text=True)
    resp = client.post("/admin/settings/auth/entraid/register/poll", data={"_csrf": token})
    assert resp.location.endswith(f"/admin/settings/auth#p-{ENTRAID_KEY}")


def test_declined_and_cancel(register_client, monkeypatch, microsoft):
    _app, client, token = register_client
    monkeypatch.setattr(entraid_register, "device_poll", lambda *a: {"error": "authorization_declined",
                                                         "error_description": "AADSTS70000: declined"})
    client.post("/admin/settings/auth/entraid/register", data={"_csrf": token, "provider_uid": ENTRAID, "app_name": "X"})
    data = client.post("/admin/settings/auth/entraid/register/poll", headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert data["state"] == "error" and "declined" in data["message"]
    client.post("/admin/settings/auth/entraid/register", data={"_csrf": token, "provider_uid": ENTRAID, "app_name": "X"})
    client.post("/admin/settings/auth/entraid/register/cancel", data={"_csrf": token})
    assert 'value="WXYZ-9876"' not in client.get(REGISTER).get_data(as_text=True)


def test_http_public_name_is_refused(make_app, microsoft):
    app = make_app({"network": {"public_url": "http://files.example.com"}, "auth": entraid_auth()})
    client, token = signed_in(app, "root", role="admin", csrf_url=REGISTER)
    html = client.get(REGISTER).get_data(as_text=True)
    assert "solo acepta direcciones de vuelta HTTPS" in html
    client.post("/admin/settings/auth/entraid/register", data={"_csrf": token, "provider_uid": ENTRAID, "app_name": "X"})
    assert 'value="WXYZ-9876"' not in client.get(REGISTER).get_data(as_text=True)


def test_register_requires_admin(logged):
    client, token = logged
    assert client.get(REGISTER).status_code == 403
    assert client.post("/admin/settings/auth/entraid/register/poll", data={"_csrf": token}).status_code == 403


def test_register_without_a_provider(register_client):
    """Sin un Entra ID (o con uno que no existe) el asistente lleva a darlo de alta en la lista de proveedores."""
    _app, client, token = register_client
    for url in ("/admin/settings/auth/entraid/register", "/admin/settings/auth/entraid/register?provider_uid=nada"):
        assert client.get(url).location.endswith("/admin/settings/auth#p-oidc-new")


# --------------------------------------------------------------------------- el secreto, los grupos, probar y reparar

@pytest.fixture
def entraid_admin(make_app, monkeypatch):
    app = make_app({"auth": entraid_auth(tenant_id="t1", client_id="c1", client_secret="s",
                                       secret_expires_at="2000-01-01")})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    monkeypatch.setattr(entraid_register, "device_start", lambda *a: {
        "device_code": "dc", "user_code": "CODE-1", "verification_uri": "https://microsoft.com/devicelogin"})
    monkeypatch.setattr(entraid_register, "device_poll", lambda *a: {"access_token": "tok"})
    return app, client, get_csrf(client, "/admin/settings/auth")


def test_secret_expiry_banner_and_rotation(entraid_admin, monkeypatch):
    from storageweb.web.context import settings

    app, client, token = entraid_admin
    html = client.get("/f/home/").get_data(as_text=True)
    assert "El secreto de Entra ID ha caducado" in html and "Renovar el secreto" in html
    monkeypatch.setattr(entraid_register, "rotate_secret", lambda tok, cid, **kw: {
        "client_secret": "nuevo", "secret_expires_at": "2099-01-01T00:00:00+00:00"})
    client.post("/admin/settings/auth/entraid/rotate", data={"_csrf": token, "provider_uid": ENTRAID})
    assert 'value="CODE-1"' in client.get(f"/admin/settings/auth/entraid/register?provider_uid={ENTRAID}").get_data(as_text=True)
    resp = client.post("/admin/settings/auth/entraid/register/poll", data={"_csrf": token})
    assert resp.location.endswith(f"/admin/settings/auth#p-{ENTRAID_KEY}")
    with app.test_request_context():
        en = entraid_section(settings())
    assert en["client_secret"] == "nuevo" and en["secret_expires_at"].startswith("2099")
    assert "Renovar el secreto" not in client.get("/f/home/").get_data(as_text=True)
    assert "entraid_secret_rotated" in client.get("/admin/settings/audit").get_data(as_text=True)


def test_grant_groups_and_group_names(entraid_admin, monkeypatch):
    app, client, token = entraid_admin
    granted = []
    monkeypatch.setattr(entraid_register, "grant_group_read", lambda tok, cid: granted.append(cid))
    client.post("/admin/settings/auth/entraid/grant-groups", data={"_csrf": token, "provider_uid": ENTRAID})
    client.post("/admin/settings/auth/entraid/register/poll", data={"_csrf": token})
    assert granted == ["c1"]

    gid = "11111111-1111-1111-1111-111111111111"
    monkeypatch.setattr(entraid_directory, "names_for", lambda section, ids: {gid: "Sistemas"} if gid in ids else {})
    monkeypatch.setattr(entraid_directory, "search_groups", lambda section, q,
                        limit=20: [{"external_id": gid, "label": "Sistemas"}])
    uid = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva")
    from storageweb.core import groups as gc
    with app.app_context():
        gc.sync_external(get_db(), uid, ENTRAID_KEY, [gid])
    html = client.get("/admin/groups/pending").get_data(as_text=True)       # la vista «Sin dar de alta»
    assert "<strong>Sistemas</strong>" in html and f"external_id={gid}" in html
    assert client.post(f"/admin/groups/directory/{ENTRAID_KEY}/search", json={"q": "Sis"}, headers={"X-CSRF-Token": token}).get_json()["groups"][0]["label"] == "Sistemas"
    html = client.get(f"/admin/users/{U(uid)}").get_data(as_text=True)
    assert "<strong>Sistemas</strong>" in html


def test_group_picker_endpoints(entraid_admin, monkeypatch):
    """Lo que pide el buscador de grupos de la tarjeta de Entra ID: la búsqueda dice si se pudo leer el directorio
    (``readable``) y los App Roles de la aplicación llegan aparte; todo solo para administradores."""
    app, client, token = entraid_admin
    roles = [{"value": "StorageWeb.Admin", "label": "StorageWeb Admin", "description": "Todo"}]
    monkeypatch.setattr(entraid_directory, "app_roles", lambda section: roles)
    assert client.get(f"/admin/groups/directory/{ENTRAID_KEY}/roles").get_json() == {"roles": roles, "readable": True}
    monkeypatch.setattr(entraid_directory, "app_roles", lambda section: None)          # sin Application.Read.All
    assert client.get(f"/admin/groups/directory/{ENTRAID_KEY}/roles").get_json() == {"roles": [], "readable": False}
    monkeypatch.setattr(entraid_directory, "search_groups", lambda section, q, limit=20: None)
    found = client.post(f"/admin/groups/directory/{ENTRAID_KEY}/search", json={"q": "Sis"},
                        headers={"X-CSRF-Token": token}).get_json()
    assert found["groups"] == [] and found["readable"] is False
    assert client.get(f"/admin/groups/directory/{ENTRAID_KEY}/search?q=Sis").status_code == 405    # nunca en la URL
    assert client.get("/admin/groups/directory/nada/roles").status_code == 404
    other, _ = signed_in(app, "pepe", csrf_url=None, role="user")
    assert other.get(f"/admin/groups/directory/{ENTRAID_KEY}/roles").status_code in (302, 403)
    assert other.post(f"/admin/groups/directory/{ENTRAID_KEY}/search", json={"q": "Sis"}).status_code in (302, 400, 403)


def test_check_shows_grant_button_when_groups_missing(entraid_admin, monkeypatch):
    _app, client, token = entraid_admin
    monkeypatch.setattr(entraid_check, "check", lambda section, uri, secret_is_new=False, **_kw: [
        {"key": "secret", "ok": True, "message": "ok"},
        {"key": "groups", "ok": False, "message": "sin permiso", "fixable": True}])
    assert client.post("/admin/settings/auth/entraid/test", data={"_csrf": token}).status_code == 404   # ¿cuál Entra ID?
    client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, "provider_uid": ENTRAID})
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "Reparar automáticamente" in html and f'form="entraid-repair-form-{ENTRAID_KEY}"' in html
    assert PASSWORD


def test_group_names_with_the_system_groups_also_there(make_app, monkeypatch):
    """Con PAM disponible (Linux y macOS; aquí, simulado), su directorio de grupos solo nombra los grupos del sistema:
    el Object ID de un grupo de Entra ID lo nombra Entra ID (antes PAM decía conocerlo todo, con su propio id por
    nombre, y como gana la primera respuesta los grupos de Entra ID salían por su GUID)."""
    from storageweb.core import groups as gc
    from storageweb.providers import pam
    gid = "11111111-1111-1111-1111-111111111111"
    app = make_app({"auth": entraid_auth(tenant_id="t1", client_id="c1", client_secret="s")})
    monkeypatch.setattr(entraid_directory, "names_for", lambda section, ids: {gid: "Sistemas"} if gid in ids else {})
    pam.simulate(True)
    try:
        with app.test_request_context():
            from storageweb.web.context import settings
            assert gc.directory_names(settings(), [gid, "developers", "no-existe"]) == {
                gid: "Sistemas", "developers": "developers"}
        uid = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva")
        with app.app_context():
            gc.sync_external(get_db(), uid, ENTRAID_KEY, [gid])
        client, _ = signed_in(app, "root", role="admin", csrf_url=None)
        assert "<strong>Sistemas</strong>" in client.get("/admin/groups/pending").get_data(as_text=True)
    finally:
        pam.simulate(False)


def test_entraid_settings_show_group_names_and_search(make_app, monkeypatch):
    """Ajustes de Entra ID: abrir la página nunca pregunta a Microsoft; los nombres de los Object IDs del mapeo y de
    los grupos permitidos los pide el navegador después (admin/group-picker.js, ``details`` de #group-picker-config →
    groups.directory_details), también los de «Quién entra» ([data-group-ref])."""
    gid, other = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
    app = make_app({"auth": entraid_auth(tenant_id="t1", client_id="c1", client_secret="s",
                                       role_mappings={gid: "admin", "StorageWeb.User": "user"},
                                       allowed_groups=[gid, other])})
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/settings/auth")
    asked = []

    def info(section, ids):
        asked.append(sorted(ids))
        return {gid: {"label": "Sistemas", "description": "", "kind": "security"}} if gid in ids else {}
    monkeypatch.setattr(entraid_directory, "info_for", info)
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert asked == []                                     # la página no espera a Microsoft
    assert f'data-group-ref="{gid}"' in html and f'data-group-ref="{other}"' in html       # «Quién entra»
    assert f'data-group-roles="group-picker-config-{ENTRAID_KEY}"' in html and "data-group-allowed" in html
    assert f'name="{ENTRAID_KEY}_allowed_groups"' in html
    assert "js/admin/group-picker.js" in html and "js/admin/directory.js" not in html
    picker = json.loads(re.search(rf'id="group-picker-config-{ENTRAID_KEY}">(.*?)</script>', html, re.S).group(1))
    assert picker["search_url"] == f"/admin/groups/directory/{ENTRAID_KEY}/search"
    assert picker["details_url"] == f"/admin/groups/directory/{ENTRAID_KEY}/details"
    assert picker["roles_url"] == f"/admin/groups/directory/{ENTRAID_KEY}/roles" and picker["directory"] is True
    assert picker["suggest"] == ["StorageWeb.Admin", "StorageWeb.User", "StorageWeb.None"]
    assert picker["known_groups"] == {}
    # Lo que pide el navegador después: los Object IDs en el cuerpo, nunca en la URL; solo esos, no los App Roles
    found = client.post(picker["details_url"], json={"external_ids": [gid.upper(), other]}, headers={"X-CSRF-Token": token})
    assert found.get_json() == {"known_groups": {gid: {"label": "Sistemas", "kind": "security"}}}
    assert asked == [sorted([gid, other])]
    assert client.post(picker["details_url"], json={"external_ids": "no-es-una-lista"},
                       headers={"X-CSRF-Token": token}).get_json() == {"known_groups": {}}
    assert client.post(picker["details_url"], json={"external_ids": [gid]}).status_code in (400, 403)       # sin CSRF
    assert client.post("/admin/groups/directory/oidc-nadie/details", json={"external_ids": [gid]},
                       headers={"X-CSRF-Token": token}).status_code == 404


def test_entraid_settings_without_directory_keep_plain_ids(make_app):
    app = make_app({"auth": entraid_auth(tenant_id="", client_id="", client_secret="",  # sin directorio
                                       role_mappings={"StorageWeb.Admin": "admin"})})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert 'value="StorageWeb.Admin"' in html
    picker = json.loads(re.search(rf'id="group-picker-config-{ENTRAID_KEY}">(.*?)</script>', html, re.S).group(1))
    # Sin directorio: los App Roles de StorageWeb se ofrecen igual; ni búsqueda ni lectura de los de la aplicación
    assert picker["search_url"] == "" and picker["roles_url"] == "" and picker["directory"] is False
    assert picker["suggest"] == ["StorageWeb.Admin", "StorageWeb.User", "StorageWeb.None"]


def test_repair_flow_fixes_and_saves_a_new_secret(entraid_admin, monkeypatch):
    """«Reparar automáticamente»: con el secreto mal, inicia sesión con Microsoft, arregla y guarda el secreto nuevo."""
    from storageweb.web.context import settings

    app, client, token = entraid_admin
    results = [{"key": "metadata", "ok": True, "message": "ok"},
               {"key": "redirect", "ok": False, "message": "no registrada", "fixable": True},
               {"key": "secret", "ok": False, "message": "no válido", "fixable": True}]
    monkeypatch.setattr(entraid_check, "check", lambda section, uri, secret_is_new=False, **_kw: results)
    client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, "provider_uid": ENTRAID})
    calls = []

    def repair(tok, client_id, *, redirect_uri, new_secret, frontchannel_logout_url, **kw):
        calls.append((client_id, redirect_uri, new_secret, frontchannel_logout_url))
        return {"fixed": ["Dirección de vuelta añadida", "Secreto nuevo"], "warnings": [],
                "login_consent": ["openid", "profile", "email", "User.Read"],
                "client_secret": "nuevo-secreto", "secret_expires_at": "2028-11-15T00:00:00+00:00"}
    monkeypatch.setattr(entraid_register, "repair_app", repair)
    resp = client.post("/admin/settings/auth/entraid/repair", data={"_csrf": token, "provider_uid": ENTRAID})
    # El código, en el modal común sobre la pestaña de Entra ID (no en otra página)
    assert resp.status_code == 302 and resp.location.endswith(f"/admin/settings/auth#p-{ENTRAID_KEY}")
    page = client.get(resp.location).get_data(as_text=True)
    assert 'id="device-flow"' in page and "Reparar la aplicación en Entra ID" in page
    resp = client.post("/admin/settings/auth/entraid/register/poll", data={"_csrf": token},
                       headers={"Accept": "application/json"})
    data = resp.get_json()
    assert data["state"] == "done" and "Reparado" in data["message"]
    assert calls == [("c1", f"http://localhost/auth/{ENTRAID_KEY}/callback", True,
                      f"http://localhost/auth/{ENTRAID_KEY}/frontchannel-logout")]
    with app.app_context():
        assert entraid_section(settings())["client_secret"] == "nuevo-secreto"
        from storageweb.core.accounts import login_state
        assert login_state.last_login_scopes(get_db(), ENTRAID_KEY)["source"] == "consent"
    assert "entraid_app_repaired" in client.get("/admin/settings/audit").get_data(as_text=True)


def test_cancel_a_repair_goes_back_to_the_entraid_tab(entraid_admin, monkeypatch):
    """Cancelar reparar (o renovar) vuelve a Inicio de sesión, a la pestaña de Entra ID: la aplicación ya estaba
    configurada. Cancelar un registro, en cambio, vuelve a la página de registrar."""
    _app, client, token = entraid_admin
    results = [{"key": "redirect", "ok": False, "message": "no registrada", "fixable": True}]
    monkeypatch.setattr(entraid_check, "check", lambda section, uri, secret_is_new=False, **_kw: results)
    client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, "provider_uid": ENTRAID})
    resp = client.post("/admin/settings/auth/entraid/repair", data={"_csrf": token, "provider_uid": ENTRAID})
    assert resp.location.endswith(f"#p-{ENTRAID_KEY}")
    back = client.post("/admin/settings/auth/entraid/register/cancel", data={"_csrf": token})
    assert back.location.endswith(f"/admin/settings/auth#p-{ENTRAID_KEY}")
    client.post("/admin/settings/auth/entraid/rotate", data={"_csrf": token, "provider_uid": ENTRAID})
    assert client.post("/admin/settings/auth/entraid/register/cancel", data={"_csrf": token}).location.endswith(f"#p-{ENTRAID_KEY}")


def test_the_details_of_the_test_can_be_hidden(entraid_admin, monkeypatch):
    """«Ocultar» quita la prueba del estado (al recargar ya no sale), y probar otra vez la enseña de nuevo."""
    _app, client, token = entraid_admin
    results = [{"key": "metadata", "ok": True, "message": "El tenant existe y responde"}]
    monkeypatch.setattr(entraid_check, "check", lambda section, uri, secret_is_new=False, **_kw: results)
    client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, "provider_uid": ENTRAID})
    assert "El tenant existe y responde" in client.get("/admin/settings/auth").get_data(as_text=True)
    back = client.post("/admin/settings/auth/entraid/test/hide", data={"_csrf": token, "provider_uid": ENTRAID})
    assert back.location.endswith(f"/admin/settings/auth#p-{ENTRAID_KEY}")
    page = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "El tenant existe y responde" not in page and "data-check-result" not in page
    client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, "provider_uid": ENTRAID})
    assert "El tenant existe y responde" in client.get("/admin/settings/auth").get_data(as_text=True)


def test_no_repair_button_when_nothing_can_be_fixed(entraid_admin, monkeypatch):
    _app, client, token = entraid_admin
    monkeypatch.setattr(entraid_check, "check", lambda section, uri, secret_is_new=False, **_kw: [
        {"key": "metadata", "ok": False, "message": "el tenant no existe"}])
    client.post("/admin/settings/auth/entraid/test", data={"_csrf": token, "provider_uid": ENTRAID})
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "Reparar automáticamente" not in html
    # Siempre a mano con una aplicación
    assert "Reparar la aplicación" in html and f'form="entraid-repair-form-{ENTRAID_KEY}"' in html
    assert "https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationMenuBlade/~/Overview/appId/c1" in html



def test_entraid_secret_lifetime_and_warning(monkeypatch):
    from storageweb.providers.entraid import register as er
    from storageweb.providers.entraid.method import DEFAULTS as ENTRAID_DEFAULTS
    from storageweb.providers.entraid.method import EntraIDMethod
    sent = {}

    def fake_graph(method, path, token, body=None):
        if path.endswith("/addPassword"):
            sent["end"] = body["passwordCredential"]["endDateTime"]
            return {"secretText": "s", "endDateTime": sent["end"]}
        return {"value": [{"id": "obj", "displayName": "X"}]}

    monkeypatch.setattr(er.http, "_graph", fake_graph)
    er.rotate_secret("tok", "c1", secret_months=6)
    days = (datetime.fromisoformat(sent["end"]) - datetime.now(timezone.utc)).days
    assert 178 <= days <= 180                                                  # 6 meses, no 24
    soon = (datetime.now(timezone.utc) + timedelta(days=45)).isoformat(timespec="seconds")
    method = EntraIDMethod.from_item(entraid_item())
    section = {**ENTRAID_DEFAULTS, "client_id": "c1", "secret_expires_at": soon}
    assert method.notices({**section, "secret_warn_days": 30}) == []
    assert [n.key for n in method.notices({**section, "secret_warn_days": 60})] == [f"secret_expiring:{ENTRAID_KEY}"]
