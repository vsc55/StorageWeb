"""Administración por zonas: Resumen, submenú, buscador (Ctrl+K) y Acceso → Carpetas compartidas."""
from __future__ import annotations

import pytest

from storageweb.core.storage import available_roots
from storageweb.db.repositories import audit, users
from storageweb.web.context import get_db, settings
from tests.helpers import PU, S, add_user, login, page_form, visible, signed_in


@pytest.fixture
def app(make_app, tmp_path):
    (tmp_path / "sw").mkdir()
    return make_app({"storage": {"shares": [
        {"uid": S("software"), "address": "software", "label": "Software", "path": str(tmp_path / "sw"), "users": [PU("ana")], "groups": ["it"]},
        {"uid": S("facturas"), "address": "facturas", "label": "Facturas", "path": str(tmp_path / "no-existe"), "users": ["*"]}]}})


def test_overview_shows_alerts_and_zones(admin):
    client, _ = admin
    html = visible(client.get("/admin/").get_data(as_text=True))
    assert "Necesita tu atención · 1" in html and "La carpeta compartida «Facturas» no existe en el servidor" in html
    assert f'href="/admin/access/shares#share-{S("facturas")}"' in html
    for zone in ("Personas", "Acceso", "Seguridad", "Sistema", "Lo que más se hace"):
        assert zone in html
    assert 'class="rail-badge"' in html  # el globo del Resumen en la barra lateral


def test_overview_has_the_trash_links_jobs_and_security(admin, tmp_path):
    """Lo que se añadió después también sale en el Resumen (vista Por zonas): la papelera (cuánto hay y cuánto
    ocupa), los enlaces activos, las ubicaciones, el programador, la verificación en dos pasos y las comprobaciones
    de la seguridad; y la tarea frecuente de restaurar algo borrado."""
    client, token = admin
    html = visible(client.get("/admin/?view=zones").get_data(as_text=True))
    for text in ("Papelera", "vacía", "Enlaces para compartir", "0 activos", "Ubicaciones de almacenamiento",
                 "Programador", "Verificación en dos pasos", "comprobaciones en orden",
                 "Restaurar algo borrado", "la papelera está vacía"):
        assert text in html, text
    home = tmp_path / "data" / "homes" / "root"
    home.mkdir(parents=True, exist_ok=True)
    (home / "a.txt").write_text("hola")
    client.post("/delete/home/a.txt", data={"_csrf": token})
    html = visible(client.get("/admin/").get_data(as_text=True))
    assert "1 elemento · 4 B" in html and "1 elemento en la papelera" in html


def test_zone_subnav_and_page_kind(admin):
    client, _ = admin
    html = client.get("/admin/groups/list").get_data(as_text=True)
    # Zona Personas: Usuarios, Grupos y Sesiones; la página actual marcada
    assert 'href="/admin/users/"' in html and 'href="/admin/settings/sessions"' in html
    assert 'class="zone-link is-current" href="/admin/groups/"' in html
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert "Bloqueos" in html and "Direcciones bloqueadas" in html and "IPs bloqueadas" not in html
    # La cabecera solo dice «Solo lectura» (en las que solo enseñan); ni «al guardar» ni «al momento»
    head = html[html.index('class="page-card-title"'):html.index("</h1>", html.index('class="page-card-title"')) + 200]
    assert 'class="head-chip"' not in head.split("</div>")[0] and "Se aplica al guardar" not in html
    # Una página por tema: los tokens y WebDAV no están entre las reglas de bloqueo, sino en la suya
    assert 'name="security_api_tokens_enabled"' not in html and 'name="security_webdav_enabled"' not in html
    html = client.get("/admin/settings/apps").get_data(as_text=True)
    assert 'name="security_api_tokens_enabled"' in html and 'name="security_webdav_passwords_enabled"' in html and 'name="security_block_minutes"' not in html
    assert client.get("/admin/settings/ips").status_code == 404           # unida a Bloqueos
    html = client.get("/admin/settings/security_status").get_data(as_text=True)
    assert 'class="head-chip"' in html and "Solo lectura" in html
    # Acceso: la matriz de grupos es una vista de Carpetas compartidas (su entrada del menú, activa) y se recuerda
    html = client.get("/admin/access/shares/matrix").get_data(as_text=True)
    assert 'class="zone-link is-current" href="/admin/access/shares"' in html and "Carpetas compartidas" in html
    assert 'href="/admin/access/shares/matrix" aria-current="page"' in html                 # el cambio de vista
    assert 'href="/admin/access/shares/matrix"' not in html.split('class="zone-nav"')[1].split("</nav>")[0]
    assert client.get("/admin/access/shares").headers["Location"].endswith("/admin/access/shares/matrix")
    assert client.get("/admin/access/shares?view=list").status_code == 200
    assert client.get("/admin/access/shares").status_code == 200                    # ahora, la lista



