"""Huellas y duplicados (core/finder/index.py, core/finder/duplicates.py, web/views/finder.py): lo movido o renombrado
se reconoce sin releerlo, las huellas solo de lo que comparte tamaño, los grupos de copias que ve cada persona,
«duplicados:», la pestaña Duplicados, «Quedarme con una», el panel del explorador, la columna Copias, Sistema →
Buscador y la ficha de una ubicación."""
from __future__ import annotations

import re
from html import unescape as html_unescape

import pytest

from storageweb.core import backends
from tests.fakes import FakeSMB
from tests.helpers import S, L, last_audit, signed_in, update_settings, visible

BIG = b"contenido repetido " * 200            # 3,8 KB: igual en tres sitios
OTHER = b"x" * len(BIG)                      # el mismo tamaño que BIG, distinto: solo comparte tamaño


@pytest.fixture
def setup(make_app, tmp_path):
    shared = tmp_path / "equipo"
    shared.mkdir()
    app = make_app({"storage": {"shares": [{"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"]}]}, "finder": {"engine": "index", "hash_min_mb": 0},
                    "permissions": {"user": {"view_trash": True}}})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    for rel, data in (("informes/Presupuesto.pdf", BIG), ("copias/Presupuesto (1).pdf", BIG),
                      ("otro.pdf", OTHER), ("solo.txt", b"unico")):
        p = home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    (shared / "Presupuesto equipo.pdf").write_bytes(BIG)
    return app, client, token, home, shared


def _index(app):
    from storageweb.core import maintenance
    from storageweb.web.context import get_db, settings
    with app.test_request_context():
        run = maintenance.Run("finder_index", by_hand=True)
        maintenance.run_task(get_db(), settings(), maintenance.find_task("finder_index"), run)
        return {f["key"]: f["value"] for f in run.figures}


def _groups(app, username="ana"):
    from storageweb.core import people, storage
    from storageweb.core.finder import duplicates
    from storageweb.web.context import get_db, settings
    with app.test_request_context():
        user = people.get_by_username(get_db(), username)
        return duplicates.groups(get_db(), settings(), storage.available_roots(user, settings()))


def test_fingerprints_only_of_what_shares_its_size(setup):
    app, _client, _token, _home, _shared = setup
    figures = _index(app)
    assert figures["hashed"] >= 4                       # las tres copias y la del mismo tamaño; «solo.txt», no
    found = _groups(app)
    assert len(found) == 1
    group = found[0]
    assert group.kind == "sha256" and len(group.copies) == 3 and group.extra == 2 * len(BIG)
    assert {c.root["address"] for c in group.copies} == {"home", "equipo"}
    assert group.oldest in group.copies


def test_a_moved_file_keeps_what_was_read(setup):
    app, _client, _token, home, _shared = setup
    _index(app)
    (home / "informes" / "Presupuesto.pdf").rename(home / "Presupuesto movido.pdf")
    figures = _index(app)
    assert figures["moved"] == 1 and figures["hashed"] == 0          # reconocido: ni se relee ni se vuelve a calcular
    found = _groups(app)
    assert any(c.rel == "Presupuesto movido.pdf" for c in found[0].copies)


def test_the_duplicates_query_and_tab(setup):
    app, client, token, _home, _shared = setup
    _index(app)
    html = visible(client.get("/search?q=duplicados:").get_data(as_text=True))
    assert "con copias idénticas en" in html and "Quedarme con una" in html and "Presupuesto" in html
    assert "La más antigua" in html
    # Con otro filtro que ninguna cumple: nada
    assert "No hay duplicados" in visible(client.get("/search?q=duplicados:+ext:docx").get_data(as_text=True))
    tab = visible(client.get("/search/duplicates").get_data(as_text=True))
    assert "Archivos repetidos" in tab and "Dejar la más antigua" in tab and "Espacio de más" in tab
    assert "Presupuesto" in visible(client.get("/search/duplicates?q=presu").get_data(as_text=True))
    assert "No hay duplicados" in visible(client.get("/search/duplicates?q=zzz").get_data(as_text=True))
    csv = client.get("/search/duplicates/export")
    assert csv.status_code == 200 and "Presupuesto" in csv.get_data(as_text=True)
    # El desplegable Exportar: CSV y JSON, con los filtros puestos
    assert "/search/duplicates/export?format=json&amp;q=presu" in client.get("/search/duplicates?q=presu").get_data(as_text=True)
    rows = client.get("/search/duplicates/export?format=json").get_json()
    assert any(r["name"].startswith("Presupuesto") for r in rows) and "hash" in rows[0]
    assert client.get("/search/duplicates/export?format=xml").status_code == 404
    assert "Historial" in visible(client.get("/search/history").get_data(as_text=True))


