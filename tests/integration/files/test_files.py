import io
import os
import re

import pytest

from tests.helpers import PU, S, add_user, get_csrf, last_audit, login, signed_in, update_settings, visible
from storageweb.web.context import get_db


def upload(client, token, url, files, as_json=True):
    data = {"files": [(io.BytesIO(content), name) for name, content in files]}
    headers = {"X-CSRF-Token": token}
    if as_json:
        headers["Accept"] = "application/json"
    return client.post(url, data=data, headers=headers, content_type="multipart/form-data")


def test_home_created_on_first_access(logged, home):
    client, _ = logged
    assert home.is_dir()
    html = client.get("/f/home/").get_data(as_text=True)
    assert "Mi carpeta" in html and "Esta carpeta está vacía" in html


def test_upload_and_download(logged, home):
    client, token = logged
    resp = upload(client, token, "/upload/home/", [("informe año.txt", b"contenido")])
    assert resp.status_code == 200
    assert resp.get_json() == {"saved": ["informe año.txt"], "errors": []}
    assert (home / "informe año.txt").read_bytes() == b"contenido"

    resp = client.get("/download/home/informe año.txt")
    assert resp.status_code == 200 and resp.data == b"contenido"
    assert "attachment" in resp.headers["Content-Disposition"]


def test_upload_without_csrf_rejected(logged, home):
    client, _ = logged
    resp = upload(client, "malo", "/upload/home/", [("a.txt", b"x")])
    assert resp.status_code == 400
    assert not (home / "a.txt").exists()


def test_upload_form_fallback_redirects(logged, home):
    client, token = logged
    resp = client.post("/upload/home/", data={"files": [(io.BytesIO(b"x"), "a.txt")], "_csrf": token},
                       content_type="multipart/form-data")
    assert resp.status_code == 302
    assert (home / "a.txt").exists()


def test_upload_duplicate_gets_suffix(logged, home):
    client, token = logged
    upload(client, token, "/upload/home/", [("a.txt", b"1")])
    upload(client, token, "/upload/home/", [("a.txt", b"2")])
    assert (home / "a.txt").read_bytes() == b"1"
    assert (home / "a (1).txt").read_bytes() == b"2"


def test_upload_filename_traversal_is_neutralized(logged, home, tmp_path):
    client, token = logged
    upload(client, token, "/upload/home/", [("../../escape.txt", b"x")])
    assert (home / "escape.txt").exists()
    assert not (tmp_path / "data" / "escape.txt").exists()


def test_upload_too_large(logged, home):
    client, token = logged
    resp = upload(client, token, "/upload/home/", [("big.bin", b"x" * (6 * 1024 * 1024))])
    assert resp.status_code == 413
    assert not (home / "big.bin").exists()


def test_the_form_respects_the_maximum_size(app, logged, home):
    """El formulario sin JavaScript: el navegador no mira el tamaño, así que lo mira el servidor."""
    client, token = logged
    update_settings(app, uploads={"max_file_size_mb": 1})
    resp = client.post("/upload/home/", data={"files": [(io.BytesIO(b"x" * (1024 * 1024 + 1)), "big.bin"),
                                                        (io.BytesIO(b"x"), "a.txt")], "_csrf": token},
                       content_type="multipart/form-data", follow_redirects=True)
    assert "big.bin: Ocupa más de 1,0 MB." in visible(resp.get_data(as_text=True))
    assert [p.name for p in home.iterdir()] == ["a.txt"]
    assert "big.bin" in last_audit(app, "upload_failed")["target"]


def test_no_temp_files_left(logged, home):
    client, token = logged
    upload(client, token, "/upload/home/", [("a.txt", b"x"), ("b.txt", b"y")])
    assert sorted(p.name for p in home.iterdir()) == ["a.txt", "b.txt"]


def test_mkdir_and_nested_upload(logged, home):
    client, token = logged
    client.post("/mkdir/home/", data={"name": "Proyectos", "_csrf": token})
    assert (home / "Proyectos").is_dir()
    upload(client, token, "/upload/home/Proyectos", [("a.bin", b"x")])
    assert (home / "Proyectos" / "a.bin").exists()
    html = client.get("/f/home/Proyectos").get_data(as_text=True)
    assert "a.bin" in html and "Proyectos" in html


def test_mkdir_invalid_or_existing(logged, home):
    client, token = logged
    client.post("/mkdir/home/", data={"name": "x", "_csrf": token})
    html = client.post("/mkdir/home/", data={"name": "x", "_csrf": token},
                       follow_redirects=True).get_data(as_text=True)
    assert "Ya existe" in html
    html = client.post("/mkdir/home/", data={"name": "..", "_csrf": token},
                       follow_redirects=True).get_data(as_text=True)
    assert "no válido" in html


def test_listing_sorted_and_hidden(logged, home):
    client, _ = logged
    (home / "zeta.txt").write_text("z")
    (home / "Alfa").mkdir()
    (home / ".oculto").write_text("o")
    html = client.get("/f/home/").get_data(as_text=True)
    assert html.index("Alfa") < html.index("zeta.txt")
    assert ".oculto" not in html


