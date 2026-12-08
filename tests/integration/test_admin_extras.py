"""Bloqueo de IPs, mantenimiento (copias, compactación, CSV), marca y extras de Entra ID desde la web."""
import io
import json
import re
import subprocess  # noqa: F401  (los comandos de la CLI se prueban en proceso)

import pytest

from storageweb.core import ipban
from storageweb.db.repositories import ip_rules
from storageweb.providers.entra import check as entra_check, directory as entra_directory, register as entra_register
from storageweb.web.context import get_db
from tests.helpers import PASSWORD, add_user, get_csrf, U, signed_in

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
OTHER_IP = {"REMOTE_ADDR": "203.0.113.50"}


pytestmark = pytest.mark.usefixtures("fresh_ipban")


# --------------------------------------------------------------------------- IPs

def test_blocked_ip_gets_403(app, admin):
    client, token = admin
    resp = client.post("/admin/settings/security/ip", data={"_csrf": token, "kind": "ban", "network": "203.0.113.0/24",
                                                            "minutes": "0", "reason": "pruebas"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/admin/settings/security#ip-rules")
    blocked = app.test_client()
    resp = blocked.get("/login", environ_base=OTHER_IP)
    assert resp.status_code == 403 and "bloqueada" in resp.get_data(as_text=True)
    html = client.get("/admin/settings/security").get_data(as_text=True)
    assert "203.0.113.0/24" in html and "pruebas" in html
    with app.app_context():
        rule = ip_rules.list_rules(get_db(), "ban")[0]
    client.post(f"/admin/settings/security/ip/{rule['id']}/delete", data={"_csrf": token})
    assert blocked.get("/login", environ_base=OTHER_IP).status_code == 200


def test_cannot_block_own_address(app, admin):
    client, token = admin
    html = client.post("/admin/settings/security/ip", data={"_csrf": token, "kind": "ban", "network": "127.0.0.1"},
                       follow_redirects=True).get_data(as_text=True)
    assert "No puedes bloquear la dirección que estás usando" in html


def test_automatic_ban_from_failed_logins(make_app):
    app = make_app({"security": {"ipban_threshold": 3, "max_login_failures": 50}})
    add_user(app, "ana")
    client = app.test_client()
    for _ in range(3):
        token = get_csrf(client, "/login") if False else None
        page = client.get("/login", environ_base=OTHER_IP).get_data(as_text=True)
        import re
        csrf = re.search(r'name="_csrf" value="([^"]+)"', page).group(1)
        client.post("/login", data={"_csrf": csrf, "username": "ana", "password": "mala"}, environ_base=OTHER_IP)
    assert client.get("/login", environ_base=OTHER_IP).status_code == 403
    assert app.test_client().get("/login").status_code == 200          # 127.0.0.1 nunca se bloquea
    assert token is None


def test_cli_ip_unban(app, make_app):
    from storageweb import cli

    with app.app_context():
        ipban.ban(get_db(), "198.51.100.7", by="root")
    cfg_path = app.config["SW"]["_config_path"]
    assert cli.main(["--config", cfg_path, "ip-unban", "--all"]) == 0
    with app.app_context():
        assert ip_rules.list_rules(get_db(), "ban") == []
    assert cli.main(["--config", cfg_path, "ip-allow", "10.0.0.0/8"]) == 0
    assert cli.main(["--config", cfg_path, "ip-list"]) == 0


# --------------------------------------------------------------------------- mantenimiento

def test_backups_from_the_web(app, admin):
    client, token = admin
    resp = client.post("/admin/settings/maintenance/backups", data={"_csrf": token})
    assert resp.status_code == 302
    html = client.get("/admin/settings/backups").get_data(as_text=True)
    import re
    name = re.search(r"<code>(storageweb-backup-[^<]+)</code>", html).group(1)
    resp = client.get(f"/admin/settings/maintenance/backups/{name}")
    assert resp.status_code == 200 and resp.data[:2] == b"\x1f\x8b" and "attachment" in resp.headers["Content-Disposition"]
    resp.close()  # en Windows el fichero no se puede borrar mientras la respuesta lo tenga abierto
    assert client.get("/admin/settings/maintenance/backups/..%2Fconfig.json").status_code == 404
    client.post(f"/admin/settings/maintenance/backups/{name}/delete", data={"_csrf": token})
    assert f"<code>{name}</code>" not in client.get("/admin/settings/backups").get_data(as_text=True)


def test_vacuum_purge_and_csv(app, admin):
    client, token = admin
    assert client.post("/admin/settings/maintenance/vacuum", data={"_csrf": token}).status_code == 302
    # Limpiar la auditoría ya: en Seguridad → Auditoría (no en Mantenimiento)
    html = client.post("/admin/audit/purge", data={"_csrf": token}, follow_redirects=True).get_data(as_text=True)
    assert "Define antes la retención" in html
    assert client.post("/admin/settings/maintenance/purge", data={"_csrf": token}).status_code == 404
    page = client.get("/admin/settings/maintenance").get_data(as_text=True)
    assert "audit/purge" not in page and "audit/export" not in page
    resp = client.get("/admin/audit/export?action=login")
    text = resp.data.decode("utf-8-sig")
    assert resp.mimetype == "text/csv" and text.splitlines()[0] == "ts,level,username,user_uid,action,target,target_uid,ip,detail"
    # El desplegable Exportar de la auditoría: CSV y JSON, con los filtros puestos
    page = client.get("/admin/settings/audit?action=login").get_data(as_text=True)
    assert "/admin/audit/export?format=csv&amp;action=login" in page and "/admin/audit/export?format=json&amp;action=login" in page
    rows = client.get("/admin/audit/export?format=json&action=login").get_json()
    assert rows and set(rows[0]) == {"ts", "level", "username", "user_uid", "action", "target", "target_uid", "ip", "detail"}
    assert {r["action"] for r in rows} == {"login"}
    assert client.get("/admin/audit/export?format=xml").status_code == 404
    assert ",root," in text and ",login," in text and "db_vacuum" not in text     # (entre los dos, el uid de root)


def test_every_task_has_a_label_and_hint():
    """La página de Mantenimiento enseña cada tarea con su nombre y qué hace: ninguna sin ellos."""
    from storageweb.core import maintenance
    from pathlib import Path

    import storageweb
    icons = (Path(storageweb.__file__).parent / "web" / "templates" / "_icons.html").read_text(encoding="utf-8")
    for t in maintenance.tasks():
        assert str(t.label) != t.name and str(t.hint), t.name
        assert f'id="i-{t.icon}"' in icons, (t.name, t.icon)          # su icono existe


def test_maintenance_page_and_run_now(app, admin):
    from storageweb.core import maintenance
    from storageweb.db.repositories import audit
    client, token = admin
    html = client.get("/admin/settings/maintenance").get_data(as_text=True)
    assert "Comprobar la papelera" in html and "Ejecutar ahora" in html and 'id="task-trash_check"' in html
    assert "Compactar la base de datos" in html                  # la base de datos vive aquí, no en Copias
    assert "Compactar la base de datos" not in client.get("/admin/settings/backups").get_data(as_text=True)

    assert "&#34;task&#34;: &#34;trash_check&#34;" in html     # con JavaScript, una tarea con su ventana (data-job)
    # Sin JavaScript: la misma tarea (en los tests, en la petición) y lo que encontró en el aviso
    resp = client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "cleanup"},
                       follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "«Cerrar las sesiones caducadas» hecha: Todo en orden. Sesiones caducadas cerradas: 0" in html
    with app.app_context():
        conn = get_db()
        assert maintenance.state(conn).get("cleanup")       # apuntada como hecha
        rows = audit.recent(conn, action="maintenance_run")
        assert rows and rows[0]["target"] is None and rows[0]["detail"] == "task=cleanup closed=0"

    assert client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "nada"}).status_code == 404
    assert client.post("/admin/settings/maintenance/run", data={"task": "trash_check"}).status_code in (302, 400, 403)

    assert maintenance._claim("trash_check")                    # ya en marcha (la programada, otro clic)
    try:
        html = client.get("/admin/settings/maintenance").get_data(as_text=True)
        assert "En marcha…" in html
        html = client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "trash_check"},
                           follow_redirects=True).get_data(as_text=True)
        assert "«Comprobar la papelera» ya está en marcha." in html
    finally:
        maintenance._release("trash_check")


