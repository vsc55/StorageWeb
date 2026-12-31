"""Las herramientas de desarrollo del servidor (web/devtools/): solo con «serve --dev». Lo que recogen de cada
petición para el panel de debug.js."""
from __future__ import annotations

import json
import re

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
    assert page.headers["X-StorageWeb-Debug"].isdigit()
    server = _info(page.get_data(as_text=True))["server"]
    assert server["sql_count"] == len(server["sql"]) > 0 and all("ms" in q and "params" in q for q in server["sql"])
    assert any(t["name"] == "auth/login.html" for t in server["templates"])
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
    assert query["where"][0]["place"].startswith("db/repositories/users.py:") and query["where"][0]["fn"] == "list_all"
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
    # por cómo empieza: el panel recorta las consultas largas, y el FROM de esta se queda fuera
    [tokens] = [r for r in summary["repeated"] if r["sql"].startswith("SELECT t.id, t.user_id,")]
    assert tokens["times"] == 3 and sum(o["times"] for o in tokens["origins"]) == 3
    assert all(o["where"][0]["fn"] == "list_for_user" for o in tokens["origins"])


def test_home_reads_the_tokens_once(dev_app):
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    login(client, "root")
    server = _info(client.get("/home").get_data(as_text=True))["server"]
    # por cómo empieza: el panel recorta las consultas largas, y el WHERE de esta se queda fuera
    assert len([q for q in server["sql"] if q["sql"].startswith("SELECT t.id, t.user_id,")]) == 1


def test_only_from_this_machine(dev_app):
    client = dev_app.test_client()
    assert client.get("/_dev/requests", environ_base={"REMOTE_ADDR": "192.0.2.10"}).status_code == 403


def test_session_masked_settings_with_origin_view_as_language_and_untranslated(dev_app):
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    login(client, "root")
    with client.session_transaction() as s:
        s["telegram_link"] = {"code": "secreto"}
        s["telegram_check"] = {"results": [{"key": "token", "ok": True, "message": "El bot responde."}]}
        s["new_secret:entra"] = 1796155779.38                  # cuándo se creó: un número, no un secreto
        s["mfa_proof"] = "x"
    page = client.get("/admin/settings/general")
    server = _info(page.get_data(as_text=True))["server"]
    assert server["session"]["_csrf"] if "_csrf" in server["session"] else True
    # con su forma (el árbol del panel), y tapado lo secreto a cualquier nivel: aquí, el código de un solo uso
    assert server["session"]["telegram_link"] == {"code": "••••"}
    # «key» sola es el identificador de algo (aquí, de una comprobación): no se tapa
    assert server["session"]["telegram_check"]["results"][0]["key"] == "token"
    assert server["session"]["new_secret:entra"] == 1796155779.38
    assert server["session"]["mfa_proof"] == "••••" and server["session"].get("csrf_token", "••••") == "••••"
    assert server["session"]["session_id"] == "••••"                    # el identificador de la sesión, tapado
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
    """Como el panel: con el token CSRF de la página (con sesión, el de /home; sin ella, el de /login)."""
    from tests.helpers import csrf_from
    page = client.get("/home")
    if page.status_code != 200:
        page = client.get("/login")
    return client.post(path, json=body or {}, environ_base=LOCAL,
                       headers={"X-CSRF-Token": csrf_from(page.get_data(as_text=True))})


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
    assert client.get("/admin/users/list").status_code == 200
    as_user = client.get("/home?_as=role:user")
    assert _info(as_user.get_data(as_text=True))["server"]["view_as"]["real"] == "root"
    assert client.get("/admin/users/list").status_code == 403          # como el rol «user», sin la administración
    client.get("/home?_as=off")
    assert client.get("/admin/users/list").status_code == 200
    from tests.helpers import U
    page = client.get(f"/home?_as=user:{U(ana)}").get_data(as_text=True)
    assert _info(page)["server"]["view_as"]["label"] == "ana"
    client.get("/home?_as=off")
    # Quien no es administrador no puede hacerse pasar por nadie
    other = dev_app.test_client()
    login(other, "ana")
    other.get("/home?_as=role:admin")
    assert other.get("/admin/users/list").status_code == 403


