"""Sistema → Archivos: la página con una pestaña por cosa. Ahora (solo datos: las subidas por vía, las rechazadas por
motivo, quién sube más, la cronología: ``core/files/page``), Subidas (con las subidas a medias de todos, Descartar y
Exportar), Ocultos (las sugerencias de un clic y «Probar una ruta»: ``patterns.explain``), Carpetas compartidas (cómo
están las del disco) y Al día."""
from __future__ import annotations


from storageweb import patterns
from storageweb.core import audit, uploads, vias
from storageweb.core.files import page as files_page
from storageweb.web.context import get_db, settings
from tests.helpers import S, add_user, get_user, last_audit, last_detail, visible

URL = "/admin/settings/files"
JSON = {"Accept": "application/json"}


def test_the_page(admin):
    client, _token = admin
    html = client.get(URL).get_data(as_text=True)
    page = visible(html)
    for tab in ("Ahora", "Subidas", "Ocultos", "Carpetas compartidas", "Al día"):
        assert f"<legend>{tab}</legend>" in html
    assert 'class="status-bar is-ok" id="files-band"' in html and "Subidas sin límite de tamaño" in page
    # Los ajustes, todos en el formulario de la página; los botones de las tablas, en el formulario oculto
    for name in ("uploads_max_file_size_mb", "storage_hidden_patterns", "storage_create_shares", "storage_live_seconds", "storage_live_scan_seconds"):
        assert f'name="{name}"' in html
    # Cuándo se descartan las subidas a medias, en Mantenimiento → Cuánto se guarda (aquí, el valor y el enlace)
    assert 'name="uploads_keep_unused_hours"' not in html and "#f-uploads-keep_unused_hours" in html
    assert '<form id="files-act" method="post" class="js-confirm" data-quiet' in html
    assert "No hay subidas a medias." in page and "Probar una ruta" in page and 'data-pattern="@eaDir/"' in html


def _log(app, action, target, detail, username="ana"):
    with app.app_context():
        audit.log(get_db(), action, target, username=username, detail=detail)


def test_now_counts_uploads_by_way_and_why_they_were_refused(app, admin):
    client, _token = admin
    add_user(app, "ana")
    _log(app, "upload", "home:/informe.pdf", f"size={3 * 1024 * 1024}")                       # la web
    _log(app, "upload", "home:/a.txt", "size=2048 via=webdav")                                      # WebDAV
    _log(app, "upload", "home:/src/b.py", 'size=10 via=vscode token="Visual Studio Code (PC)"')   # VS Code
    _log(app, "upload", "home:/c.bin", 'size=5 via=api token="copias"')                               # la API
    _log(app, "link_uploaded", "home:/buzon/d.jpg", "link=abcd1234 owner=ana size=7", username=None)   # un buzón
    _log(app, "upload", "home:/atajo", "mode=shortcut")                                         # no es una subida
    _log(app, "upload_failed", "home:/grande.iso", 'status=413 error="El archivo supera el máximo"')
    _log(app, "upload_failed", "home:/x.zip", 'reason=client error="se cortó"')
    _log(app, "quota_exceeded", "home:/y.zip", "size=9 via=api")
    _log(app, "quota_exceeded", "home:/nota.md", "size=3 action=edit")                                # editar no es subir
    with app.app_context():
        found = files_page.overview(get_db(), settings(), "24h")
    assert found["by_via"] == {"web": 1, "webdav": 1, "vscode": 1, "api": 1, "links": 1}
    assert found["uploads"] == 5 and found["size"] == 3 * 1024 * 1024 + 2048 + 10 + 5 + 7
    assert found["refused"] == 3 and found["reasons"]["too_large"] == 1 and found["reasons"]["cut"] == 1
    assert found["reasons"]["quota"] == 1
    assert found["people"][0]["username"] == "ana" and any(p["link"] for p in found["people"])
    kinds = [it["kind"] for day in found["story"] for it in day["items"]]
    assert "upload" in kinds and kinds.count("refused") == 3
    page = visible(client.get(URL + "?period=24h").get_data(as_text=True))
    assert "Por qué se rechazan" in page and "Quién sube más" in page and "Demasiado grande" in page


def test_now_counts_every_upload_however_many_there_are(app, monkeypatch):
    """Las cifras las suma la base de datos: no dependen de lo que lee la cronología, que va por tandas y para en cuanto
    tiene sus líneas."""
    monkeypatch.setattr(files_page, "STORY_SCAN", 15)
    monkeypatch.setattr(files_page, "STORY_BATCH", 5)
    add_user(app, "ana")
    for i in range(30):
        _log(app, "upload", f"home:/docs/{i}.txt", 'size=100 via=vscode token="PC"')
    _log(app, "link_uploaded", "home:/buzon/a.jpg", "link=abcd1234 owner=ana size=7", username=None)
    _log(app, "upload", "home:/mode=shortcut.txt", "size=1")                           # se llama así: sí es una subida
    with app.app_context():
        for period in ("24h", "all"):
            found = files_page.overview(get_db(), settings(), period)
            assert found["by_via"] == {"web": 1, "webdav": 0, "vscode": 30, "api": 0, "links": 1}
            assert found["size"] == 30 * 100 + 7 + 1 and sum(c["total"] for c in found["columns"]) == 32
            assert [(p["username"], p["link"], p["count"]) for p in found["people"]] == [("ana", False, 31), ("ana", True, 1)]
            assert [(it["via"], it["count"]) for day in found["story"] for it in day["items"]] == [("web", 1), ("links", 1), ("vscode", 13)]


