"""Conectar una aplicación iniciando sesión en el navegador (/connect): OAuth con PKCE (core/connect.py)."""
from __future__ import annotations

import re
import secrets
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest

from storageweb.core import apps, connect
from storageweb.core.audit.details import detail_pairs
from storageweb.db.repositories import api_tokens, audit, users
from storageweb.web.context import get_db, runtime, settings

from tests.helpers import add_user, csrf_from, login, signed_in, basic_auth

REDIRECT = "vscode://storageweb.storageweb-sync/auth"


def _pkce():
    verifier = secrets.token_urlsafe(48)
    return verifier, connect.challenge_of(verifier)


def _start(client, challenge, state="estado-de-prueba-123", redirect=REDIRECT, device="PORTATIL-01"):
    return client.get("/connect/vscode", query_string={"redirect_uri": redirect, "challenge": challenge,
                                                        "state": state, "device": device})


def _allow(client, challenge, state="estado-de-prueba-123", action="allow", redirect=REDIRECT, **extra):
    page = _start(client, challenge, state, redirect=redirect)
    assert page.status_code == 200
    form = {"_csrf": csrf_from(page.get_data(as_text=True)), "redirect_uri": redirect, "state": state,
            "challenge": challenge, "device": "PORTATIL-01", "action": action, "scope": "write", "days": "365", **extra}
    resp = client.post("/connect/vscode", data=form)
    assert resp.status_code == 200
    target = unescape(re.search(r'id="connect-return" href="([^"]+)"', resp.get_data(as_text=True)).group(1))
    assert target.startswith(REDIRECT + "?")
    return parse_qs(urlsplit(target).query)


def test_full_flow_gives_a_working_token(app, logged):
    client, _csrf = logged
    verifier, challenge = _pkce()
    page = _start(client, challenge).get_data(as_text=True)
    assert "Visual Studio Code" in page and "PORTATIL-01" in page and "ana" in page
    back = _allow(client, challenge)
    assert back["state"] == ["estado-de-prueba-123"]
    code = back["code"][0]

    # Otro cliente (la extensión, sin cookies) canjea el código con el verifier
    app_client = app.test_client()
    resp = app_client.post("/connect/token", json={"code": code, "verifier": verifier})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.headers["Cache-Control"] == "no-store"
    data = resp.get_json()
    assert data["username"] == "ana"
    assert data["label"] == "Visual Studio Code (PORTATIL-01)"
    assert app_client.open("/dav/home/", method="PROPFIND", headers={**basic_auth("ana", data["token"]), "Depth": "1"}).status_code == 207

    # Un solo uso
    assert app_client.post("/connect/token", json={"code": code, "verifier": verifier}).status_code == 400
    with app.app_context():
        user = users.get_by_username(get_db(), "ana")
        names = [t["label"] for t in api_tokens.list_for_user(get_db(), user["id"])]
        actions = [(r["action"], r["detail"]) for r in audit.recent(get_db(), limit=20)]
        assert [d["how"] for d in apps.devices(get_db(), settings())] == ["connect"]          # lo dice la auditoría
    assert names == ["Visual Studio Code (PORTATIL-01)"]
    assert ("app_authorized", 'label="PORTATIL-01"') in actions
    made = detail_pairs(dict(actions)["api_token_created"])
    assert made.pop("until") and made == {"label": data["label"], "prefix": data["token"][:9], "owner": "ana", "scope": "write", "flow": "connect"}