def test_rename(logged, home):
    client, token = logged
    (home / "viejo.txt").write_text("x")
    client.post("/rename/home/viejo.txt", data={"name": "nuevo.txt", "_csrf": token})
    assert (home / "nuevo.txt").exists() and not (home / "viejo.txt").exists()


def test_rename_conflict(logged, home):
    client, token = logged
    (home / "a.txt").write_text("a")
    (home / "b.txt").write_text("b")
    html = client.post("/rename/home/a.txt", data={"name": "b.txt", "_csrf": token},
                       follow_redirects=True).get_data(as_text=True)
    assert "Ya existe" in html
    assert (home / "b.txt").read_text() == "b"


def test_delete_file_and_folder(logged, home):
    client, token = logged
    (home / "a.txt").write_text("a")
    (home / "dir" / "sub").mkdir(parents=True)
    (home / "dir" / "sub" / "x").write_text("x")
    client.post("/delete/home/a.txt", data={"_csrf": token})
    client.post("/delete/home/dir", data={"_csrf": token})
    assert [p.name for p in home.iterdir()] == [".sw-trash"]           # a la papelera (tests/integration/files/test_trash.py)


def test_cannot_delete_root(logged, home):
    client, token = logged
    assert client.post("/delete/home/", data={"_csrf": token}).status_code in (404, 405)
    assert home.is_dir()


def test_delete_symlink_removes_link_not_target(logged, home):
    client, token = logged
    (home / "real").mkdir()
    (home / "real" / "dato.txt").write_text("x")
    try:
        os.symlink(home / "real", home / "enlace", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("El sistema no permite crear symlinks")
    client.post("/delete/home/enlace", data={"_csrf": token})
    assert not (home / "enlace").exists()
    assert (home / "real" / "dato.txt").exists()


@pytest.mark.parametrize("url", [
    "/download/home/../../config.json",
    "/download/home/..%2F..%2Fconfig.json",
    "/f/home/../../",
    "/download/home/%2e%2e/%2e%2e/config.json",
])
def test_path_traversal(logged, url):
    client, _ = logged
    resp = client.get(url, follow_redirects=True)
    assert resp.status_code == 404


def test_users_are_isolated(app, client, tmp_path):
    add_user(app, "ana")
    add_user(app, "beto")
    login(client, "beto")
    token = get_csrf(client, "/f/home/")
    upload(client, token, "/upload/home/", [("de-beto.txt", b"x")])
    client.post("/logout", data={"_csrf": token})
    login(client, "ana")
    assert "de-beto.txt" not in client.get("/f/home/").get_data(as_text=True)
    assert client.get("/download/home/../beto/de-beto.txt").status_code == 404


def test_custom_home_path(app, client, tmp_path):
    custom = tmp_path / "otra-ruta"
    add_user(app, "ana", home_path=str(custom))
    login(client, "ana")
    client.get("/f/home/")
    assert custom.is_dir()


# --------------------------------------------------------------------------- shares

@pytest.fixture
def shares_app(make_app, tmp_path):
    for name in ("comun", "docs", "rrhh"):
        (tmp_path / name).mkdir()
    (tmp_path / "docs" / "leeme.txt").write_text("hola")
    app = make_app({"storage": {"shares": [
        {"uid": S("comun"), "address": "comun", "label": "Común", "path": str(tmp_path / "comun"), "users": ["*"]},
        {"uid": S("docs"), "address": "docs", "path": str(tmp_path / "docs"), "read_only": True, "users": ["*"]},
        {"uid": S("rrhh"), "address": "rrhh", "path": str(tmp_path / "rrhh"), "users": [PU("carla")], "groups": ["rrhh"]},
        {"uid": S("falta"), "address": "falta", "path": str(tmp_path / "no-existe"), "users": ["*"]},
    ]}})
    add_user(app, "ana")
    add_user(app, "beto", groups=["rrhh"])
    add_user(app, "carla")
    return app


def test_share_visibility(shares_app):
    client = shares_app.test_client()
    login(client, "ana")
    html = client.get("/f/home/").get_data(as_text=True)
    assert "Común" in html and "/f/docs/" in html and "/f/rrhh/" not in html
    assert client.get("/f/rrhh/").status_code == 404


@pytest.mark.parametrize("user", ["beto", "carla"])
def test_share_by_group_or_user(shares_app, user):
    client = shares_app.test_client()
    login(client, user)
    assert client.get("/f/rrhh/").status_code == 200


def test_share_upload(shares_app, tmp_path):
    client = shares_app.test_client()
    login(client, "ana")
    token = get_csrf(client, "/f/comun/")
    upload(client, token, "/upload/comun/", [("x.txt", b"x")])
    assert (tmp_path / "comun" / "x.txt").exists()


def test_details_say_who_uploaded_edited_or_created(shares_app, tmp_path):
    """Los detalles dicen quién subió o creó cada cosa por última vez (la auditoría, una consulta para el trozo):
    en una compartida, lo ve cualquiera; en la carpeta personal (mismo objetivo «home:/…» para todos) solo cuenta
    lo de su dueño; lo puesto en el disco por fuera de StorageWeb no consta."""
    ana, ana_token = signed_in(shares_app, "ana", create=False, csrf_url="/f/comun/")
    upload(ana, ana_token, "/upload/comun/", [("x.txt", b"x")])
    ana.post("/mkdir/comun/", data={"_csrf": ana_token, "name": "nueva"})
    (tmp_path / "comun" / "fuera.txt").write_text("y")
    carla, carla_token = signed_in(shares_app, "carla", create=False, csrf_url="/f/comun/")
    page = carla.get("/f/comun/").get_data(as_text=True)
    row = lambda name: page.split(f'data-name="{name}"', 1)[1].split(">", 1)[0]   # noqa: E731
    assert 'data-by="ana"' in row("x.txt") and 'data-by-label="Subido por"' in row("x.txt")
    assert 'data-by="ana"' in row("nueva") and 'data-by-label="Creada por"' in row("nueva")
    assert "data-by=" not in row("fuera.txt")
    assert 'id="details-by"' in page
    # «Sincronizar con VS Code»: la extensión, con este servidor y esta carpeta
    assert f'href="vscode://storageweb.storageweb-sync/sync?server_url=http%3A%2F%2Flocalhost&amp;root_key={S("comun")}&amp;path="' in page
    # Las columnas opcionales: de serie, Tipo, Tamaño y Modificado; carla elige descargas, enlaces y las fechas
    assert re.findall(r'<th class="[^"]*" scope="col" data-col="(\w+)"', page) == ["name", "type", "size", "mtime"]
    carla.post("/files/layout", json={"order": ["downloads", "links", "added_at", "edited_at", "opened"],
                                      "visible_columns": ["mtime", "downloads", "links", "added_at", "edited_at", "opened"]},
               headers={"X-CSRF-Token": carla_token})
    for _ in range(2):
        carla.get("/download/comun/x.txt")
    update_settings(shares_app, permissions={"user": {"share_links": True}})
    made = ana.post("/links", data={"_csrf": ana_token, "address": "comun", "path": "x.txt", "mode": "download"})
    page = carla.get("/f/comun/").get_data(as_text=True)
    cells = page.split('data-name="x.txt"', 1)[1].split("</tr>", 1)[0]
    assert '<td class="num">2</td>' in cells and "Usado por ti" not in cells
    assert made.status_code in (200, 201) and "1 enlace activo" in cells
    filled = re.findall(r'<td class="col-date">([^<]+)</td>', cells)
    assert len(filled) == 3                         # fecha de subida, usado por ti (lo descargó) y modificado; sin edición
    # La carpeta personal de carla no hereda lo que ana subió a la suya con el mismo nombre
    upload(ana, ana_token, "/upload/home/", [("mismo.txt", b"a")])
    (tmp_path / "data" / "homes" / "carla").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "homes" / "carla" / "mismo.txt").write_text("c")
    mine = carla.get("/f/home/").get_data(as_text=True)
    assert "mismo.txt" in mine and "data-by=" not in mine
    assert 'data-by="ana"' in ana.get("/f/home/").get_data(as_text=True)


