"""Sesiones en el servidor y tokens de API personales."""
import io
import re
from datetime import datetime, timedelta, timezone

import pytest

from storageweb.db.repositories import api_tokens, audit, sessions, users
from storageweb.web.context import get_db
from tests.helpers import PASSWORD, U, add_user, get_csrf, login, signed_in


def _sessions(app, username=None):
    with app.app_context():
        rows = sessions.list_all(get_db())
    return [r for r in rows if username is None or r["username"] == username]


# --------------------------------------------------------------------------- sesiones

def test_login_registers_and_logout_removes_session(app, client):
    add_user(app, "ana")
    login(client, "ana")
    rows = _sessions(app, "ana")
    assert len(rows) == 1 and rows[0]["ip"] == "127.0.0.1"
    client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    assert _sessions(app, "ana") == []


def test_admin_closes_a_session(app, admin):
    client, token = admin
    ana, _ = signed_in(app, "ana", csrf_url=None)
    assert ana.get("/f/home/").status_code == 200
    html = client.get("/admin/settings/sessions").get_data(as_text=True)
    assert "ana" in html and "Sesiones abiertas" in html
    sid = _sessions(app, "ana")[0]["id"]
    client.post(f"/admin/settings/sessions/{sid}/close", data={"_csrf": token})
    assert ana.get("/f/home/").status_code == 302                     # fuera en la siguiente petición


def test_close_all_sessions_of_user_and_disable(app, admin):
    client, token = admin
    uid = add_user(app, "ana")
    a1, a2 = app.test_client(), app.test_client()
    login(a1, "ana")
    login(a2, "ana")
    assert len(_sessions(app, "ana")) == 2
    client.post(f"/admin/settings/sessions/user/{U(uid)}/close", data={"_csrf": token})
    assert _sessions(app, "ana") == [] and a1.get("/f/home/").status_code == 302
    login(a1, "ana")
    client.post(f"/admin/users/{U(uid)}/status", data={"_csrf": token, "enabled": "0"})
    assert _sessions(app, "ana") == []


def test_profile_sessions_and_password_change(app, client):
    other, _ = signed_in(app, "ana", csrf_url=None)
    login(client, "ana")
    html = client.get("/profile/security").get_data(as_text=True)
    assert "Sesiones abiertas" in html and "esta" in html
    token = get_csrf(client, "/profile")
    client.post("/profile/password", data={"_csrf": token, "current_password": PASSWORD,
                                           "new_password": "otra-clave-larga", "repeat_password": "otra-clave-larga"})
    assert other.get("/f/home/").status_code == 302 and client.get("/f/home/").status_code == 200
    assert len(_sessions(app, "ana")) == 1


def test_cookie_without_a_registered_session_is_rejected(app, client):
    """Una cookie firmada sin sesión registrada (sin «session_id») no da acceso: toda sesión pasa por la tabla."""
    user_id = add_user(app, "ana")
    with client.session_transaction() as s:
        s["user_id"] = user_id
        s["source"] = "local"
    assert client.get("/f/home/").status_code == 302
    assert _sessions(app, "ana") == []


# --------------------------------------------------------------------------- tokens de API

@pytest.fixture
def user_token(app, client):
    """Crea un token desde el perfil y lo devuelve en claro (solo se muestra una vez)."""
    def _make(scope="read"):
        if not _exists(app, "ana"):
            add_user(app, "ana")
        login(client, "ana")
        csrf = get_csrf(client, "/profile")
        client.post("/profile/tokens", data={"_csrf": csrf, "label": f"script-{scope}", "scope": scope, "days": "30"})
        found = re.search(r'value="(sw_[A-Za-z0-9_\-]+)"', client.get("/profile/tokens").get_data(as_text=True))
        assert found
        return found.group(1)
    return _make


def _exists(app, name):
    with app.app_context():
        return users.get_by_username(get_db(), name) is not None


def _bearer(plain):
    return {"Authorization": f"Bearer {plain}"}


def test_token_shown_once_and_lists_json(app, client, user_token, tmp_path):
    plain = user_token("read")
    html = client.get("/profile/tokens").get_data(as_text=True)
    assert plain not in html and "script-read" in html                 # ya no se vuelve a mostrar
    api = app.test_client()
    resp = api.get("/f/home/", headers=_bearer(plain))
    data = resp.get_json()
    assert resp.status_code == 200 and data["address"] == "home" and data["permissions"] == ["download"]


