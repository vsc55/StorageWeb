"""Seguridad → Aplicaciones y API (la sección ``clients``): la página (banda, Ahora, API, Unidad de red,
Aplicaciones), la política de tokens nueva (alcance máximo, cuántos por persona, el segundo paso para crearlos), la
unidad de red de solo lectura y por redes, conectar desde el navegador, «Probar la conexión», desconectar un equipo
con VS Code y lo que cuenta *Ahora* (``core/apps``)."""
from __future__ import annotations

import re

import pytest

from storageweb import httpclient
from storageweb.core import apps, audit, tokens
from storageweb.web.context import get_db, settings
from tests.helpers import (add_user, api_token, basic_auth, fake_http, get_user, last_audit, signed_in, stored_settings,
                           update_settings, visible)
from tests.sso_helpers import ENTRA_KEY, entra_auth, entra_cfg

URL = "/admin/settings/clients"
JSON = {"Accept": "application/json"}


def test_the_page(admin, app):
    client, _token = admin
    html = client.get(URL).get_data(as_text=True)
    page = visible(html)
    assert "<h1>Aplicaciones y API</h1>" in html
    for tab in ("Ahora", "API", "Unidad de red", "Aplicaciones"):
        assert f"<legend>{tab}</legend>" in html
    assert 'id="apps-band"' in html and "API y unidad de red encendidas" in page
    assert "Tokens vigentes" in page and "Uso por día" in page and "Probar la conexión" in page
    assert "Conectar desde el navegador" in page and "Entrar con la cuenta del equipo" in page and "Solo lectura" in page
    assert 'name="trash_replaced_folders"' in html                       # viene de la Papelera: solo pasa por aquí
    # Las redes, como etiquetas (una e Intro, admin/tag-list.js), como los proxies de confianza
    assert 'name="webdav_networks" data-list="network"' in html and 'name="admin_token_networks" data-list="network"' in html
    assert "js/admin/tag-list.js" in html
    # Sin un método que lo sepa hacer, «Cambiar» lleva a Inicio de sesión
    assert 'href="/admin/settings/auth">Cambiar →</a>' in html
    trash = client.get("/admin/settings/trash").get_data(as_text=True)
    assert 'name="trash_replaced_folders"' not in trash and "/admin/settings/clients#f-trash-replaced_folders" in trash


def test_change_the_computer_account_goes_to_its_field(make_app):
    """«Cambiar» de entrar con la cuenta del equipo lleva al campo de su método en Inicio de sesión (el ancla abre su
    pestaña): con un Entra ID, a su casilla, que tiene que estar en esa página."""
    app = make_app({"auth": entra_auth(**entra_cfg())})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    html = client.get(URL).get_data(as_text=True)
    anchor = re.search(r'href="/admin/settings/auth#([^"]+)">Cambiar', html).group(1)
    assert ENTRA_KEY in anchor and anchor.endswith("desktop_sign_in")
    assert f'id="{anchor}"' in client.get("/admin/settings/auth").get_data(as_text=True)


def test_saving_the_new_settings(admin, app):
    client, token = admin
    form = {"_csrf": token, "api_tokens": "on", "webdav": "on", "api_explorer": "on", "app_connect": "on",
            "api_token_max_days": "0", "api_token_unused_days": "90", "admin_token_networks": "",
            "api_token_max_scope": "read", "api_tokens_per_user": "3", "api_token_mfa": "on",
            "webdav_read_only": "on", "webdav_networks": "10.0.0.0/8\n192.168.1.5", "trash_replaced_folders": ""}
    assert client.post(URL, data=form).status_code == 302
    sec = stored_settings(app)["security"]
    assert sec["api_token_max_scope"] == "read" and sec["api_tokens_per_user"] == 3 and sec["api_token_mfa"] is True
    assert sec["webdav_read_only"] is True and sec["webdav_networks"] == ["10.0.0.0/8", "192.168.1.5/32"]
    with app.app_context():
        assert settings()["trash"]["replaced_folders"] is False
    # Guardar la Papelera ya no toca reemplazar carpetas
    client.post("/admin/settings/trash", data={"_csrf": token, "trash_enabled": "on", "trash_home": "on",
                                               "trash_keep_days": "30", "trash_max_percent": "0", "trash_max_mb": "0"})
    with app.app_context():
        assert settings()["trash"]["replaced_folders"] is False
    bad = client.post(URL, data={**form, "webdav_networks": "no-es-una-red"})
    assert bad.status_code == 400


def test_token_policy(app):
    """Alcance máximo y cuántos por persona: los personales y los de las aplicaciones; rotar no cuenta como uno más."""
    add_user(app, "ana")
    with app.app_context():
        conn, ana = get_db(), get_user(app, "ana")
        with pytest.raises(tokens.TokenError):
            tokens.create(conn, ana, name="x", scope="write", days=0, max_scope="read")
        plain, _id = tokens.create(conn, ana, name="lectura", scope="read", days=0, max_scope="read")
        assert plain
        tokens.create(conn, ana, name="dos", scope="read", days=0, per_user=2)
        with pytest.raises(tokens.TokenError, match="revoca uno"):
            tokens.create(conn, ana, name="tres", scope="read", days=0, per_user=2)
        from storageweb.core import connect
        _plain, name, _days, token_id = connect._token_for(conn, ana, connect.CLIENTS["vscode"], "PC", "write", 90, 0,
                                                           "read", 0)
        assert tokens.get(conn, token_id)["scope"] == "read"               # pidió escribir: de lectura


