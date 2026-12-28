"""Entrar con Microsoft Entra ID (providers/entraid: oauth2 y MSAL) contra un Microsoft simulado: el flujo completo y lo
que se rechaza, los endpoints propios, entrar directamente con Microsoft, y el alta y el rol de las cuentas que llegan
(alta automática, mapeo de grupos a roles, cuentas hechas a mano)."""
import base64
import hashlib
import time
from urllib.parse import parse_qs, urlparse

import pytest

from storageweb import providers
from storageweb.db.repositories import users
from storageweb.providers.entraid import msal, oauth2
from storageweb.web.context import get_db
from tests.helpers import S, U, add_user, audit_actions, get_csrf, get_user, last_audit, signed_in
from tests.sso_helpers import (CLIENT_ID, ENTRAID_KEY, TENANT, base_claims, entraid_auth, entraid_cfg, finish_login,
                               sso_login, start_login)


# --------------------------------------------------------------------------- flujo completo


def test_login_button_visible(entraid_app):
    html = entraid_app().test_client().get("/login").get_data(as_text=True)
    assert "Iniciar sesión con Entra ID" in html


def test_authorize_request(entraid_app, token_endpoint):
    client = entraid_app().test_client()
    url, q = start_login(client, token_endpoint)
    assert url.netloc == "login.microsoftonline.com"
    assert url.path == f"/{TENANT}/oauth2/v2.0/authorize"
    assert q["client_id"] == CLIENT_ID and q["response_type"] == "code"
    assert q["redirect_uri"] == f"https://files.ejemplo.com/auth/{ENTRAID_KEY}/callback"
    assert q["code_challenge_method"] == "S256"
    assert set(q["scope"].split()) >= {"openid", "profile", "email", "User.Read"}
    assert q["state"] and q["nonce"] and q["state"] != q["nonce"]


def test_full_login_provisions_user(entraid_app, token_endpoint, tmp_path):
    app = entraid_app(diagnostics=True)
    client = app.test_client()
    _, q = start_login(client, token_endpoint, next_url="/f/home/")
    resp = finish_login(client, q["state"])
    assert resp.status_code == 302 and resp.location == "/f/home/"

    call = token_endpoint.calls[0]
    assert call["url"] == f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token"
    assert call["data"]["code"] == "codigo"
    assert call["data"]["client_secret"] == "secreto"
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(call["data"]["code_verifier"].encode()).digest()).rstrip(b"=").decode()
    assert challenge == q["code_challenge"]

    html = client.get("/f/home/").get_data(as_text=True)
    assert "Juan Pérez" in html
    assert (tmp_path / "data" / "homes" / "juan@contoso.com").is_dir()
    with app.app_context():
        user = users.get_by_username(get_db(), "juan@contoso.com")
        assert user["source"] == ENTRAID_KEY and user["external_id"] == "oid-juan"
        # Lo que mandó (pestaña Diagnóstico), sin los claims técnicos (firmas, fechas, nonce…)
        from storageweb.core.accounts import login_state
        seen = login_state.last_login_attributes(get_db(), ENTRAID_KEY)
        assert seen["username"] == "juan@contoso.com" and seen["values"]["oid"] == ["oid-juan"]
        assert not {"nonce", "exp", "iat", "aud", "iss"} & set(seen["values"])


@pytest.mark.parametrize("amr, detail", [(["pwd", "mfa"], f"method={ENTRAID_KEY} mfa=yes"), (["pwd"], f"method={ENTRAID_KEY} mfa=no"),
                                         (None, f"method={ENTRAID_KEY}")])
def test_login_records_mfa_from_amr(entraid_app, token_endpoint, amr, detail):
    """El claim «amr» dice si Microsoft pidió el segundo paso: queda en el detalle de ``login``; sin él, nada."""
    app = entraid_app()
    client = app.test_client()
    extra = {"amr": amr} if amr is not None else {}
    assert sso_login(client, token_endpoint, **extra).status_code == 302
    with app.app_context():
        row = get_db().execute("SELECT detail FROM audit_log WHERE action = 'login' ORDER BY id DESC").fetchone()
    assert row["detail"] == detail


def test_second_login_reuses_user_by_oid(entraid_app, token_endpoint):
    app = entraid_app()
    client = app.test_client()
    sso_login(client, token_endpoint)
    client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    assert sso_login(client, token_endpoint, preferred_username="juan.nuevo@contoso.com").status_code == 302
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_strip_domain(entraid_app, token_endpoint):
    app = entraid_app(strip_domain=True)
    client = app.test_client()
    sso_login(client, token_endpoint)
    with app.app_context():
        assert users.get_by_username(get_db(), "juan") is not None


