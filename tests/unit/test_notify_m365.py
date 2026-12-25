"""Notificaciones por correo con Microsoft 365 (Graph, con una aplicación o con la cuenta conectada): enviar, los
errores, los ajustes y reparar la aplicación de correo."""
from __future__ import annotations

import base64
import json

import pytest

from storageweb.core.notifications import channels, delivery, m365
from storageweb.db.repositories import settings as settings_repo
from storageweb.settings import ConfigError, load_config, secretbox
from storageweb.settings.secretbox import MAIL_ACCOUNT_KEY
from tests.helpers import no_links, notify_cfg

KEY = secretbox.parse_key(secretbox.generate_key())


def _jwt(claims: dict) -> str:
    part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
    return f"{part({'alg': 'none'})}.{part(claims)}.x"


@pytest.fixture(autouse=True)
def _clean():
    m365.clear_cache()
    yield
    m365.clear_cache()


# --------------------------------------------------------------------------- Microsoft 365

class FakeMicrosoft:
    """Lo que contestarían Entra ID y Graph a las peticiones de Entra ID (``register.http._request``)."""

    def __init__(self):
        self.calls = []
        self.refresh = "rt-2"

    def __call__(self, method, url, *, form=None, body=None, token=None, timeout=None):
        self.calls.append({"url": url, "form": form, "body": body, "token": token})
        if url.endswith("/oauth2/v2.0/token"):
            return 200, {"access_token": "user-token", "expires_in": 3600, "refresh_token": self.refresh}
        if url.endswith("/sendMail"):
            return 202, {}
        return 404, {"error": {"code": "NotFound", "message": url}}


@pytest.fixture
def microsoft(monkeypatch):
    """Entra ID y Graph simulados: las peticiones (``register.http._request``, las de ``providers/entraid/mail``) y el token
    de aplicación (el de ``directory.app_token``, el mismo del directorio)."""
    from storageweb.providers.entraid import directory, register
    fake = FakeMicrosoft()
    fake.app_tokens = []
    monkeypatch.setattr(register.http, "_request", fake)
    monkeypatch.setattr(directory, "app_token", lambda cfg: fake.app_tokens.append(cfg) or "app-token")
    return fake


GRAPH_APP = {"enabled": True, "method": "graph", "graph_auth": "app", "graph_tenant_id": "contoso.onmicrosoft.com",
             "graph_client_id": "11111111-2222-3333-4444-555555555555", "graph_client_secret": "s3cr3t",
             "sender": "avisos@contoso.com", "to": ["it@contoso.com", "jefe@contoso.com"], "to_admins": False}


def test_graph_as_an_application(db_conn, microsoft):
    cfg = notify_cfg(email=GRAPH_APP)
    assert channels.enabled(cfg, "email")
    assert delivery.test(db_conn, cfg, "email", no_links, "root") == "it@contoso.com, jefe@contoso.com"
    [send] = microsoft.calls
    assert microsoft.app_tokens[0]["tenant_id"] == "contoso.onmicrosoft.com"
    assert microsoft.app_tokens[0]["client_secret"] == "s3cr3t"
    assert send["url"] == "https://graph.microsoft.com/v1.0/users/avisos%40contoso.com/sendMail"
    assert send["token"] == "app-token"
    message = send["body"]["message"]
    assert [r["emailAddress"]["address"] for r in message["bccRecipients"]] == ["it@contoso.com", "jefe@contoso.com"]
    assert message["body"]["contentType"] == "HTML" and message["subject"] == "[StorageWeb] Notificación de prueba"
    delivery.test(db_conn, cfg, "email", no_links, "root")
    assert [c["url"].rsplit("/", 1)[-1] for c in microsoft.calls] == ["sendMail", "sendMail"]


def test_graph_errors_are_reasons(db_conn, monkeypatch):
    from storageweb.providers.entraid.register import RegisterError

    def no_token(cfg):
        raise RegisterError("AADSTS7000215: Invalid client secret provided.")
    from storageweb.providers.entraid import directory
    monkeypatch.setattr(directory, "app_token", no_token)
    with pytest.raises(channels.NotifyError, match="^Entra ID: AADSTS7000215: Invalid client secret provided.$"):
        delivery.test(db_conn, notify_cfg(email=GRAPH_APP), "email", no_links, "root")


