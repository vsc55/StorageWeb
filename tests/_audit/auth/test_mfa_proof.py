"""*Mi perfil*: cambiar el segundo paso pide haberlo demostrado hace poco (``_proved``/``_may_add``: «quien tenga la
sesión abierta en un equipo ajeno no puede ... añadir su propia passkey»). ``setup`` (GET /profile/mfa) y ``confirm``
no lo comprueban: si una cuenta que ya tiene una passkey dejó a medias el alta de la app de códigos, cualquiera con su
sesión, pasados los 5 minutos de la prueba, ve la semilla y la confirma: un factor nuevo sin demostrar nada."""
import re
import time as real_time

import pytest

from storageweb.core import mfa
from storageweb.db.repositories import mfa as mfa_repo, users
from storageweb.web.context import get_db

from tests.helpers import get_csrf, signed_in
from tests.mfa_helpers import code, encryption_key


def _passkey_account(app, username="ana"):
    """Una cuenta con una passkey (sin la app) y sus códigos de recuperación, como tras registrarla en el perfil."""
    with app.app_context():
        user = users.get_by_username(get_db(), username)
        mfa_repo.add_passkey(get_db(), user["id"], credential_id="Y3JlZC1hdWRpdA", public_key="x", alg=-7,
                             sign_count=0, label="Llave", aaguid="")
        return mfa._new_recovery(get_db(), user)


def _start_totp_with_proof(client, recovery):
    """La persona demuestra el segundo factor (un código de recuperación) y empieza el alta de la app; no la acaba."""
    token = get_csrf(client, "/profile/security")
    resp = client.post("/profile/mfa/prove", data={"_csrf": token, "code": recovery})
    assert resp.status_code == 302
    resp = client.post("/profile/mfa/begin", data={"_csrf": token})
    assert resp.status_code == 302 and resp.location.endswith("/profile/mfa")
    return token


def _pending_secret(app, username="ana"):
    with app.app_context():
        user = users.get_by_username(get_db(), username)
        return mfa.pending_setup(get_db(), encryption_key(app), user, "x")["secret"]


def _later(monkeypatch, seconds=600):
    """Pasan ``seconds``: la prueba (5 min, en la cookie) ya no vale."""
    from storageweb.web.views.mfa import profile
    shifted = real_time.time() + seconds
    monkeypatch.setattr(profile.time, "time", lambda: shifted)


def test_begin_needs_proof_when_enrolled(app, monkeypatch):
    """Control: con una passkey y sin prueba, empezar el alta de la app no se deja (begin comprueba _proved)."""
    client, token = signed_in(app, "ana", csrf_url="/profile/security")
    _passkey_account(app)
    resp = client.post("/profile/mfa/begin", data={"_csrf": token})
    assert resp.status_code == 302 and "/profile/mfa" not in resp.location.split("#")[0][-12:]
    with app.app_context():
        assert not mfa.status(get_db(), users.get_by_username(get_db(), "ana"))["pending"]


def test_owner_with_fresh_proof_can_finish(app):
    """Control: la dueña, con la prueba reciente, acaba el alta (el camino legítimo funciona)."""
    client, _ = signed_in(app, "ana", csrf_url=None)
    codes = _passkey_account(app)
    token = _start_totp_with_proof(client, codes[0])
    secret = _pending_secret(app)
    resp = client.post("/profile/mfa/confirm", data={"_csrf": token, "code": code(secret)})
    assert resp.status_code == 302
    with app.app_context():
        assert mfa.has_totp(get_db(), users.get_by_username(get_db(), "ana"))


def test_pending_totp_cannot_be_finished_without_proof(app, monkeypatch):
    client, _ = signed_in(app, "ana", csrf_url=None)
    codes = _passkey_account(app)
    token = _start_totp_with_proof(client, codes[0])     # la dueña empieza y lo deja a medias
    _later(monkeypatch)                                  # ... y se va; otro usa la sesión abierta pasados 10 min
    page = client.get("/profile/mfa")
    secret = _pending_secret(app)
    shown = secret in re.sub(r"\s", "", page.get_data(as_text=True))
    resp = client.post("/profile/mfa/confirm", data={"_csrf": token, "code": code(secret)})
    with app.app_context():
        added = mfa.has_totp(get_db(), users.get_by_username(get_db(), "ana"))
    assert not (shown or added), f"semilla enseñada={shown}, app activada sin prueba={added} ({resp.status_code})"
