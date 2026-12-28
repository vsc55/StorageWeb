"""Seguridad → API y WebDAV (la sección ``clients``): la página (banda, Ahora, API, Unidad de red,
Aplicaciones), la política de tokens nueva (alcance máximo, cuántos por persona, el segundo paso para crearlos), la
unidad de red de solo lectura y por redes, conectar desde el navegador, «Probar la conexión», desconectar un equipo
con VS Code (revocar su token) y lo que cuenta *Ahora* (``core/apps``)."""
from __future__ import annotations

import re
from datetime import timedelta

import pytest

from storageweb import httpclient
from storageweb.clock import iso, iso_ago, now_iso, parse_iso
from storageweb.core import apps, audit, tokens
from storageweb.db.repositories import users
from storageweb.web.context import get_db, settings
from tests.helpers import (S, U, add_user, api_token, basic_auth, fake_http, get_user, last_audit, signed_in, stored_settings,
                           update_settings, visible)
from tests.sso_helpers import ENTRAID_KEY, entraid_auth, entraid_cfg

URL = "/admin/settings/apps"
VSC = "/admin/settings/vscode"
JSON = {"Accept": "application/json"}


def test_the_page(admin, app):
    client, _token = admin
    html = client.get(URL).get_data(as_text=True)
    page = visible(html)
    assert "<h1>API y WebDAV</h1>" in html
    for tab in ("Ahora", "API", "WebDAV", "Aplicaciones"):
        assert f"<legend>{tab}</legend>" in html
    assert 'id="apps-band"' in html and "API y WebDAV encendidos" in page
    assert "Tokens vigentes" in page and "Última actividad" in page and "Probar la conexión" in page
    assert "Visual Studio Code tiene su propia página" in page and 'href="/admin/settings/vscode"' in html
    vsc = client.get(VSC).get_data(as_text=True)          # lo de VS Code, en su página (pestaña Conexión)
    assert "Se conectan con:" in visible(vsc) and "La cuenta del equipo" in visible(vsc)
    assert 'name="security_app_connect_enabled"' in vsc and "Un token hecho a mano" in visible(vsc) and "Descargar las plantillas" in visible(vsc)
    assert 'name="trash_keep_replaced_folders"' in html                       # viene de la Papelera: solo pasa por aquí
    # Las redes, como etiquetas (una e Intro, admin/tag-list.js), como los proxies de confianza
    assert 'name="security_webdav_allowed_networks" data-list="network"' in html and 'name="security_admin_token_allowed_networks" data-list="network"' in html
    assert "js/admin/tag-list.js" in html
    # Sin un método que lo sepa hacer, «Cambiar» lleva a Inicio de sesión
    assert 'href="/admin/settings/auth">Cambiar →</a>' in vsc
    trash = client.get("/admin/settings/trash").get_data(as_text=True)
    assert 'name="trash_keep_replaced_folders"' not in trash and "/admin/settings/apps#f-trash-keep_replaced_folders" in trash


def test_change_the_computer_account_goes_to_its_field(make_app):
    """«Cambiar» de entrar con la cuenta del equipo lleva al campo de su método en Inicio de sesión (el ancla abre su
    pestaña): con un Entra ID, a su casilla, que tiene que estar en esa página."""
    app = make_app({"auth": entraid_auth(**entraid_cfg())})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    html = client.get(VSC).get_data(as_text=True)
    anchor = re.search(r'href="/admin/settings/auth#([^"]+)">Cambiar', html).group(1)
    assert ENTRAID_KEY in anchor and anchor.endswith("desktop_login")
    assert f'id="{anchor}"' in client.get("/admin/settings/auth").get_data(as_text=True)


