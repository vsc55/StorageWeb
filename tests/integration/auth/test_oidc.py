"""OAuth2 / OpenID Connect genérico (providers/oidc): varios proveedores a la vez, cada uno un método de inicio de sesión con su
clave (oidc-<id>). Sus ajustes (validación, secreto cifrado, el registro que sigue a los ajustes), el flujo completo
contra un proveedor de mentira que firma de verdad (descubrimiento, claves, token, userinfo), lo que se rechaza (firma,
emisor, nonce, grupos) y la página de administración (dar de alta, la pestaña de cada uno, quitar, probar)."""
from __future__ import annotations

import re
import time
from urllib.parse import parse_qs, urlparse

import pytest

from storageweb import providers
from storageweb.providers.oidc import client as oidc_client
from storageweb.providers.oidc import method as oidc
from storageweb.settings import secretbox
from storageweb.settings.errors import ConfigError
from storageweb.web.context import get_db
from tests.helpers import P, add_user, fake_http, stored_settings, update_settings
from tests.sso_helpers import KID, OTHER_KEY, jwks, signed

ISSUER = "https://sso.example.com/realms/empresa"
DOC = {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
       "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
       "userinfo_endpoint": f"{ISSUER}/protocol/openid-connect/userinfo",
       "end_session_endpoint": f"{ISSUER}/protocol/openid-connect/logout", "jwks_uri": f"{ISSUER}/certs",
       "id_token_signing_alg_values_supported": ["RS256"], "claims_supported": ["sub", "groups", "email"],
       "scopes_supported": ["openid", "profile", "email"]}
URL = "/admin/settings/auth"
KEY = f"oidc-{P('keycloak')}"     # la clave del proveedor de las pruebas: oidc-<uid>


def provider(**values) -> dict:
    return {"uid": P("keycloak"), "label": "Keycloak", "preset": "keycloak", "enabled": True, "issuer": ISSUER,
            "client_id": "storageweb", "client_secret": "secreto", **values}


def id_token(expected_nonce: str, *, key=None, alg="RS256", kid=KID, **claims) -> str:
    now = int(time.time())
    return signed({"iss": ISSUER, "aud": "storageweb", "sub": "sub-ana", "nonce": expected_nonce, "iat": now,
                   "exp": now + 300, "preferred_username": "Ana", "email": "ana@example.com", "name": "Ana García",
                   "groups": ["/admins"], **claims}, kid=kid, alg=alg, key=key)


class FakeIdP:
    """Un Keycloak de mentira: descubrimiento, claves (las de tests/sso_helpers), token y userinfo."""

    def __init__(self, monkeypatch):
        self.nonce = ""
        self.claims: dict = {}
        self.token_kwargs: dict = {}
        self.userinfo: dict = {"sub": "sub-ana"}
        self.with_id_token = True
        oidc_client.clear_cache()
        self.asked = fake_http(monkeypatch, self.answer)

    def answer(self, method, url, body):
        if url == f"{ISSUER}/.well-known/openid-configuration":
            return 200, DOC
        if url == DOC["jwks_uri"]:
            return 200, jwks()
        if url == DOC["token_endpoint"]:
            found = {"access_token": "acceso", "token_type": "Bearer"}
            if self.with_id_token:
                found["id_token"] = id_token(self.nonce, **self.token_kwargs, **self.claims)
            return 200, found
        if url == DOC["userinfo_endpoint"]:
            return 200, self.userinfo
        return 404, {"error": "not_found"}


@pytest.fixture
def idp(monkeypatch):
    return FakeIdP(monkeypatch)


@pytest.fixture
def oidc_app(make_app):
    def _make(**values):
        return make_app({"auth": {"oidc": {"providers": [provider(**values)]}},
                         "network": {"public_url": "https://files.example.com"}})
    return _make


def signed_in(client) -> bool:
    """Si ese navegador tiene sesión (su inicio responde en vez de mandar a la entrada)."""
    return client.get("/home").status_code == 200


def sign_in(client, idp, *, state=None):
    start = client.get(f"/auth/{KEY}/login")
    assert start.status_code == 302, start.get_data(as_text=True)
    q = {k: v[0] for k, v in parse_qs(urlparse(start.location).query).items()}
    idp.nonce = q["nonce"]
    return client.get(f"/auth/{KEY}/callback?code=codigo&state={state or q['state']}"), q


# --------------------------------------------------------------------------- ajustes y registro

