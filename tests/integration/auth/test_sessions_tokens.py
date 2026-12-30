"""Sesiones en el servidor y tokens de API personales."""
import io
import re
from datetime import datetime, timedelta, timezone

import pytest

from storageweb.db.repositories import api_tokens, audit, sessions, users
from storageweb.clock import iso_ago
from storageweb.web.context import get_db
from tests.helpers import PASSWORD, U, add_user, get_csrf, login, signed_in, visible
from tests.other_engine import LAST_ENTRY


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


EDGE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Mobile/15E148 Safari/604.1"
PAGE = "/admin/settings/sessions"


def _open(app, session_id, username, agent=EDGE, ip="192.0.2.7", *, started=1.0, used=0.0, login_detail=None):
    """Una sesión abierta hace ``started`` horas y usada hace ``used``, con su entrada en la auditoría (``login_detail``)."""
    with app.app_context():
        conn = get_db()
        user = users.get_by_username(conn, username)
        sessions.create(conn, session_id, user["id"], ip, agent)
        conn.execute("UPDATE sessions SET created_at = ?, last_seen_at = ? WHERE id = ?",
                     (iso_ago(minutes=started * 60), iso_ago(minutes=used * 60), session_id))
        if login_detail is not None:
            audit.log(conn, "login", None, username=username, ip=ip, detail=login_detail)
            conn.execute(f"UPDATE audit_log SET at = ? WHERE id = {LAST_ENTRY}", (iso_ago(minutes=started * 60),))
        conn.commit()


def test_what_the_page_says_of_each_session(app, admin):
    """Su estado, cuándo terminará (sin actividad o por lo más que dura, lo antes) y cómo inició sesión, de la auditoría."""
    from storageweb.core.sessions import page
    for name in ("ana", "beto"):
        add_user(app, name)
    _open(app, "s-ana", "ana", started=2, used=0, login_detail="method=local mfa=totp")
    _open(app, "s-ana-2", "ana", IPHONE, "203.0.113.5", started=23, used=3)
    _open(app, "s-beto", "beto", started=30, used=9)
    cfg = {"session": {"idle_hours": 8, "max_hours": 24}, "timezone": "UTC"}
    with app.app_context():
        found = {s["id"]: s for s in page.rows(get_db(), cfg)}
        every = page.figures(list(found.values()), cfg, None)
        now = page.overview(get_db(), cfg, "7d", list(found.values()))
    ana, phone, beto = found["s-ana"], found["s-ana-2"], found["s-beto"]
    assert (ana["state"], ana["browser"], ana["method"], ana["mfa"]) == ("online", "Edge · Windows", "local", "yes")
    assert ana["ends_at"][:16] == iso_ago(hours=-8)[:16] and ana["ends_by"] == "idle"       # 8 horas después de usarla
    assert (phone["state"], phone["browser"], phone["method"], phone["mfa"]) == ("recent", "Safari · iOS", "", None)
    assert phone["ends_at"][:16] == iso_ago(hours=-1)[:16] and phone["ends_by"] == "max"    # le queda una de las 24
    assert beto["state"] == "expired"
    assert every["by_person"][ana["user_id"]] == 2 and every["most"] == {"label": "ana", "count": 2} and every["idle_count"] == 2
    assert [c["hours"] for c in every["idle_choices"]] == [1, 4] and every["idle_choices"][0]["count"] == 2
    assert now["totals"]["sessions"] >= 1 and {b["label"] for b in now["browsers"]} >= {"Edge · Windows", "Safari · iOS"}
    line = next(it for day in now["timeline"] for it in day["items"] if it["row"]["username"] == "ana")
    assert (line["kind"], line["method"], line["mfa"], line["browser"]) == ("login", "local", "yes", "Edge · Windows")