def test_unfinished_uploads_can_be_exported_and_discarded(app, admin, tmp_path):
    client, token = admin
    add_user(app, "ana")
    staging = tmp_path / "staging"
    staging.mkdir()
    with app.app_context():
        ana = get_user(app, "ana")
        uploads.create(get_db(), upload_id="u1", user_id=ana["id"], root_key="home", dir_rel="docs", staging_dir=str(staging),
                       name="video.mp4", size=1000)
    part = uploads.part_path(staging, "u1")
    part.write_bytes(b"x" * 400)
    html = client.get(URL).get_data(as_text=True)
    assert "video.mp4" in html and 'id="files-pending"' in html and 'data-tab-state="info"' in html
    csv = client.get("/admin/settings/files/uploads/export?format=csv").get_data(as_text=True)
    assert "video.mp4" in csv and "ana" in csv and last_detail(app, "uploads_exported") == "format=csv count=1"
    got = client.post("/admin/settings/files/uploads/u1/discard", headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert got["ok"] and "video.mp4" in got["message"]
    assert not part.exists() and last_audit(app, "upload_discarded")["detail"] == "size=1000 owner=ana"
    with app.app_context():
        assert uploads.list_all(get_db()) == []
    again = client.post("/admin/settings/files/uploads/u1/discard", headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert again["ok"] is False


def test_trying_paths_with_the_written_patterns(admin):
    client, token = admin
    h = {**JSON, "X-CSRF-Token": token}
    got = client.post("/admin/settings/files/hidden/check", headers=h,
                      data={"pattern": [".git/", "~$*", "/privado"], "path": ["web/.git/config", "Informes/~$a.docx",
                                                                          "web/privado/x", "privado/", "nota.txt"]}).get_json()
    shown = {r["path"]: r for r in got["results"]}
    assert shown["web/.git/config"]["pattern"] == ".git/" and shown["web/.git/config"]["folder"] == "web/.git"
    assert shown["web/.git/config"]["inside"] and shown["Informes/~$a.docx"]["pattern"] == "~$*"
    assert not shown["web/privado/x"]["hidden"] and shown["privado/"]["hidden"] and not shown["nota.txt"]["hidden"]
    bad = client.post("/admin/settings/files/hidden/check", headers=h, data={"pattern": ["!x"], "path": ["a"]}).get_json()
    assert bad["ok"] is False and "«!»" in bad["message"]


def test_explain_says_which_pattern_and_where():
    assert patterns.explain([".git/"], "a/.git/config") == (".git/", "a/.git")
    assert patterns.explain([".git/"], "a/.git") is None                  # un archivo llamado .git no es carpeta
    assert patterns.explain(["/privado"], "x/privado") is None and patterns.explain(["/privado"], "privado/a")
    assert patterns.explain(["*.tmp", "Thumbs.db"], "f/THUMBS.DB") == ("Thumbs.db", "f/THUMBS.DB")


def test_shared_folders_say_how_they_are(make_app, tmp_path):
    here = tmp_path / "proyectos"
    here.mkdir()
    app = make_app({"storage": {"create_shares": False, "shares": [
        {"uid": S("proyectos"), "address": "proyectos", "label": "Proyectos", "path": str(here), "users": ["*"]},
        {"uid": S("facturas"), "address": "facturas", "label": "Facturas", "path": str(tmp_path / "no-esta"), "users": ["*"]}]}})
    with app.app_context():
        states = {s["address"]: s["state"] for s in files_page.shares(settings())}
    assert states == {"proyectos": "exists", "facturas": "missing"}
    from tests.helpers import signed_in
    client, _ = signed_in(app, "root", role="admin")
    html = client.get(URL).get_data(as_text=True)
    assert "no disponible para nadie hasta que alguien la cree" in visible(html) and 'data-tab-state="warn"' in html


def test_suggestions_leave_out_the_patterns_already_there(make_app):
    app = make_app({"storage": {"hidden_patterns": ["thumbs.db", "@eaDir/"]}})
    with app.app_context():
        from storageweb.web.views.settings.files import hidden_suggestions
        offered = [s["pattern"] for s in hidden_suggestions(settings())]
    assert "Thumbs.db" not in offered and "@eaDir/" not in offered and "desktop.ini" in offered


def test_upload_detail_parsing():
    row = lambda action, detail: {"action": action, "detail": detail}  # noqa: E731
    assert vias.via_of(row("upload", 'size=5 via=vscode token="x"')) == "vscode"
    assert files_page.size_of(row("link_uploaded", "link=ab owner=ana size=77")) == 77
    assert files_page.size_of(row("upload", "mode=shortcut")) is None
    assert files_page.refusal_of(row("upload_failed", 'status=502 error="no"')) == "write"
    assert files_page.refusal_of(row("upload_failed", 'status=429 error="muchas"')) == "too_many"
    assert files_page.refusal_of(row("quota_exceeded", "size=1 action=edit")) is None
