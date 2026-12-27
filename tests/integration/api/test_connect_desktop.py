"""Entrar desde VS Code con la cuenta de Windows (/connect/desktop): la extensión canjea un token de Microsoft para la
API de StorageWeb por un token de API, con las mismas reglas que el inicio de sesión de Entra ID."""
from __future__ import annotations

import pytest

from storageweb.core import apps
from storageweb.db.repositories import api_tokens, users
from storageweb.web.context import get_db, settings
from tests.sso_helpers import OTHER_KEY, desktop_token, fake_microsoft
from tests.helpers import add_user, basic_auth, last_audit, update_settings
from tests.sso_helpers import CLIENT_ID, ENTRAID_KEY, TENANT

URL = "/connect/desktop"


@pytest.fixture
def app(entraid_app, monkeypatch):
    fake_microsoft(monkeypatch)
    return entraid_app(desktop_login=True)


def _redeem(http, tok, **extra):
    return http.post(URL, json={"method": ENTRAID_KEY, "client": "vscode", "access_token": tok, "device": "PC-JUAN",
                                **extra})


def test_what_the_extension_has_to_ask(app, entraid_app):
    found = app.test_client().get(URL).get_json()["methods"]
    assert found == [{"key": ENTRAID_KEY, "label": "Entra ID", "provider": "microsoft", "tenant_id": TENANT,
                      "scopes": [f"api://{CLIENT_ID}/access_as_user"]}]
    off = entraid_app()                                                   # sin activar: no se ofrece
    assert off.test_client().get(URL).get_json()["methods"] == []
    assert _redeem(off.test_client(), desktop_token()).status_code == 404


def test_a_windows_account_gets_a_token(app):
    resp = _redeem(app.test_client(), desktop_token())
    assert resp.status_code == 200 and resp.headers["Cache-Control"] == "no-store"
    data = resp.get_json()
    assert data["username"] == "juan@contoso.com" and data["label"] == "Visual Studio Code (PC-JUAN)"
    assert data["token"].startswith("sw_") and data["days"] == 90
    with app.app_context():
        user = users.get_by_username(get_db(), "juan@contoso.com")
        assert user["source"] == ENTRAID_KEY and user["external_id"] == "oid-juan"     # alta automática, como al entrar
        assert [t["label"] for t in api_tokens.list_for_user(get_db(), user["id"])] == ["Visual Studio Code (PC-JUAN)"]
    # El token vale para la unidad de red
    dav = app.test_client().open("/dav/", method="PROPFIND", headers={**basic_auth("juan@contoso.com", data["token"]),
                                                                       "Depth": "1"})
    assert dav.status_code == 207
    assert last_audit(app, "app_authorized")["detail"] == f"method={ENTRAID_KEY} flow=desktop"
    assert last_audit(app, "api_token_created")["detail"].endswith(" flow=connect-desktop")
    with app.app_context():
        assert [d["how"] for d in apps.devices(get_db(), settings())] == ["connect-desktop"]


def test_a_bad_microsoft_token_is_refused_and_counted(app, monkeypatch):
    from storageweb.core import blocking
    offenses = []
    monkeypatch.setattr(blocking, "record_offense", lambda conn, cfg, ip, kind: offenses.append(kind))
    for bad in (desktop_token(key=OTHER_KEY), desktop_token(scp="User.Read"), "no-es-un-token"):
        resp = _redeem(app.test_client(), bad)
        assert resp.status_code == 401 and resp.get_json()["error"] == "invalid_token"
    assert offenses == ["token_invalid"] * 3
    assert last_audit(app, "login_failed")["detail"] == f"method={ENTRAID_KEY} flow=desktop reason=invalid_token"
    # Un token auténtico pero caducado, de otra organización o pedido por otra aplicación no es un ataque: no cuenta
    # (la IP de una oficina entera)
    other = "99999999-2222-3333-4444-555555555555"
    for genuine in (desktop_token(exp=1), desktop_token(tid=other, iss=f"https://login.microsoftonline.com/{other}/v2.0"),
                    desktop_token(azp="otra-app")):
        assert _redeem(app.test_client(), genuine).status_code == 401
    assert offenses == ["token_invalid"] * 3
    # Falsificado y de otra organización: la firma se mira antes, cuenta
    assert _redeem(app.test_client(), desktop_token(tid=other, key=OTHER_KEY)).status_code == 401
    assert offenses == ["token_invalid"] * 4


def test_microsoft_unreachable(app, monkeypatch):
    from storageweb.providers.entraid import access_token, register
    monkeypatch.setattr(access_token, "_request", lambda *a, **kw: (_ for _ in ()).throw(register.RegisterError("x")))
    access_token.clear_cache()
    for _n in range(3):
        resp = _redeem(app.test_client(), desktop_token())
        assert resp.status_code == 503 and resp.get_json()["error"] == "unavailable"
    with app.app_context():                     # sin llenar la auditoría: cualquiera, sin autenticar, podría
        rows = get_db().execute("SELECT COUNT(*) FROM audit_log WHERE action = 'login_failed'").fetchone()[0]
    assert rows == 0


def test_not_offered_for_personal_accounts(entraid_app, monkeypatch):
    fake_microsoft(monkeypatch)
    app = entraid_app(desktop_login=True, tenant_id="consumers")
    assert app.test_client().get(URL).get_json()["methods"] == []
    assert _redeem(app.test_client(), desktop_token()).status_code == 404


