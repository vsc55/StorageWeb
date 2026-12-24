
import io
import re

from storageweb import __version__
from tests.helpers import PASSWORD, add_user, get_csrf, last_audit, login, visible
from tests.sso_helpers import ENTRAID_KEY, entraid_auth, entraid_cfg
from storageweb.web.context import get_db


def test_requires_login(client):
    resp = client.get("/f/home/")
    assert resp.status_code == 302 and "/login" in resp.location


def test_login_page(client):
    html = client.get("/login").get_data(as_text=True)
    assert 'name="username"' in html
    assert "Microsoft" not in visible(html)  # Entra desactivado (el catálogo de textos del JS no cuenta)
    # Solo cuenta local: el formulario a la vista, sin plegar, y la ilustración de serie en el lateral
    assert 'class="login-local"' not in html and "autofocus" in html
    assert "/static/img/login-classic.svg" in html and 'class="public-bar"' not in html
    assert '<use href="#i-logo">' in html and "/branding/favicon.svg?v=" in html   # logo y favicon de serie
    assert "StorageWeb " + __version__ not in html                             # la versión no se enseña sin sesión


def test_default_favicon_follows_the_main_color(make_app):
    app = make_app({"branding": {"primary_color": "#aa3300"}})
    resp = app.test_client().get("/branding/favicon.svg")
    assert resp.mimetype == "image/svg+xml" and 'fill="#aa3300"' in resp.get_data(as_text=True)


def test_with_sso_the_local_account_is_folded(make_app):
    app = make_app({"auth": entraid_auth(**entraid_cfg())})
    add_user(app, "ana")
    client = app.test_client()
    html = client.get("/login?show_page=1").get_data(as_text=True)
    assert html.index(f"/auth/{ENTRAID_KEY}/login") < html.index('name="username"')   # Entra ID primero
    assert "Iniciar sesión con Entra ID" in html                                  # el botón, con su nombre
    assert '<details class="login-local">' in html and "Usar una cuenta local" in html
    assert "autofocus" not in html                                            # el campo está plegado
    # Tras un intento fallido sale desplegado y con el usuario escrito
    html = login(client, "ana", "mal").get_data(as_text=True)
    assert '<details class="login-local" open>' in html and 'value="ana"' in html and "autofocus" in html


def test_custom_sign_in_image(app, admin):
    client, token = admin
    jpeg = b"\xff\xd8\xff" + b"\0" * 64
    resp = client.post("/admin/settings/branding/login-image",
                       data={"_csrf": token, "login_image": (io.BytesIO(jpeg), "foto.jpg")},
                       content_type="multipart/form-data")
    assert resp.status_code == 302
    html = app.test_client().get("/login").get_data(as_text=True)
    assert "/branding/login-image?v=" in html and "/static/img/login-classic.svg" not in html
    assert app.test_client().get("/branding/login-image").data == jpeg           # sin iniciar sesión
    with app.app_context():
        assert get_db().execute("SELECT 1 FROM audit_log WHERE action = 'branding_login_image_updated'").fetchone()
    client.post("/admin/settings/branding/login-image/delete", data={"_csrf": token})
    assert app.test_client().get("/branding/login-image").status_code == 404
    assert "/static/img/login-classic.svg" in app.test_client().get("/login").get_data(as_text=True)


def test_choose_sign_in_illustration(app, admin):
    client, token = admin
    from tests.helpers import page_form
    page = client.get("/admin/settings/appearance").get_data(as_text=True)
    assert page.count('name="branding_login_art"') == 6 and 'value="classic" checked' in page
    data = {**page_form(client, "/admin/settings/appearance"), "branding_login_art": "waves"}
    assert client.post("/admin/settings/appearance", data=data).status_code == 302
    assert "/static/img/login-waves.svg" in app.test_client().get("/login").get_data(as_text=True)
    assert app.test_client().get("/static/img/login-waves.svg").status_code == 200
    html = client.post("/admin/settings/appearance", data={**data, "branding_login_art": "../x"},
                       follow_redirects=True).get_data(as_text=True)
    assert "branding.login_art" in html                                       # valor no válido: no se guarda
    assert "/static/img/login-waves.svg" in app.test_client().get("/login").get_data(as_text=True)
    # Aleatoria: una de las cinco en cada carga
    assert client.post("/admin/settings/appearance", data={**data, "branding_login_art": "random"}).status_code == 302
    seen = set()
    for _ in range(40):
        html = app.test_client().get("/login").get_data(as_text=True)
        seen.add(re.search(r"/static/img/login-(\w+)\.svg", html).group(1))
    assert len(seen) > 1 and seen <= {"classic", "sync", "waves", "mosaic", "layers"}