def test_without_the_index_there_is_no_duplicates_tab(setup):
    app, client, _token, _home, _shared = setup
    update_settings(app, finder={"engine": "live"})
    assert client.get("/search/duplicates").status_code == 302
    assert "Duplicados" not in visible(client.get("/search").get_data(as_text=True)).split("Cómo buscar")[0]
    assert "necesitan el índice" in visible(client.get("/search?q=duplicados:").get_data(as_text=True))


def test_keep_one_sends_the_others_to_the_trash(setup):
    app, client, token, home, shared = setup
    _index(app)
    group = _groups(app)[0]
    modal = client.get(f"/search/duplicates/resolve?key={group.key}").get_data(as_text=True)
    assert "Quedarme con una copia" in modal and 'name="keep_copy"' in modal and "Mandar 2 copias a la papelera" in modal
    keep = next(c for c in group.copies if c.root["address"] == "equipo")
    resp = client.post("/jobs", json={"action": "dedupe", "items": [group.key], "keep_copy": keep.target,
                                      "move_links": True}, headers={"X-CSRF-Token": token})
    assert resp.status_code == 202, resp.get_data(as_text=True)
    job = resp.get_json()
    assert job["state"] == "done" and job["done"] == 2
    assert (shared / "Presupuesto equipo.pdf").exists()
    assert not (home / "informes" / "Presupuesto.pdf").exists() and not (home / "copias" / "Presupuesto (1).pdf").exists()
    assert last_audit(app, "duplicates_resolved")["detail"].startswith("group_count=1 removed_count=2")
    # Lo que no es una de sus copias no vale como «la que se queda»
    bad = client.post("/jobs", json={"action": "dedupe", "items": [group.key], "keep_copy": "equipo:/otra.pdf"},
                      headers={"X-CSRF-Token": token})
    assert bad.status_code in (400, 404)


def test_keep_the_oldest_of_several(setup):
    app, client, token, home, shared = setup
    _index(app)
    group = _groups(app)[0]
    resp = client.post("/jobs", json={"action": "dedupe", "items": [group.key]}, headers={"X-CSRF-Token": token})
    assert resp.status_code == 202 and resp.get_json()["done"] == 2
    left = [p for p in (home / "informes" / "Presupuesto.pdf", home / "copias" / "Presupuesto (1).pdf",
                        shared / "Presupuesto equipo.pdf") if p.exists()]
    assert len(left) == 1


def test_a_read_only_copy_is_never_removed(make_app, tmp_path):
    shared = tmp_path / "archivo"
    shared.mkdir()
    (shared / "a.bin").write_bytes(BIG)
    app = make_app({"storage": {"shares": [{"uid": S("archivo"), "address": "archivo", "label": "Archivo", "path": str(shared), "users": ["*"],
                                            "read_only_users": ["*"]}]}, "finder": {"engine": "index", "hash_min_mb": 0}})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    home.mkdir(parents=True, exist_ok=True)
    (home / "a.bin").write_bytes(BIG)
    _index(app)
    group = _groups(app)[0]
    # Que se quede la de mi carpeta: la otra es de solo lectura, no hay nada que quitar
    mine = next(c for c in group.copies if c.root["address"] == "home")
    resp = client.post("/jobs", json={"action": "dedupe", "items": [group.key], "keep_copy": mine.target},
                       headers={"X-CSRF-Token": token})
    assert resp.status_code == 400 and (shared / "a.bin").exists()