def test_outbox_keeps_what_would_be_sent(dev_app):
    from storageweb.core.notifications import channels
    cfg = {"notifications": {"telegram": {"chats": ["42"]}}}
    answer = channels.send_email(cfg, ["ana@example.com"], "Asunto", "texto", "<p>hola</p>")
    assert answer.startswith("ana@example.com (desarrollo: no se envió")     # a quién iba, y que no salió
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
    from storageweb.core.notifications import channels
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


def test_explain_tells_a_full_scan_from_an_index(dev_app):
    client = dev_app.test_client()
    scan = _post(client, "/_dev/explain", {"sql": "SELECT * FROM users WHERE display_name = ?"}).get_json()
    assert scan["full_scans"] == 1 and re.match("SCAN users|Seq Scan on users|ALL on users", scan["plan"][0]["detail"])
    found = _post(client, "/_dev/explain", {"sql": "SELECT * FROM users WHERE id = :id"}).get_json()
    assert found["full_scans"] == 0 and not re.match("SCAN|Seq|ALL", found["plan"][0]["detail"])
    assert "error" in _post(client, "/_dev/explain", {"sql": "SELECT * FROM nothing_here"}).get_json()   # 200: el error, dentro


def test_console_only_reads(dev_app):
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    answer = _post(client, "/_dev/sql", {"sql": "SELECT username, role FROM users"}).get_json()
    assert answer["columns"] == ["username", "role"] and ["root", "admin"] in answer["rows"]
    assert "error" in _post(client, "/_dev/sql", {"sql": "DELETE FROM users"}).get_json()
    assert "error" in _post(client, "/_dev/sql", {"sql": "ATTACH DATABASE 'x.db' AS x"}).get_json()
    assert "error" in _post(client, "/_dev/sql", {"sql": "SELECT 1; SELECT 2"}).get_json()
    assert _post(client, "/_dev/sql", {"sql": "SELECT COUNT(*) FROM users"}).get_json()["rows"] == [[1]]
    # El índice de Buscar está en otro archivo: se lee como si fuera el mismo, y tampoco se cambia
    assert _post(client, "/_dev/sql", {"sql": "SELECT COUNT(*) FROM finder_files"}).get_json()["rows"] == [[0]]
    assert "error" in _post(client, "/_dev/sql", {"sql": "INSERT INTO finder_folders (place, rel) VALUES ('x', '')"}).get_json()


def test_profile_of_one_request(dev_app):
    client = dev_app.test_client()
    page = client.get("/login?_profile=1")
    server = _info(page.get_data(as_text=True))["server"]
    assert server["profiling"] and server["request_id"] == int(page.headers["X-StorageWeb-Debug"])
    record = client.get(f"/_dev/requests/{server['request_id']}", environ_base=LOCAL).get_json()
    ours = [r for r in record["profile"] if r["ours"]]
    assert ours and all(r["file"].endswith((".py", ".html")) and r["total_ms"] >= 0 for r in ours)   # .html: la plantilla compilada
    assert not _info(client.get("/login").get_data(as_text=True))["server"]["profiling"]


def test_an_uncaught_error_is_kept_with_its_trace(dev_app):
    def boom():
        raise RuntimeError("se rompió")
    dev_app.add_url_rule("/_boom", "boom", boom)
    client = dev_app.test_client()
    with pytest.raises(RuntimeError):            # en desarrollo Flask lo deja pasar (al depurador)
        client.get("/_boom")
    [record] = [r for r in _recent(client) if r["path"] == "/_boom"]
    assert record["status"] == 500 and record["error"]["type"] == "RuntimeError"
    assert record["error"]["message"] == "se rompió"
    assert record["error"]["frames"][-1]["fn"] == "boom" and record["error"]["frames"][-1]["line"] > 0


