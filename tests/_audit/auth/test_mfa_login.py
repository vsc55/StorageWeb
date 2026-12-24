"""El paso del código al entrar (web/views/mfa/login.py): la nota ``mfa_pending`` no es una sesión, los fallos cuentan
en el mismo limitador (sin escaparse cambiando mayúsculas) y los códigos son de un uso."""
from storageweb.db.repositories import users
from storageweb.web.context import get_db

from tests.helpers import PASSWORD, add_user, get_csrf, login
from tests.mfa_helpers import code, enroll, submit


def _sessions(app) -> int:
    with app.app_context():
        return get_db().execute("SELECT COUNT(*) FROM sessions").fetchone()[0]


def test_pending_note_is_not_a_session(app):
    add_user(app, "ana")
    enroll(app, "ana")
    client = app.test_client()
    resp = login(client, "ana")
    assert resp.status_code == 302 and resp.location.endswith("/login/mfa")
    assert _sessions(app) == 0
    for url in ("/f/home/", "/home", "/profile/security", "/admin/"):
        assert client.get(url).status_code == 302, url
    # la nota copiada a otro navegador tampoco abre nada sin el código
    other = app.test_client()
    other.set_cookie("storageweb_session", client.get_cookie("storageweb_session").value)
    assert other.get("/f/home/").status_code == 302
    assert other.post("/login/mfa", data={"_csrf": get_csrf(other, "/login/mfa"), "code": "000000"}).status_code == 200
    assert _sessions(app) == 0


def test_codes_single_use_and_old_note_replay(app):
    add_user(app, "ana")
    secret, recovery = enroll(app, "ana")
    client = app.test_client()
    login(client, "ana")
    before = client.get_cookie("storageweb_session").value       # copia de la cookie con la nota
    good = code(secret, 1)
    assert submit(client, "/login/mfa", good).status_code == 302 and _sessions(app) == 1
    # Reenviar la cookie de antes (aún con la nota) y el mismo código: no abre otra sesión
    replay = app.test_client()
    replay.set_cookie("storageweb_session", before)
    resp = replay.post("/login/mfa", data={"_csrf": get_csrf(replay, "/login/mfa"), "code": good})
    assert resp.status_code == 200 and _sessions(app) == 1
    # un código de recuperación vale una vez
    c2 = app.test_client()
    login(c2, "ana")
    assert submit(c2, "/login/mfa", recovery[0]).status_code == 302
    c3 = app.test_client()
    login(c3, "ana")
    assert submit(c3, "/login/mfa", recovery[0]).status_code == 200
    assert _sessions(app) == 2


def _login_from(client, username, ip, password=PASSWORD):
    env = {"REMOTE_ADDR": ip}
    token = get_csrf(client)
    return client.post("/login", data={"username": username, "password": password, "_csrf": token},
                       environ_base=env)


def _code_from(client, value, ip):
    token = get_csrf(client, "/login/mfa")
    return client.post("/login/mfa", data={"_csrf": token, "code": value}, environ_base={"REMOTE_ADDR": ip})


def test_wrong_codes_throttle_even_with_other_case(app):
    """Los fallos de código con «ANA», «Ana»… cuentan para la cuenta «ana» (cada uno desde otra IP, para que solo
    cuente la clave de la cuenta): escribir el nombre de otra manera no da intentos nuevos, y volver a poner la
    contraseña correcta no reinicia el contador."""
    add_user(app, "ana")
    secret, _codes = enroll(app, "ana")
    for n, typed in enumerate(("ANA", "Ana", "aNa")):
        client = app.test_client()
        resp = _login_from(client, typed, f"198.51.100.{n + 1}")
        assert resp.status_code == 302 and resp.location.endswith("/login/mfa"), (typed, resp.status_code)
        assert _code_from(client, "000000", f"198.51.100.{n + 1}").status_code == 200
    client = app.test_client()
    resp = _login_from(client, "ana", "198.51.100.99")
    if resp.status_code == 302 and resp.location.endswith("/login/mfa"):
        resp = _code_from(client, code(secret, 1), "198.51.100.99")
    assert resp.status_code == 200, "la cuenta debería estar esperando tras 3 fallos de código (2 gratis + espera)"
    assert _sessions(app) == 0


def test_enrol_step_cannot_skip_to_session(make_app):
    """Con la política que exige el factor, la contraseña sola no da sesión: hay que configurarlo antes."""
    app = make_app({"security": {"mfa_required": "all"}})
    add_user(app, "ana")
    client = app.test_client()
    resp = login(client, "ana")
    assert resp.location.endswith("/login/mfa/enroll") and _sessions(app) == 0
    assert client.get("/f/home/").status_code == 302
    resp = client.post("/login/mfa/enroll", data={"_csrf": get_csrf(client, "/login/mfa/enroll"), "code": "123456"})
    assert resp.status_code == 200 and _sessions(app) == 0


def test_disabled_between_password_and_code(app):
    add_user(app, "ana")
    secret, _codes = enroll(app, "ana")
    client = app.test_client()
    login(client, "ana")
    token = get_csrf(client, "/login/mfa")
    with app.app_context():
        get_db().execute("UPDATE users SET enabled = 0 WHERE username = 'ana'")
        get_db().commit()
    resp = client.post("/login/mfa", data={"_csrf": token, "code": code(secret, 1)})
    assert _sessions(app) == 0 and resp.status_code == 302 and "/login" in resp.location


def test_webdav_password_refused_with_mfa(make_app):
    from tests.helpers import basic_auth
    app = make_app({"security": {"webdav_passwords_enabled": True}})
    add_user(app, "ana")
    client = app.test_client()
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD)).status_code == 207
    enroll(app, "ana")
    resp = client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD))   # aunque esté en la caché
    assert resp.status_code == 401 and resp.headers["X-StorageWeb-Reason"] == "mfa_requires_token"