@pytest.mark.parametrize("bad_claims", [
    {"aud": "otra-app"},
    {"iss": "https://login.microsoftonline.com/otro-tenant/v2.0"},
    {"tid": "otro-tenant"},
    {"exp": -3600},                     # segundos desde ahora, al ejecutarlo: la batería dura más de una hora
    {"nbf": 3600},
    {"nonce": "nonce-falso"},
    {"oid": None, "sub": None},
    {"preferred_username": None, "email": None},
])
def test_invalid_tokens_rejected(entraid_app, token_endpoint, bad_claims):
    client = entraid_app().test_client()
    token_endpoint.claims_extra = {k: int(time.time()) + v if k in ("exp", "nbf") else v
                                   for k, v in bad_claims.items()}
    _, q = start_login(client, token_endpoint)
    resp = finish_login(client, q["state"])
    assert resp.status_code == 302 and "/login" in resp.location
    assert client.get("/f/home/").status_code == 302


def test_state_mismatch(entraid_app, token_endpoint):
    client = entraid_app().test_client()
    start_login(client, token_endpoint)
    resp = finish_login(client, "otro-state")
    assert "/login" in resp.location
    assert token_endpoint.calls == []  # no se llega a canjear el código


def test_callback_without_flow(entraid_app, token_endpoint):
    client = entraid_app().test_client()
    resp = finish_login(client, "x")
    assert "/login" in resp.location


def test_provider_error_param(entraid_app, token_endpoint):
    client = entraid_app().test_client()
    _, q = start_login(client, token_endpoint)
    resp = client.get(f"/auth/{ENTRAID_KEY}/callback?state={q['state']}&error=access_denied")
    assert "/login" in resp.location
    assert token_endpoint.calls == []


def test_token_endpoint_error(entraid_app, token_endpoint):
    client = entraid_app().test_client()
    token_endpoint.response = {"error": "invalid_grant", "error_description": "AADSTS..."}
    assert "/login" in sso_login(client, token_endpoint).location


def test_network_error(entraid_app, monkeypatch):
    client = entraid_app(token_url="http://127.0.0.1:9/token", timeout_seconds=1).test_client()
    resp = client.get(f"/auth/{ENTRAID_KEY}/login")
    state = parse_qs(urlparse(resp.location).query)["state"][0]
    resp = finish_login(client, state)
    assert "/login" in resp.location


def test_expired_flow(entraid_app, token_endpoint, monkeypatch):
    client = entraid_app().test_client()
    _, q = start_login(client, token_endpoint)
    real = time.time
    monkeypatch.setattr(oauth2.time, "time", lambda: real() + oauth2.FLOW_MAX_AGE_SECONDS + 5)
    assert "/login" in finish_login(client, q["state"]).location
    assert token_endpoint.calls == []


def test_allowed_groups_and_roles(entraid_app, token_endpoint):
    app = entraid_app(allowed_groups=["GRP-FIN", "StorageWeb.User"])
    client = app.test_client()

    assert "/login" in sso_login(client, token_endpoint, groups=["otro"]).location

    assert sso_login(client, token_endpoint, groups=["grp-fin"]).location == "/"
    client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})

    assert sso_login(client, token_endpoint, roles=["StorageWeb.User"]).location == "/"


def test_group_based_share(make_app, token_endpoint, tmp_path):
    (tmp_path / "fin").mkdir()
    app = make_app({"auth": entraid_auth(**entraid_cfg()), "storage": {"shares": [
        {"uid": S("finanzas"), "address": "finanzas", "path": str(tmp_path / "fin"), "users": [], "groups": ["grp-fin"]}]}})
    client = app.test_client()
    sso_login(client, token_endpoint, groups=["GRP-FIN"])
    assert client.get("/f/finanzas/").status_code == 200

    # Al volver a entrar sin el grupo pierde el acceso
    client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    sso_login(client, token_endpoint, groups=[])
    assert client.get("/f/finanzas/").status_code == 404


def test_no_takeover_of_local_account(entraid_app, token_endpoint):
    app = entraid_app()
    add_user(app, "juan@contoso.com")
    client = app.test_client()
    assert "/login" in sso_login(client, token_endpoint).location
    assert client.get("/f/home/").status_code == 302