def test_pseudo_language_changes_every_translated_text(dev_app):
    from storageweb import i18n
    assert i18n.pseudo("Save %(name)s <b>now</b>") == "[Šàvé %(name)s <b>ñõw</b> ~~~~~~~~]"
    client = dev_app.test_client()
    page = client.get("/login?_lang=pseudo").get_data(as_text=True)
    assert 'lang="en"' in page and "[Šîĝñ îñ" in page
    assert _info(page)["server"]["view_as_lang"] == "pseudo"
    assert "[" not in i18n.gettext("Sign in")         # fuera de la petición, el texto de siempre
    assert "[Šîĝñ" not in client.get("/login?_lang=off").get_data(as_text=True)


def test_template_context_css_version_and_a_sample_notification(dev_app):
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    login(client, "root")
    server = _info(client.get("/admin/users/list").get_data(as_text=True))["server"]
    # La página solo trae cuántas variables recibe cada plantilla; las variables, al pedirlas
    assert server["contexts"]["admin/users/list.html"] > 0
    url = f"/_dev/contexts/{server['request_id']}?name=admin/users/list.html"
    context = client.get(url, environ_base=LOCAL).get_json()["vars"]
    assert isinstance(context["users"], list) and context["users"][0]["username"] == "root"     # con su forma
    assert client.get(f"/_dev/contexts/{server['request_id']}?name=nope", environ_base=LOCAL).status_code == 404
    assert client.get("/_dev/css-version", environ_base=LOCAL).get_json()["version"] > 0
    events = client.get("/_dev/notify", environ_base=LOCAL).get_json()["events"]
    assert any(e["key"] == "user_created" for e in events)
    client = dev_app.test_client()                  # el panel manda los POST con el token CSRF de la página
    _post(client, "/_dev/outbox/clear")
    sent = _post(client, "/_dev/notify", {"event": "user_created"}).get_json()
    assert "email" in sent["done"] and "webhook" in sent["done"]
    box = client.get("/_dev/outbox", environ_base=LOCAL).get_json()["messages"]
    assert {m["channel"] for m in box} >= {"email", "webhook"}
    assert _post(client, "/_dev/notify", {"event": "nope"}).status_code == 404
    _post(client, "/_dev/outbox/capture", {"on": False})
    assert _post(client, "/_dev/notify", {"event": "user_created"}).status_code == 409


def test_reveal_what_is_masked_only_with_the_terminal_code(dev_app):
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    login(client, "root")
    with client.session_transaction() as s:
        s["telegram_link"] = {"code": "secreto-123"}
    ask = {"source": "session", "path": "telegram_link.code"}
    assert _post(client, "/_dev/reveal", ask).get_json() == {"locked": True}            # sin desbloquear, nada
    assert _post(client, "/_dev/unlock", {"code": "no-es"}).status_code == 403
    code = devtools.unmask_code()
    from werkzeug.debug import get_pin_and_cookie_name
    assert code == get_pin_and_cookie_name(dev_app)[0]             # el «Debugger PIN» de Werkzeug
    until = _post(client, "/_dev/unlock", {"code": code.upper()}).get_json()["until"]   # sin distinguir mayúsculas
    assert until > 0
    assert _post(client, "/_dev/reveal", ask).get_json() == {"value": "secreto-123"}
    assert _post(client, "/_dev/reveal", {"source": "session", "path": "nada.de.esto"}).status_code == 404
    assert _post(client, "/_dev/reveal", {"source": "otra", "path": "x"}).status_code == 400
    page = _info(client.get("/admin/settings/general").get_data(as_text=True))["server"]
    assert page["dev"]["unmasked_until"] == until and page["session"]["telegram_link"] == {"code": "••••"}  # la página, tapada
    _post(client, "/_dev/lock")
    assert _post(client, "/_dev/reveal", ask).get_json() == {"locked": True}
    # Cinco códigos mal seguidos: a esperar (aunque el sexto sea el bueno)
    for _ in range(devtools.UNLOCK_TRIES):
        _post(client, "/_dev/unlock", {"code": "mal"})
    assert _post(client, "/_dev/unlock", {"code": code}).status_code == 429


