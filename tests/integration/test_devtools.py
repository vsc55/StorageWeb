"""Las herramientas de desarrollo del servidor (web/devtools.py): solo con «serve --dev». Lo que recogen de cada
petición para el panel de debug.js."""
from __future__ import annotations

import json

import pytest

from storageweb.web import devtools
from tests.helpers import add_user, login


@pytest.fixture
def dev_app(make_app):
    app = make_app({"default_locale": "es"})
    app.debug = True                      # como serve --dev, antes de la primera petición
    devtools.init_devtools(app)
    yield app
    app.debug = False


def _info(html: str) -> dict:
    start = html.index('id="sw-debug">') + len('id="sw-debug">')
    return json.loads(html[start:html.index("</script>", start)])


def _recent(client) -> list[dict]:
    answer = client.get("/_dev/requests", environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert answer.status_code == 200
    return answer.get_json()["requests"]


def test_each_request_with_its_sql_templates_and_what_it_left(dev_app):
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    page = client.get("/login")
    assert page.headers["X-SW-Debug"].isdigit()
    server = _info(page.get_data(as_text=True))["server"]
    assert server["sql_count"] == len(server["sql"]) > 0 and all("ms" in q and "params" in q for q in server["sql"])
    assert any(t["name"] == "login.html" for t in server["templates"])
    # Un envío que redirige: su auditoría queda en las peticiones recientes, no en la página siguiente
    login(client, "root")
    posted = [r for r in _recent(client) if r["method"] == "POST" and r["path"].startswith("/login")]
    assert posted and posted[-1]["status"] == 302 and "login" in [a["action"] for a in posted[-1]["audit"]]
    assert posted[-1]["render_ms"] == 0 and posted[-1]["sql_ms"] >= 0


def test_repeated_queries_are_counted(dev_app):
    from flask import g
    from storageweb.web.context import get_db
    with dev_app.test_request_context("/"):
        devtools._start()
        for _ in range(devtools.REPEATED):
            get_db().execute("SELECT COUNT(*) FROM users").fetchone()
        summary = devtools._summary(g.sw_dev)
    assert summary["repeated"] == [{"times": devtools.REPEATED, "sql": "SELECT COUNT(*) FROM users"}]


def test_only_from_this_machine(dev_app):
    client = dev_app.test_client()
    assert client.get("/_dev/requests", environ_base={"REMOTE_ADDR": "192.0.2.10"}).status_code == 403


def test_session_masked_settings_with_origin_view_as_language_and_untranslated(dev_app):
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    login(client, "root")
    with client.session_transaction() as s:
        s["telegram_link"] = {"code": "secreto"}
        s["mfa_proof"] = "x"
    page = client.get("/admin/settings/general")
    server = _info(page.get_data(as_text=True))["server"]
    assert server["session"]["_csrf"] if "_csrf" in server["session"] else True
    assert server["session"]["telegram_link"] != "••••" and "secreto" in str(server["session"]["telegram_link"])
    assert server["session"]["mfa_proof"] == "••••" and server["session"].get("csrf_token", "••••") == "••••"
    assert server["session"]["sid"] == "••••"                    # el identificador de la sesión, tapado
    rows = {r["path"]: r for r in server["settings"]}
    assert "app_name" in rows and rows["app_name"]["origin"] in ("default", "web", "file", "env")
    # Ver como: otro idioma sin tocar la configuración (y se recuerda hasta quitarlo)
    english = client.get("/admin/settings/general?_lang=en").get_data(as_text=True)
    assert 'lang="en"' in english and _info(english)["server"]["view_as_lang"] == "en"
    assert 'lang="en"' in client.get("/admin/settings/general").get_data(as_text=True)
    assert 'lang="es"' in client.get("/admin/settings/general?_lang=off").get_data(as_text=True)
    # Un texto que no está en el catálogo
    from flask import g
    from storageweb import i18n
    with dev_app.test_request_context("/"):
        devtools._start()
        token = i18n.set_locale("es")
        i18n.gettext("A text nobody translated yet")
        i18n.gettext("Save")
        i18n.reset_locale(token)
        assert g.sw_dev["untranslated"] == ["A text nobody translated yet"]


def test_nothing_without_dev(make_app):
    app = make_app()
    devtools.init_devtools(app)            # sin app.debug, no hace nada
    client = app.test_client()
    assert "X-SW-Debug" not in client.get("/login").headers
    assert client.get("/_dev/requests").status_code == 404