def test_validate_fills_and_checks():
    section = {"providers": [{"uid": P("google").upper(), "issuer": "https://accounts.google.com"}]}
    oidc._validate(section, {})
    item = section["providers"][0]
    assert item["uid"] == P("google") and item["label"] == P("google") and item["username_claim"] == "preferred_username"
    assert item["preset"] == "generic" and item["enabled"] is False and item["timeout_seconds"] == 15
    for bad in ([{"uid": "google", "issuer": "https://x"}], [{"uid": P("x"), "issuer": "http://x.com"}],
                [{"uid": P("x"), "issuer": "https://x"}, {"uid": P("x"), "issuer": "https://y"}],
                [{"uid": P("x"), "issuer": "https://x", "enabled": True}]):
        with pytest.raises(ConfigError):
            oidc._validate({"providers": bad}, {})


def test_sync_makes_one_method_per_provider():
    cfg = {"auth": {"oidc": {"providers": [provider(), provider(uid=P("google"), label="Google", preset="google",
                                                                issuer="https://accounts.google.com")]}}}
    try:
        providers.sync(cfg)
        found = providers.get(KEY)
        assert found is not None and found.sso and found.label == "Keycloak" and found.family == "oidc"
        assert found.section(cfg)["client_id"] == "storageweb"
        assert "https://sso.example.com" in providers.origins()
        assert {f"oidc-{P('google')}", KEY} <= {m.key for m in providers.methods()}
        providers.sync({"auth": {"oidc": {"providers": [provider()]}}})
        assert providers.get(f"oidc-{P('google')}") is None and providers.get(KEY) is found  # sin cambios: el mismo
    finally:
        providers.sync({"auth": {"oidc": {"providers": []}}})
    assert providers.get(KEY) is None


def test_secret_of_each_provider_is_encrypted_and_masked():
    key = bytes(range(32))
    doc = {"auth": {"oidc": {"providers": [provider(), provider(uid=P("otro"), client_secret="")]}}}
    sealed = secretbox.encrypt_doc(key, doc)
    secret = sealed["auth"]["oidc"]["providers"][0]["client_secret"]
    assert secretbox.is_encrypted(secret) and sealed["auth"]["oidc"]["providers"][1]["client_secret"] == ""
    assert secretbox.decrypt_doc(key, sealed) == doc
    from storageweb.settings.loader import mask_secrets
    assert mask_secrets(doc)["auth"]["oidc"]["providers"][0]["client_secret"] == "********"


def test_a_provider_on_is_enough_to_sign_in(make_app):
    """Con todo lo demás apagado, un proveedor encendido cuenta como «alguna forma de entrar»."""
    app = make_app({"auth": {"local": {"enabled": False}, "oidc": {"providers": [provider()]}}})
    with app.test_request_context():
        from storageweb.web.context import settings
        assert settings()["auth"]["oidc"]["providers"][0]["enabled"] is True


# --------------------------------------------------------------------------- el flujo

def test_login_button_and_authorize_request(oidc_app, idp):
    client = oidc_app().test_client()
    html = client.get("/login").get_data(as_text=True)
    assert "Iniciar sesión con Keycloak" in html and f"/auth/{KEY}/login" in html
    start = client.get(f"/auth/{KEY}/login")
    url = urlparse(start.location)
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert f"{url.scheme}://{url.netloc}{url.path}" == DOC["authorization_endpoint"]
    assert q["client_id"] == "storageweb" and q["response_type"] == "code" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == f"https://files.example.com/auth/{KEY}/callback"
    assert set(q["scope"].split()) == {"openid", "profile", "email"}
    # La CSP deja ir al proveedor (form-action: el cierre de sesión redirige allí)
    assert "https://sso.example.com" in start.headers["Content-Security-Policy"]


def test_full_login_provisions_with_groups_and_role(oidc_app, idp):
    app = oidc_app(role_mappings={"/admins": "admin"})
    client = app.test_client()
    resp, _q = sign_in(client, idp)
    assert resp.status_code == 302 and signed_in(client)
    token_call = next(a for a in idp.asked if a[1] == DOC["token_endpoint"])
    sent = parse_qs(token_call[2].decode())
    assert sent["client_secret"] == ["secreto"] and sent["code"] == ["codigo"] and sent["code_verifier"]
    with app.app_context():
        from storageweb.core import people
        user = people.get_by_username(get_db(), "ana")
        assert user["source"] == KEY and user["external_id"] == "sub-ana"
        assert user["role"] == "admin" and user["display_name"] == "Ana García" and user["email"] == "ana@example.com"
        assert "/admins" in user["external_groups"]
        row = get_db().execute("SELECT detail FROM audit_log WHERE action = 'login' ORDER BY id DESC").fetchone()
    assert row["detail"] == f"method={KEY}"