def test_the_session_id_is_nowhere_in_the_page(dev_app):
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    login(client, "root")
    with client.session_transaction() as s:
        sid = s["session_id"]
    html = client.get("/admin/users/list").get_data(as_text=True)
    server = _info(html)["server"]
    asked = [q for q in server["sql"] if "FROM sessions" in q["sql"]]
    assert asked and all(set(eval(q["params"])) <= {"••••"} for q in asked)   # noqa: S307 (repr de una tupla)
    assert sid not in html                       # ni en la sesión, ni en los parámetros de las consultas
    record = [r for r in _recent(client) if r["path"].startswith("/admin/users/list")][-1]
    assert sid not in json.dumps(record)


def test_own_code_when_the_werkzeug_pin_is_off(dev_app, monkeypatch, capsys):
    monkeypatch.setenv("WERKZEUG_DEBUG_PIN", "off")
    code = devtools._unlock_code(dev_app)
    assert len(code) == 7 and code[3] == "-" and code in capsys.readouterr().out    # en la terminal


def test_live_pages_state_and_simulated_change(dev_app):
    from storageweb import changes
    client = dev_app.test_client()
    ident = changes.watch_id("folder|local|x|")
    before = client.get("/_dev/live", query_string={"id": ident}, environ_base=LOCAL).get_json()
    assert before["ids"][ident] == {"seq": None, "scanned_ago": None} and before["boot"] == changes.BOOT
    bumped = _post(client, "/_dev/live/bump", {"ids": [ident]}).get_json()
    assert bumped["ids"][ident]["seq"] == bumped["seq"] > 0
    assert changes.version([ident]).endswith(f"-{bumped['seq']}")      # la página que lo mira se pondrá al día
    assert _post(client, "/_dev/live/rescan", {"ids": [ident]}).status_code == 200


def test_nothing_without_dev(make_app):
    app = make_app()
    devtools.init_devtools(app)            # sin app.debug, no hace nada
    client = app.test_client()
    assert "X-StorageWeb-Debug" not in client.get("/login").headers
    assert client.get("/_dev/requests").status_code == 404
    assert client.get("/_dev/static-versions").status_code == 404


def test_static_versions_are_those_of_url_for(dev_app):
    """La pestaña Estáticos compara lo cargado con /_dev/static-versions: la versión de ahora de cada .js y .css, la
    misma del ?v= que pone url_for('static', …)."""
    from flask import url_for
    from urllib.parse import parse_qs, urlsplit
    found = dev_app.test_client().get("/_dev/static-versions", environ_base=LOCAL).get_json()["versions"]
    with dev_app.test_request_context():
        for name in ("js/live.js", "css/base.css", "js/debug/tools.js"):
            assert found[name] == parse_qs(urlsplit(url_for("static", filename=name)).query)["v"][0], name
    assert not any(name.endswith((".html", ".json", ".png")) for name in found)       # solo js y css