def test_read_token_downloads_but_cannot_upload(app, client, user_token, home):
    plain = user_token("read")
    home.mkdir(parents=True, exist_ok=True)
    (home / "a.txt").write_text("hola", encoding="utf-8")
    api = app.test_client()
    assert api.get("/download/home/a.txt", headers=_bearer(plain)).data == b"hola"
    resp = api.post("/upload/home/", headers=_bearer(plain), data={"files": (io.BytesIO(b"x"), "b.txt")})
    assert resp.status_code == 403


def test_write_token_uploads_without_csrf(app, client, user_token, home):
    plain = user_token("write")
    api = app.test_client()
    resp = api.post("/upload/home/", headers={**_bearer(plain), "Accept": "application/json"},
                    data={"files": (io.BytesIO(b"datos"), "nuevo.txt")})
    assert resp.status_code == 200 and resp.get_json()["saved"] == ["nuevo.txt"]
    assert (home / "nuevo.txt").read_bytes() == b"datos"
    with app.app_context():                     # la auditoría dice con qué token: script, VS Code, unidad…
        [row] = audit.recent(get_db(), 1, action="upload")
    assert row["detail"].endswith(' token="script-write"')


def test_token_cannot_reach_admin_or_profile(app, client, user_token):
    plain = user_token("write")
    api = app.test_client()
    assert api.get("/profile", headers=_bearer(plain)).status_code == 403
    assert api.get("/admin/users/list", headers=_bearer(plain)).status_code == 403


def test_bad_token_and_disabled_tokens(app, make_app, client, user_token):
    plain = user_token("read")
    api = app.test_client()
    assert api.get("/f/home/", headers=_bearer("sw_falso")).status_code == 401
    app2 = make_app({"security": {"api_tokens_enabled": False}})
    assert app2.test_client().get("/f/home/", headers=_bearer(plain)).status_code == 401


def test_revoke_token(app, client, user_token):
    plain = user_token("read")
    html = client.get("/profile/tokens").get_data(as_text=True)
    token_id = re.search(r'/profile/tokens/(\d+)/revoke', html).group(1)
    client.post(f"/profile/tokens/{token_id}/revoke", data={"_csrf": get_csrf(client, "/profile")})
    assert app.test_client().get("/f/home/", headers=_bearer(plain)).status_code == 401


def test_settings_sessions_overview_close_all(app, admin):
    from storageweb.core import tokens

    client, token = admin
    uid = add_user(app, "beto")
    beto = app.test_client()
    login(beto, "beto")
    with app.app_context():
        tokens.create(get_db(), users.get_by_id(get_db(), uid), label="script-beto", scope="read", days=30)
    html = client.get("/admin/settings/sessions").get_data(as_text=True)
    assert "beto" in html and "script-beto" in html and "Cerrar todas menos la mía" in html
    client.post("/admin/settings/sessions/close-all", data={"_csrf": token})
    assert beto.get("/f/home/").status_code == 302 and client.get("/f/home/").status_code == 200
    assert {r["username"] for r in _sessions(app)} == {"root"}


def test_close_selected_sessions(app, admin):
    client, token = admin
    for name in ("beto", "carla"):
        add_user(app, name)
        login(app.test_client(), name)
    beto_sid = _sessions(app, "beto")[0]["id"]
    own_sid = _sessions(app, "root")[0]["id"]
    html = client.get("/admin/settings/sessions").get_data(as_text=True)
    assert f'name="session_ids" value="{beto_sid}"' in html and f'name="session_ids" value="{own_sid}"' not in html
    # La propia nunca se cierra aunque llegue en la lista
    client.post("/admin/settings/sessions/close-selected", data={"_csrf": token, "session_ids": [beto_sid, own_sid]})
    assert {r["username"] for r in _sessions(app)} == {"root", "carla"}
    html = client.post("/admin/settings/sessions/close-selected", data={"_csrf": token},
                       follow_redirects=True).get_data(as_text=True)
    assert "Selecciona al menos una sesión." in html


def test_close_idle_sessions(app, admin):
    client, token = admin
    add_user(app, "beto")
    login(app.test_client(), "beto")
    with app.app_context():
        get_db().execute("UPDATE sessions SET last_seen_at = '2020-01-01T00:00:00+00:00' WHERE user_id = "
                         "(SELECT id FROM users WHERE username = 'beto')")
        get_db().commit()
    assert client.post("/admin/settings/sessions/close-idle", data={"_csrf": token, "hours": "5"}).status_code == 400
    client.post("/admin/settings/sessions/close-idle", data={"_csrf": token, "hours": "24"})
    assert {r["username"] for r in _sessions(app)} == {"root"}