def test_the_explorer_shows_copies_history_and_fingerprint(setup):
    app, client, token, home, _shared = setup
    _index(app)
    page = client.get("/f/home/informes").get_data(as_text=True)
    assert 'id="details-about"' in page and "js/files/file-about.js" in page
    about = visible(client.get("/search/about?address=home&path=informes/Presupuesto.pdf").get_data(as_text=True))
    assert "Copias idénticas" in about and "Equipo" in about and "Huella SHA-256" in about
    # Renombrado desde StorageWeb: la historia lo dice, con quién
    client.post("/rename/home/informes/Presupuesto.pdf", data={"_csrf": token, "name": "Presupuesto final.pdf"})
    _index(app)
    about = visible(client.get("/search/about?address=home&path=informes/Presupuesto final.pdf").get_data(as_text=True))
    assert "Renombrado" in about and "Presupuesto.pdf" in about
    # La columna «Copias» (cuando la persona la tiene visible)
    from storageweb.core import browse as browse_core, people
    from storageweb.web.context import get_db, settings
    with app.test_request_context():
        browse_core.save_browse_layout(get_db(), people.get_by_username(get_db(), "ana"),
                                      {"visible_columns": ["name", "size", "copies"]}, settings())
    rows = client.get("/f/home/copias").get_data(as_text=True)
    assert "copias idénticas en tus carpetas" in rows


def test_the_finder_settings_and_a_location_say_what_they_give(setup, monkeypatch, tmp_path):
    app, client, _token, _home, _shared = setup
    smb = tmp_path / "smb"
    (smb / "nas" / "files" / "sw").mkdir(parents=True)
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "smb", lambda loc: FakeSMB(smb))
    backends.clear_cache()
    update_settings(app, storage={"locations": [{"uid": L("nas"), "label": "NAS", "type": "smb", "host": "nas",
                                                 "share": "files", "path": "sw", "username": "u", "password": "CLAVE"}]})
    _index(app)
    admin, _t = signed_in(app, "root", role="admin")
    page = visible(admin.get("/admin/settings/finder").get_data(as_text=True))
    assert "Huellas y duplicados" in page and "Lo que da cada carpeta" in page and "Calcular huellas" in page
    assert "Movidos sin releer" in page
    # las cifras y la tabla se renuevan solas con el bloque del índice (search.js); con el motor de índice,
    # el bloque pide renovarse
    assert 'id="finder-fp-tiles"' in page and 'id="finder-fp-caps"' in page and 'data-index-poll=' in page
    loc = visible(admin.get(f"/admin/locations/{L('nas')}").get_data(as_text=True))
    assert "Dentro y huella" in loc and "Lo que da SMB" in loc and "Id al mover" in loc


def test_programs_do_not_get_everything_with_the_duplicates_term(setup):
    """«duplicados:» solo tiene sentido en la página: sin otros filtros, para un programa sería «todo»."""
    _app, client, token, _home, _shared = setup
    assert client.get("/search?q=duplicados:", headers={"Accept": "application/json"}).status_code == 400
    assert client.post("/search/runs", json={"q": "duplicados:"}, headers={"X-CSRF-Token": token}).status_code == 400


def test_a_fresh_copy_is_a_duplicate_at_once_and_says_where_it_comes_from(make_app, tmp_path):
    """Copiar un archivo pequeño en su misma carpeta: Duplicados lo enseña sin esperar a la tarea (se pone al día al
    abrirse), y la copia dice quién la creó y de cuál viene."""
    app = make_app({"finder": {"engine": "index"}})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    home.mkdir(parents=True, exist_ok=True)
    (home / "tools.zip").write_bytes(b"zip" * 100)                   # 300 bytes: sin tamaño mínimo de serie
    (home / "vacio.txt").write_bytes(b"")
    (home / "vacio2.txt").write_bytes(b"")                           # los vacíos no son duplicados
    _index(app)
    job = client.post("/jobs", json={"action": "copy", "address": "home", "items": ["tools.zip"], "dest_address": "home",
                                     "dest_path": "", "conflicts": {"tools.zip": "keep"}},
                      headers={"X-CSRF-Token": token}).get_json()
    assert job["done"] == 1 and (home / "tools (1).zip").exists()
    assert last_audit(app, "copy")["target"] == "home:/tools (1).zip"
    assert last_audit(app, "copy")["detail"] == 'from="home:/tools.zip"'
    tab = visible(client.get("/search/duplicates").get_data(as_text=True))
    assert "tools.zip" in tab and "vacio.txt" not in tab and "vacio2.txt" not in tab
    page = client.get("/f/home/").get_data(as_text=True)
    assert 'data-name="tools (1).zip"' in page and 'data-by-label="Creado por"' in page
    about = visible(client.get("/search/about?address=home&path=tools (1).zip").get_data(as_text=True))
    assert "Copiado" in about and "tools.zip" in about
    # Y está en Recientes, como «Copiado» (también con su filtro)
    recent = visible(client.get("/recent").get_data(as_text=True))
    assert "tools (1).zip" in recent and "Copiado" in recent
    assert "tools (1).zip" in visible(client.get("/recent?action=copy").get_data(as_text=True))