def test_saving_the_new_settings(admin, app):
    client, token = admin
    form = {"_csrf": token, "security_api_tokens_enabled": "on", "security_webdav_enabled": "on", "security_api_explorer_enabled": "on",
            "security_api_token_max_days": "0", "security_api_token_unused_days": "90", "security_admin_token_allowed_networks": "",
            "security_api_token_max_scope": "read", "security_api_token_max_per_user": "3", "security_api_token_mfa": "on",
            "security_webdav_read_only": "on", "security_webdav_allowed_networks": "10.0.0.0/8\n192.168.1.5", "trash_keep_replaced_folders": ""}
    assert client.post(URL, data=form).status_code == 302
    sec = stored_settings(app)["security"]
    assert sec["api_token_max_scope"] == "read" and sec["api_token_max_per_user"] == 3 and sec["api_token_mfa"] is True
    assert sec["webdav_read_only"] is True and sec["webdav_allowed_networks"] == ["10.0.0.0/8", "192.168.1.5/32"]
    with app.app_context():
        assert settings()["trash"]["keep_replaced_folders"] is False
    # Guardar la Papelera ya no toca reemplazar carpetas
    client.post("/admin/settings/trash", data={"_csrf": token, "trash_enabled": "on", "trash_home_enabled": "on",
                                               "trash_keep_days": "30", "trash_max_percent": "0", "trash_max_mb": "0"})
    with app.app_context():
        assert settings()["trash"]["keep_replaced_folders"] is False
    bad = client.post(URL, data={**form, "security_webdav_allowed_networks": "no-es-una-red"})
    assert bad.status_code == 400


def test_connect_from_the_browser_is_on_the_vscode_page(admin, app):
    """«Conectar desde el navegador» se guarda en Seguridad → VS Code (pestaña Conexión, su formulario);
    guardar API y WebDAV ya no lo toca."""
    client, token = admin
    assert client.post(VSC, data={"_csrf": token, "vscode_part": "connect"}).status_code == 302
    assert stored_settings(app)["security"]["app_connect_enabled"] is False
    client.post(URL, data={"_csrf": token, "security_api_tokens_enabled": "on", "security_webdav_enabled": "on"})
    assert stored_settings(app)["security"]["app_connect_enabled"] is False
    client.post(VSC, data={"_csrf": token, "vscode_part": "connect", "security_app_connect_enabled": "on"})
    assert stored_settings(app).get("security", {}).get("app_connect_enabled", True) is True      # lo de serie: no se guarda


def test_policy_templates_download(admin, app):
    """Las plantillas de directivas: el ADMX, un ADML por idioma y el ejemplo de macOS y Linux, como los trae la
    extensión; la descarga queda en la auditoría."""
    import io
    import zipfile
    client, _token = admin
    resp = client.get("/admin/settings/vscode/policies.zip")
    assert resp.status_code == 200 and "attachment" in resp.headers["Content-Disposition"]
    names = set(zipfile.ZipFile(io.BytesIO(resp.data)).namelist())
    assert {"storageweb.admx", "en-US/storageweb.adml", "es-ES/storageweb.adml", "vscode-policy.example.json"} <= names
    assert last_audit(app, "vscode_policies_downloaded")["detail"] == f"count={len(names)}"


def test_token_policy(app):
    """Alcance máximo y cuántos por persona: los personales y los de las aplicaciones; rotar no cuenta como uno más."""
    add_user(app, "ana")
    with app.app_context():
        conn, ana = get_db(), get_user(app, "ana")
        with pytest.raises(tokens.TokenError):
            tokens.create(conn, ana, label="x", scope="write", days=0, max_scope="read")
        plain, _id = tokens.create(conn, ana, label="lectura", scope="read", days=0, max_scope="read")
        assert plain
        tokens.create(conn, ana, label="dos", scope="read", days=0, per_user=2)
        with pytest.raises(tokens.TokenError, match="revoca uno"):
            tokens.create(conn, ana, label="tres", scope="read", days=0, per_user=2)
        from storageweb.core import connect
        _plain, name, _days, token_id = connect._token_for(conn, ana, connect.CLIENTS["vscode"], "PC", "write", 90, 0,
                                                           "read", 0)
        assert tokens.get_by_id(conn, token_id)["scope"] == "read"               # pidió escribir: de lectura