def test_each_person_chooses_the_columns_their_order_width_and_the_details_panel(shares_app, tmp_path):
    """Las columnas del explorador y el panel de detalles se guardan en la cuenta (users.ui_prefs): cuáles, en qué orden
    y su ancho; lo que no vale se descarta; ordenar por una columna nueva (aquí, las descargas) es en el servidor,
    con las carpetas primero y lo que no tiene ese dato al final; «Volver a las columnas de serie»."""
    for name in ("a.txt", "b.txt", "c.txt"):
        (tmp_path / "comun" / name).write_text(name)
    (tmp_path / "comun" / "carpeta").mkdir()
    ana, token = signed_in(shares_app, "ana", create=False, csrf_url="/f/comun/")
    for name, times in (("a.txt", 1), ("c.txt", 3)):
        for _ in range(times):
            ana.get(f"/download/comun/{name}")
    post = lambda body: ana.post("/files/layout", json=body, headers={"X-CSRF-Token": token})   # noqa: E731
    saved = post({"order": ["downloads", "nada", "size"], "visible_columns": ["downloads", "size", "nada"],
                  "widths": {"downloads": 9999, "name": 10, "nada": 300, "size": "x"}, "details_open": False})
    assert saved.status_code == 200 and saved.get_json() | {"revision": 0} == {
        "visible_columns": ["name", "downloads", "size"], "details_open": False, "revision": 0}
    page = ana.get("/f/comun/").get_data(as_text=True)
    heads = re.findall(r'<th class="[^"]*" scope="col" data-col="(\w+)"(?: data-width="(\d+)")?', page)
    assert heads == [("name", "50"), ("downloads", "1200"), ("size", "110")]       # límites 50–1200; el de serie
    assert '<th class="col-filler" aria-hidden="true"></th>' in page            # la de sacrificio, al final
    # «Restablecer los anchos»: los de serie (Nombre, 360), con las mismas columnas
    post({"order": ["downloads", "size"], "visible_columns": ["downloads", "size"], "widths": {}, "details_open": False})
    again = re.findall(r'<th class="[^"]*" scope="col" data-col="(\w+)"(?: data-width="(\d+)")?', ana.get("/f/comun/").get_data(as_text=True))
    assert again == [("name", "360"), ("downloads", "110"), ("size", "110")]
    assert '<div class="explorer details-off">' in page and 'aria-pressed="false"' in page
    by_downloads = re.findall(r'<tr class="file-row[^"]*" data-name="([^"]+)"', ana.get("/f/comun/?sort=downloads&order=desc").get_data(as_text=True))
    assert by_downloads[:4] == ["carpeta", "c.txt", "a.txt", "b.txt"]
    assert re.findall(r'<tr class="file-row[^"]*" data-name="([^"]+)"', ana.get("/f/comun/?sort=downloads").get_data(as_text=True))[:4] ==         ["carpeta", "a.txt", "c.txt", "b.txt"]
    assert post("no es un objeto").status_code == 400
    # Nombre es una columna más: va donde se ponga (siempre se ve: si no está, la primera)
    post({"order": ["size", "name", "downloads"], "visible_columns": ["size", "name", "downloads"], "details_open": False})
    heads = re.findall(r'<th class="[^"]*" scope="col" data-col="(\w+)"', ana.get("/f/comun/").get_data(as_text=True))
    assert heads == ["size", "name", "downloads"]
    row = ana.get("/f/comun/").get_data(as_text=True).split('data-name="a.txt"', 1)[1].split("</tr>", 1)[0]
    assert row.index('class="num"') < row.index('class="name"')                  # la celda del nombre, también en su sitio
    # Es de la cuenta: otro navegador ve lo mismo; otra persona, lo de serie
    other = shares_app.test_client()
    login(other, "ana")
    assert '<div class="explorer details-off">' in other.get("/f/comun/").get_data(as_text=True)
    carla, _ = signed_in(shares_app, "carla", create=False, csrf_url="/f/comun/")
    assert '<div class="explorer">' in carla.get("/f/comun/").get_data(as_text=True)
    assert post({"reset": True}).get_json() | {"revision": 0} == {"visible_columns": ["name", "type", "size", "mtime"],
                                                                  "details_open": True, "revision": 0}