def test_mfa_from_amr(oidc_app, idp):
    app = oidc_app()
    idp.claims = {"amr": ["pwd", "otp"]}
    sign_in(app.test_client(), idp)
    with app.app_context():
        row = get_db().execute("SELECT detail FROM audit_log WHERE action = 'login' ORDER BY id DESC").fetchone()
    assert row["detail"] == f"method={KEY} mfa=yes"


@pytest.mark.parametrize("change, code", [
    ({"token_kwargs": {"key": OTHER_KEY}}, "invalid_signature"),
    ({"token_kwargs": {"alg": "none"}}, "invalid_signature"),
    ({"claims": {"iss": "https://otro.example.com"}}, "invalid_issuer"),
    ({"claims": {"aud": "otra-app"}}, "invalid_audience"),
    ({"claims": {"nonce": "otro"}}, "invalid_nonce"),
    ({"claims": {"exp": int(time.time()) - 3600}}, "token_expired"),
])
def test_bad_tokens_are_refused(oidc_app, idp, change, code):
    app = oidc_app()
    for name, value in change.items():
        setattr(idp, name, value)
    client = app.test_client()
    resp, _q = sign_in(client, idp)
    assert resp.status_code == 302 and not signed_in(client)
    with app.app_context():
        row = get_db().execute("SELECT detail FROM audit_log WHERE action = 'login_failed' ORDER BY id DESC").fetchone()
    assert row["detail"] == f"method={KEY} reason={code}"


def test_wrong_state_is_refused(oidc_app, idp):
    client = oidc_app().test_client()
    resp, _q = sign_in(client, idp, state="otro")
    assert resp.status_code == 302 and not signed_in(client)


def test_allowed_groups(oidc_app, idp):
    app = oidc_app(allowed_groups=["/storage"])
    client = app.test_client()
    sign_in(client, idp)
    assert not signed_in(client)
    with app.app_context():
        row = get_db().execute("SELECT detail FROM audit_log WHERE action = 'login_denied'").fetchone()
    assert row["detail"] == f"method={KEY} reason=not_allowed"
    idp.claims = {"groups": ["/storage"]}
    sign_in(client, idp)
    assert signed_in(client)


def test_groups_from_userinfo_when_not_in_the_token(oidc_app, idp):
    """El id_token sin el claim de grupos: se piden a userinfo (de la misma persona)."""
    app = oidc_app(allowed_groups=["devs"])
    idp.claims = {"groups": None}
    idp.userinfo = {"sub": "sub-ana", "groups": ["devs"]}
    client = app.test_client()
    sign_in(client, idp)
    assert signed_in(client)
    idp.userinfo = {"sub": "otra-persona", "groups": ["devs"]}
    client = app.test_client()
    sign_in(client, idp)
    assert not signed_in(client)


def test_oauth2_without_id_token_uses_userinfo(oidc_app, idp):
    """OAuth2 sin OpenID Connect: sin id_token, la persona sale de userinfo."""
    app = oidc_app(username_claim="login", groups_claim="")
    idp.with_id_token = False
    idp.userinfo = {"id": 4242, "login": "Pepe", "email": "pepe@example.com"}
    client = app.test_client()
    sign_in(client, idp)
    assert signed_in(client)
    with app.app_context():
        from storageweb.core import people
        assert people.get_by_username(get_db(), "pepe")["external_id"] == "4242"


def test_logout_at_the_provider(oidc_app, idp):
    app = oidc_app(single_logout=True)
    client = app.test_client()
    sign_in(client, idp)
    from tests.helpers import get_csrf
    resp = client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    assert resp.location.startswith(DOC["end_session_endpoint"] + "?client_id=storageweb")


def test_unreachable_provider(oidc_app, monkeypatch):
    from storageweb import httpclient
    oidc_client.clear_cache()
    fake_http(monkeypatch, lambda m, u, b: httpclient.HTTPFailure("sin red"))
    client = oidc_app().test_client()
    resp = client.get(f"/auth/{KEY}/login")
    assert resp.status_code == 302 and "/login" in resp.location


# --------------------------------------------------------------------------- la página