def test_profile_respects_the_policy(make_app):
    from tests.mfa_helpers import code, enroll
    app = make_app({"security": {"api_token_max_scope": "read", "api_token_mfa": True}})
    client, csrf = signed_in(app, "ana", csrf_url="/profile/tokens")
    page = client.get("/profile/tokens").get_data(as_text=True)
    assert 'value="write"' not in page and 'value="read"' in page
    form = {"_csrf": csrf, "label": "script", "scope": "read", "days": "90"}
    client.post("/profile/tokens", data=form)                          # sin el segundo paso: vale
    secret, _codes = enroll(app, "ana")
    assert 'name="code"' in client.get("/profile/tokens").get_data(as_text=True)
    client.post("/profile/tokens", data={**form, "label": "otro"})       # con él y sin código: no
    client.post("/profile/tokens", data={**form, "label": "tercero", "code": code(secret, 1)})
    with app.app_context():
        names = {r["label"] for r in get_db().execute("SELECT label FROM api_tokens").fetchall()}
    assert names == {"script", "tercero"}


@pytest.fixture
def drive(make_app, tmp_path):
    shared = tmp_path / "equipo"
    shared.mkdir()
    (shared / "a.txt").write_bytes(b"hola")
    app = make_app({"storage": {"shares": [{"uid": S("equipo"), "address": "equipo", "path": str(shared), "users": ["*"]}]}})
    add_user(app, "ana")
    return app, basic_auth("ana", api_token(app, "ana"))


def test_read_only_drive(drive):
    app, headers = drive
    client = app.test_client()
    update_settings(app, security={"webdav_read_only": True})
    assert client.get("/dav/equipo/a.txt", headers=headers).status_code == 200
    for method in ("PUT", "DELETE", "MKCOL"):
        resp = client.open("/dav/equipo/b.txt", method=method, headers=headers, data=b"x")
        assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "read_only", method


def test_drive_networks(drive):
    app, headers = drive
    client = app.test_client()
    update_settings(app, security={"webdav_allowed_networks": ["10.0.0.0/8"]})
    resp = client.open("/dav/", method="PROPFIND", headers=headers, environ_base={"REMOTE_ADDR": "203.0.113.4"})
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "network_not_allowed"
    ok = client.open("/dav/", method="PROPFIND", headers=headers, environ_base={"REMOTE_ADDR": "10.1.2.3"})
    assert ok.status_code == 207
    assert last_audit(app, "login_failed") is None                    # no cuenta como intento fallido


def test_connect_from_the_browser_can_be_turned_off(make_app):
    app = make_app({"security": {"app_connect_enabled": False}})
    client, _csrf = signed_in(app, "ana", csrf_url=None)
    resp = client.get("/connect/vscode", query_string={"redirect_uri": "vscode://storageweb.storageweb-sync/auth",
                                                       "challenge": "a" * 43, "state": "estado-de-prueba-123"})
    assert resp.status_code == 404


def test_now_counts_what_programs_do(drive):
    """El último programa de cada token (su User-Agent), por qué vía se hizo cada cosa y las cifras de los tokens."""
    app, headers = drive
    client = app.test_client()
    client.get("/dav/equipo/a.txt", headers={**headers, "User-Agent": "Microsoft-WebDAV-MiniRedir/10.0.19045"})
    with app.app_context():
        conn, cfg = get_db(), settings()
        ana = get_user(app, "ana")
        tokens.create(conn, ana, label="Visual Studio Code (PC-ANA)", scope="write", days=90)
        audit.log(conn, "upload", "equipo:/b.txt", username="ana", detail="via=vscode token=\"Visual Studio Code (PC-ANA)\"")
        audit.log(conn, "download", "equipo:/a.txt", username="ana", detail="via=api token=\"copias\"")
        found = apps.overview(conn, cfg)
        devices = apps.devices(conn, cfg)
        # Lo nuevo cuenta en el momento
        audit.log(conn, "upload", "equipo:/c.txt", username="ana", detail="via=vscode token=\"Visual Studio Code (PC-ANA)\"")
        again = apps.overview(conn, cfg)
    assert again["totals"]["vscode"] == 2 and again["columns"][-1]["total"] == 4
    assert found["valid"] == 2 and found["device_count"] == 1
    assert found["totals"]["webdav"] == 1 and found["totals"]["vscode"] == 1 and found["totals"]["api"] == 1
    lines = [i for day in found["timeline"] for i in day["items"]]               # la cronología: cada token, su programa
    assert any(i["program"] == "windows" for i in lines) and found["clients"][0]["label"] == "Explorador de Windows"
    # Sin la extensión (tiene su cronología en Seguridad → VS Code): ni lo que hizo ni el alta de su token; el gráfico
    # sí la cuenta (totals arriba)
    assert {i["via"] for i in lines if i["kind"] == "sync"} == {"webdav", "api"}
    assert not any("Visual Studio Code" in i["token"] for i in lines)
    assert [d["device"] for d in devices] == ["PC-ANA"]