def test_the_server_sets_the_default_layout_of_the_file_browser(shares_app, tmp_path):
    """*Sistema → Archivos → Explorador* (tables.browse_columns/browse_widths/browse_details): lo de serie para quien no
    lo ha cambiado y a lo que vuelve *Volver a las columnas de serie*; los anchos de cada persona solo cuentan si son
    suyos (data-default es el del servidor); el loader rechaza columnas que no existen."""
    from storageweb.settings import ConfigError
    from storageweb.settings.loader import normalize
    from tests.helpers import page_form, settings_form, stored_settings
    admin = shares_app.test_client()
    add_user(shares_app, "root", role="admin")
    login(admin, "root")
    form = settings_form(admin, "appearance")
    assert form["tables_browse_columns"] == ["name, type, size, mtime"] and form["tables_browse_widths"] == [""]
    assert "tables_browse_details" in form
    form["tables_browse_columns"] = ["mtime, downloads, type"]
    form["tables_browse_widths"] = ["name:420, mtime:150, downloads:130"]          # 150 = el de StorageWeb: no se guarda
    form.pop("tables_browse_details")
    assert admin.post("/admin/settings/appearance", data=form).status_code in (200, 302)
    stored = stored_settings(shares_app)["tables"]
    assert stored["browse_columns"] == ["name", "mtime", "downloads", "type"]
    assert stored["browse_widths"] == {"name": 420, "downloads": 130} and stored["browse_details"] is False
    page = admin.get("/admin/settings/appearance").get_data(as_text=True)
    assert 'value="name, mtime, downloads, type"' in page and 'value="name:420, downloads:130"' in page
    # Quien no ha tocado nada lo ve así; el panel, plegado
    ana, token = signed_in(shares_app, "ana", create=False, csrf_url="/f/comun/")
    page = ana.get("/f/comun/").get_data(as_text=True)
    heads = re.findall(r'<th class="[^"]*" scope="col" data-col="(\w+)" data-width="(\d+)" data-default="(\d+)"', page)
    assert heads == [("name", "420", "420"), ("mtime", "150", "150"), ("downloads", "130", "130"), ("type", "110", "110")]
    assert '<div class="explorer details-off">' in page
    # Su ancho propio manda; los demás siguen al servidor
    ana.post("/files/layout", json={"order": ["mtime", "downloads", "type"], "visible_columns": ["mtime", "downloads", "type"],
                                    "widths": {"mtime": 200}, "details_open": True}, headers={"X-CSRF-Token": token})
    form = settings_form(admin, "appearance")
    form["tables_browse_widths"] = ["downloads:140"]
    admin.post("/admin/settings/appearance", data=form)
    page = ana.get("/f/comun/").get_data(as_text=True)
    heads = re.findall(r'<th class="[^"]*" scope="col" data-col="(\w+)" data-width="(\d+)" data-default="(\d+)"', page)
    assert heads[:3] == [("name", "360", "360"), ("mtime", "200", "150"), ("downloads", "140", "140")]
    # Maestro y detalle: a la izquierda quién tiene sus propios ajustes; elegir a alguien enseña su explorador, que se
    # cambia y se devuelve a lo de serie desde aquí (sin recargar)
    carla, carla_token = signed_in(shares_app, "carla", create=False, csrf_url="/f/comun/")
    carla.post("/files/layout", json={"visible_columns": [], "details_open": False}, headers={"X-CSRF-Token": carla_token})
    with shares_app.app_context():
        from storageweb.core import people
        ana_uid, carla_uid = (people.get_by_username(get_db(), n)["uid"] for n in ("ana", "carla"))
    listing = lambda html: html.split('id="browse-list"', 1)[1].split("</nav>", 1)[0]   # noqa: E731
    page = admin.get("/admin/settings/appearance").get_data(as_text=True)
    assert f"user_uid={ana_uid}" in listing(page) and f"user_uid={carla_uid}" in listing(page)
    assert "1 ancho" in listing(page) and "Columnas" in listing(page)
    assert 'id="browse-defaults-pane">' in page and "Guardar su explorador" not in page
    page = admin.get(f"/admin/settings/appearance?user_uid={carla_uid}").get_data(as_text=True)
    assert 'id="browse-defaults-pane" hidden' in page and f'name="user_uid" value="{carla_uid}"' in page
    assert f'name="layout_{carla_uid}_columns" data-browse-columns value="name"' in page          # Nombre siempre se ve
    # Cada fila con su ↺ (a lo de serie: ancho vacío, y si se ve y dónde: data-default-pos)
    assert 'max="1200" step="1"' in page                # cualquier píxel: el explorador guarda 477, no 470
    assert page.count("data-reset-row") == 26 and 'data-col="mtime" data-label="Modificado" data-index="3" data-default-pos="1"' in page
    admin_token = get_csrf(admin, "/admin/settings/appearance")
    send = lambda url, data: admin.post(url, data={"_csrf": admin_token, **data}, headers={"Accept": "application/json"})  # noqa: E731
    # Se guarda con la barra de la página, como los ajustes, y se vuelve a la misma persona
    url = f"/admin/settings/appearance?user_uid={carla_uid}"
    form = page_form(admin, url)
    form[f"layout_{carla_uid}_columns"] = ["size, type"]
    form[f"layout_{carla_uid}_widths"] = ["name:500, size:x"]
    form[f"layout_{carla_uid}_details"] = ["on"]
    saved = admin.post(url, data=form)
    assert saved.status_code == 302 and saved.headers["Location"].endswith(f"?user_uid={carla_uid}")
    heads = re.findall(r'<th class="[^"]*" scope="col" data-col="(\w+)" data-width="(\d+)"', carla.get("/f/comun/").get_data(as_text=True))
    assert heads == [("name", "500"), ("size", "110"), ("type", "110")]
    assert '<div class="explorer">' in carla.get("/f/comun/").get_data(as_text=True)
    admin.post(url, data=page_form(admin, url))                         # sin cambios: nada (ni auditoría)
    # Igual que lo de serie: deja de tener ajustes propios
    form = page_form(admin, url)
    form[f"layout_{carla_uid}_columns"] = ["mtime, downloads, type"]
    form[f"layout_{carla_uid}_widths"] = ["downloads:140"]
    form.pop(f"layout_{carla_uid}_details", None)
    admin.post(url, data=form)
    assert f"user_uid={carla_uid}" not in listing(admin.get("/admin/settings/appearance").get_data(as_text=True))
    carla.post("/files/layout", json={"visible_columns": ["size"]}, headers={"X-CSRF-Token": carla_token})
    done = send("/admin/settings/appearance/reset-browse", {"user_uid": ana_uid})
    assert done.status_code == 200 and "vuelve a ver el explorador predeterminado" in done.get_json()["message"]
    page = admin.get("/admin/settings/appearance").get_data(as_text=True)
    assert f"user_uid={ana_uid}" not in listing(page) and f"user_uid={carla_uid}" in listing(page)
    assert send("/admin/settings/appearance/reset-browse", {"all": "1"}).get_json()["message"].startswith("1 persona")
    assert "Nadie ha cambiado su explorador" in admin.get("/admin/settings/appearance").get_data(as_text=True)
    assert send("/admin/settings/appearance/reset-browse", {"user_uid": "nada"}).status_code == 404
    with shares_app.app_context():
        actions = [r["action"] for r in get_db().execute(
            "SELECT action FROM audit_log WHERE action LIKE 'browse_layout_%' ORDER BY id")]
    assert actions == ["browse_layout_updated", "browse_layout_updated", "browse_layout_reset", "browse_layout_reset"]
    ana.post("/files/layout", json={"order": ["mtime", "downloads", "type"], "visible_columns": ["mtime", "downloads", "type"],
                                    "widths": {"mtime": 200}, "details_open": True}, headers={"X-CSRF-Token": token})
    # Volver a las de serie = las del servidor
    reset = ana.post("/files/layout", json={"reset": True}, headers={"X-CSRF-Token": token}).get_json()
    assert reset | {"revision": 0} == {"visible_columns": ["name", "mtime", "downloads", "type"], "details_open": False,
                                       "revision": 0}
    for bad in ({"browse_columns": ["nada"]}, {"browse_widths": {"nada": 100}}, {"browse_widths": {"name": 10}},
                {"browse_widths": "x"}):
        with pytest.raises(ConfigError) as exc:
            normalize({"tables": bad}, tmp_path / "config.json")
        assert exc.value.field == "tables." + next(iter(bad))
    assert normalize({"tables": {"browse_columns": "Size, size,type"}}, tmp_path / "config.json")["tables"]["browse_columns"] == ["name", "size", "type"]