def test_simulated_reverse_proxies(dev_app):
    """La píldora DEV simula proxies delante: cada petición llega como si pasara por ellos (las del panel, no)."""
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    login(client, "root")
    body = {"on": True, "client": "203.0.113.50",
            "proxies": [{"name": "balanceador", "ip": "10.0.0.5"}, {"name": "nginx", "ip": "127.0.0.1"}]}
    state = _post(client, "/_dev/proxy", body).get_json()
    assert state["on"] and state["preview"]["REMOTE_ADDR"] == "127.0.0.1"
    assert state["preview"]["HTTP_X_FORWARDED_FOR"] == "203.0.113.50, 10.0.0.5"
    html = client.get("/admin/settings/network").get_data(as_text=True)
    assert 'data-set-field="network_proxy_hops" data-set-value="2"' in html       # 1 salto con 2 proxies: propone 2
    # «como si behind_proxy» viene marcado de serie (aquí no cambia nada: este servidor ya arrancó con él)
    assert _info(html)["server"]["dev"]["proxy"] == {"on": True, "count": 2, "behind": True}
    assert client.get("/_dev/proxy", environ_base=LOCAL).status_code == 200   # el panel llega tal cual
    assert "error" in _post(client, "/_dev/proxy", {**body, "client": "no-es-una-ip"}).get_json()
    assert _post(client, "/_dev/proxy", {"on": False}).get_json()["on"] is False
    assert 'data-set-field="network_proxy_hops"' not in client.get("/admin/settings/network").get_data(as_text=True)


def test_simulated_proxies_as_if_behind_proxy(make_app):
    """Arrancado sin server.behind_proxy, la simulación puede hacer como si estuviera activado (solo en el proceso)."""
    app = make_app({"default_locale": "es", "server": {"behind_proxy": False}})
    app.debug = True
    devtools.init_devtools(app)
    try:
        add_user(app, "root", role="admin")
        client = app.test_client()
        login(client, "root")
        assert "net-direct" in client.get("/admin/settings/network").get_data(as_text=True)    # sin proxy: el aviso
        body = {"on": True, "behind": True, "client": "203.0.113.50", "proxies": [{"name": "nginx", "ip": "127.0.0.1"}]}
        assert _post(client, "/_dev/proxy", body).status_code == 200 and app.config["SW"]["server"]["behind_proxy"] is True
        html = client.get("/admin/settings/network").get_data(as_text=True)
        assert "net-direct" not in html and "net-settings" in html and "<code>203.0.113.50</code>" in html
        assert _post(client, "/_dev/proxy", {**body, "on": False}).status_code == 200 and app.config["SW"]["server"]["behind_proxy"] is False
    finally:
        app.debug = False
        devtools.uninstall()


def test_simulated_vulnerabilities_in_the_last_result_and_in_the_checks(dev_app):
    """La píldora DEV inventa vulnerabilidades (CVE) en varias bibliotecas de orígenes distintos: al momento en el
    último resultado (y se quitan, volviendo al real) y en las comprobaciones siguientes."""
    from storageweb.core import advisories, maintenance
    from storageweb.web.context import get_db
    base = {"ecosystem": "PyPI", "kind": "Python", "installed": "1.0", "latest": "1.0", "state": "current", "url": "",
            "error": "", "vulns": [], "risk": 0, "feature": "", "required_by": []}
    rows = [{**base, "name": "flask", "group": "required"}, {**base, "name": "boto3", "group": "optional"},
            {**base, "name": "jinja2", "group": "other", "required_by": ["flask"]},
            {**base, "name": "mermaid", "group": "javascript", "ecosystem": "npm"}, {**base, "name": "pip", "group": "other"}]
    real = {"at": "2026-12-01T10:00:00+00:00", "rows": rows, "vulns_ok": True, "vulns_error": "", "vuln_asked": 5,
            **advisories.totals(rows)}
    with dev_app.app_context():
        maintenance.put_state(get_db(), advisories.RESULT_KEY, real)
        get_db().commit()
    client = dev_app.test_client()
    assert _post(client, "/_dev/advisories", {"apply": True}).get_json()["advisories"] == {"on": False, "applied": True}
    with dev_app.app_context():
        faked = maintenance.state(get_db())[advisories.RESULT_KEY]
    vulnerable = {r["name"] for r in faked["rows"] if r["vulns"]}
    assert vulnerable == {"flask", "boto3", "jinja2", "mermaid"}                  # pip: nadie la pide, no se elige
    assert faked["vuln_total"] == 4 and faked["vulnerable_count"] == 4 and faked["worst"] == "critical"
    # Y versiones nuevas, en otras (aquí solo queda pip, que no pide nadie: no se elige)
    newer = {r["name"]: r for r in faked["rows"] if r["state"] == "behind"}
    assert not set(newer) & vulnerable
    assert devtools._bumped("1.44.16") == "1.44.17" and devtools._bumped("2.9.0.post0") == "2.9.1"
    assert _post(client, "/_dev/advisories", {"apply": False}).get_json()["advisories"]["applied"] is False
    with dev_app.app_context():
        assert maintenance.state(get_db())[advisories.RESULT_KEY]["vuln_total"] == 0
    # En las comprobaciones: el envoltorio de advisories.check las añade mientras está encendido
    assert _post(client, "/_dev/advisories", {"on": True}).get_json()["advisories"]["on"] is True
    original = next(o for m, n, o in devtools._installed["patches"] if m is advisories.job and n == "check")
    assert advisories.job.check is not original              # donde la llama la comprobación en marcha
    assert devtools._with_fake_vulns(real)["vuln_total"] == 4
    devtools.uninstall()
    assert devtools._adv_sim == {"on": False, "saved": None}