def test_maintenance_run_needs_admin(app, logged):
    client, token = logged
    assert client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "cleanup"}).status_code == 403


# --------------------------------------------------------------------------- marca

def test_logo_and_color(app, admin):
    client, token = admin
    resp = client.post("/admin/settings/branding/logo", data={"_csrf": token, "logo": (io.BytesIO(PNG), "mi-logo.png")},
                       content_type="multipart/form-data")
    assert resp.status_code == 302
    html = client.get("/f/home/").get_data(as_text=True)
    assert "/brand/logo?v=" in html
    assert app.test_client().get("/brand/logo").data == PNG                  # también sin iniciar sesión
    from tests.helpers import page_form
    data = page_form(client, "/admin/settings/appearance")          # Sistema → Apariencia → Tema y marca
    data.update({"primary_color": ["custom"], "primary_custom": ["#AA3300"]})       # «Otro…», con su selector
    assert client.post("/admin/settings/appearance", data=data).status_code == 302
    html = app.test_client().get("/login").get_data(as_text=True)
    assert "/brand.css?v=" in html
    assert "--primary: #aa3300" in client.get("/brand.css").get_data(as_text=True)
    page = client.get("/admin/settings/appearance").get_data(as_text=True)
    assert 'name="primary_color" value="custom" checked' in page and 'value="#aa3300" aria-label="Tu propio color principal"' in page
    # Una de las muestras, y la de serie («»: sin color propio)
    data.update({"primary_color": ["#7c3aed"]})
    client.post("/admin/settings/appearance", data=data)
    assert "--primary: #7c3aed" in client.get("/brand.css").get_data(as_text=True)
    assert 'name="primary_color" value="#7c3aed" checked' in client.get("/admin/settings/appearance").get_data(as_text=True)
    data.update({"primary_color": [""]})
    client.post("/admin/settings/appearance", data=data)
    assert 'name="primary_color" value="" checked' in client.get("/admin/settings/appearance").get_data(as_text=True)
    client.post("/admin/settings/branding/logo/delete", data={"_csrf": token})
    assert app.test_client().get("/brand/logo").status_code == 404