def test_sessions_and_tokens_in_three_tabs(app, admin):
    """Ahora, Sesiones y Tokens: buscar, por persona, ordenar en el servidor y el filtro de los tokens, cada lista lo suyo."""
    from storageweb.core import tokens
    client, _token = admin
    for name in ("ana", "beto"):
        add_user(app, name)
    _open(app, "s-ana", "ana", login_detail="method=local mfa=totp")
    _open(app, "s-ana-2", "ana", IPHONE, "203.0.113.5", used=2)
    _open(app, "s-beto", "beto", ip="198.51.100.9", used=1)
    with app.app_context():
        conn = get_db()
        for who, label in (("ana", "copias"), ("beto", "Visual Studio Code (PC-BETO)")):
            tokens.create(conn, users.get_by_username(conn, who), label=label, scope="read", days=30)

    def tables(query=""):
        html = client.get(f"{PAGE}?{query}").get_data(as_text=True)
        return html, html.split('id="sessions-open"')[1].split('id="sessions-tokens"')[0], html.split('id="sessions-tokens"')[1]
    html, opened, listed = tables()
    assert [html.index(f'data-tab-key="{key}"') for key in ("now", "sessions", "tokens")] == sorted(
        html.index(f'data-tab-key="{key}"') for key in ("now", "sessions", "tokens"))
    assert "sessions-close &lt;usuario&gt; o --all" in opened               # escapado: si no, el navegador se lo come
    assert "4 sesiones abiertas" in visible(html) and "Quién está conectado" in visible(html)
    assert opened.index('value="s-ana"') < opened.index('value="s-beto"') < opened.index('value="s-ana-2"')    # la última, primero
    assert "Seguridad → Inicio de sesión" in visible(opened)
    # La ficha de cada una: cómo inició sesión, por qué terminará y las otras de esa persona
    def detail_of(session_id):
        cell = opened.split(f'data-key="detail-{session_id}"')[1].split("<td", 1)[1].split("</tr>")[0]
        return " ".join(re.sub(r"<[^>]+>", " ", "<td" + cell).split())
    detail = detail_of("s-ana")
    assert "Cómo inició sesión Local con verificación en dos pasos" in detail and "si no hace nada más" in detail
    assert "Sus otras sesiones Safari · iOS" in detail and "Cerrar sus 2 sesiones" in detail
    assert "es la única que tiene abierta" in detail_of("s-beto")
    assert "copias" in listed and "PC-BETO" in listed and "Seguridad → API y WebDAV" in visible(listed)
    # Buscar en una no toca la otra; ordenar, tampoco
    _html, opened, listed = tables("sessions_q=203.0.113&tab=sessions")
    assert 'value="s-ana-2"' in opened and 'value="s-beto"' not in opened and "PC-BETO" in listed
    _html, opened, _listed = tables("sessions_sort=ip&sessions_order=asc")
    assert opened.index('value="s-ana"') < opened.index('value="s-beto"') < opened.index('value="s-ana-2"')
    assert "Ninguna sesión coincide" in visible(tables("sessions_q=zzz")[1])
    # Los tokens, por para qué son
    assert "copias" not in tables("tokens_kind=vscode")[2] and "PC-BETO" in tables("tokens_kind=vscode")[2]
    tables("tokens_kind=all")
    # Por persona: cada una con lo suyo debajo y «Cerrar las 2» de quien tiene varias; se recuerda
    _html, opened, listed = tables("sessions_view=people")
    assert opened.count('class="people-group"') == 3 and "2 sesiones · 1 token" in visible(opened) and "Cerrar las 2" in visible(opened)
    assert 'class="people-group"' in tables()[1] and 'class="people-group"' not in listed
    assert 'class="people-group"' in tables("tokens_view=people&sessions_view=list")[2]


def test_session_actions_answer_without_reloading(app, admin):
    """Con JavaScript, cada acción contesta en JSON y la página renueva sus partes; una sesión que ya no está lo dice."""
    client, token = admin
    add_user(app, "ana")
    _open(app, "s-ana", "ana")
    h = {"Accept": "application/json", "X-CSRF-Token": token}
    got = client.post(f"{PAGE}/s-ana/close", headers=h).get_json()
    assert got["ok"] and got["message"] == "Sesión cerrada." and _sessions(app, "ana") == []
    assert client.post(f"{PAGE}/s-ana/close", headers=h).get_json()["message"] == "Esa sesión ya estaba cerrada."
    got = client.post(f"{PAGE}/close-selected", headers=h)
    assert got.get_json()["ok"] is False and got.get_json()["message"] == "Selecciona al menos una sesión."


def test_an_open_or_closed_session_is_a_change(app):
    """La página se pone al día sola: abrir y cerrar una sesión cuentan como cambio; usarla, no."""
    from storageweb import changes
    add_user(app, "ana")
    ids = [changes.watch_id(changes.SESSIONS)]
    seen = [changes.version(ids)]
    _open(app, "s-ana", "ana")
    seen.append(changes.version(ids))
    with app.app_context():
        sessions.delete(get_db(), "s-ana")
    seen.append(changes.version(ids))
    assert len(set(seen)) == 3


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
        ana = users.get_by_username(get_db(), "ana")
        with pytest.raises(tokens.TokenError):                                     # uno que ya no vale no se renueva
            tokens.rotate(get_db(), ana, api_tokens.get_by_id(get_db(), old_id), 60)
        get_db().execute("UPDATE api_tokens SET created_at = ? WHERE id = ?", (iso_ago(days=5), old_id))
        _plain, new_id = tokens.rotate(get_db(), ana, api_tokens.get_by_id(get_db(), old_id), 60)
        assert tokens.original_days(api_tokens.get_by_id(get_db(), new_id)) in (30, 90)          # rotar recorta a 60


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