def test_reuse_one_of_my_tokens_rotates_it(app, logged):
    """En vez de un token nuevo, uno de los suyos: se rota al canjear (mismo nombre, alcance e historia, otro valor;
    el de antes deja de valer). Solo los suyos, vigentes y de los que da una aplicación (nunca uno de administración
    ni el de otra persona)."""
    from storageweb.core import tokens
    client, _csrf = logged
    add_user(app, "otra")
    with app.app_context():
        conn = get_db()
        ana, other = users.get_by_username(conn, "ana"), users.get_by_username(conn, "otra")
        old, mine = tokens.create(conn, ana, label="WebDev", scope="write", days=90)
        _plain, theirs = tokens.create(conn, other, label="De otra", scope="write", days=90)
    verifier, challenge = _pkce()
    page = _start(client, challenge).get_data(as_text=True)
    assert "Reutilizar uno de mis tokens" in page and f'<option value="{mine}">WebDev' in page and "De otra" not in page
    # El de otra persona: no se deja elegir
    assert _start(client, challenge).status_code == 200
    page = _start(client, challenge).get_data(as_text=True)
    form = {"_csrf": csrf_from(page), "redirect_uri": REDIRECT, "state": "estado-de-prueba-123", "challenge": challenge,
            "device": "PORTATIL-01", "action": "allow", "token_choice": "reuse", "token_id": str(theirs)}
    assert client.post("/connect/vscode", data=form).status_code == 400
    back = _allow(client, challenge, token_choice="reuse", token_id=str(mine))
    data = app.test_client().post("/connect/token", json={"code": back["code"][0], "verifier": verifier}).get_json()
    assert data["label"] == "WebDev" and data["token"] != old
    http = app.test_client()
    assert http.open("/dav/home/", method="PROPFIND", headers={**basic_auth("ana", data["token"]), "Depth": "1"}).status_code == 207
    assert http.open("/dav/home/", method="PROPFIND", headers={**basic_auth("ana", old), "Depth": "1"}).status_code == 401
    with app.app_context():
        names = [t["label"] for t in api_tokens.list_for_user(get_db(), ana["id"])]
        actions = [(r["action"], r["target"], r["detail"]) for r in audit.recent(get_db(), limit=20)]
    assert names == ["WebDev"]                                          # el mismo, no uno más
    said, = [detail_pairs(d) for a, target, d in actions if (a, target) == ("api_token_rotated", "WebDev")]
    assert said.pop("until") and said == {"label": "WebDev", "prefix": data["token"][:9], "owner": "ana", "scope": "write",
                                       "replaces": old[:9], "flow": "connect"}
    assert not any(a == "api_token_created" and "flow=connect" in d for a, _t, d in actions)


def test_a_token_revoked_meanwhile_is_not_reused(app, logged):
    """Elegido para reutilizar y revocado antes de canjear el código: el código ya no vale (no crea otro)."""
    from storageweb.core import tokens
    client, _csrf = logged
    with app.app_context():
        _old, mine = tokens.create(get_db(), users.get_by_username(get_db(), "ana"), label="WebDev", scope="write", days=90)
    verifier, challenge = _pkce()
    back = _allow(client, challenge, token_choice="reuse", token_id=str(mine))
    with app.app_context():
        tokens.revoke(get_db(), tokens.get_by_id(get_db(), mine))
    assert app.test_client().post("/connect/token", json={"code": back["code"][0], "verifier": verifier}).status_code == 400


def test_code_without_the_right_verifier_is_useless(app, logged):
    client, _csrf = logged
    verifier, challenge = _pkce()
    code = _allow(client, challenge)["code"][0]
    other = app.test_client()
    assert other.post("/connect/token", json={"code": code, "verifier": secrets.token_urlsafe(48)}).status_code == 400
    # El intento fallido gasta el código: ni con el verifier bueno
    assert other.post("/connect/token", json={"code": code, "verifier": verifier}).status_code == 400
    assert other.post("/connect/token", json={"code": "inventado", "verifier": verifier}).status_code == 400
    with app.app_context():
        assert api_tokens.list_for_user(get_db(), users.get_by_username(get_db(), "ana")["id"]) == []


def test_denied_returns_an_error_and_no_code(logged):
    client, _csrf = logged
    _verifier, challenge = _pkce()
    back = _allow(client, challenge, action="deny")
    assert back["error"] == ["access_denied"] and "code" not in back
    # Cancelar no vuelve sola a la aplicación (el navegador no intenta abrir VS Code): solo el botón, si se quiere;
    # permitir, sí (data-auto, auth/connect.js)
    page = _start(client, challenge).get_data(as_text=True)
    form = {"_csrf": csrf_from(page), "redirect_uri": REDIRECT, "state": "estado-de-prueba-123", "challenge": challenge,
            "device": "PORTATIL-01", "action": "deny"}
    denied = client.post("/connect/vscode", data=form).get_data(as_text=True)
    assert 'id="connect-return"' in denied and "data-auto" not in denied
    form["action"] = "allow"
    assert 'data-auto="1"' in client.post("/connect/vscode", data={**form, "scope": "write", "days": "365"}).get_data(as_text=True)