def test_pam_simulation(dev_app):
    """PAM simulado (/_dev/pam): disponible también en Windows, con las cuentas de ejemplo (Probar una cuenta y la
    entrada); se recuerda en data_dir para seguir tras reiniciar y, al apagarlo, PAM se apaga si estaba encendido."""
    from pathlib import Path

    from storageweb import providers
    from storageweb.providers import pam
    from storageweb.web.context import settings
    from tests.helpers import update_settings

    method = providers.get("pam")
    mark = Path(dev_app.config["SW"]["data_dir"]) / devtools.PAM_MARK
    client = dev_app.test_client()
    answer = _post(client, "/_dev/pam", {"on": True}).get_json()
    assert answer["on"] is True and {a["name"] for a in answer["accounts"]} == {"juan", "admin", "invitado"}
    assert method.unavailable() is None and mark.exists()
    assert pam.check({}, "juan", "demo") == {"ok": True, "reason": "", "groups": ["developers", "users"]}
    assert pam.check({}, "juan", "mal")["reason"] == "bad_password"
    assert pam.check({}, "nadie", "demo")["reason"] == "no_user"
    assert pam.check({"allowed_groups": ["wheel"]}, "invitado", "demo")["reason"] == "not_allowed"
    # Encendido desde la web (en Windows también: la validación lo deja mientras se simula), y en la página
    update_settings(dev_app, auth={"pam": {"enabled": True}})
    add_user(dev_app, "root", role="admin")
    login(client, "root")
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "data-account-test" in html and 'data-mirror="pam_enabled"' in html
    # Apagarlo: PAM se apaga antes (si no, en Windows los ajustes de la web dejarían de ser válidos) y se olvida
    answer = _post(client, "/_dev/pam", {"on": False}).get_json()
    assert answer["on"] is False and not mark.exists()
    with dev_app.test_request_context():
        assert settings()["auth"]["pam"]["enabled"] is False
    devtools.uninstall()
    assert pam.simulated() is False


def test_pam_simulation_survives_a_restart(make_app, tmp_path):
    """La marca en data_dir: una aplicación nueva (el recargador de serve --dev) arranca con PAM simulado."""
    from pathlib import Path

    from storageweb.providers import pam

    app = make_app({"default_locale": "es"})
    (Path(app.config["SW"]["data_dir"]) / devtools.PAM_MARK).write_text("on\n", encoding="utf-8")
    app.debug = True
    try:
        devtools.init_devtools(app)
        assert pam.simulated() is True
    finally:
        app.debug = False
        devtools.uninstall()
    assert pam.simulated() is False