def test_the_file_browser_layout_is_never_overwritten_and_updates_itself(shares_app):
    """Lo que ve cada uno tiene su revisión (data-layout-revision, también con lo de serie): el explorador abierto no pisa
    lo que cambió la administración (409, se pone al día) ni la administración lo que cambió la persona mientras lo
    tenía cargado (aviso, queda lo suyo); los dos se enteran por live (changes.layout_of, LAYOUTS, BROWSE_DEFAULTS)."""
    from storageweb import changes
    from tests.helpers import page_form
    admin = shares_app.test_client()
    add_user(shares_app, "root", role="admin")
    login(admin, "root")
    ana, token = signed_in(shares_app, "ana", create=False, csrf_url="/f/comun/")
    with shares_app.app_context():
        from storageweb.core import people
        ana_row = people.get_by_username(get_db(), "ana")
    rev_of = lambda: re.search(r'data-layout-revision="(\w+)"', ana.get("/f/comun/").get_data(as_text=True)).group(1)  # noqa: E731
    watch = lambda *keys: changes.version([changes.watch_id(k) for k in keys])  # noqa: E731
    post = lambda body: ana.post("/files/layout", json=body, headers={"X-CSRF-Token": token})  # noqa: E731
    first = rev_of()
    seen = watch(changes.layout_of(ana_row["id"]), changes.LAYOUTS)
    saved = post({"visible_columns": ["size"], "revision": first})
    assert saved.status_code == 200 and saved.get_json()["revision"] == rev_of() != first
    assert watch(changes.layout_of(ana_row["id"]), changes.LAYOUTS) != seen     # su explorador y la lista de la admin
    # Lo que llega con una revisión vieja no pisa nada: 409 y la página se pone al día
    stale = post({"visible_columns": ["mtime"], "revision": first})
    assert stale.status_code == 409 and stale.get_json()["conflict"] is True
    assert 'data-col="size"' in ana.get("/f/comun/").get_data(as_text=True)
    # La administración la tiene cargada; ana la cambia; guardar lo de la administración no la pisa
    url = f"/admin/settings/appearance?user_uid={ana_row['uid']}"
    form = page_form(admin, url)
    assert form[f"layout_{ana_row['uid']}_revision"] == [rev_of()] and form[f"layout_{ana_row['uid']}_base"] == ["name, size||1"]
    post({"visible_columns": ["size", "downloads"], "revision": rev_of()})
    form[f"layout_{ana_row['uid']}_columns"] = ["type"]
    page = admin.post(url, data=form, follow_redirects=True).get_data(as_text=True)
    assert "ana cambió su explorador mientras lo editabas" in page
    assert re.findall(r'scope="col" data-col="(\w+)"', ana.get("/f/comun/").get_data(as_text=True)) == ["name", "size", "downloads"]
    # Sin tocarla, guardar la página tampoco la pisa ni avisa
    form = page_form(admin, url)
    post({"visible_columns": ["mtime"], "revision": rev_of()})
    page = admin.post(url, data=form, follow_redirects=True).get_data(as_text=True)
    assert "mientras lo editabas" not in page
    assert re.findall(r'scope="col" data-col="(\w+)"', ana.get("/f/comun/").get_data(as_text=True)) == ["name", "mtime"]
    # Cambiar lo de serie avisa a todos los exploradores abiertos (y cambia la revisión de quien lo sigue: carla)
    carla, _carla_token = signed_in(shares_app, "carla", create=False, csrf_url="/f/comun/")
    carla_rev = lambda: re.search(r'data-layout-revision="(\w+)"', carla.get("/f/comun/").get_data(as_text=True)).group(1)  # noqa: E731
    before, defaults = carla_rev(), watch(changes.BROWSE_DEFAULTS)
    form = page_form(admin, "/admin/settings/appearance")
    form["tables_browse_details"] = []
    form.pop("tables_browse_details")
    admin.post("/admin/settings/appearance", data=form)
    assert watch(changes.BROWSE_DEFAULTS) != defaults and carla_rev() != before
    page = admin.get(url).get_data(as_text=True)
    assert 'id="live-config"' in page and "data-browse-reload" in page