def test_graph_with_the_signed_in_account(db_conn, microsoft):
    cfg = notify_cfg(email={"enabled": True, "method": "graph", "graph_auth": "user", "to": ["it@contoso.com"],
                      "to_admins": False})
    with pytest.raises(channels.NotifyError, match="no account signed in"):
        delivery.test(db_conn, cfg, "email", no_links, "root", encryption_key=KEY)
    client, authority = m365.device_client(cfg["notifications"]["email"])
    assert authority.endswith("/organizations/oauth2/v2.0")
    found = m365.connect(db_conn, KEY, {"access_token": "a", "refresh_token": "rt-1",
                                        "id_token": _jwt({"preferred_username": "avisos@contoso.com", "tid": "t1"})},
                         client, authority, "root")
    assert found["account"] == "avisos@contoso.com" and "refresh_token" not in found
    stored = settings_repo.get(db_conn, MAIL_ACCOUNT_KEY)
    assert secretbox.is_encrypted(stored["refresh_token"]) and "rt-1" not in json.dumps(stored)
    delivery.test(db_conn, cfg, "email", no_links, "root", encryption_key=KEY)
    refresh, send = microsoft.calls[-2:]
    assert refresh["form"]["refresh_token"] == "rt-1" and refresh["form"]["grant_type"] == "refresh_token"
    assert send["url"] == "https://graph.microsoft.com/v1.0/me/sendMail" and send["token"] == "user-token"
    # Microsoft dio otro refresh token: se guarda (cifrado)
    stored = settings_repo.get(db_conn, MAIL_ACCOUNT_KEY)
    assert secretbox.decrypt(KEY, stored["refresh_token"]) == "rt-2"
    # Rotar la clave de cifrado también lo vuelve a cifrar
    new = secretbox.parse_key(secretbox.generate_key())
    assert secretbox.rekey(db_conn, KEY, new) >= 1
    assert secretbox.decrypt(new, settings_repo.get(db_conn, MAIL_ACCOUNT_KEY)["refresh_token"]) == "rt-2"
    m365.disconnect(db_conn, "root")
    assert m365.account(db_conn) is None


# --------------------------------------------------------------------------- ajustes

@pytest.mark.parametrize("section, field", [
    ({"email": {"enabled": True, "method": "graph", "graph_auth": "app", "graph_tenant_id": "contoso.onmicrosoft.com",
                "graph_client_id": "11111111-2222-3333-4444-555555555555", "sender": "a@b.es"}},
     "notifications.email.graph_client_secret"),
    ({"email": {"method": "exchange"}}, "notifications.email.method"),
    ({"email": {"graph_client_id": "no-es-un-guid"}}, "notifications.email.graph_client_id"),
])
def test_invalid_settings(write_config, section, field):
    with pytest.raises(ConfigError) as exc:
        load_config(write_config({"notifications": section}))
    assert exc.value.field == field


def test_the_signed_in_account_needs_nothing_else(write_config):
    cfg = load_config(write_config({"notifications": {"email": {"enabled": True, "method": "graph",
                                                                "graph_auth": "user"}}}))
    assert cfg["notifications"]["email"]["graph_auth"] == "user"


# --------------------------------------------------------------------------- reparar la aplicación de correo