def test_end_session_shows_the_signed_out_notice(dev_app):
    """Pestaña Sesión del panel: cierra la sesión de verdad y la siguiente petición de la página recibe el 401
    «signed_out» (el aviso «Tu sesión ha terminado» de common.js)."""
    from tests.helpers import get_csrf
    add_user(dev_app, "root", role="admin")
    client = dev_app.test_client()
    login(client, "root")
    token = get_csrf(client, "/home")
    local = {"REMOTE_ADDR": "127.0.0.1"}
    got = client.post("/_dev/end-session", headers={"X-CSRF-Token": token, "Accept": "application/json"}, environ_base=local)
    assert got.status_code == 200 and got.get_json()["ok"] is True
    answer = client.get("/jobs", headers={"Accept": "application/json"}, environ_base=local)
    assert answer.status_code == 401 and answer.headers["X-StorageWeb-Reason"] == "signed_out"


def test_simulated_throttle_of_addresses_and_accounts(dev_app):
    """La pestaña Frenos: deja el limitador de intentos como lo dejarían los fallos de verdad, sin auditoría."""
    from storageweb.web.context import throttle
    client = dev_app.test_client()
    with dev_app.test_request_context():       # su conexión ve lo que escriben las peticiones (la misma base de datos)
        limiter = throttle()
        limiter.clear()
        state = client.get("/_dev/throttle", environ_base=LOCAL).get_json()
        assert state["addresses"] == [] and state["accounts"] == []
        assert state["limits"]["ip_max_failures"] == limiter.ip_max_failures

        throttled = _post(client, "/_dev/throttle", {"action": "throttle_ip", "ip": "203.0.113.7", "scope": "webdav"}).get_json()
        assert [(f["ip"], f["scope"]) for f in throttled["addresses"]] == [("203.0.113.7", "webdav")]
        assert limiter.is_blocked("203.0.113.7", None, "webdav") and not limiter.is_blocked("203.0.113.7", None)

        slow = _post(client, "/_dev/throttle", {"action": "throttle_account", "username": "ana"}).get_json()
        assert [(w["username"], w["blocked"]) for w in slow["accounts"]] == [("ana", False)]
        assert 1 < limiter.wait("192.0.2.1", "ana") <= limiter.account_max_wait_seconds      # espera, no bloqueada
        blocked = _post(client, "/_dev/throttle", {"action": "block_account", "username": "eva", "scope": "links"}).get_json()
        assert ("eva", True) in [(w["username"], w["blocked"]) for w in blocked["accounts"]]
        assert limiter.wait("192.0.2.1", "eva", "links") > limiter.account_max_wait_seconds and not limiter.is_blocked("192.0.2.1", "eva")
        assert len(blocked["addresses"]) == 1                      # las cuentas no frenan otras direcciones

        removed = _post(client, "/_dev/throttle", {"action": "remove", "username": "ana"}).get_json()
        assert [w["username"] for w in removed["accounts"]] == ["eva"]
        removed = _post(client, "/_dev/throttle", {"action": "remove", "ip": "203.0.113.7"}).get_json()
        assert removed["addresses"] == []
        cleared = _post(client, "/_dev/throttle", {"action": "clear"}).get_json()
        assert cleared["addresses"] == [] and cleared["accounts"] == [] and not limiter.throttled_addresses()

        for body, error in (({"action": "throttle_ip", "ip": "1.2.3.4", "scope": "ftp"}, "entrada"),
                            ({"action": "nope"}, "acción"), ({"action": "throttle_ip"}, "dirección"),
                            ({"action": "block_account"}, "cuenta"), ({"action": "remove"}, "dirección")):
            answer = _post(client, "/_dev/throttle", body)
            assert answer.status_code == 400 and error in answer.get_json()["error"], body


def test_simulated_throttle_only_in_dev(make_app):
    app = make_app()
    devtools.init_devtools(app)
    assert app.test_client().get("/_dev/throttle", environ_base=LOCAL).status_code == 404
