"""La sesión de Flask es una cookie FIRMADA pero NO cifrada: lo que se guarda en ella se lee sin la clave (base64 +
zlib). Aquí: qué secretos acaban en ella."""
import base64
import json
import zlib

import pytest

from storageweb.db.repositories import users
from storageweb.web.context import get_db

from tests.helpers import get_csrf, signed_in
from tests.mfa_helpers import code, encryption_key
from tests.sso_helpers import start_login


def _readable(cookie: str) -> dict:
    """El contenido de la cookie sin comprobar la firma ni conocer la clave (como lo vería quien la copie)."""
    payload = cookie.split(".")
    compressed = cookie.startswith(".")
    data = payload[1] if compressed else payload[0]
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    return json.loads(zlib.decompress(raw) if compressed else raw)


def test_session_cookie_is_signed_and_tamper_proof(app):
    """Control: la cookie no se puede alterar (cambiar uid/sid invalida la firma)."""
    client, _ = signed_in(app, "ana")
    cookie = client.get_cookie("storageweb_session").value
    content = _readable(cookie)
    assert "user_id" in content and "session_id" in content
    other = app.test_client()
    forged = base64.urlsafe_b64encode(json.dumps({**content, "uid": 999}).encode()).rstrip(b"=").decode()
    other.set_cookie("storageweb_session", forged + "." + ".".join(cookie.split(".")[-2:]))
    assert other.get("/f/home/").status_code == 302


def test_recovery_codes_not_readable_from_cookie(app):
    """CORREGIDO (V17): en la cookie solo va una referencia; los códigos, en la memoria del servidor."""
    client, _ = signed_in(app, "ana", csrf_url=None)
    token = get_csrf(client, "/profile/security")
    client.post("/profile/mfa/begin", data={"_csrf": token})
    with app.app_context():
        from storageweb.core import mfa
        secret = mfa.pending_setup(get_db(), encryption_key(app), users.get_by_username(get_db(), "ana"), "x")["secret"]
    resp = client.post("/profile/mfa/confirm", data={"_csrf": token, "code": code(secret)})
    assert resp.location.endswith("/profile/mfa/codes")
    content = json.dumps(_readable(client.get_cookie("storageweb_session").value))
    shown = client.get("/profile/mfa/codes").get_data(as_text=True)
    with app.app_context():
        assert mfa.status(get_db(), users.get_by_username(get_db(), "ana"))["recovery_left"] > 0
    import re
    # Los códigos, de su lista (``<li><code>…``): en toda la página, el token CSRF (que también va en la cookie) a
    # veces contiene un trozo con la misma forma
    found = re.findall(r"<li><code>([A-Z0-9]{5}-[A-Z0-9]{5})</code></li>", shown)
    assert len(found) >= 8 and not any(c in content for c in found)


def test_sso_flow_secrets_in_cookie(entraid_app, token_endpoint):
    """Informativo (sin xfail): el flujo de SSO (state, nonce y el verifier de PKCE) va en la cookie legible. Es la
    cookie del propio navegador, HttpOnly, y el cliente es confidencial (client_secret): no da nada por sí solo."""
    client = entraid_app().test_client()
    start_login(client, token_endpoint)
    flow = _readable(client.get_cookie("storageweb_session").value)["sso"]["flow"]
    assert {"state", "nonce", "code_verifier"} <= set(flow)