def test_a_client_that_is_not_text(app):
    for client in ([], {"a": 1}, 7, None):
        resp = _redeem(app.test_client(), desktop_token(), client=client)
        assert resp.status_code == 400 and resp.get_json()["error"] == "unknown_client"


def test_an_account_the_directory_disabled_is_not_enabled_again(app):
    """El token de Microsoft vale ~1 h: puede ser de antes de que el directorio desactivara la cuenta (la web sí la
    reactiva, su id_token es siempre nuevo)."""
    add_user(app, "juan@contoso.com", password=None, source=ENTRAID_KEY, external_id="oid-juan")
    with app.app_context():
        uid = users.get_by_username(get_db(), "juan@contoso.com")["id"]
        users.update(get_db(), uid, enabled=0, disabled_reason=users.DIRECTORY)
    resp = _redeem(app.test_client(), desktop_token())
    assert resp.status_code == 403 and resp.get_json()["error"] == "denied"
    with app.app_context():
        assert not users.get_by_id(get_db(), uid)["enabled"]


def test_the_email_is_kept_when_the_token_has_none(app):
    add_user(app, "juan@contoso.com", password=None, source=ENTRAID_KEY, external_id="oid-juan")
    with app.app_context():
        uid = users.get_by_username(get_db(), "juan@contoso.com")["id"]
        users.update(get_db(), uid, email="juan.perez@correo.contoso.com")
    assert _redeem(app.test_client(), desktop_token()).status_code == 200
    with app.app_context():
        assert users.get_by_id(get_db(), uid)["email"] == "juan.perez@correo.contoso.com"


def test_a_body_that_is_not_an_object(app):
    for body in ([1, 2], "texto", 7, None):
        resp = app.test_client().post(URL, json=body)
        assert resp.status_code == 404 and resp.get_json()["error"] == "not_enabled"


def test_without_the_user_name_claim_it_is_refused_not_renamed(entraid_app, monkeypatch):
    """El token de acceso no trae «upn» (el id_token sí, como claim opcional): sin él no se entra con otro nombre
    (el email), que renombraría la cuenta y su carpeta."""
    fake_microsoft(monkeypatch)
    app = entraid_app(desktop_login=True, username_claim="upn")
    add_user(app, "juan.upn@contoso.com", password=None, source=ENTRAID_KEY, external_id="oid-juan")
    resp = _redeem(app.test_client(), desktop_token(email="juan@contoso.com"))
    assert resp.status_code == 403 and "upn" in resp.get_json()["message"]
    with app.app_context():
        assert users.get_by_username(get_db(), "juan.upn@contoso.com") is not None      # sin renombrar
    assert _redeem(app.test_client(), desktop_token(upn="Juan.UPN@contoso.com")).get_json()["username"] == "juan.upn@contoso.com"


def test_the_allowed_groups_apply(entraid_app, monkeypatch):
    fake_microsoft(monkeypatch)
    strict = entraid_app(desktop_login=True, allowed_groups=["g-permitido"])
    resp = _redeem(strict.test_client(), desktop_token(groups=["g-otro"]))
    assert resp.status_code == 403 and resp.get_json()["error"] == "denied"
    assert "no tiene permiso" in resp.get_json()["message"]
    assert _redeem(strict.test_client(), desktop_token(groups=["g-permitido"])).status_code == 200


def test_a_disabled_account_cannot(app):
    add_user(app, "juan@contoso.com", password=None, source=ENTRAID_KEY, external_id="oid-juan")
    with app.app_context():
        users.update(get_db(), users.get_by_username(get_db(), "juan@contoso.com")["id"], enabled=0)
    resp = _redeem(app.test_client(), desktop_token())
    assert resp.status_code == 403 and "desactivada" in resp.get_json()["message"]


def test_tokens_disabled_and_unknown_client(app):
    assert _redeem(app.test_client(), desktop_token(), client="otra-app").get_json()["error"] == "unknown_client"
    update_settings(app, security={"api_tokens_enabled": False})
    resp = _redeem(app.test_client(), desktop_token())
    assert resp.status_code == 403 and resp.get_json()["error"] == "tokens_disabled"


def test_no_csrf_and_no_session_needed(app):
    """La extensión no tiene cookies: el canje no pide token CSRF (el secreto es el token de Microsoft, firmado)."""
    client = app.test_client()
    assert _redeem(client, desktop_token()).status_code == 200


def test_redeeming_the_same_microsoft_token_again_replaces_the_api_token(app):
    """El token de Microsoft vale ~1 h: canjearlo otra vez (*Volver a entrar*, o quien lo haya copiado) da un token de
    API nuevo y revoca el anterior; nunca quedan dos vivos por uno de Microsoft. Otro token de Microsoft, sí suma."""
    http = app.test_client()
    tok = desktop_token()
    first = _redeem(http, tok).get_json()["token"]
    second = _redeem(http, tok).get_json()["token"]
    assert first != second
    dav = {"Depth": "1"}
    assert http.open("/dav/", method="PROPFIND", headers={**basic_auth("juan@contoso.com", first), **dav}).status_code == 401
    assert http.open("/dav/", method="PROPFIND", headers={**basic_auth("juan@contoso.com", second), **dav}).status_code == 207
    assert last_audit(app, "api_token_revoked")["detail"].startswith('label="Visual Studio Code (PC-JUAN)" prefix=sw_')
    _redeem(http, desktop_token(uti="otro-token"))
    with app.app_context():
        user = users.get_by_username(get_db(), "juan@contoso.com")
        assert len(api_tokens.list_for_user(get_db(), user["id"])) == 2