def test_read_only_share(shares_app, tmp_path):
    client = shares_app.test_client()
    login(client, "ana")
    token = get_csrf(client, "/f/docs/")
    assert client.get("/download/docs/leeme.txt").data == b"hola"
    assert upload(client, token, "/upload/docs/", [("n.txt", b"x")]).status_code == 403
    assert client.post("/delete/docs/leeme.txt", data={"_csrf": token}).status_code == 403
    assert client.post("/rename/docs/leeme.txt", data={"name": "z", "_csrf": token}).status_code == 403
    assert client.post("/mkdir/docs/", data={"name": "z", "_csrf": token}).status_code == 403
    assert (tmp_path / "docs" / "leeme.txt").exists()
    assert "Subir archivos" not in visible(client.get("/f/docs/").get_data(as_text=True))


def test_missing_share_dir(shares_app):
    client = shares_app.test_client()
    login(client, "ana")
    assert client.get("/f/falta/").status_code == 404


def test_create_shares_option(make_app, tmp_path):
    app = make_app({"storage": {"create_shares": True, "shares": [
        {"uid": S("nuevo"), "address": "nuevo", "path": str(tmp_path / "nuevo"), "users": ["*"]}]}})
    client, _ = signed_in(app, "ana", csrf_url=None)
    assert client.get("/f/nuevo/").status_code == 200
    assert (tmp_path / "nuevo").is_dir()