def test_admin_page_has_a_tab_per_provider_and_the_add_tab(admin, app, idp):
    client, token = admin
    update_settings(app, auth={"oidc": {"providers": [provider(client_secret="s3cr3t-xyz")]}})
    html = client.get(URL).get_data(as_text=True)
    assert f'id="p-{KEY}"' in html and f'name="{KEY}_issuer"' in html
    assert f'name="{KEY}_auto_provision" data-switch' in html
    assert 'id="p-oidc-new"' in html and 'id="oidc-add-form"' in html and f'data-key="{KEY}"' in html
    assert f"https://files.example.com/auth/{KEY}/callback" in html or f"/auth/{KEY}/callback" in html
    assert "s3cr3t-xyz" not in html


def test_add_a_provider_from_a_template(admin, app):
    client, token = admin
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "google", "label": "Google",
                                                  "client_id": "abc.apps.googleusercontent.com", "client_secret": "s3"})
    stored = stored_settings(app)["auth"]["oidc"]["providers"]
    first = stored[0]["uid"]                                    # su uid, al azar: no sale del nombre
    assert resp.status_code == 302 and resp.location.endswith(f"#p-oidc-{first}") and first != P("google")
    assert stored[0]["label"] == "Google" and stored[0]["issuer"] == "https://accounts.google.com"
    assert stored[0]["username_claim"] == "email" and stored[0]["groups_claim"] == "" and not stored[0]["enabled"]
    assert secretbox.is_encrypted(stored[0]["client_secret"])
    # Otro con el mismo nombre: otra clave
    client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "google", "label": "Google"})
    both = stored_settings(app)["auth"]["oidc"]["providers"]
    assert [p["label"] for p in both] == ["Google", "Google"] and both[0]["uid"] == first and both[1]["uid"] != first
    with app.app_context():
        row = get_db().execute("SELECT target, detail FROM audit_log WHERE action = 'provider_created'").fetchone()
    assert (row["target"], row["detail"]) == (f"oidc-{first}", "preset=google")


def test_the_address_shown_before_adding_is_the_one_it_gets(admin, app):
    """«Añadir SSO» enseña la dirección de vuelta que hay que registrar en el proveedor antes de añadirlo: la de su uid
    (el mismo aunque añadirlo falle), no una sacada de su nombre."""
    client, token = admin
    shown = re.search(r'value="([^"]+)" id="oidc-new-redirect-uri"', client.get(URL).get_data(as_text=True)).group(1)
    assert shown == re.search(r'value="([^"]+)" id="oidc-new-redirect-uri"',
                              client.get(URL).get_data(as_text=True)).group(1)       # otra visita: la misma
    client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "google", "label": "Google"})
    key = f"oidc-{stored_settings(app)['auth']['oidc']['providers'][0]['uid']}"
    assert shown.endswith(f"/auth/{key}/callback")
    after = re.search(r'value="([^"]+)" id="oidc-new-redirect-uri"', client.get(URL).get_data(as_text=True)).group(1)
    assert after != shown                                   # ya usado: el siguiente, otro


def test_save_the_tab_keeps_the_secret(admin, app):
    from tests.helpers import settings_form
    client, token = admin
    client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "keycloak", "label": "Keycloak", "issuer": ISSUER,
                                         "client_id": "storageweb", "client_secret": "s3"})
    key = f"oidc-{stored_settings(app)['auth']['oidc']['providers'][0]['uid']}"     # el uid que le dio la web
    data = settings_form(client, "auth")
    data.update({f"{key}_enabled": "on", f"{key}_label": "Keycloak de la empresa",
                 f"{key}_mapping_group": ["/admins"], f"{key}_mapping_role": ["admin"],
                 f"{key}_scopes": "groups offline_access"})
    data.pop(f"{key}_client_secret", None)
    assert client.post(URL, data=data).status_code == 302
    with app.test_request_context():
        from storageweb.web.context import settings
        item = settings()["auth"]["oidc"]["providers"][0]
    assert item["enabled"] and item["label"] == "Keycloak de la empresa" and item["client_secret"] == "s3"
    assert item["role_mappings"] == {"/admins": "admin"} and item["scopes"] == ["groups", "offline_access"]