def test_choose_the_mark_of_unsaved_changes(app, admin):
    """Apariencia → Tema y marca: cómo marcan los formularios un campo cambiado sin guardar (branding.unsaved_mark). De
    serie la etiqueta; lo elegido llega a cada página en <html data-unsaved-mark> (css/admin/04-formularios.css)."""
    from tests.helpers import page_form, stored_settings
    client, _token = admin
    page = client.get("/admin/settings/appearance").get_data(as_text=True)
    assert page.count('name="branding_unsaved_mark"') == 6 and 'data-unsaved-mark="label"' in page
    assert 'name="branding_unsaved_mark" value="label" data-field="branding.unsaved_mark" checked' in page
    form = page_form(client, "/admin/settings/appearance")
    assert client.post("/admin/settings/appearance", data={**form, "branding_unsaved_mark": "undo"}).status_code == 302
    assert stored_settings(app)["branding"]["unsaved_mark"] == "undo"
    assert 'data-unsaved-mark="undo"' in client.get("/admin/settings/general").get_data(as_text=True)
    html = client.post("/admin/settings/appearance", data={**form, "branding_unsaved_mark": "otra"},
                       follow_redirects=True).get_data(as_text=True)
    assert "branding.unsaved_mark" in html and stored_settings(app)["branding"]["unsaved_mark"] == "undo"


def test_choose_the_look_of_the_shared_link_page(app, admin):
    """Apariencia → Página de un enlace compartido: su texto y su fondo (como la entrada, aleatoria, uno o varios de
    los dibujos o su foto propia)."""
    from tests.helpers import page_form, stored_settings
    client, token = admin
    page = client.get("/admin/settings/appearance").get_data(as_text=True)
    assert page.count('name="branding_link_art"') == 5 and page.count('name="branding_link_art_mode"') == 2
    assert page.count('name="branding_link_layout"') == 3 and page.index('name="branding_link_layout"') < page.index('name="branding_link_art"')
    assert page.count('name="branding_link_panel"') == 5 and 'name="branding_link_panel" value="card" data-field="branding.link_panel" checked' in page
    assert 'name="branding_link_layout" value="brand" data-field="branding.link_layout" checked' in page
    assert 'name="branding_link_art_mode" value="login" checked' in page                  # de serie: como la entrada
    form = page_form(client, "/admin/settings/appearance")
    data = {**form, "branding_link_art": ["waves", "mosaic"], "branding_link_layout": "none", "branding_link_panel": "fade"}
    assert client.post("/admin/settings/appearance", data=data).status_code == 302
    saved = stored_settings(app)["branding"]
    assert saved["link_art"] == ["waves", "mosaic"] and saved["link_layout"] == "none" and saved["link_panel"] == "fade"
    html = client.post("/admin/settings/appearance", data={**data, "branding_link_panel": "otro"},
                       follow_redirects=True).get_data(as_text=True)
    assert "branding.link_panel" in html
    random_data = {k: v for k, v in data.items() if k != "branding_link_art"}
    client.post("/admin/settings/appearance", data={**random_data, "branding_link_art_mode": "random"})
    assert stored_settings(app)["branding"]["link_art"] == ["random"]
    client.post("/admin/settings/appearance", data={**random_data, "branding_link_art_mode": "login"})
    assert stored_settings(app)["branding"].get("link_art", []) == []
    html = client.post("/admin/settings/appearance", data={**data, "branding_link_layout": "otro"},
                       follow_redirects=True).get_data(as_text=True)
    assert "branding.link_layout" in html                                     # no válido: no se guarda
    # Su foto propia: subirla la elige como fondo; la página del enlace la sirve
    jpeg = b"\xff\xd8\xff" + b"\0" * 64
    resp = client.post("/admin/settings/branding/link-image",
                       data={"_csrf": token, "link_image": (io.BytesIO(jpeg), "fondo.jpg")},
                       content_type="multipart/form-data")
    assert resp.status_code == 302
    assert "photo" in stored_settings(app)["branding"]["link_art"]
    assert app.test_client().get("/branding/link-image").status_code == 200
    page = client.get("/admin/settings/appearance").get_data(as_text=True)
    assert 'name="branding_link_art" value="photo"' in page and "Quitar tu foto" in page
    client.post("/admin/settings/branding/link-image/delete", data={"_csrf": token})
    assert app.test_client().get("/branding/link-image").status_code == 404