def test_a_sync_of_many_files_is_counted_without_reading_them_one_by_one(app):
    """Lo que un programa repite en el mismo minuto llega de la base de datos en una fila con cuántas fueron; las cifras,
    el gráfico y la cronología cuentan todas, cada programa y persona por su lado."""
    pc = 'via=vscode token="Visual Studio Code (PC)"'
    add_user(app, "ana")
    with app.app_context():
        conn, cfg = get_db(), settings()
        base = parse_iso(now_iso()).replace(second=0) - timedelta(minutes=10)
        for minute, second, action, detail, times in (
                (0, 5, "upload", pc, 40), (0, 50, "mkdir", pc, 3), (2, 0, "upload", pc, 7), (2, 1, "delete", pc, 2),
                (3, 0, "download", 'via=api token="copias"', 5), (4, 0, "upload", "via=webdav", 6)):
            at = iso(base + timedelta(minutes=minute, seconds=second))
            for i in range(times):
                conn.execute("INSERT INTO audit_log (at, username, action, target, detail) VALUES (?, 'ana', ?, ?, ?)",
                             (at, action, f"home:/{i}.txt", f"size={i} {detail}" if action == "upload" else detail))
        conn.commit()
        rows = audit.program_activity(conn, None)
        ours, every = apps.vscode_overview(conn, cfg, "24h"), apps.overview(conn, cfg, "24h")
    assert [r["count"] for r in rows] == [6, 5, 2, 7, 3, 40]
    assert ours["totals"] == {"upload": 50, "download": 0, "delete": 2, "other": 0} and ours["operations"] == 52
    assert sum(c["total"] for c in ours["columns"]) == 52 and ours["active_count"] == 1
    (line,) = [i for day in ours["timeline"] for i in day["items"]]              # una sola: de la primera a la última
    assert line["ops"] == ours["totals"]
    assert (line["first_at"], line["last_at"]) == (iso(base + timedelta(seconds=5)), iso(base + timedelta(minutes=2, seconds=1)))
    assert every["totals"] == {"api": 5, "webdav": 6, "vscode": 52}
    assert [(i["via"], sum(i["ops"].values())) for day in every["timeline"] for i in day["items"]] == [("webdav", 6), ("api", 5)]