def test_disabled_entraid_user(entraid_app, token_endpoint):
    app = entraid_app()
    add_user(app, "juan@contoso.com", password=None, source=ENTRAID_KEY, external_id="oid-juan")
    with app.app_context():
        conn = get_db()
        conn.execute("UPDATE users SET enabled = 0")
        conn.commit()
    client = app.test_client()
    assert "/login" in sso_login(client, token_endpoint).location


def test_single_logout(entraid_app, token_endpoint):
    client = entraid_app(single_logout=True).test_client()
    sso_login(client, token_endpoint)
    resp = client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    assert resp.location.startswith(f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/logout")


def test_entraid_disabled_routes(client, entraid_app):
    """Sin darlo de alta no es un método de inicio de sesión (sus direcciones no existen); dado de alta pero apagado, a la
    página de inicio de sesión."""
    assert client.get(f"/auth/{ENTRAID_KEY}/login").status_code == 404
    assert client.get(f"/auth/{ENTRAID_KEY}/callback").status_code == 404
    off = entraid_app(enabled=False).test_client()
    assert "/login" in off.get(f"/auth/{ENTRAID_KEY}/login").location
    assert "/login" in off.get(f"/auth/{ENTRAID_KEY}/callback").location


# --------------------------------------------------------------------------- endpoints propios


def test_custom_endpoints_generic_oidc(make_app, token_endpoint):
    app = make_app({"auth": entraid_auth(
        enabled=True, client_id=CLIENT_ID, client_secret="s",
        authorize_url="https://idp.local/authorize", token_url="https://idp.local/token",
        issuer="https://idp.local")})
    client = app.test_client()
    url, q = start_login(client, token_endpoint)
    assert url.netloc == "idp.local"
    token_endpoint.claims_extra = {"iss": "https://idp.local", "tid": None}
    assert finish_login(client, q["state"]).location == "/"
    assert token_endpoint.calls[0]["url"] == "https://idp.local/token"


def test_multitenant_issuer_uses_tid(make_app, token_endpoint):
    app = make_app({"auth": entraid_auth(**entraid_cfg(tenant_id="organizations"))})
    client = app.test_client()
    assert sso_login(client, token_endpoint, tid="t-9", iss="https://login.microsoftonline.com/t-9/v2.0").location == "/"


# --------------------------------------------------------------------------- MSAL


class FakeMsal:
    claims: dict = {}

    def initiate_auth_code_flow(self, scopes, redirect_uri, prompt):
        assert "openid" not in scopes  # MSAL no admite scopes reservados
        return {"auth_uri": "https://login.microsoftonline.com/x/authorize?state=abc",
                "state": "abc", "redirect_uri": redirect_uri}

    def acquire_token_by_auth_code_flow(self, flow, args):
        if args.get("state") != flow["state"]:
            raise ValueError("state mismatch")
        return {"id_token_claims": dict(self.claims)}


def test_msal_provider(entraid_app, monkeypatch):
    fake = FakeMsal()
    fake.claims = base_claims("", oid="o-msal", preferred_username="m@contoso.com")
    monkeypatch.setattr(msal, "_msal_app", lambda section: fake)
    client = entraid_app(sso_library="msal", scopes=["openid", "User.Read"]).test_client()
    resp = client.get(f"/auth/{ENTRAID_KEY}/login")
    assert resp.location.startswith("https://login.microsoftonline.com/")
    assert client.get(f"/auth/{ENTRAID_KEY}/callback?code=x&state=zzz").location.endswith("/login?show_page=1")
    client.get(f"/auth/{ENTRAID_KEY}/login")
    assert client.get(f"/auth/{ENTRAID_KEY}/callback?code=x&state=abc").location == "/"


@pytest.mark.parametrize("bad", [
    {"aud": "otra-app"}, {"iss": "https://login.microsoftonline.com/otro/v2.0"}, {"exp": 1}, {"nbf": 4102444800},
    {"exp": None}])
def test_msal_checks_the_token_like_oauth2(entraid_app, monkeypatch, bad):
    """MSAL no mira para quién es el id_token, quién lo emitió ni si ha caducado (desde su 1.38): lo hace StorageWeb."""
    fake = FakeMsal()
    fake.claims = base_claims("", preferred_username="m@contoso.com", **bad)
    monkeypatch.setattr(msal, "_msal_app", lambda section: fake)
    app = entraid_app(sso_library="msal")
    client = app.test_client()
    client.get(f"/auth/{ENTRAID_KEY}/login")
    assert client.get(f"/auth/{ENTRAID_KEY}/callback?code=x&state=abc").location.endswith("/login?show_page=1")
    with app.app_context():
        assert users.get_by_username(get_db(), "m@contoso.com") is None


def test_msal_unreachable(entraid_app, monkeypatch):
    def boom(section):
        raise ConnectionError("sin internet")
    monkeypatch.setattr(msal, "_msal_app", boom)
    client = entraid_app(sso_library="msal").test_client()
    resp = client.get(f"/auth/{ENTRAID_KEY}/login")
    assert "/login" in resp.location


@pytest.mark.parametrize("installed, entraid, state, works", [
    (True, {"sso_library": "msal"}, "selected", True),
    (False, {"sso_library": "msal"}, "selected", False),                     # guardar sin tocarla no la cambia
    (False, {"sso_library": "msal", "enabled": False}, "selected", True),    # apagado, se puede elegir la otra
    (False, {"sso_library": "oauth2"}, "disabled", True)])
def test_msal_is_an_optional_extra(entraid_app, monkeypatch, installed, entraid, state, works):
    """Sin la biblioteca: encendido con ella, «No disponible aquí»; con la de serie o apagado, su ficha entera."""
    monkeypatch.setattr(msal, "available", lambda: installed)
    client, _token = signed_in(entraid_app(**entraid), "jefe", role="admin")
    page = client.get("/admin/settings/auth").get_data(as_text=True)
    assert f'<option value="msal" {state}>' in page
    assert ("storageweb[msal]" in page) is not installed
    why_not = providers.get(ENTRAID_KEY).unavailable()
    assert (why_not is None) is works and (works or why_not in page)


# --------------------------------------------------------------------------- entrar directamente con Microsoft

def test_auto_login(entraid_app, token_endpoint):
    app = entraid_app(auto_login=True)
    client = app.test_client()
    # /login (y cualquier página protegida) van directamente a Microsoft, conservando «next»
    resp = client.get("/login?next=/f/home/")
    assert resp.status_code == 302 and resp.location.startswith(f"/auth/{ENTRAID_KEY}/login") and "next=/f/home/" in resp.location
    assert client.get("/f/home/").location.startswith("/login")
    # ?show_page=1 muestra la página (usuarios locales, rescate)
    page = client.get("/login?show_page=1").get_data(as_text=True)
    assert 'name="password"' in page and "Microsoft" in page
    # Entrar, salir: tras salir no se vuelve a entrar solo
    _url, q = start_login(client, token_endpoint)
    assert finish_login(client, q["state"]).status_code == 302
    csrf = get_csrf(client, "/f/home/")
    resp = client.post("/logout", data={"_csrf": csrf})
    assert resp.location.endswith("/login?show_page=1")
    # Un error del proveedor tampoco entra en bucle
    _url, q = start_login(client, token_endpoint)
    resp = client.get(f"/auth/{ENTRAID_KEY}/callback?state={q['state']}&error=access_denied")
    assert "show_page=1" in resp.location
    # Con la opción desactivada, /login muestra la página
    assert entraid_app().test_client().get("/login").status_code == 200


def test_auto_login_setting_in_the_admin(entraid_app):
    app = entraid_app()
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    assert f'name="{ENTRAID_KEY}_auto_login"' in client.get("/admin/settings/auth").get_data(as_text=True)


def test_login_records_granted_scopes(entraid_app, token_endpoint):
    """Cada inicio de sesión guarda qué permisos concedió Microsoft: la comprobación de la conexión los usa para
    decir si falta alguno de los de inicio de sesión."""
    from storageweb.core.accounts import login_state
    from tests.sso_helpers import base_claims, make_jwt

    app = entraid_app()
    client = app.test_client()
    with app.app_context():
        assert login_state.last_login_scopes(get_db(), ENTRAID_KEY) is None
    _, q = start_login(client, token_endpoint)
    token_endpoint.response = {"id_token": make_jwt(base_claims(token_endpoint.nonce)), "access_token": "at",
                               "scope": "openid profile email https://graph.microsoft.com/User.Read"}
    assert finish_login(client, q["state"]).status_code == 302
    with app.app_context():
        last = login_state.last_login_scopes(get_db(), ENTRAID_KEY)
    assert last["scopes"] == ["User.Read", "email", "openid", "profile"] and last["at"]


def test_entraid_name_and_email_come_from_entraid(entraid_app, token_endpoint):
    """El nombre y el email de un usuario de Entra ID los pone Entra ID en cada inicio de sesión: la ficha los
    muestra de solo lectura y guardarla no los cambia."""
    app = entraid_app()
    client = app.test_client()
    sso_login(client, token_endpoint, email="juan@contoso.com")
    admin, _ = signed_in(app, "root", role="admin", csrf_url=None)
    with app.app_context():
        juan = users.get_by_external(get_db(), ENTRAID_KEY, "oid-juan")
    token = get_csrf(admin, f"/admin/users/{U(juan['id'])}")
    html = admin.get(f"/admin/users/{U(juan['id'])}").get_data(as_text=True)
    assert 'name="display_name" value="Juan Pérez" maxlength="200" readonly' in html
    assert 'name="email" value="juan@contoso.com" maxlength="200" readonly' in html
    assert "vienen de Entra ID" in html
    admin.post(f"/admin/users/{U(juan['id'])}", data={"_csrf": token, "display_name": "Otro", "email": "x@y.z",
                                                   "role": "user", "home_path": "", "enabled": "on"})
    with app.app_context():
        juan = users.get_by_id(get_db(), juan["id"])
    assert juan["display_name"] == "Juan Pérez" and juan["email"] == "juan@contoso.com"
    html = admin.get(f"/admin/users/panel?user_uid={U(juan['id'])}").get_data(as_text=True)
    assert 'value="Juan Pérez" maxlength="200" readonly' in html
    # Al volver a entrar se actualizan desde Entra ID (también el email)
    client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    sso_login(client, token_endpoint, email="juan.perez@contoso.com", name="Juan Pérez García")
    with app.app_context():
        juan = users.get_by_id(get_db(), juan["id"])
    assert juan["display_name"] == "Juan Pérez García" and juan["email"] == "juan.perez@contoso.com"


# --------------------------------------------------------------------------- alta y rol de las cuentas

@pytest.fixture
def entraid(make_app):
    def _make(**entraid_overrides):
        return make_app({"auth": entraid_auth(**entraid_cfg(**entraid_overrides))})
    return _make


def test_auto_provision_default_role(entraid, token_endpoint):
    app = entraid(default_role="user")
    client = app.test_client()
    assert sso_login(client, token_endpoint).location == "/"
    assert get_user(app, "juan@contoso.com")["role"] == "user"
    assert client.get("/admin/users/list").status_code == 403


def test_auto_provision_role_mapping_admin(entraid, token_endpoint):
    app = entraid(role_mappings={"StorageWeb.Admin": "admin"})
    client = app.test_client()
    sso_login(client, token_endpoint, roles=["StorageWeb.Admin"])
    assert get_user(app, "juan@contoso.com")["role"] == "admin"
    assert client.get("/admin/users/list").status_code == 200


def test_role_sync_on_login(entraid, token_endpoint):
    app = entraid(role_mappings={"grp-admins": "admin"}, sync_role_on_login=True)
    add_user(app, "root", role="admin")                  # queda otra: al único no se le quita (más abajo)
    client = app.test_client()
    sso_login(client, token_endpoint, groups=["GRP-ADMINS"])
    assert get_user(app, "juan@contoso.com")["role"] == "admin"

    client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    sso_login(client, token_endpoint, groups=[])
    assert get_user(app, "juan@contoso.com")["role"] == "none"         # el de las cuentas nuevas


def test_role_not_synced_keeps_manual_role(entraid, token_endpoint):
    app = entraid(role_mappings={"grp-admins": "admin"}, sync_role_on_login=False)
    client = app.test_client()
    sso_login(client, token_endpoint)
    with app.app_context():
        users.update(get_db(), get_user(app, "juan@contoso.com")["id"], role="admin")  # el admin lo promociona
    client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    sso_login(client, token_endpoint)
    assert get_user(app, "juan@contoso.com")["role"] == "admin"


def test_no_auto_provision_rejects_unknown(entraid, token_endpoint):
    app = entraid(auto_provision=False)
    client = app.test_client()
    resp = sso_login(client, token_endpoint)
    assert "/login" in resp.location
    assert "no está dada de alta" in client.get("/login").get_data(as_text=True)
    assert get_user(app, "juan@contoso.com") is None


def test_no_auto_provision_links_precreated_user(entraid, token_endpoint):
    """Una cuenta dada de alta a mano se vincula en su primer inicio de sesión. Su rol lo decide Entra ID (los App Roles
    mapeados de serie): con StorageWeb.Admin sigue siendo administradora."""
    app = entraid(auto_provision=False)
    add_user(app, "juan@contoso.com", password=None, source=ENTRAID_KEY, role="admin")
    client = app.test_client()
    assert sso_login(client, token_endpoint, roles=["StorageWeb.Admin"]).location == "/"
    u = get_user(app, "juan@contoso.com")
    assert u["external_id"] == "oid-juan" and u["role"] == "admin"
    # Un segundo usuario de Entra con otro oid no puede reclamar esa cuenta ya vinculada
    other = app.test_client()
    assert "/login" in sso_login(other, token_endpoint, oid="oid-impostor").location


def test_entraid_decides_the_role_even_of_an_account_made_by_hand(entraid, token_endpoint):
    """Con los mapeos (de serie, los tres App Roles) y «Recalcular el rol al entrar», manda Entra ID: una administradora
    dada de alta a mano que entra sin ningún App Role de StorageWeb queda con el rol por defecto; sin mapeos, su rol
    se conserva."""
    app = entraid(auto_provision=False, default_role="none")
    add_user(app, "root", role="admin")
    add_user(app, "juan@contoso.com", password=None, source=ENTRAID_KEY, role="admin")
    sso_login(app.test_client(), token_endpoint)
    assert get_user(app, "juan@contoso.com")["role"] == "none"
    kept = entraid(auto_provision=False, role_mappings={})
    add_user(kept, "ana@contoso.com", password=None, source=ENTRAID_KEY, role="admin")
    sso_login(kept.test_client(), token_endpoint, oid="oid-ana", preferred_username="ana@contoso.com")
    assert get_user(kept, "ana@contoso.com")["role"] == "admin"


def test_provisioning_is_audited(entraid, token_endpoint):

    app = entraid()
    client = app.test_client()
    sso_login(client, token_endpoint)
    actions = audit_actions(app, 10)
    assert "user_provisioned" in actions and "login" in actions


def test_provisioning_settings_from_web(make_app, token_endpoint):
    """El admin cambia el alta automática y el rol por defecto desde la web."""
    from tests.helpers import settings_form

    app = make_app({"auth": entraid_auth(**entraid_cfg())})
    admin_client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    data = settings_form(admin_client, "auth")
    data[f"{ENTRAID_KEY}_default_role"] = ["admin"]
    data[f"{ENTRAID_KEY}_client_secret"] = [""]
    assert admin_client.post("/admin/settings/auth", data=data).status_code == 302

    client = app.test_client()
    sso_login(client, token_endpoint)
    assert get_user(app, "juan@contoso.com")["role"] == "admin"

    data = settings_form(admin_client, "auth")
    data.pop(f"{ENTRAID_KEY}_auto_provision", None)
    assert admin_client.post("/admin/settings/auth", data=data).status_code == 302
    token_endpoint.claims_extra = {"oid": "oid-otro", "preferred_username": "otro@contoso.com"}
    other = app.test_client()
    _, q = start_login(other, token_endpoint)
    assert "/login" in finish_login(other, q["state"]).location
    assert get_user(app, "otro@contoso.com") is None


def test_the_only_administrator_keeps_the_role(entraid, token_endpoint, caplog):
    """Si Entra ID ya no le da el rol al único administrador activo, se queda con él (nadie podría arreglar los ajustes
    desde la web) y se avisa; en cuanto hay otro, lo pierde al entrar. Uno desactivado no cuenta."""
    app = entraid(role_mappings={"grp-admins": "admin"})
    add_user(app, "apagada", role="admin", enabled=False)
    sso_login(app.test_client(), token_endpoint, groups=["GRP-ADMINS"])
    sso_login(app.test_client(), token_endpoint, groups=[])
    assert get_user(app, "juan@contoso.com")["role"] == "admin"
    kept = last_audit(app, "role_kept")
    assert kept["username"] == "juan@contoso.com" and f'to="none" method={ENTRAID_KEY}' in kept["detail"]
    assert "role_changed" not in audit_actions(app) and "keeps the administrator role" in caplog.text
    add_user(app, "root", role="admin")
    sso_login(app.test_client(), token_endpoint, groups=[])
    assert get_user(app, "juan@contoso.com")["role"] == "none" and "role_changed" in audit_actions(app)