def test_post_without_csrf_rejected(app, client):
    add_user(app, "ana")
    resp = client.post("/login", data={"username": "ana", "password": PASSWORD})
    assert resp.status_code == 400


def test_wrong_password(app, client):
    add_user(app, "ana")
    resp = login(client, "ana", "incorrecta")
    assert resp.status_code == 200
    assert "incorrectos" in resp.get_data(as_text=True)


def test_unknown_user(client):
    resp = login(client, "nadie", "loquesea")
    assert "incorrectos" in resp.get_data(as_text=True)


def test_login_success_and_case_insensitive(app, client):
    add_user(app, "ana")
    resp = login(client, "ANA")
    assert resp.status_code == 302 and resp.location == "/"
    assert client.get("/f/home/").status_code == 200


def test_login_next_redirect_is_safe(app, client):
    add_user(app, "ana")
    assert login(client, "ana", next_url="/f/home/").location == "/f/home/"
    client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
    assert login(client, "ana", next_url="//evil.example").location == "/"
    # El navegador quita tabuladores y saltos de línea: «/<TAB>/evil» sería «//evil» (otro sitio)
    for evil in ("/\t/evil.example", "/\n/evil.example", "/\r/evil.example", " //evil.example", "/x\x00", "/\\evil.example"):
        client.post("/logout", data={"_csrf": get_csrf(client, "/f/home/")})
        assert login(client, "ana", next_url=evil).location == "/", repr(evil)


def test_disabled_user_cannot_login(app, client):
    uid = add_user(app, "ana")
    with app.app_context():
        conn = get_db()
        conn.execute("UPDATE users SET enabled = 0 WHERE id = ?", (uid,))
        conn.commit()
    # Con la contraseña buena se le dice por qué (es esa persona) y no cuenta como intento fallido
    resp = login(client, "ana")
    assert resp.status_code == 302
    assert "Tu cuenta está deshabilitada" in client.get(resp.location).get_data(as_text=True)
    assert last_audit(app, "login_failed")["detail"] == "reason=account_disabled"
    # Con una contraseña mala, como siempre: no se revela nada
    page = login(client, "ana", password="otra-cosa").get_data(as_text=True)
    assert "incorrectos" in page and "desactivada" not in visible(page)   # (el catálogo de textos de JS dice «desactivada»)


def test_disabling_user_kills_session(app, logged):
    client, _ = logged
    with app.app_context():
        conn = get_db()
        conn.execute("UPDATE users SET enabled = 0 WHERE username = 'ana'")
        conn.commit()
    assert client.get("/f/home/").status_code == 302


def test_local_login_can_be_disabled(make_app):
    app = make_app({"auth": {"local": {"enabled": False}, **entraid_auth(**entraid_cfg())}})
    add_user(app, "ana")
    client = app.test_client()
    html = client.get("/login").get_data(as_text=True)
    assert 'name="username"' not in html
    assert client.post("/login", data={"username": "ana", "password": PASSWORD,
                                       "_csrf": get_csrf(client)}).status_code == 200
    assert client.get("/f/home/").status_code == 302


def test_entraid_user_cannot_use_password_form(app, client):
    add_user(app, "juan@contoso.com", password=None, source=ENTRAID_KEY, external_id="oid-1")
    assert "incorrectos" in login(client, "juan@contoso.com", "x").get_data(as_text=True)


def test_logout(logged):
    client, token = logged
    resp = client.post("/logout", data={"_csrf": token})
    assert resp.status_code == 302
    assert client.get("/f/home/").status_code == 302


def test_logout_requires_post(logged):
    client, _ = logged
    assert client.get("/logout").status_code == 405