def test_a_hand_made_token_used_by_the_extension_is_a_computer(admin, app):
    """La extensión se presenta («StorageWeb-Sync/… (editor; equipo)», en su cabecera X-StorageWeb-Agent: el
    User-Agent lo cambian otras extensiones del mismo VS Code): un token hecho a mano con el que entra sale en Equipos
    conectados, con su equipo y «token hecho a mano», lo que hace lleva la marca de la extensión y sigue en *Ahora*
    después de revocar el token; uno que usa otro programa, no."""
    client, csrf = admin
    add_user(app, "ana")
    with app.app_context():
        conn, ana = get_db(), get_user(app, "ana")
        plain, mine = tokens.create(conn, ana, label="WebDev", scope="write", days=90)
        other_plain, other = tokens.create(conn, ana, label="respaldo-nocturno", scope="read", days=90)
    agent = "StorageWeb-Sync/0.8.1 (Visual Studio Code 1.99.0; MAC-ANA)"
    extension = {"Authorization": f"Bearer {plain}", "User-Agent": "windows-ai-studio/1.6.24", "X-StorageWeb-Agent": agent}
    assert app.test_client().get("/api/v1/roots", headers=extension).status_code == 200
    app.test_client().get("/api/v1/roots", headers={"Authorization": f"Bearer {other_plain}", "User-Agent": "curl/8.0"})
    page = visible(client.get(VSC).get_data(as_text=True))
    assert "MAC-ANA" in page and "token hecho a mano" in page and "respaldo-nocturno" not in page
    # Acaba de usarlo: conectado ahora (punto, cuenta y la pestaña), con su versión, su editor y su IP en columnas
    assert "1 conectado ahora" in page and 'data-tab-state="ok"' in client.get(VSC).get_data(as_text=True)
    table = client.get(VSC).get_data(as_text=True).split('data-table="vsc-devices"', 1)[1]
    row = visible(table.split("MAC-ANA", 1)[1].split("Revocar el token", 1)[0])
    assert "0.8.1" in row and "Visual Studio Code" in row and "127.0.0.1" in row
    assert 'class="state-pill is-online"' in table.split("MAC-ANA", 1)[0].rsplit("<tr ", 1)[1]    # su estado, delante
    # Por persona (recordado): una fila por persona con sus equipos debajo, sin ordenar por columnas
    people = client.get(f"{VSC}?devices_view=people").get_data(as_text=True)
    assert 'class="people-group"' in people and "1 equipo" in visible(people) and "data-no-sort" in people
    assert 'class="people-group"' in client.get(VSC).get_data(as_text=True)
    assert 'class="people-group"' not in client.get(f"{VSC}?devices_view=list").get_data(as_text=True)
    assert "Equipos conectados" in page and "Operaciones" in page and "Última actividad" in page    # Ahora
    # Lo que hace con ese token lleva la marca de la extensión: en la cronología, con su equipo
    assert app.test_client().put("/dav/home/informe.txt", data=b"hola", headers=extension).status_code == 201
    assert last_audit(app, "upload")["detail"].endswith('via=vscode token="WebDev"')
    now = visible(client.get(f"{VSC}?period=24h").get_data(as_text=True))
    assert "MAC-ANA" in now and "subido 1" in now and "subidos 1" in now
    assert "Extensión 0.8.1" in page and "Visual Studio Code" in page                    # con qué se conectan
    assert "MAC-ANA" in visible(client.get(f"{VSC}?devices_q=mac").get_data(as_text=True))      # buscado en el servidor
    assert "Ningún equipo coincide" in visible(client.get(f"{VSC}?devices_q=zzz").get_data(as_text=True))
    with app.app_context():
        found = apps.overview(get_db(), settings())
        assert found["device_count"] == 1 and any(c["key"] == "vscode" for c in found["clients"])
    # Su ficha (al abrir la fila): desde dónde, lo que hizo y subió, la carpeta, el último archivo, su token
    file = visible(client.get(f"/admin/settings/sessions/tokens/{mine}").get_data(as_text=True))
    assert "1 dirección" in file and "127.0.0.1" in file and "Subido 4" in file and "home:/" in file
    assert "Subió 1 archivo" in file and "informe.txt" in file and "Lectura y escritura" in file and "Todo lo que hizo, en la auditoría" in file
    h = {**JSON, "X-CSRF-Token": csrf}
    assert client.post(f"{VSC}/devices/{other}/revoke", headers=h).status_code == 404
    assert client.post(f"{VSC}/devices/{mine}/revoke", headers=h).get_json()["ok"]
    # Revocado: ya no es un equipo conectado, pero lo que hizo sigue siendo de VS Code (el gráfico y la cronología)
    with app.app_context():
        found = apps.vscode_overview(get_db(), settings(), "24h")
    assert found["total"] == 0 and found["totals"]["upload"] == 1
    lines = [it for day in found["timeline"] for it in day["items"]]
    assert {it["kind"] for it in lines} == {"sync", "revoked"} and all(it["token"] == "WebDev" for it in lines)