def test_audit_file_operations(app, logged, home):

    client, token = logged
    upload(client, token, "/upload/home/", [("a.txt", b"x")])
    client.get("/download/home/a.txt")
    client.post("/delete/home/a.txt", data={"_csrf": token})
    with app.app_context():
        rows = get_db().execute(
            "SELECT action, target FROM audit_log WHERE action IN ('upload','download','delete') ORDER BY id"
        ).fetchall()
    assert [(r["action"], r["target"]) for r in rows] == [
        ("upload", "home:/a.txt"), ("download", "home:/a.txt"), ("delete", "home:/a.txt")]


# --------------------------------------------------------------------------- layout C: orden, árbol y detalle

def test_sort_by_size_and_date(logged, home):
    import os
    import time

    client, _ = logged
    (home / "grande.bin").write_bytes(b"x" * 3000)
    (home / "medio.bin").write_bytes(b"x" * 2000)
    (home / "pequeno.bin").write_bytes(b"x" * 10)
    (home / "carpeta").mkdir()
    now = time.time()
    os.utime(home / "pequeno.bin", (now, now))
    os.utime(home / "grande.bin", (now - 100, now - 100))
    os.utime(home / "medio.bin", (now - 50, now - 50))

    def order(query):
        html = client.get(f"/f/home/{query}").get_data(as_text=True)
        names = ["carpeta", "grande.bin", "medio.bin", "pequeno.bin"]
        return sorted(names, key=lambda n: html.index(f'data-name="{n}"'))

    assert order("?sort=size&order=desc") == ["carpeta", "grande.bin", "medio.bin", "pequeno.bin"]
    assert order("?sort=size") == ["carpeta", "pequeno.bin", "medio.bin", "grande.bin"]
    assert order("?sort=mtime&order=desc") == ["carpeta", "pequeno.bin", "medio.bin", "grande.bin"]
    assert order("?sort=nada") == ["carpeta", "grande.bin", "medio.bin", "pequeno.bin"]  # valor no válido = nombre
    html = client.get("/f/home/?sort=size&order=desc").get_data(as_text=True)
    assert 'aria-sort="descending"' in html


def test_tree_shows_path_and_subfolders(logged, home):
    client, _ = logged
    (home / "Proyectos" / "2026").mkdir(parents=True)
    (home / "Proyectos" / "Contratos").mkdir()
    html = client.get("/f/home/Proyectos").get_data(as_text=True)
    tree = html.split('class="tree"', 1)[1].split("</aside>", 1)[0]
    assert "Proyectos" in tree and "2026" in tree and "Contratos" in tree
    assert 'class="tree-item depth-1 is-current"' in tree


def test_row_data_for_details_panel(logged, home):
    client, _ = logged
    (home / "informe.zip").write_bytes(b"x" * 1536)
    html = client.get("/f/home/").get_data(as_text=True)
    assert 'data-name="informe.zip"' in html and 'data-dir="0"' in html
    assert 'data-kind-label="Archivo ZIP"' in html and 'data-size-text="1,5 KB"' in html
    assert 'data-href="/download/home/informe.zip"' in html


def test_folder_tree_shows_siblings_on_every_level(logged, home):
    """El árbol de la izquierda, como el Explorador: al entrar en una carpeta no desaparecen sus hermanas."""
    import re
    client, _ = logged
    for rel in ("Codigo/src/app", "Codigo/docs", "Prueba/x", "Otra"):
        (home / rel).mkdir(parents=True, exist_ok=True)
    (home / "suelto.txt").write_bytes(b"x")
    html = client.get("/f/home/Codigo/src/").get_data(as_text=True)
    tree = html[html.index('class="tree"'):html.index('class="listing"')]
    names = re.findall(r'depth-(\d) ?([a-z-]*)"[^>]*>\s*<svg[^>]*>.*?</svg><span class="tree-name">([^<]+)<', tree, re.S)
    assert [(lvl, name) for lvl, _cls, name in names] == [
        ("1", "Codigo"), ("2", "docs"), ("2", "src"), ("3", "app"), ("1", "Otra"), ("1", "Prueba")]
    states = {name: cls for _lvl, cls, name in names}
    assert states["src"] == "is-current" and states["Codigo"] == "on-path" and states["Prueba"] == ""
    assert "suelto.txt" not in tree, "solo carpetas"


