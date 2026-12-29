"""/connect (OAuth con PKCE, core/connect.py): código de un uso, verifier, redirect fijo, CSRF y alcance."""
import re
import secrets
from html import unescape
from urllib.parse import parse_qs, urlsplit


from storageweb.core import connect
from storageweb.db.repositories import one_time_values
from storageweb.web.context import get_db

from tests.helpers import add_user, api_token, csrf_from, signed_in

REDIRECT = "vscode://storageweb.storageweb-sync/auth"
STATE = "estado-de-prueba-123"


def _pkce():
    verifier = secrets.token_urlsafe(48)
    return verifier, connect.challenge_of(verifier)


def _codes(app) -> int:
    """Cuántos códigos hay sin canjear."""
    with app.app_context():
        return one_time_values.count(get_db(), connect.CODE.name)


def _form(client, challenge, **extra):
    page = client.get("/connect/vscode", query_string={"redirect_uri": REDIRECT, "challenge": challenge,
                                                        "state": STATE, "device": "PC"})
    assert page.status_code == 200
    return {"_csrf": csrf_from(page.get_data(as_text=True)), "redirect_uri": REDIRECT, "state": STATE,
            "challenge": challenge, "device": "PC", "action": "allow", "scope": "write", "days": "365", **extra}


def _allow(client, challenge, **extra):
    resp = client.post("/connect/vscode", data=_form(client, challenge, **extra))
    return resp


def _code(resp) -> str:
    target = unescape(re.search(r'id="connect-return" href="([^"]+)"', resp.get_data(as_text=True)).group(1))
    return parse_qs(urlsplit(target).query)["code"][0]


def _token_count(app) -> int:
    with app.app_context():
        return get_db().execute("SELECT COUNT(*) FROM api_tokens").fetchone()[0]


def test_code_single_use_and_needs_verifier(app):
    client, _ = signed_in(app, "ana", csrf_url=None)
    verifier, challenge = _pkce()
    code = _code(_allow(client, challenge))
    other = app.test_client()
    # un verifier equivocado gasta el código y no crea nada
    assert other.post("/connect/token", json={"code": code, "verifier": secrets.token_urlsafe(48)}).status_code == 400
    assert other.post("/connect/token", json={"code": code, "verifier": verifier}).status_code == 400
    assert _token_count(app) == 0
    # el camino legítimo: código nuevo y su verifier → token que funciona
    code = _code(_allow(client, challenge))
    resp = other.post("/connect/token", json={"code": code, "verifier": verifier})
    assert resp.status_code == 200 and resp.get_json()["token"].startswith("sw_")
    assert other.post("/connect/token", json={"code": code, "verifier": verifier}).status_code == 400   # un uso
    assert _token_count(app) == 1


def test_redirect_fixed_and_csrf_needed(app):
    client, _ = signed_in(app, "ana", csrf_url=None)
    _verifier, challenge = _pkce()
    for bad in ("https://evil.example/auth", "vscode://storageweb.storageweb-sync/auth/../x",
                "vscode://storageweb.storageweb-sync/authX", "vscode://otra.extension/auth"):
        resp = client.get("/connect/vscode", query_string={"redirect_uri": bad, "challenge": challenge,
                                                            "state": STATE})
        assert resp.status_code == 400, bad
    form = _form(client, challenge)
    form.pop("_csrf")
    assert client.post("/connect/vscode", data=form).status_code == 400   # sin CSRF no se emite código
    assert _codes(app) == 0


def test_scope_cannot_be_admin_and_bearer_cannot_mint_tokens(app):
    """Desde /connect no se pide un token de administración, y un token (p. ej. de lectura) no puede usar /connect
    para conseguir otro de escritura: el blueprint no está en TOKEN_BLUEPRINTS."""
    add_user(app, "root", role="admin")
    client, _ = signed_in(app, "root", create=False, csrf_url=None)
    _verifier, challenge = _pkce()
    assert _allow(client, challenge, scope="admin").status_code == 400
    read = api_token(app, "root", scope="read")
    resp = app.test_client().get("/connect/vscode", headers={"Authorization": f"Bearer {read}"},
                                 query_string={"redirect_uri": REDIRECT, "challenge": challenge, "state": STATE})
    assert resp.status_code == 403
    assert _codes(app) == 0


def test_disabled_account_cannot_redeem(app):
    client, _ = signed_in(app, "ana", csrf_url=None)
    verifier, challenge = _pkce()
    code = _code(_allow(client, challenge))
    with app.app_context():
        get_db().execute("UPDATE users SET enabled = 0 WHERE username = 'ana'")
        get_db().commit()
    assert app.test_client().post("/connect/token", json={"code": code, "verifier": verifier}).status_code == 400
    assert _token_count(app) == 0


def test_one_person_cannot_exhaust_pending_codes(app, monkeypatch):
    # Lo mismo con menos peticiones: un máximo mayor que el cupo de cada persona
    monkeypatch.setattr(connect, "CODE", connect.CODE._replace(most=3 * connect.CODE.each))
    mallory, _ = signed_in(app, "mallory", csrf_url=None)
    _v, challenge = _pkce()
    for _ in range(5 * connect.CODE.each):   # muchas más de las que le caben
        assert _allow(mallory, challenge).status_code == 200
    ana, _ = signed_in(app, "ana", csrf_url=None)
    _v2, challenge2 = _pkce()
    resp = _allow(ana, challenge2)
    assert resp.status_code == 200, f"ana no puede conectar su aplicación: {resp.status_code}"