def test_the_record_of_a_token_counts_everything_it_did(admin, app):
    """La ficha de un token cuenta todo lo que hizo, sin un tope de entradas; lo de otra persona con un token del mismo nombre
    es de la suya; y su alta sigue saliendo por mucho que haya hecho después."""
    client, _token = admin
    ana, beto = add_user(app, "ana"), add_user(app, "beto")
    with app.app_context():
        conn = get_db()
        ids = {who: tokens.create(conn, users.get_by_id(conn, uid), label="copias", scope="write", days=0)[1]
               for who, uid in (("ana", ana), ("beto", beto))}
        conn.execute("UPDATE api_tokens SET created_at = ? WHERE id = ?", (iso_ago(days=60), ids["ana"]))
        now = {who: tokens.get_by_id(conn, token_id)["prefix"] for who, token_id in ids.items()}
        audit.log(conn, "api_token_created", "copias", username="beto", detail=f"prefix={now['beto']}")
        # Seis veces renovado: cada una cambia de prefijo, y su historia sigue; la de otro suyo con el mismo nombre, no
        chain = [f"sw_{i}" for i in range(6)] + [now["ana"]]
        audit.log(conn, "api_token_created", "copias", username="ana", detail=f"prefix={chain[0]}")
        audit.log(conn, "api_token_created", "copias", username="ana", detail="prefix=sw_otro")
        for old, new in zip(chain, chain[1:], strict=False):
            audit.log(conn, "api_token_rotated", "copias", username="ana", detail=f"prefix={new} replaces={old}")
        many = [(now_iso(), "ana", U(ana), "upload", f"equipo:/Proyecto {i % 2}/sub/f{i}.txt", 'size=10 via=api token="copias"', "192.0.2.1")
                for i in range(5200)]
        many += [(iso_ago(days=40), "ana", U(ana), "download", "equipo:/viejo.txt", 'via=api token="copias"', "192.0.2.9"),
                 (now_iso(), "beto", U(beto), "delete", "home:/x.txt", 'via=api token="copias"', "192.0.2.2")]
        conn.executemany("INSERT INTO audit_log (at, username, user_uid, action, target, detail, ip) VALUES (?, ?, ?, ?, ?, ?, ?)", many)
        conn.commit()
        rows = {t["username"]: t for t in apps.token_rows(conn, settings()) if t["label"] == "copias"}
        info, other = apps.token_detail(conn, rows["ana"]), apps.token_detail(conn, rows["beto"])
    assert info["operations"] == info["ops"]["upload"] == 5200 and info["uploaded"] == 52000
    assert info["folders"] == [{"path": f"equipo:/Proyecto {i}", "count": 2600, "percent": 100} for i in (0, 1)]
    assert [(s["ip"], s["count"]) for s in info["ips"]] == [("192.0.2.1", 5200), ("192.0.2.9", 1)]    # lo de antes, también
    assert [h["kind"] for h in info["history"]] == ["rotated"] * 6 + ["created"]
    # Lo último que hizo, junto: todo lo de cada vez, con la carpeta común y unos cuantos nombres
    assert [(r["kind"], r["count"], r["folder"], len(r["names"])) for r in info["runs"]] == [
        ("upload", 2600, "equipo:/Proyecto 1/sub", apps.DETAIL_RUN_NAMES), ("upload", 2600, "equipo:/Proyecto 0/sub", apps.DETAIL_RUN_NAMES),
        ("download", 1, "equipo:/", 1)]
    assert other["operations"] == other["ops"]["delete"] == 1 and [f["path"] for f in other["folders"]] == ["home:/"]
    page = visible(client.get(f"/admin/settings/sessions/tokens/{ids['ana']}").get_data(as_text=True))
    assert "5200 operaciones" in page and "Token creado" in page and "equipo:/Proyecto 1" in page
    assert "Subió 2600 archivos" in page and "2594 más" in page and "No caduca" in page
    assert "Ver 4 más" in page and page.count("Token renovado") == 6         # las tres últimas y el resto, al pulsar
    assert client.get("/admin/settings/sessions/tokens/99999").status_code == 404