def test_profile_respects_the_policy(make_app):
    from tests.mfa_helpers import code, enrol
    app = make_app({"security": {"api_token_max_scope": "read", "api_token_mfa": True}})
    client, csrf = signed_in(app, "ana", csrf_url="/profile/tokens")
    page = client.get("/profile/tokens").get_data(as_text=True)
    assert 'value="write"' not in page and 'value="read"' in page
    form = {"_csrf": csrf, "name": "script", "scope": "read", "days": "90"}
    client.post("/profile/tokens", data=form)                          # sin el segundo paso: vale
    secret, _codes = enrol(app, "ana")
    assert 'name="code"' in client.get("/profile/tokens").get_data(as_text=True)
    client.post("/profile/tokens", data={**form, "name": "otro"})       # con él y sin código: no
    client.post("/profile/tokens", data={**form, "name": "tercero", "code": code(secret, 1)})
    with app.app_context():
        names = {r["name"] for r in get_db().execute("SELECT name FROM api_tokens").fetchall()}
    assert names == {"script", "tercero"}


@pytest.fixture
def drive(make_app, tmp_path):
    shared = tmp_path / "equipo"
    shared.mkdir()
    (shared / "a.txt").write_bytes(b"hola")
    app = make_app({"storage": {"shares": [{"name": "equipo", "path": str(shared), "users": ["*"]}]}})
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
    update_settings(app, security={"webdav_networks": ["10.0.0.0/8"]})
    resp = client.open("/dav/", method="PROPFIND", headers=headers, environ_base={"REMOTE_ADDR": "203.0.113.4"})
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "network_not_allowed"
    ok = client.open("/dav/", method="PROPFIND", headers=headers, environ_base={"REMOTE_ADDR": "10.1.2.3"})
    assert ok.status_code == 207
    assert last_audit(app, "login_failed") is None                    # no cuenta como intento fallido


def test_connect_from_the_browser_can_be_turned_off(make_app):
    app = make_app({"security": {"app_connect": False}})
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
        tokens.create(conn, ana, name="Visual Studio Code (PC-ANA)", scope="write", days=90)
        audit.log(conn, "upload", "equipo:/b.txt", username="ana", detail="webdav token=Visual Studio Code (PC-ANA)")
        audit.log(conn, "download", "equipo:/a.txt", username="ana", detail="token=copias")
        found = apps.overview(conn, cfg)
        devices = apps.devices(conn, cfg)
        # Los días pasados quedan contados (no se vuelven a recorrer); lo de hoy se sigue contando
        audit.log(conn, "upload", "equipo:/c.txt", username="ana", detail="webdav token=Visual Studio Code (PC-ANA)")
        again = apps.overview(conn, cfg)
    assert again["totals"]["vscode"] == 2 and again["columns"][-1]["total"] == 4
    assert found["valid"] == 2 and found["devices"] == 1
    assert found["totals"]["webdav"] == 1 and found["totals"]["vscode"] == 1 and found["totals"]["api"] == 1
    assert found["recent"][0]["program"] == "windows" and found["clients"][0]["label"] == "Explorador de Windows"
    assert [d["device"] for d in devices] == ["PC-ANA"]


def test_drive_check(admin, app, monkeypatch):
    client, token = admin
    fake_http(monkeypatch, lambda method, url, body: (200, b"", {"DAV": "1, 2"}))
    got = client.post("/admin/settings/clients/drive-check", headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert got["ok"] and "contesta" in got["message"]
    assert last_audit(app, "webdav_checked")["detail"] == "ok"
    assert "Probada hace" in visible(client.get(URL).get_data(as_text=True))
    fake_http(monkeypatch, lambda method, url, body: httpclient.HTTPFailure("connection refused"))
    got = client.post("/admin/settings/clients/drive-check", headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert got["ok"] is False and "connection refused" in got["message"]
    html = client.get(URL).get_data(as_text=True)
    assert 'data-tab-state-text="La última prueba de la unidad de red falló"' in html


def test_disconnect_a_computer(admin, app):
    client, token = admin
    add_user(app, "ana")
    with app.app_context():
        conn, ana = get_db(), get_user(app, "ana")
        _plain, vscode = tokens.create(conn, ana, name="Visual Studio Code (PC-ANA)", scope="write", days=90)
        _plain, other = tokens.create(conn, ana, name="copias", scope="read", days=90)
    assert "PC-ANA" in visible(client.get(URL).get_data(as_text=True))
    h = {**JSON, "X-CSRF-Token": token}
    assert client.post(f"/admin/settings/clients/devices/{other}/disconnect", headers=h).status_code == 404
    got = client.post(f"/admin/settings/clients/devices/{vscode}/disconnect", headers=h).get_json()
    assert got["ok"] and "PC-ANA" in got["message"]
    with app.app_context():
        assert tokens.get(get_db(), vscode) is None and tokens.get(get_db(), other) is not None
    assert last_audit(app, "api_token_revoked")["target"] == "ana"


def test_the_page_updates_itself(admin, app):
    """Se pone al día sola (live.js) con lo que hace un programa o un token nuevo; no con cualquier cosa."""
    from storageweb import changes
    client, _token = admin
    assert 'id="live-config"' in client.get(URL).get_data(as_text=True)
    ids = [changes.watch_id(changes.APPS)]
    with app.app_context():
        conn = get_db()
        before = changes.version(ids)
        audit.log(conn, "settings_updated", None, username="root", detail="general")
        assert changes.version(ids) == before
        audit.log(conn, "download", "equipo:/a.txt", username="ana", detail="webdav")
        assert changes.version(ids) != before