def test_throttle_blocks_after_failures(make_app):
    app = make_app({"security": {"ip_max_failures": 3}})
    add_user(app, "ana")
    client = app.test_client()
    for _ in range(3):
        login(client, "ana", "mal")
    resp = login(client, "ana")  # contraseña correcta, pero bloqueado
    assert "Demasiados" in resp.get_data(as_text=True)


def test_account_waits_longer_from_many_addresses(make_app, monkeypatch):
    """Contra una cuenta desde muchas IPs: no se bloquea a la primera, cada fallo hace esperar más (y lo que llega
    antes de tiempo ni se mira ni cuenta) y al llegar a security.account_max_failures, bloqueo."""
    from storageweb.core import throttle
    now = [1000.0]
    monkeypatch.setattr(throttle, "_now", lambda: now[0])
    app = make_app({"security": {"account_max_failures": 4, "ip_ban_enabled": False}})
    add_user(app, "ana")

    def attempt(ip, password="mal"):
        client = app.test_client()
        client.environ_base["REMOTE_ADDR"] = ip
        return login(client, "ana", password)
    attempt("10.0.0.1"), attempt("10.0.0.2"), attempt("10.0.0.3")
    page = attempt("10.0.0.4", PASSWORD).get_data(as_text=True)      # la buena, un segundo antes de tiempo
    assert "inténtalo de nuevo en 1 segundo" in page
    now[0] += 1
    assert attempt("10.0.0.5", PASSWORD).status_code == 302          # esperó: entra (y borra la espera)
    for i in range(4):
        now[0] += 60
        attempt(f"10.0.1.{i}")
    now[0] += 60
    assert "Espera unos minutos" in attempt("10.0.2.1", PASSWORD).get_data(as_text=True)  # al cuarto, bloqueada


def test_audit_records_login(app, client):
    add_user(app, "ana")
    login(client, "ana", "mal")
    login(client, "ana")
    with app.app_context():
        actions = [r["action"] for r in get_db().execute("SELECT action FROM audit_log ORDER BY id")]
    assert actions == ["login_failed", "login"]


def test_security_headers(client):
    resp = client.get("/login")
    assert "default-src 'self'" in resp.headers["Content-Security-Policy"]
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


def test_hidden_until_the_page_is_ready(client):
    """La página va oculta hasta que tiene sus estilos y sus scripts (sin verla un momento sin estilos o a medio
    montar): el único estilo en línea, permitido por la CSP por su huella exacta; js/ready.js, el último script, la
    enseña."""
    import base64
    import hashlib
    import re

    resp = client.get("/login")
    html = resp.get_data(as_text=True)
    styles = re.findall(r"<style>(.*?)</style>", html, re.S)
    assert len(styles) == 1 and "html:not(.sw-ready){opacity:0" in styles[0]
    digest = base64.b64encode(hashlib.sha256(styles[0].encode()).digest()).decode()
    assert f"style-src 'self' 'sha256-{digest}';" in resp.headers["Content-Security-Policy"]
    assert html.index("<style>") < html.index("css/base.css")
    scripts = re.findall(r'<script src="([^"]+)"', html)
    assert scripts[-1].split("?")[0].endswith("/js/ready.js")    # con su versión (?v=, web/static_files.py)
    assert client.get(scripts[-1]).status_code == 200



def test_session_cookie_flags(make_app):
    app = make_app({"session": {"cookie_secure": True}})
    add_user(app, "ana")
    client = app.test_client()
    resp = login(client, "ana")
    cookie = resp.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=Lax" in cookie


def test_healthz_without_login(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok"}


def test_healthz_says_restoring_without_failing_while_a_backup_is_restored(client):
    """Mientras se restaura una copia, la web contesta 503, pero /healthz no: un 503 haría que un orquestador
    reiniciara el contenedor a mitad de la restauración."""
    from storageweb.core import backups
    backups.RESTORING.set()
    try:
        resp = client.get("/healthz")
        assert resp.status_code == 200 and resp.get_json() == {"status": "restoring"}
        assert client.get("/login").status_code == 503
    finally:
        backups.RESTORING.clear()
    assert client.get("/healthz").get_json() == {"status": "ok"}