def test_the_last_things_a_token_did_are_joined():
    """Lo mismo en la misma carpeta, seguido, es una entrada aunque en medio haga otra cosa; un archivo repetido cuenta una vez, y
    lo de después de un rato, aparte. Solo se lee hasta tener enteras las que se enseñan."""
    def row(minutes, action, target):
        return {"at": iso_ago(minutes=minutes), "action": action, "target": target}
    rows = [row(1, "upload", "equipo:/Web/src/app.py"), row(2, "delete", "equipo:/Web/tmp/a.txt"), row(3, "edit", "equipo:/Web/docs/uso.md"),
            row(4, "upload", "equipo:/Web/src/app.py"), row(5, "mkdir", "home:/Fotos"), row(20, "upload", "equipo:/Web/src/rutas.py"),
            row(90, "upload", "equipo:/Web/src/app.py"), row(200, "rename", "home:/x.txt"), row(400, "download", "home:/y.txt")]
    read = iter(rows)
    runs = apps._last_runs(read)
    assert [(r["kind"], r["op"], r["count"], r["folder"], r["names"]) for r in runs] == [
        ("upload", "upload", 3, "equipo:/Web", ["src/app.py", "docs/uso.md", "src/rutas.py"]),
        ("delete", "delete", 1, "equipo:/Web/tmp", ["a.txt"]), ("mkdir", "upload", 1, "home:/", ["Fotos"]),
        ("upload", "upload", 1, "equipo:/Web/src", ["app.py"])]
    assert (runs[0]["first_at"], runs[0]["last_at"]) == (rows[5]["at"], rows[0]["at"])
    assert next(read)["target"] == "home:/y.txt" and apps._last_runs([]) == []


def test_drive_check(admin, app, monkeypatch):
    client, token = admin
    fake_http(monkeypatch, lambda method, url, body: (200, b"", {"DAV": "1, 2"}))
    got = client.post("/admin/settings/apps/test-drive", headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert got["ok"] and "contesta" in got["message"]
    assert last_audit(app, "webdav_tested")["detail"] == "result=ok"
    assert "Probada hace" in visible(client.get(URL).get_data(as_text=True))
    fake_http(monkeypatch, lambda method, url, body: httpclient.HTTPFailure("connection refused"))
    got = client.post("/admin/settings/apps/test-drive", headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert got["ok"] is False and "connection refused" in got["message"]
    html = client.get(URL).get_data(as_text=True)
    assert 'data-tab-state-text="La última prueba de WebDAV falló"' in html


def test_revoke_a_computers_token(admin, app):
    client, token = admin
    add_user(app, "ana")
    with app.app_context():
        conn, ana = get_db(), get_user(app, "ana")
        _plain, vscode = tokens.create(conn, ana, label="Visual Studio Code (PC-ANA)", scope="write", days=90)
        _plain, other = tokens.create(conn, ana, label="copias", scope="read", days=90)
    assert "PC-ANA" in visible(client.get(VSC).get_data(as_text=True))
    h = {**JSON, "X-CSRF-Token": token}
    assert client.post(f"{VSC}/devices/{other}/revoke", headers=h).status_code == 404
    got = client.post(f"{VSC}/devices/{vscode}/revoke", data={"note": "PC perdido"}, headers=h).get_json()
    assert got["ok"] and "PC-ANA" in got["message"]
    with app.app_context():
        end = tokens.ending(tokens.get_by_id(get_db(), vscode))
        assert (end["kind"], end["reason"], end["by"], end["note"]) == ("revoked", "admin", "root", "PC perdido") and tokens.get_by_id(get_db(), other) is not None
    assert last_audit(app, "api_token_revoked")["target"] == "ana"
    page = visible(client.get(f"{VSC}?tab=connect").get_data(as_text=True))
    assert "tokens_kind=vscode&amp;tokens_ended=1" in page and f'data-key="{vscode}"' not in page


def test_the_page_updates_itself(admin, app):
    """Se pone al día sola (live.js) con lo que hace un programa o un token nuevo; no con cualquier cosa."""
    from storageweb import changes
    client, _token = admin
    for page in (URL, VSC):                         # también la de VS Code: los mismos datos
        html = client.get(page).get_data(as_text=True)
        assert 'id="live-config"' in html and changes.watch_id(changes.APPS) in html
    ids = [changes.watch_id(changes.APPS)]
    with app.app_context():
        conn = get_db()
        before = changes.version(ids)
        audit.log(conn, "settings_updated", None, username="root", detail="section=general")
        assert changes.version(ids) == before
        audit.log(conn, "download", "equipo:/a.txt", username="ana", detail="via=webdav")
        assert changes.version(ids) != before