def test_svg_logo_is_sandboxed_and_bad_files_refused(app, admin):
    client, token = admin
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
    client.post("/admin/settings/branding/logo", data={"_csrf": token, "logo": (io.BytesIO(svg), "l.svg")},
                content_type="multipart/form-data")
    resp = app.test_client().get("/brand/logo")
    assert resp.mimetype == "image/svg+xml" and "sandbox" in resp.headers["Content-Security-Policy"]
    html = client.post("/admin/settings/branding/logo", data={"_csrf": token, "logo": (io.BytesIO(b"GIF89a"), "l.gif")},
                       content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
    assert "PNG, JPEG, WebP o SVG" in html


# --------------------------------------------------------------------------- Entra ID

@pytest.fixture
def entra_admin(make_app, monkeypatch):
    app = make_app({"auth": {"entraid": {"tenant_id": "t1", "client_id": "c1", "client_secret": "s",
                                       "secret_expires": "2000-01-01"}}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    monkeypatch.setattr(entra_register, "device_start", lambda *a: {
        "device_code": "dc", "user_code": "CODE-1", "verification_uri": "https://microsoft.com/devicelogin"})
    monkeypatch.setattr(entra_register, "device_poll", lambda *a: {"access_token": "tok"})
    return app, client, get_csrf(client, "/admin/settings/auth")


def test_secret_expiry_banner_and_rotation(entra_admin, monkeypatch):
    from storageweb.web.context import settings

    app, client, token = entra_admin
    html = client.get("/f/home/").get_data(as_text=True)
    assert "El secreto de Entra ID ha caducado" in html and "Renovar el secreto" in html
    monkeypatch.setattr(entra_register, "rotate_secret", lambda tok, cid, **kw: {
        "client_secret": "nuevo", "secret_expires": "2099-01-01T00:00:00+00:00"})
    client.post("/admin/settings/entra/rotate", data={"_csrf": token})
    assert 'value="CODE-1"' in client.get("/admin/settings/entra/register").get_data(as_text=True)
    resp = client.post("/admin/settings/entra/register/poll", data={"_csrf": token})
    assert resp.location.endswith("/admin/settings/auth")
    with app.test_request_context():
        en = settings()["auth"]["entraid"]
    assert en["client_secret"] == "nuevo" and en["secret_expires"].startswith("2099")
    assert "Renovar el secreto" not in client.get("/f/home/").get_data(as_text=True)
    assert "entra_secret_rotated" in client.get("/admin/settings/audit").get_data(as_text=True)


def test_grant_groups_and_group_names(entra_admin, monkeypatch):
    app, client, token = entra_admin
    granted = []
    monkeypatch.setattr(entra_register, "grant_group_read", lambda tok, cid: granted.append(cid))
    client.post("/admin/settings/entra/grant-groups", data={"_csrf": token})
    client.post("/admin/settings/entra/register/poll", data={"_csrf": token})
    assert granted == ["c1"]

    gid = "11111111-1111-1111-1111-111111111111"
    monkeypatch.setattr(entra_directory, "names_for", lambda ecfg, ids: {gid: "Sistemas"} if gid in ids else {})
    monkeypatch.setattr(entra_directory, "search_groups", lambda ecfg, q, limit=20: [{"id": gid, "name": "Sistemas"}])
    uid = add_user(app, "eva@x.com", password=None, source="entraid", external_id="o-eva")
    from storageweb.core import groups as gc
    with app.app_context():
        gc.sync_external(get_db(), uid, "entraid", [gid])
    html = client.get("/admin/groups/pending").get_data(as_text=True)       # la vista «Sin dar de alta»
    assert "<strong>Sistemas</strong>" in html and f"external_id={gid}" in html
    assert client.post("/admin/groups/directory/entraid/search", json={"q": "Sis"}, headers={"X-CSRF-Token": token}).get_json()["groups"][0]["name"] == "Sistemas"
    html = client.get(f"/admin/users/{U(uid)}").get_data(as_text=True)
    assert "<strong>Sistemas</strong>" in html


def test_group_picker_endpoints(entra_admin, monkeypatch):
    """Lo que pide el buscador de grupos de la tarjeta de Entra ID: la búsqueda dice si se pudo leer el directorio
    (``readable``) y los App Roles de la aplicación llegan aparte; todo solo para administradores."""
    app, client, token = entra_admin
    roles = [{"value": "StorageWeb.Admin", "name": "StorageWeb Admin", "description": "Todo"}]
    monkeypatch.setattr(entra_directory, "app_roles", lambda ecfg: roles)
    assert client.get("/admin/groups/directory/entraid/roles").get_json() == {"roles": roles, "readable": True}
    monkeypatch.setattr(entra_directory, "app_roles", lambda ecfg: None)          # sin Application.Read.All
    assert client.get("/admin/groups/directory/entraid/roles").get_json() == {"roles": [], "readable": False}
    monkeypatch.setattr(entra_directory, "search_groups", lambda ecfg, q, limit=20: None)
    found = client.post("/admin/groups/directory/entraid/search", json={"q": "Sis"},
                        headers={"X-CSRF-Token": token}).get_json()
    assert found["groups"] == [] and found["readable"] is False
    assert client.get("/admin/groups/directory/entraid/search?q=Sis").status_code == 405    # nunca en la URL
    assert client.get("/admin/groups/directory/nada/roles").status_code == 404
    other, _ = signed_in(app, "pepe", csrf_url=None, role="user")
    assert other.get("/admin/groups/directory/entraid/roles").status_code in (302, 403)
    assert other.post("/admin/groups/directory/entraid/search", json={"q": "Sis"}).status_code in (302, 400, 403)


def test_check_shows_grant_button_when_groups_missing(entra_admin, monkeypatch):
    _app, client, token = entra_admin
    monkeypatch.setattr(entra_check, "check", lambda ecfg, uri, secret_is_new=False, **_kw: [
        {"key": "secret", "ok": True, "message": "ok"},
        {"key": "groups", "ok": False, "message": "sin permiso", "fixable": True}])
    client.post("/admin/settings/entra/test", data={"_csrf": token})
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "Reparar automáticamente" in html and 'form="entra-repair-form"' in html
    assert PASSWORD


def test_entra_settings_show_group_names_and_search(make_app, monkeypatch):
    """Ajustes de Entra ID: junto a cada Object ID de las asociaciones y de los grupos permitidos se ve el nombre
    del grupo (sin JS, debajo; con JS, la tabla de admin/group-picker.js con los datos de #group-picker-config)."""
    gid, other = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
    app = make_app({"auth": {"entraid": {"tenant_id": "t1", "client_id": "c1", "client_secret": "s",
                                       "role_mappings": {gid: "admin", "StorageWeb.User": "user"},
                                       "allowed_groups": [gid, other]}}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    asked = []

    def info(ecfg, ids):
        asked.append(sorted(ids))
        return {gid: {"name": "Sistemas", "description": "", "kind": "security"}} if gid in ids else {}
    monkeypatch.setattr(entra_directory, "info_for", info)
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert '<small class="muted">Sistemas</small>' in html                 # mapeo: el nombre bajo el Object ID
    assert "Sistemas · " + other in html                   # grupos permitidos: nombre o, si no se sabe, el id
    assert 'data-group-roles="group-picker-config"' in html and 'name="entraid_allowed_groups"' in html and "data-group-allowed" in html
    assert "js/admin/group-picker.js" in html and "js/admin/directory.js" not in html
    assert asked and asked[-1] == sorted([gid, other])      # solo los Object IDs, no los App Roles
    picker = json.loads(re.search(r'id="group-picker-config">(.*?)</script>', html, re.S).group(1))
    assert picker["search"] == "/admin/groups/directory/entraid/search"
    assert picker["roles"] == "/admin/groups/directory/entraid/roles" and picker["directory"] is True
    assert picker["suggest"] == ["StorageWeb.Admin", "StorageWeb.User", "StorageWeb.None"]
    assert picker["known"] == {gid: {"name": "Sistemas", "kind": "security"}}


def test_entra_settings_without_directory_keep_plain_ids(make_app):
    app = make_app({"auth": {"entraid": {"tenant_id": "", "client_id": "", "client_secret": "",  # sin directorio
                                       "role_mappings": {"StorageWeb.Admin": "admin"}}}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert 'value="StorageWeb.Admin"' in html
    picker = json.loads(re.search(r'id="group-picker-config">(.*?)</script>', html, re.S).group(1))
    # Sin directorio: los App Roles de StorageWeb se ofrecen igual; ni búsqueda ni lectura de los de la aplicación
    assert picker["search"] == "" and picker["roles"] == "" and picker["directory"] is False
    assert picker["suggest"] == ["StorageWeb.Admin", "StorageWeb.User", "StorageWeb.None"]



def test_repair_flow_fixes_and_saves_a_new_secret(entra_admin, monkeypatch):
    """«Reparar automáticamente»: con el secreto mal, inicia sesión con Microsoft, arregla y guarda el secreto nuevo."""
    from storageweb.web.context import settings

    app, client, token = entra_admin
    results = [{"key": "metadata", "ok": True, "message": "ok"},
               {"key": "redirect", "ok": False, "message": "no registrada", "fixable": True},
               {"key": "secret", "ok": False, "message": "no válido", "fixable": True}]
    monkeypatch.setattr(entra_check, "check", lambda ecfg, uri, secret_is_new=False, **_kw: results)
    client.post("/admin/settings/entra/test", data={"_csrf": token})
    calls = []

    def repair(tok, client_id, *, redirect_uri, new_secret, logout_url, **kw):
        calls.append((client_id, redirect_uri, new_secret, logout_url))
        return {"fixed": ["Redirect URI añadida", "Secreto nuevo"], "warnings": [],
                "signin_consent": ["openid", "profile", "email", "User.Read"],
                "client_secret": "nuevo-secreto", "secret_expires": "2028-11-15T00:00:00+00:00"}
    monkeypatch.setattr(entra_register, "repair_app", repair)
    resp = client.post("/admin/settings/entra/repair", data={"_csrf": token})
    # El código, en el modal común sobre la pestaña de Entra ID (no en otra página)
    assert resp.status_code == 302 and resp.location.endswith("/admin/settings/auth#p-entraid")
    page = client.get(resp.location).get_data(as_text=True)
    assert 'id="device-flow"' in page and "Reparar la aplicación en Entra ID" in page
    resp = client.post("/admin/settings/entra/register/poll", data={"_csrf": token},
                       headers={"Accept": "application/json"})
    data = resp.get_json()
    assert data["status"] == "complete" and "Reparado" in data["message"]
    assert calls == [("c1", "http://localhost/auth/entraid/callback", True,
                      "http://localhost/auth/entraid/frontchannel-logout")]
    with app.app_context():
        assert settings()["auth"]["entraid"]["client_secret"] == "nuevo-secreto"
        from storageweb.core import accounts
        assert accounts.last_signin_scopes(get_db(), "entraid")["source"] == "consent"
    assert "entra_app_repaired" in client.get("/admin/settings/audit").get_data(as_text=True)


def test_cancel_a_repair_goes_back_to_the_entra_tab(entra_admin, monkeypatch):
    """Cancelar reparar (o renovar) vuelve a Inicio de sesión, a la pestaña de Entra ID: la aplicación ya estaba
    configurada. Cancelar un registro, en cambio, vuelve a la página de registrar."""
    _app, client, token = entra_admin
    results = [{"key": "redirect", "ok": False, "message": "no registrada", "fixable": True}]
    monkeypatch.setattr(entra_check, "check", lambda ecfg, uri, secret_is_new=False, **_kw: results)
    client.post("/admin/settings/entra/test", data={"_csrf": token})
    assert client.post("/admin/settings/entra/repair", data={"_csrf": token}).location.endswith("#p-entraid")
    back = client.post("/admin/settings/entra/register/cancel", data={"_csrf": token})
    assert back.location.endswith("/admin/settings/auth#p-entraid")
    client.post("/admin/settings/entra/rotate", data={"_csrf": token})
    assert client.post("/admin/settings/entra/register/cancel", data={"_csrf": token}).location.endswith("#p-entraid")


def test_the_details_of_the_test_can_be_hidden(entra_admin, monkeypatch):
    """«Ocultar» quita la prueba del estado (al recargar ya no sale), y probar otra vez la enseña de nuevo."""
    _app, client, token = entra_admin
    results = [{"key": "metadata", "ok": True, "message": "El tenant existe y responde"}]
    monkeypatch.setattr(entra_check, "check", lambda ecfg, uri, secret_is_new=False, **_kw: results)
    client.post("/admin/settings/entra/test", data={"_csrf": token})
    assert "El tenant existe y responde" in client.get("/admin/settings/auth").get_data(as_text=True)
    back = client.post("/admin/settings/entra/test/hide", data={"_csrf": token})
    assert back.location.endswith("/admin/settings/auth#p-entraid")
    page = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "El tenant existe y responde" not in page and "data-check-result" not in page
    client.post("/admin/settings/entra/test", data={"_csrf": token})
    assert "El tenant existe y responde" in client.get("/admin/settings/auth").get_data(as_text=True)


def test_no_repair_button_when_nothing_can_be_fixed(entra_admin, monkeypatch):
    _app, client, token = entra_admin
    monkeypatch.setattr(entra_check, "check", lambda ecfg, uri, secret_is_new=False, **_kw: [
        {"key": "metadata", "ok": False, "message": "el tenant no existe"}])
    client.post("/admin/settings/entra/test", data={"_csrf": token})
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "Reparar automáticamente" not in html
    assert "Reparar la aplicación" in html and 'form="entra-repair-form"' in html  # siempre a mano con una aplicación
    assert "https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationMenuBlade/~/Overview/appId/c1" in html


def test_an_ipv4_seen_as_ipv6_is_the_same_address(make_app):
    """Con un servidor que escucha en «::» con doble pila, una IPv4 llega como «::ffff:a.b.c.d»: es la misma dirección
    para los bloqueos, las listas blancas y el contador de intentos fallidos (y así se apunta en la auditoría)."""
    app = make_app({"security": {"ipban_threshold": 2, "max_login_failures": 50}})
    add_user(app, "ana")
    mapped = {"REMOTE_ADDR": "::ffff:203.0.113.60"}
    plain = {"REMOTE_ADDR": "203.0.113.60"}
    client = app.test_client()
    for env in (plain, mapped):                       # un fallo con cada forma: dos de la misma IP
        token = get_csrf(client)
        client.post("/login", data={"username": "ana", "password": "mala", "_csrf": token}, environ_base=env)
    assert client.get("/login", environ_base=mapped).status_code == 403
    assert client.get("/login", environ_base=plain).status_code == 403
    with app.app_context():
        assert {r["ip"] for r in get_db().execute("SELECT ip FROM audit_log WHERE action = 'login_failed'")} == \
            {"203.0.113.60"}
    with app.app_context():
        ipban.ban(get_db(), "198.51.100.8", by="root")
    ipban.invalidate()
    assert app.test_client().get("/login", environ_base={"REMOTE_ADDR": "::ffff:198.51.100.8"}).status_code == 403
    assert ipban.canonical_ip("::ffff:10.0.0.1") == "10.0.0.1" and ipban.canonical_ip("2001:db8:0::1") == "2001:db8::1"
    assert ipban.canonical_ip("no-es-una-ip") == "no-es-una-ip"