def test_long_page_names_are_short_in_the_zone_menu(admin):
    """Un nombre que no cabe en una línea del menú junto a su número (más de nav.MENU_CHARS letras) se enseña corto;
    el título de la página y el ``title`` del enlace siguen diciendo el entero."""
    client, _ = admin
    html = client.get("/admin/settings/backups").get_data(as_text=True)
    menu = html[html.index('class="zone-nav"'):html.index("</nav>", html.index('class="zone-nav"'))]
    assert 'title="Copias de seguridad">' in menu and '<span class="zone-label">Copias</span>' in menu
    assert '<span class="zone-label">Almacenamiento</span>' in menu and '<span class="zone-label">Mantenimiento</span>' in menu
    assert "<h1" in html and "Copias de seguridad" in html[html.index("<h1"):html.index("</h1>")]


def test_web_changes_badge_in_subnav(admin):
    client, _ = admin
    data = page_form(client, "/admin/settings/homes")
    data.pop("storage_create_home", None)                      # Carpetas personales: no crearlas al entrar
    client.post("/admin/settings/homes", data=data)
    html = client.get("/admin/access/roles/list").get_data(as_text=True)
    # Submenú: valores no predeterminados por página (los tests ponen rename y delete a True)
    assert "1 ajuste no tiene su valor predeterminado" in html and "2 ajustes no tienen su valor predeterminado" in html


def test_search_json(app, admin):
    client, _ = admin
    add_user(app, "eva", display_name="Eva Martín")
    data = client.get("/admin/search?format=json&q=copia").get_json()
    kinds = {(r["kind"], r["title"]) for r in data["results"]}
    assert ("action", "Hacer una copia ahora") in kinds
    setting = next(r for r in data["results"] if r["kind"] == "setting" and r["url"].endswith("backup_keep_count"))
    assert setting["url"] == "/admin/settings/backups#f-maintenance-backup_keep_count"
    assert setting["where"] == "Sistema → Copias de seguridad"
    # Sin tildes ni mayúsculas, usuarios y carpetas
    titles = [r["title"] for r in client.get("/admin/search?format=json&q=MARTIN").get_json()["results"]]
    assert "Eva Martín" in titles
    results = client.get("/admin/search?format=json&q=factur").get_json()["results"]
    assert {"kind": "share", "url": f"/admin/access/shares/{S('facturas')}"}.items() <= results[0].items()
    # Los secretos nunca salen como valor
    secret = next(r for r in client.get("/admin/search?format=json&q=client secret").get_json()["results"]
                  if r["kind"] == "setting")
    assert secret["hint"] == ""


def test_search_never_shows_json(admin):
    """El valor de un ajuste con forma de diccionario (cuotas por grupo…) se dice en palabras, no con su JSON."""
    from storageweb.web.search import _value
    client, _ = admin
    with client.application.test_request_context():
        assert _value({"quotas": {"group_quotas": {"uno": 5120}}}, "quotas.group_quotas") == "1 elemento"
        assert _value({"vscode": {"groups": [{"group_uid": "a"}, {"group_uid": "b"}]}}, "vscode.groups") == "2 elementos"
        assert _value({"quotas": {"group_quotas": {}}}, "quotas.group_quotas") == "vacío"


def test_search_page_without_js(admin):
    client, _ = admin
    html = client.get("/admin/search?q=proxy").get_data(as_text=True)
    assert "Red y HTTPS" in html and 'href="/admin/settings/network"' in html
    assert "Nada con «zzzz»." in client.get("/admin/search?q=zzzz").get_data(as_text=True)


def test_search_is_admin_only(app, logged):
    client, _ = logged
    assert client.get("/admin/search?format=json&q=a").status_code in (302, 403)
    assert 'id="admin-search"' not in client.get("/f/home/").get_data(as_text=True)


def test_folder_list_and_detail(admin):
    client, _ = admin
    html = visible(client.get("/admin/access/shares").get_data(as_text=True))
    assert "Software" in html and "Facturas" in html and "No existe en el servidor: créala o cambia su ruta." in html
    assert 'class="status-bar is-bad" id="shares-band"' in html and "no existe en el servidor" in html   # la banda
    html = client.get(f"/admin/access/shares/{S('software')}").get_data(as_text=True)
    assert f'name="entry_ref" value="{PU("ana")}"' in html and 'name="entry_ref" value="it"' in html   # ana, por su uid
    assert client.get(f"/admin/access/shares/{S('nada')}").status_code == 404