@pytest.mark.parametrize("redirect", [
    "https://evil.example.com/auth", "vscode://otra.extension/auth", "vscode://storageweb.storageweb-sync/auth/../x",
    "vscode://storageweb.storageweb-sync/auth?x=1", "vscode://storageweb.storageweb-sync/auth?windowId=1&x=2",
    "vscode://storageweb.storageweb-sync/auth?windowId=abc", "vscode://storageweb.storageweb-sync/auth%3Fx=1",
    "javascript:alert(1)", ""])
def test_only_the_extension_return_address_is_allowed(logged, redirect):
    client, _csrf = logged
    _verifier, challenge = _pkce()
    resp = _start(client, challenge, redirect=redirect)
    assert resp.status_code == 400
    assert "connect-return" not in resp.get_data(as_text=True)  # nada a lo que volver


@pytest.mark.parametrize("redirect", [REDIRECT + "?windowId=1", REDIRECT + "%3FwindowId=1"])
def test_the_window_of_vscode_goes_back_with_the_code(logged, redirect):
    """VS Code añade su ventana a la vuelta (``?windowId=1``; a veces llega codificada, ``%3F``): se acepta y vuelve
    como un parámetro más de la dirección fija, con el código."""
    client, _csrf = logged
    _verifier, challenge = _pkce()
    back = _allow(client, challenge, redirect=redirect)
    assert back["windowId"] == ["1"] and back["code"] and back["state"] == ["estado-de-prueba-123"]


def test_bad_requests_and_login_required(app, client, logged):
    _verifier, challenge = _pkce()
    fresh = app.test_client()
    resp = _start(fresh, challenge)
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]  # primero, iniciar sesión
    logged_client, _csrf = logged
    assert _start(logged_client, "corto").status_code == 400
    assert _start(logged_client, challenge, state="x").status_code == 400
    assert logged_client.get("/connect/otra-app", query_string={"redirect_uri": REDIRECT, "challenge": challenge,
                                                                 "state": "estado-de-prueba-123"}).status_code == 400
    # El POST de la página necesita el CSRF de la sesión (el canje, no)
    resp = logged_client.post("/connect/vscode", data={"redirect_uri": REDIRECT, "challenge": challenge,
                                                       "state": "estado-de-prueba-123", "action": "allow"})
    assert resp.status_code == 400


def test_login_then_back_to_the_authorization_page(app, client):
    add_user(app, "ana")
    _verifier, challenge = _pkce()
    first = _start(client, challenge)
    next_url = parse_qs(urlsplit(first.headers["Location"]).query)["next"][0]
    assert next_url.startswith("/connect/vscode?")
    resp = login(client, "ana", next_url=next_url)
    assert resp.headers["Location"].endswith(next_url) or next_url in resp.headers["Location"]


def test_disabled_when_api_tokens_are_off(make_app):
    app = make_app({"security": {"api_tokens_enabled": False}})
    client, _ = signed_in(app, "ana", csrf_url=None)
    _verifier, challenge = _pkce()
    assert _start(client, challenge).status_code == 403
    assert app.test_client().post("/connect/token", json={"code": "x", "verifier": "y" * 43}).status_code == 403


def test_device_name_is_cleaned():
    assert connect.clean_device("  PC <script>  de\nAna  ") == "PC script de Ana"
    assert len(connect.clean_device("x" * 200)) == 40
    assert connect.clean_device(None) == ""


def test_one_person_cannot_use_up_the_pending_codes(app):
    """Cada persona tiene como mucho cinco autorizaciones sin canjear (las más antiguas se descartan): una sola cuenta
    no llena el máximo de todos y deja a los demás sin poder conectar una aplicación."""
    ana, luis = (add_user(app, name) for name in ("ana", "luis"))
    client = connect.CLIENTS["vscode"]
    with app.app_context():
        conn, key = get_db(), runtime().encryption_key

        def ask(user):
            verifier, challenge = _pkce()
            return connect.issue(conn, key, user, client, "PC", challenge, scope="write", days=90), verifier
        first = ask(luis)
        asked = [ask(ana) for _ in range(12)]
        for code, verifier in asked[:-connect.CODE.each]:
            with pytest.raises(connect.ConnectError):
                connect.redeem(conn, key, code, verifier)
        for code, verifier in [*asked[-connect.CODE.each:], first]:
            assert connect.redeem(conn, key, code, verifier)[1]