def test_own_session_can_be_closed_from_the_list(app, admin):
    client, token = admin
    html = client.get("/admin/settings/sessions").get_data(as_text=True)
    assert "Cerrar (salir)" in html and "La tuya es la única sesión abierta." in html
    assert '<div class="muted small">root</div>' not in html  # el usuario no se repite si es el nombre visible
    client.post("/logout", data={"_csrf": token})
    assert _sessions(app) == [] and client.get("/f/home/").status_code == 302


def test_rotate_token(app, client, user_token):
    """Rotar: secreto nuevo con el mismo nombre, alcance y caducidad; el anterior deja de valer en el acto."""
    from storageweb.db.repositories import api_tokens, audit
    old = user_token("read")
    api = app.test_client()
    assert api.get("/f/home/", headers=_bearer(old)).status_code == 200
    with app.app_context():
        user = users.get_by_username(get_db(), "ana")
        [before] = api_tokens.list_for_user(get_db(), user["id"])
    csrf = get_csrf(client, "/profile")
    resp = client.post(f"/profile/tokens/{before['id']}/rotate", data={"_csrf": csrf})
    assert resp.status_code == 302 and resp.location.endswith("/profile/tokens")
    html = client.get("/profile/tokens").get_data(as_text=True)
    new = re.search(r'value="(sw_[A-Za-z0-9_\-]+)"', html).group(1)
    assert new != old and "rotado" in html
    assert api.get("/f/home/", headers=_bearer(old)).status_code == 401, "el anterior ya no vale"
    resp = api.get("/f/home/", headers=_bearer(new))
    assert resp.status_code == 200 and resp.get_json()["permissions"] == ["download"], "mismo alcance"
    with app.app_context():
        [after] = api_tokens.list_for_user(get_db(), user["id"])
        assert after["label"] == "script-read" and after["scope"] == "read" and after["id"] != before["id"]
        assert after["expires_at"] and after["expires_at"] > before["expires_at"][:10]
        assert "api_token_rotated" in [r["action"] for r in audit.recent(get_db(), 5)]

    # De otro usuario, no: 404 (y su token sigue valiendo)
    other, _ = signed_in(app, "otro", csrf_url=None)
    assert other.post(f"/profile/tokens/{after['id']}/rotate",
                      data={"_csrf": get_csrf(other, "/profile")}).status_code == 404
    assert api.get("/f/home/", headers=_bearer(new)).status_code == 200


# --------------------------------------------------------------------------- política de caducidad

def test_token_policy_helpers():
    from storageweb.core import tokens
    assert tokens.allowed_days(0) == [30, 90, 365, 0] and tokens.allowed_days(90) == [30, 90]
    assert tokens.allowed_days(60) == [30, 60] and tokens.clamp_days(0, 90) == 90 and tokens.clamp_days(30, 90) == 30
    token = {"created_at": "2026-01-01T00:00:00+00:00", "expires_at": None}
    assert tokens.effective_expiry(token, 0) is None
    assert tokens.effective_expiry(token, 10) == "2026-01-11T00:00:00+00:00"
    assert tokens.effective_expiry({**token, "expires_at": "2026-01-05T00:00:00+00:00"}, 10) == "2026-01-05T00:00:00+00:00"