def test_folder_access_levels(app, admin, tmp_path):
    client, _ = admin
    add_user(app, "ana")
    data = page_form(client, f"/admin/access/shares/{S('software')}")
    data["entry_access_level"] = ["read", "none"]          # ana solo lectura; se quita el grupo it
    data.update({"add_kind": ["group"], "add_ref": ["Fin"], "add_access_level": ["read"]})
    resp = client.post(f"/admin/access/shares/{S('software')}", data=data)
    assert resp.status_code == 302 and resp.location.endswith(f"/admin/access/shares/{S('software')}")    # su ficha
    with app.test_request_context():
        share = settings()["storage"]["shares"][0]
        assert share["users"] == [PU("ana")] and share["read_only_users"] == [PU("ana")]
        assert share["groups"] == ["fin"] and share["read_only_groups"] == ["fin"]
        ana = users.get_by_username(get_db(), "ana")
        root = next(r for r in available_roots(ana, settings()) if r["address"] == "software")
        assert root["read_only"] is True
        assert audit.recent(get_db(), 1)[0]["action"] == "share_updated"
    user = app.test_client()
    login(user, "ana")
    html = user.get("/f/software/").get_data(as_text=True)
    assert 'id="upload' not in html or "disabled" in html  # sin escritura no se puede subir


def test_folder_create_validate_and_delete(app, admin, tmp_path):
    client, _ = admin
    data = page_form(client, "/admin/access/shares/new")
    data.update({"address": ["home"], "label": ["Casa"], "path": [str(tmp_path)]})
    resp = client.post("/admin/access/shares/new", data=data)
    assert resp.status_code == 400 and "reservada" in resp.get_data(as_text=True)
    data.update({"address": ["equipo"], "add_kind": ["all"], "add_ref": [""], "add_access_level": ["read"]})
    assert client.post("/admin/access/shares/new", data=data).status_code == 302
    with app.test_request_context():
        new = settings()["storage"]["shares"][-1]
        assert new["address"] == "equipo" and new["users"] == ["*"] and new["read_only_users"] == ["*"]
    token = page_form(client, f"/admin/access/shares/{new['uid']}")["_csrf"][0]            # su uid, uno nuevo
    assert client.post(f"/admin/access/shares/{new['uid']}/delete", data={"_csrf": token}).status_code == 302
    with app.test_request_context():
        assert [s["address"] for s in settings()["storage"]["shares"]] == ["software", "facturas"]
        assert audit.recent(get_db(), 1)[0]["action"] == "share_deleted"
    assert tmp_path.exists()  # los archivos no se tocan


def test_locked_settings_are_marked(make_app, write_config):
    """Los ajustes fijados en config.json o en el entorno: candado con cuántos en el menú de la zona y la lista
    arriba de la página, con enlace a cada uno."""
    import json
    import os
    from tests.helpers import add_user, login

    app = make_app()
    path = write_config({"storage": {"show_dotfiles": True}, "tables": {"folder_page_size": 300}})   # config.json con dos ajustes fijos
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(data), encoding="utf-8")
    os.environ["STORAGEWEB_UPLOADS__MAX_FILE_SIZE_MB"] = "100"
    try:
        from storageweb import create_app
        app = create_app(str(path))
        app.testing = True
        client, _ = signed_in(app, "root", role="admin", csrf_url=None)
        html = client.get("/admin/settings/appearance").get_data(as_text=True)
        files = client.get("/admin/settings/files").get_data(as_text=True)
    finally:
        del os.environ["STORAGEWEB_UPLOADS__MAX_FILE_SIZE_MB"]
    # En el menú de la zona, el candado de cada página: 2 en Apariencia, 1 en Archivos
    assert 'class="pill pill-lock"' in html and "2 ajustes están fijados en config.json o en el entorno" in html
    assert "1 ajuste está fijado en config.json o en el entorno" in html
    assert "2 ajustes de esta página están fijados fuera de la web" in html and 'href="#f-tables-folder_page_size"' in html
    assert "STORAGEWEB_UPLOADS__MAX_FILE_SIZE_MB" in files and "STORAGEWEB_UPLOADS__MAX_FILE_SIZE_MB" not in html