def test_remove_only_without_accounts(admin, app, idp):
    client, token = admin
    update_settings(app, auth={"oidc": {"providers": [provider()]}})
    add_user(app, "ana", None, source=KEY)
    resp = client.post(URL + f"/oidc/{P('keycloak')}/delete", data={"_csrf": token})
    assert resp.status_code == 302 and stored_settings(app)["auth"]["oidc"]["providers"]
    with app.app_context():
        get_db().execute("DELETE FROM users WHERE username = 'ana'")
        get_db().commit()
    client.post(URL + f"/oidc/{P('keycloak')}/delete", data={"_csrf": token})
    assert not stored_settings(app).get("auth", {}).get("oidc")      # la lista vacía es la de serie: no se guarda


def test_check_discovery(admin, idp):
    client, token = admin
    found = client.post(URL + "/oidc/test-draft", json={"issuer": ISSUER, "groups_claim": "roles"},
                        headers={"X-CSRF-Token": token}).get_json()
    assert found["ok"] and DOC["token_endpoint"] in found["html"] and "roles" in found["html"]
    bad = client.post(URL + "/oidc/test-draft", json={"issuer": "https://nada.example.com"},
                      headers={"X-CSRF-Token": token}).get_json()
    assert not bad["ok"]
    assert client.post(URL + "/oidc/test-draft", json={"issuer": "ftp://x"}, headers={"X-CSRF-Token": token}).get_json()["ok"] is False


def test_frontchannel_logout(oidc_app, idp):
    app = oidc_app()
    client = app.test_client()
    idp.claims = {"sid": "sesion-1"}
    sign_in(client, idp)
    assert signed_in(client)
    resp = app.test_client().get(f"/auth/{KEY}/frontchannel-logout?iss={ISSUER}&sid=sesion-1")
    assert resp.status_code == 200 and not signed_in(client)


@pytest.fixture(autouse=True)
def _forget_providers():
    yield
    providers.sync({"auth": {"oidc": {"providers": []}}})
    oidc_client.clear_cache()


# --------------------------------------------------------------------------- GitHub: solo OAuth2

def test_github_signs_in_with_oauth2_and_its_api(admin, app, monkeypatch):
    """GitHub no es OpenID Connect: la plantilla pone sus direcciones fijas, no pide los permisos de OIDC ni busca su
    descubrimiento, y la persona sale de su API (``/user``: su ``login`` y su ``id``)."""
    client, token = admin
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "github", "label": "GitHub",
                                                  "client_id": "gh-cliente", "client_secret": "gh-secreto"})
    stored = stored_settings(app)["auth"]["oidc"]["providers"][0]
    key = f"oidc-{stored['uid']}"                               # el uid que le dio la web
    assert resp.location.endswith(f"#p-{key}")
    assert stored["openid"] is False and stored["userinfo_url"] == "https://api.github.com/user"
    assert stored["username_claim"] == "login" and stored["scopes"] == ["read:user", "user:email"]
    html = client.get(URL).get_data(as_text=True)
    assert 'href="#i-github"' in html and f'name="{key}_issuer"' in html and "https://api.github.com/user" in html
    providers_now = stored_settings(app)["auth"]["oidc"]["providers"]
    providers_now[0]["enabled"] = True
    update_settings(app, auth={"oidc": {"providers": providers_now}})

    asked = []

    def answer(method, url, body):
        asked.append(url)
        if url == "https://github.com/login/oauth/access_token":
            return 200, {"access_token": "gho_x", "token_type": "bearer", "scope": "read:user,user:email"}
        if url == "https://api.github.com/user":
            return 200, {"id": 4242, "login": "OctoCat", "name": "Octo Cat", "email": None}
        return 404, {}
    oidc_client.clear_cache()
    fake_http(monkeypatch, answer)
    browser = app.test_client()
    start = browser.get(f"/auth/{key}/login")
    q = {k: v[0] for k, v in parse_qs(urlparse(start.location).query).items()}
    assert start.location.startswith("https://github.com/login/oauth/authorize?")
    assert q["scope"] == "read:user user:email"                   # sin openid profile email
    browser.get(f"/auth/{key}/callback?code=c&state={q['state']}")
    assert signed_in(browser)
    assert not any(".well-known" in u for u in asked)
    with app.app_context():
        from storageweb.core import people
        user = people.get_by_username(get_db(), "octocat")
    assert user["source"] == key and user["external_id"] == "4242" and user["display_name"] == "Octo Cat"


def test_oauth2_only_needs_its_addresses():
    with pytest.raises(ConfigError):
        oidc._validate({"providers": [{"uid": P("x"), "issuer": "https://x.example.com", "openid": False}]}, {})