def test_token_policy_limits_new_and_existing_tokens(make_app):
    """security.api_token_max_days: no se crean sin caducidad ni más largos, y los que ya existen dejan de valer al
    cumplir ese tiempo desde que se crearon (aunque se crearan sin caducidad)."""
    from storageweb.core import tokens
    app = make_app()
    add_user(app, "ana")
    with app.app_context():
        ana = users.get_by_username(get_db(), "ana")
        old_plain, old_id = tokens.create(get_db(), ana, label="viejo", scope="read", days=0)
        get_db().execute("UPDATE api_tokens SET created_at = '2020-01-01T00:00:00+00:00' WHERE id = ?", (old_id,))
        get_db().commit()
    api = app.test_client()
    assert api.get("/f/home/", headers=_bearer(old_plain)).status_code == 200      # sin política: vale

    limited = make_app({"security": {"api_token_max_days": 60}})
    api = limited.test_client()
    assert api.get("/f/home/", headers=_bearer(old_plain)).status_code == 401      # con política: caducado
    client = limited.test_client()
    login(client, "ana")
    page = client.get("/profile/tokens").get_data(as_text=True)
    assert '<option value="60" selected>' in page and 'value="0"' not in page and "60 días" in page
    csrf = get_csrf(client, "/profile/tokens")
    client.post("/profile/tokens", data={"_csrf": csrf, "label": "para siempre", "scope": "read", "days": "0"})
    with limited.app_context():
        names = [t["label"] for t in api_tokens.list_for_user(get_db(), users.get_by_username(get_db(), "ana")["id"])]
    assert "para siempre" not in names                                             # rechazado
    client.post("/profile/tokens", data={"_csrf": csrf, "label": "corto", "scope": "read", "days": "30"})
    with limited.app_context():
        assert any(t["label"] == "corto" for t in api_tokens.list_for_user(get_db(), users.get_by_username(get_db(), "ana")["id"]))
    with limited.app_context():
        assert tokens.rotate(get_db(), users.get_by_username(get_db(), "ana"),
                             api_tokens.get_by_id(get_db(), old_id), 60)[0].startswith("sw_")   # rotar recorta a 60


def test_unused_tokens_alert(make_app):
    from storageweb.core import alerts, tokens
    app = make_app()
    add_user(app, "ana")
    with app.app_context():
        ana = users.get_by_username(get_db(), "ana")
        _plain, token_id = tokens.create(get_db(), ana, label="olvidado", scope="read", days=0)
        get_db().execute("UPDATE api_tokens SET created_at = '2020-01-01T00:00:00+00:00' WHERE id = ?", (token_id,))
        get_db().commit()
        from storageweb.web.context import settings
        found = [a for a in alerts.collect(settings(), app.config["SW"], {}) if a["key"] == "tokens_unused"]
    assert found and found[0]["tone"] == "info"


def test_a_session_ends_after_max_hours_even_if_used(make_app):
    """``session.max_hours``: una sesión dura como mucho eso desde que se inició, aunque no deje de usarse (una cookie
    robada no se mantiene viva para siempre); la tarea de limpieza también las cierra. 0 = sin límite."""
    from storageweb.core import maintenance
    from storageweb.web.context import settings
    from tests.helpers import last_audit

    app = make_app({"session": {"max_hours": 24}})
    client, _csrf = signed_in(app, "ana")
    other, _csrf = signed_in(app, "luis")

    def age(username, hours):
        from storageweb.clock import iso_ago
        with app.app_context():
            get_db().execute("UPDATE sessions SET created_at = ? WHERE user_id = (SELECT id FROM users WHERE "
                             "username = ?)", (iso_ago(hours=hours), username))
            get_db().commit()

    age("ana", 23)
    assert client.get("/f/home/").status_code == 200
    age("ana", 25)
    assert client.get("/f/home/").status_code == 302 and not _sessions(app, "ana")
    assert last_audit(app, "session_closed")["detail"] == "reason=max_age"
    age("luis", 25)
    with app.app_context():
        maintenance.run_task(get_db(), settings(), maintenance.find_task("session_cleanup"))
    assert not _sessions(app, "luis")


def test_without_max_hours_only_inactivity_ends_a_session(make_app):
    app = make_app({"session": {"max_hours": 0}})
    client, _csrf = signed_in(app, "ana")
    with app.app_context():
        get_db().execute("UPDATE sessions SET created_at = '2000-01-01T00:00:00+00:00'")
        get_db().commit()
    assert client.get("/f/home/").status_code == 200



def test_unused_tokens_warning_can_be_tuned_or_turned_off(make_app):
    from storageweb.core import alerts, tokens
    from storageweb.web.context import settings
    for days, expected in ((0, False), (3650, False), (30, True)):
        app = make_app({"security": {"api_token_unused_days": days}})
        add_user(app, f"u{days}")
        with app.app_context():
            user = users.get_by_username(get_db(), f"u{days}")
            _plain, token_id = tokens.create(get_db(), user, label="viejo", scope="read", days=0)
            old = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat(timespec="seconds")
            get_db().execute("UPDATE api_tokens SET created_at = ? WHERE id = ?", (old, token_id))
            get_db().commit()
            found = [a for a in alerts.collect(settings(), app.config["SW"], {}) if a["key"] == "tokens_unused"]
        assert bool(found) is expected, days