def test_repair_the_mail_app_fixes_only_what_is_missing(monkeypatch):
    from storageweb.providers.entraid import register
    calls = []

    def fake(method, url, *, token=None, form=None, body=None, timeout=None):
        calls.append((method, url.split("/v1.0", 1)[-1], body))
        if method == "GET" and "/applications?" in url:
            return 200, {"value": [{"id": "obj", "appId": "cid", "displayName": "Avisos", "isFallbackPublicClient": False,
                                    "requiredResourceAccess": [{"resourceAppId": register.GRAPH_APP_ID, "resourceAccess": [
                                        {"id": register.MAIL_SEND_ROLE, "type": "Role"}]}]}]}
        if method == "GET" and "/servicePrincipals?" in url:
            return 200, {"value": [{"id": "graphsp" if register.GRAPH_APP_ID in url else "sp"}]}
        if method == "GET" and "/oauth2PermissionGrants?" in url:
            return 200, {"value": [{"id": "g1", "consentType": "AllPrincipals", "scope": "Mail.Send"}]}
        if "/appRoleAssignments" in url:
            return 400, {"error": {"message": "Permission being assigned already exists on the object"}}
        return 204, {}
    monkeypatch.setattr(register.http, "_request", fake)
    result = register.repair_mail_app("token", "cid")
    patches = [(url, body) for method, url, body in calls if method == "PATCH"]
    resources = next(b for u, b in patches if "requiredResourceAccess" in (b or {}))["requiredResourceAccess"][0]
    assert {(a["id"], a["type"]) for a in resources["resourceAccess"]} == {
        (register.MAIL_SEND_ROLE, "Role"), (register.MAIL_SEND_SCOPE, "Scope"), (register.OFFLINE_ACCESS_SCOPE, "Scope")}
    assert any(b == {"isFallbackPublicClient": True} for u, b in patches)
    assert any("/oauth2PermissionGrants/g1" in u and b["scope"] == "Mail.Send offline_access" for u, b in patches)
    assert len(result["fixed"]) == 3 and result["warnings"] == [] and "client_secret" not in result


def test_a_mail_app_only_for_an_account_has_no_application_permission_nor_secret(monkeypatch):
    from storageweb.providers.entraid import register
    from tests.sso_helpers import make_jwt
    calls = []

    def fake(method, url, *, token=None, form=None, body=None, timeout=None):
        calls.append((method, url.split("/v1.0", 1)[-1], body))
        if method == "POST" and url.endswith("/applications"):
            return 201, {"id": "obj", "appId": "cid"}
        if method == "POST" and url.endswith("/servicePrincipals"):
            return 201, {"id": "sp"}
        if method == "GET" and "/servicePrincipals?" in url:
            return 200, {"value": [{"id": "graphsp"}]}
        if method == "GET" and "/oauth2PermissionGrants?" in url:
            return 200, {"value": []}
        return 201, {}
    monkeypatch.setattr(register.http, "_request", fake)
    result = register.register_mail_app(make_jwt(tid="t1"), name="Avisos", delegated_only=True)
    created = calls[0][2]["requiredResourceAccess"][0]["resourceAccess"]
    assert {(a["id"], a["type"]) for a in created} == set(register.MAIL_DELEGATED)
    paths = [p for _m, p, _b in calls]
    assert not any("addPassword" in p or "appRoleAssignments" in p for p in paths)
    assert "client_secret" not in result and result["client_id"] == "cid"
    grant = next(b for m, p, b in calls if m == "POST" and p == "/oauth2PermissionGrants")
    assert grant["scope"] == "Mail.Send offline_access"


def test_the_expiry_of_a_secret_comes_from_its_hint():
    """«Reparar» lee la caducidad del secreto guardado: Graph guarda sus tres primeros caracteres (``hint``)."""
    from storageweb.providers.entraid.register import secret_expiry
    app = {"passwordCredentials": [{"hint": "Abc", "endDateTime": "2027-01-01T00:00:00Z"},
                                   {"hint": "Xyz", "endDateTime": "2028-05-24T00:00:00Z"}]}
    assert secret_expiry(app, "Xyz~larguísimo") == "2028-05-24T00:00:00Z"
    assert secret_expiry(app, "otro") == "" and secret_expiry(app, "") == ""


def test_a_fresh_mail_app_without_the_permission_yet_is_pending(monkeypatch):
    from storageweb.core.notifications import m365
    from storageweb.providers.entraid import check as entraid_check
    from storageweb.providers.entraid import common as entraid_common
    monkeypatch.setattr(entraid_check, "_http_get", lambda url, timeout: (200, {}, "{}"))
    monkeypatch.setattr(entraid_common, "app_token_request", lambda cfg, timeout: {"access_token": _jwt({"roles": []})})
    mail = notify_cfg(email=GRAPH_APP)
    fresh = {r["key"]: r for r in m365.check(None, None, mail, secret_is_new=True)}
    assert fresh["mail_send"]["ok"] is None and fresh["mail_send"]["pending"]
    old = {r["key"]: r for r in m365.check(None, None, mail)}
    assert old["mail_send"]["ok"] is False and old["mail_send"]["fixable"]
    assert old["metadata"]["message"] == "El tenant existe y responde."