def test_my_activity_says_copied_not_uploaded(make_app, tmp_path):
    app = make_app({})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    home.mkdir(parents=True, exist_ok=True)
    (home / "a.txt").write_text("a")
    client.post("/jobs", json={"action": "copy", "address": "home", "items": ["a.txt"], "dest_address": "home",
                               "dest_path": "", "conflicts": {"a.txt": "keep"}}, headers={"X-CSRF-Token": token})
    page = visible(client.get("/profile/activity").get_data(as_text=True))
    assert "Copiaste" in page and "a (1).txt" in page and "Subiste" not in page


def test_my_activity_says_where_something_was_moved(make_app, tmp_path):
    app = make_app({})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    (home / "Test2").mkdir(parents=True, exist_ok=True)
    (home / "tools.zip").write_text("z")
    client.post("/jobs", json={"action": "move", "address": "home", "items": ["tools.zip"], "dest_address": "home",
                               "dest_path": "Test2"}, headers={"X-CSRF-Token": token})
    page = visible(client.get("/profile/activity").get_data(as_text=True))
    assert "Moviste tools.zip a Mi carpeta / Test2" in page and "move:home" not in page


def test_every_file_on_the_disk_has_its_fingerprint(setup):
    """La huella de todos (no solo de lo que podría estar repetido), para comprobar una descarga: «solo.txt» no
    comparte tamaño con nadie y también la tiene; y se vuelve a calcular cuando el archivo cambia."""
    import hashlib
    app, client, _token, home, _shared = setup
    update_settings(app, integrity={"block_enabled": False})   # escribe por fuera a propósito: sin cuarentena
    _index(app)
    about = visible(client.get("/search/about?address=home&path=solo.txt").get_data(as_text=True))
    assert hashlib.sha256(b"unico").hexdigest() in about
    (home / "solo.txt").write_bytes(b"cambiado")
    _index(app)
    about = visible(client.get("/search/about?address=home&path=solo.txt").get_data(as_text=True))
    assert hashlib.sha256(b"cambiado").hexdigest() in about


def test_the_panel_computes_it_when_missing(setup, monkeypatch):
    """Sin huella aún (la tarea no ha pasado): el panel la calcula ya si es pequeña; si es grande, ofrece «Calcular la
    huella», que la calcula con POST (sin recargar: files/file-about.js)."""
    import hashlib
    from storageweb.core.finder import duplicates, index
    app, client, token, home, _shared = setup
    update_settings(app, integrity={"block_enabled": False})   # escribe por fuera a propósito: sin cuarentena
    _index(app)
    monkeypatch.setattr(duplicates, "freshen", lambda *a, **k: None)   # sin el repaso al abrir: solo el panel
    monkeypatch.setattr(index, "_hash_files", lambda *a, **k: 0)        # la tarea lista, pero no calcula huellas
    (home / "nuevo.bin").write_bytes(b"recien llegado")
    (home / "grande.bin").write_bytes(b"x" * 50)
    _index(app)
    assert hashlib.sha256(b"recien llegado").hexdigest() in client.get(
        "/search/about?address=home&path=nuevo.bin").get_data(as_text=True)               # pequeño: al momento
    monkeypatch.setattr(index, "MAX_NOW_BYTES", 10)                                           # «grande»: el botón
    page = visible(client.get("/search/about?address=home&path=grande.bin").get_data(as_text=True))
    assert "Calcular la huella" in page and hashlib.sha256(b"x" * 50).hexdigest() not in page
    done = client.post("/search/about", data={"_csrf": token, "address": "home", "path": "grande.bin"},
                       headers={"X-CSRF-Token": token}).get_data(as_text=True)
    assert hashlib.sha256(b"x" * 50).hexdigest() in done


