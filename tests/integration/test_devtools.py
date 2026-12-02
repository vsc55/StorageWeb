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
    devtools.uninstall()                  # lo que cambió fuera de la aplicación: los envíos, el reloj, los avisos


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
    [repeated] = summary["repeated"]
    assert repeated["times"] == devtools.REPEATED and repeated["sql"] == "SELECT COUNT(*) FROM users"
    assert repeated["where"] == []        # solo el código de StorageWeb (no este test, ni la conexión cronometrada)
    # De dónde sale: el fichero y la línea del repositorio que la pidió (para abrirlo en VS Code)
    from storageweb.db.repositories import users
    with dev_app.test_request_context("/"):
        conn = get_db()                   # abrir la conexión ya hace consultas (las de web/context.py)
        devtools._start()
        users.list_all(conn)
        query = g.sw_dev["sql"][0]
    assert query["where"][0]["at"].startswith("db/repositories/users.py:") and query["where"][0]["fn"] == "list_all"
    assert query["where"][0]["file"].endswith("users.py") and query["where"][0]["line"] > 0


def test_repeated_query_lists_each_place_it_came_from(dev_app):
    from flask import g
    from storageweb.db.repositories import api_tokens, users
    from storageweb.web.context import get_db
    with dev_app.test_request_context("/"):
        conn = get_db()
        devtools._start()
        for _ in range(2):
            users.list_all(conn)
        api_tokens.list_for_user(conn, 1)
        api_tokens.list_for_user(conn, 1)
        api_tokens.list_for_user(conn, 1)
        summary = devtools._summary(g.sw_dev)
    [tokens] = [r for r in summary["repeated"] if "api_tokens" in r["sql"]]
    assert tokens["times"] == 3 and sum(o["times"] for o in tokens["origins"]) == 3
    assert all(o["where"][0]["fn"] == "list_for_user" for o in tokens["origins"])


def test_home_reads_the_tokens_once(dev_app):
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    login(client, "root")
    server = _info(client.get("/home").get_data(as_text=True))["server"]
    assert len([q for q in server["sql"] if "FROM api_tokens WHERE user_id" in q["sql"]]) == 1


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


LOCAL = {"REMOTE_ADDR": "127.0.0.1"}


def _post(client, path: str, body: dict | None = None):
    from tests.helpers import get_csrf
    return client.post(path, json=body or {}, environ_base=LOCAL, headers={"X-CSRF-Token": get_csrf(client)})


def test_templates_marked_view_source_and_files(dev_app):
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    login(client, "root")
    html = client.get("/admin/settings/general").get_data(as_text=True)
    assert html.lstrip().lower().startswith("<!doctype")         # nada antes del doctype (modo de compatibilidad)
    assert "<!--sw-tpl admin/settings/general.html#section-->" in html   # el bloque, con la plantilla que lo pinta
    assert html.count("<!--sw-tpl ") == html.count("<!--/sw-tpl ")
    assert "<title><!--" not in html                               # un texto (el título) no lleva marcas
    server = _info(html)["server"]
    assert server["view_source"]["file"].endswith(".py") and server["view_source"]["line"] > 0
    assert server["template_files"]["base.html"].endswith("base.html")


def test_view_as_a_role_or_a_person_only_for_admins(dev_app):
    add_user(dev_app, "root", role="admin")
    ana = add_user(dev_app, "ana", role="user")
    client = dev_app.test_client()
    login(client, "root")
    assert client.get("/admin/users").status_code == 200
    as_user = client.get("/home?_as=role:user")
    assert _info(as_user.get_data(as_text=True))["server"]["view_as"]["real"] == "root"
    assert client.get("/admin/users").status_code == 403          # como el rol «user», sin la administración
    client.get("/home?_as=off")
    assert client.get("/admin/users").status_code == 200
    from tests.helpers import U
    page = client.get(f"/home?_as=user:{U(ana)}").get_data(as_text=True)
    assert _info(page)["server"]["view_as"]["label"] == "ana"
    client.get("/home?_as=off")
    # Quien no es administrador no puede hacerse pasar por nadie
    other = dev_app.test_client()
    login(other, "ana")
    other.get("/home?_as=role:admin")
    assert other.get("/admin/users").status_code == 403


def test_outbox_keeps_what_would_be_sent(dev_app):
    from storageweb.core.notify import channels
    cfg = {"notifications": {"telegram": {"chats": ["42"]}}}
    answer = channels.send_email(cfg, ["ana@example.com"], "Asunto", "texto", "<p>hola</p>")
    assert "no se envió" in answer
    channels.send_telegram(cfg, ["uno"], silent=True)
    client = dev_app.test_client()
    box = client.get("/_dev/outbox", environ_base=LOCAL).get_json()
    mail, tg = box["messages"][-2:]
    assert mail["channel"] == "email" and mail["to"] == ["ana@example.com"] and mail["has_html"] and "html" not in mail
    assert tg["channel"] == "telegram" and tg["to"] == ["42"] and tg["texts"] == ["uno"] and tg["silent"]
    shown = client.get(f"/_dev/outbox/{mail['id']}", environ_base=LOCAL)
    assert shown.get_data(as_text=True) == "<p>hola</p>" and "default-src 'none'" in shown.headers["Content-Security-Policy"]
    assert client.get(f"/_dev/outbox/{tg['id']}", environ_base=LOCAL).status_code == 404     # sin HTML
    assert _post(client, "/_dev/outbox/capture", {"on": False}).get_json() == {"capture": False}
    assert _post(client, "/_dev/outbox/clear").status_code == 200
    assert client.get("/_dev/outbox", environ_base=LOCAL).get_json()["messages"] == []


def test_uninstall_puts_the_real_senders_back(dev_app):
    from storageweb.core.notify import channels
    assert channels.send_email.__name__ == "send"                 # el envoltorio del correo de prueba
    devtools.uninstall()
    assert channels.send_email.__name__ == "send_email"


def test_simulate_slowness_or_a_failure(dev_app):
    client = dev_app.test_client()
    assert _post(client, "/_dev/simulate", {"status": 503, "times": 1}).get_json()["simulate"]["times"] == 1
    assert client.get("/_dev/outbox", environ_base=LOCAL).status_code == 200    # las del panel, no
    assert client.get("/login").status_code == 503
    assert client.get("/login").status_code == 200                # solo la siguiente


def test_clock_moves_forward_and_back(dev_app):
    from storageweb import clock
    client = dev_app.test_client()
    before = clock.utcnow()
    assert _post(client, "/_dev/clock", {"days": 7}).get_json()["days"] == 7
    assert (clock.utcnow() - before).days in (6, 7)
    assert _post(client, "/_dev/clock", {"days": 0}).get_json()["days"] == 0
    assert (clock.utcnow() - before).days == 0


def test_background_and_caches(dev_app):
    client = dev_app.test_client()
    bg = client.get("/_dev/background", environ_base=LOCAL).get_json()
    assert "running" in bg["scheduler"] and any(t["name"] == "link_cleanup" for t in bg["tasks"])
    caches = client.get("/_dev/caches", environ_base=LOCAL).get_json()["caches"]
    assert any(c["name"] == "Traducciones" for c in caches)
    cleared = _post(client, "/_dev/caches/clear").get_json()["caches"]
    assert next(c for c in cleared if c["name"] == "Traducciones")["size"] == "0"


def test_nothing_without_dev(make_app):
    app = make_app()
    devtools.init_devtools(app)            # sin app.debug, no hace nada
    client = app.test_client()
    assert "X-SW-Debug" not in client.get("/login").headers
    assert client.get("/_dev/requests").status_code == 404