def test_the_browser_page_loads_the_upload_script_only_where_one_can_upload(make_app):
    """El bloque de scripts no ve los {% set %} del contenido: con can_upload ahí, upload.js no se cargaba nunca."""
    app = make_app({"permissions": {"user": {"upload": True}}})
    client, _ = signed_in(app, "ana", csrf_url=None)
    page = client.get("/f/home/").get_data(as_text=True)
    for script in ("js/files/app.js", "js/files/upload.js", "js/files/transfer.js", "js/files/listing.js"):
        assert script in page, script
    app = make_app({"permissions": {"user": {"upload": False}}})
    client, _ = signed_in(app, "luis", csrf_url=None)
    page = client.get("/f/home/").get_data(as_text=True)
    assert "js/files/app.js" in page and "js/files/upload.js" not in page


def test_files_in_the_rail_goes_back_to_the_last_folder(logged, home):
    """«Archivos» de la barra lateral vuelve a la carpeta en la que se estaba (tras Recientes, la papelera…); si ya no
    está, a la carpeta personal."""
    client, token = logged
    assert client.get("/files").headers["Location"].endswith("/f/home/")                  # sin nada visto aún
    client.post("/mkdir/home/", data={"name": "Proyectos", "_csrf": token})
    page = client.get("/f/home/Proyectos").get_data(as_text=True)
    assert 'href="/files"' in page                                                        # el enlace de la barra
    client.get("/recent")
    client.get("/f/home/Proyectos?fragment=rows")                                                # las filas no cuentan
    assert client.get("/files").headers["Location"].endswith("/f/home/Proyectos")
    (home / "Proyectos").rmdir()
    assert client.get("/files").headers["Location"].endswith("/f/home/")                  # ya no existe


def test_a_folder_that_cannot_be_opened_is_logged(make_app, tmp_path, monkeypatch, caplog):
    """Falta en el servidor o su almacenamiento falla: queda en el registro, y no en cada petición. Una dirección que no
    existe no es un fallo del servidor."""
    from storageweb.core import backends
    from storageweb.core.storage import roots
    app = make_app({"storage": {"create_shares": False, "shares": [
        {"uid": S("ventas"), "address": "ventas", "label": "Ventas", "path": str(tmp_path / "ventas"), "users": ["*"]}]}})
    client, _csrf = signed_in(app, "ana")
    caplog.clear()

    def opened(address):
        """El código de la respuesta y lo apuntado al pedir la carpeta."""
        caplog.clear()
        code = client.get(f"/f/{address}/").status_code
        return code, [r.getMessage() for r in caplog.records if r.name == roots.__name__]

    code, lines = opened("ventas")
    assert code == 404 and lines == [f"The folder ventas ({tmp_path / 'ventas'}) cannot be opened: "
                                     "it does not exist on the server"]
    assert opened("ventas") == (404, [])
    assert opened("otra") == (404, [])

    monkeypatch.setattr(roots, "WARN_AGAIN_SECONDS", 0)       # ha pasado ese rato, y ahora falla de otra forma

    def refused(_self):
        raise backends.BackendError("sin permiso")
    monkeypatch.setattr(backends.LocalBackend, "root_exists", refused)
    code, lines = opened("ventas")
    assert code == 502 and len(lines) == 1 and lines[0].endswith("cannot be opened: sin permiso")


# --------------------------------------------------------------------------- las filas del explorador

ODD_NAMES = ("a & b.txt", "100% #1.png", "it's (1); x=y@z.md", "ñandú +.log", "sin extensión")


def test_the_addresses_of_the_rows_are_those_of_url_for(app, logged, home):
    """Se escriben sin pedir a ``url_for`` una por fila (files._row_urls): tienen que ser las mismas."""
    from html import unescape
    from flask import url_for
    client, _token = logged
    (home / "sub dir").mkdir()
    for name in ODD_NAMES:
        (home / "sub dir" / name).write_bytes(b"x")
    page = client.get("/f/home/sub%20dir").get_data(as_text=True)
    with app.test_request_context():
        for name in ODD_NAMES:
            def to(endpoint, name=name):
                return url_for(f"files.{endpoint}", address="home", path=f"sub dir/{name}")
            row = next(r for r in map(unescape, page.split("<tr ")) if f'data-name="{name}"' in r)
            assert f'data-download-url="{to("download")}"' in row and f'data-zip-url="{to("zip_folder")}"' in row
            assert f'action="{to("rename")}"' in row and f'action="{to("delete")}"' in row
            sees = name.endswith((".txt", ".png", ".md", ".log"))
            assert f'data-view-url="{to("view") if sees else ""}"' in row


def test_a_row_does_not_ask_for_its_addresses_again(app, logged, home, monkeypatch):
    client, _token = logged
    asked, real = [], app.url_for
    monkeypatch.setattr(app, "url_for", lambda *a, **k: asked.append(a) or real(*a, **k))

    def count(files: int) -> int:
        for n in range(files):
            (home / f"f{n}.txt").write_bytes(b"x")
        client.get("/f/home/")                   # las de static/, ya escritas
        asked.clear()
        assert client.get("/f/home/").status_code == 200
        return len(asked)
    assert count(12) == count(2)