def test_the_duplicates_table_sorts_by_its_columns_and_has_the_common_pager(setup):
    """Como las demás tablas: el orden al pulsar el título de una columna (en el servidor: ?sort=&order=) y el
    paginador común con su hueco de Columnas y Recargar; sin el selector «Orden»."""
    app, client, _token, home, _shared = setup
    (home / "otro2.pdf").write_bytes(OTHER)                    # dos grupos: BIG (3 copias) y OTHER (2)
    _index(app)
    html = client.get("/search/duplicates").get_data(as_text=True)
    assert 'data-sort-server="copies"' in html and 'data-sort-key="extra"' in html and 'data-sort-order="desc"' in html
    assert 'id="dup-tools"' in html and "dup-order" not in html
    # Ver el contenido de la más antigua (un PDF: lo abre el visor), con el botón y en el nombre, como en el explorador
    assert "Ver el contenido de Presupuesto" in visible(html) and 'href="/view/' in html
    # El visor vuelve a esta página (con su orden), no a la carpeta del archivo, y no pasa a otros archivos
    view = re.search(r'href="(/view/[^"]+)"', client.get("/search/duplicates?sort=name").get_data(as_text=True)).group(1)
    assert "next=/search/duplicates?sort%3Dname" in view and "read_only=1" in view      # y solo ver: sin Editar
    page = client.get(html_unescape(view)).get_data(as_text=True)
    assert 'class="btn btn-icon viewer-back" href="/search/duplicates?sort=name"' in page
    assert "Anterior:" not in page and "Siguiente:" not in page
    def body(url):
        page = client.get(url).get_data(as_text=True)
        return page[page.index("<tbody>"):], page
    asc, page = body("/search/duplicates?sort=copies&order=asc")
    desc, _page = body("/search/duplicates?sort=copies&order=desc")
    assert asc.index("otro") < asc.index("Presupuesto") and desc.index("Presupuesto") < desc.index("otro")
    assert 'data-sort-order="asc"' in page


def test_a_quarantined_copy_has_no_view_button(setup, monkeypatch):
    """En cuarentena (Integridad), el visor no lo abre: ni el botón Ver ni el enlace en el nombre."""
    app, client, _token, _home, _shared = setup
    _index(app)
    assert 'href="/view/' in client.get("/search/duplicates").get_data(as_text=True)
    from storageweb.core import integrity
    monkeypatch.setattr(integrity, "blocked", lambda conn, cfg, root, rels: set(rels))
    html = client.get("/search/duplicates").get_data(as_text=True)
    assert 'href="/view/' not in html and "Ver el contenido de" not in visible(html)


def test_keep_one_says_when_a_copy_is_deleted_for_good(setup):
    """La copia de una carpeta sin papelera no se puede recuperar: la ventana y la lista lo dicen, y al acabar solo se
    cuentan en la papelera las que van a ella."""
    app, client, token, _home, shared = setup
    share = {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"]}
    _index(app)
    [group] = _groups(app)
    page = f"/search/duplicates/resolve?key={group.key}"
    html = visible(client.get(page).get_data(as_text=True))
    assert "Van a la papelera: se pueden recuperar" in html and "sin papelera" not in html
    question = "las que están en una carpeta sin papelera se eliminan para siempre"
    assert question not in client.get("/search/duplicates").get_data(as_text=True)
    update_settings(app, storage={"shares": [{**share, "trash_enabled": False}]})
    html = visible(client.get(page).get_data(as_text=True))
    assert html.count("Se elimina: sin papelera") == 2 and "Van a la papelera: se pueden recuperar" not in html  # su copia y la nota
    assert question in client.get("/search/duplicates").get_data(as_text=True)
    keep = next(c for c in group.copies if c.root["address"] == "home")
    job = client.post("/jobs", json={"action": "dedupe", "items": [group.key], "keep_copy": keep.target},
                      headers={"X-CSRF-Token": token}).get_json()
    assert job["done"] == 2 and job["trashed"] == 1
    assert not (shared / "Presupuesto equipo.pdf").exists() and not (shared / ".sw-trash").exists()
