"""La página Buscar (web/views/finder.py): la consulta, las fichas y las condiciones, la búsqueda en segundo plano,
la papelera, el contenido, el panel del resultado y la API."""
from __future__ import annotations

import io
import zipfile
from urllib.parse import parse_qs, urlsplit

import pytest

from storageweb.core.finder import runs
from tests.helpers import S, api_token, signed_in, update_settings, visible


@pytest.fixture
def setup(make_app, tmp_path):
    shared = tmp_path / "equipo"
    shared.mkdir()
    app = make_app({"storage": {"shares": [{"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"]}],
                                "hidden_patterns": ["*.tmp"]},
                    "permissions": {"user": {"view_trash": True}}})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    docx = io.BytesIO()
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="w"><w:p><w:r><w:t>El presupuesto de la fase 1</w:t>'
                                        '</w:r></w:p></w:document>')
    for rel, data in (("Proyectos/Acme/plan.docx", docx.getvalue()), ("Proyectos/Acme/Presupuesto 2026.pdf", b"%PDF"),
                      ("notas.md", "Revisar el presupuesto con Ana\notra línea".encode()), ("foto.jpg", b"jpg"),
                      ("presupuesto.tmp", b"oculto")):
        p = home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    (shared / "presupuesto-equipo.xlsx").write_bytes(b"x" * 2048)
    return app, client, token, home, shared


def _query(resp) -> dict:
    assert resp.status_code == 302
    return {k: v[0] for k, v in parse_qs(urlsplit(resp.location).query).items()}


def _run(client, token, q, **extra):
    resp = client.post("/search/runs", json={"q": q, **extra}, headers={"X-CSRF-Token": token})
    assert resp.status_code == 201, resp.get_data(as_text=True)
    state = client.get(f"/search/runs/{resp.get_json()['id']}?after=0").get_json()
    assert state["state"] == "done"
    return state


def test_the_page_and_its_place_in_the_rail(setup):
    _app, client, _token, _home, _shared = setup
    html = client.get("/search").get_data(as_text=True)
    assert 'class="rail-item is-current" href="/search"' in html and "Cómo buscar" in html
    html = client.get("/search?q=presupuesto+ext:pdf").get_data(as_text=True)
    assert "Extensión:</span><b>pdf</b>" in html and 'id="finder-config"' in html


def test_background_search_by_name_content_and_filters(setup):
    _app, client, token, _home, _shared = setup
    state = _run(client, token, "presupuesto")
    assert state["count"] == 2                                 # el PDF y la hoja del equipo; el .tmp está oculto
    assert "Presupuesto 2026.pdf" in state["html"] and "presupuesto-equipo.xlsx" in state["html"]
    state = _run(client, token, "presupuesto", search_content="1")      # también dentro: el .docx y las notas
    assert state["count"] == 4 and state["read"] >= 2 and "fase 1" in state["html"]
    state = _run(client, token, 'contenido:"fase 1"')
    assert state["count"] == 1 and "plan.docx" in state["html"]
    assert _run(client, token, "presupuesto ext:xlsx tamaño:>1KB")["count"] == 1
    assert _run(client, token, "presupuesto -equipo")["count"] == 1
    assert _run(client, token, 'presupuesto en:"Mi carpeta/Proyectos"')["count"] == 1
    assert _run(client, token, "ext:md ext:jpg", match="any")["count"] == 2


def test_content_can_be_switched_off(setup):
    app, client, token, _home, _shared = setup
    update_settings(app, finder={"content": False})
    assert _run(client, token, 'contenido:"fase 1"')["count"] == 0


def test_the_trash_is_searched_too(setup):
    _app, client, token, home, _shared = setup
    client.post("/delete/home/foto.jpg", data={"_csrf": token})
    assert not (home / "foto.jpg").exists()
    state = _run(client, token, "foto")
    assert state["count"] == 1 and "En la papelera" in state["html"] and 'data-in-trash="1"' in state["html"]
    assert _run(client, token, "foto papelera:no")["count"] == 0
    assert _run(client, token, "notas papelera:solo")["count"] == 0


def test_chips_and_conditions_write_the_query(setup):
    _app, client, _token, _home, _shared = setup
    assert _query(client.get("/search?q=informe&add_size=>1MB&add_ext=pdf"))["q"] == "informe ext:pdf tamaño:>1MB"
    got = _query(client.get("/search?condition_field=name&condition_not=0&condition_value=acta&condition_field=ext&condition_not=1&condition_value=tmp&match=any"))
    assert got == {"q": "acta -ext:tmp", "match": "any"}
    assert _query(client.get("/search?q=a+papelera:no&add_trash=solo"))["q"] == "a papelera:solo"
    got = _query(client.get("/search?q=plan&address=home&path=Proyectos"))     # «buscar en esta carpeta»
    assert got["q"] == 'plan en:"Mi carpeta/Proyectos"'
    html = client.get("/search?q=foo+tamaño:enorme").get_data(as_text=True)
    assert "un tamaño se escribe como" in html


def test_without_javascript_and_for_programs(setup):
    _app, client, _token, _home, _shared = setup
    html = client.get("/search?q=presupuesto&wait=1").get_data(as_text=True)
    assert "Presupuesto 2026.pdf" in visible(html) and "2 resultados" in html
    data = client.get("/search?q=presupuesto", headers={"Accept": "application/json"}).get_json()
    assert {i["name"] for i in data["items"]} == {"Presupuesto 2026.pdf", "presupuesto-equipo.xlsx"}


def test_the_result_panel(setup):
    _app, client, _token, _home, _shared = setup
    html = client.get("/search/peek?address=home&path=notas.md&q=presupuesto").get_data(as_text=True)
    assert "<mark>presupuesto</mark>" in html and "Ir a la carpeta" in html
    html = client.get("/search/peek?address=home&path=foto.jpg&q=foto").get_data(as_text=True)
    assert "no tiene texto" in html
    assert client.get("/search/peek?address=home&path=no-existe.txt&q=a").status_code == 404
    assert client.get("/search/peek?address=home&path=presupuesto.tmp&q=a").status_code == 404     # oculto


def test_a_search_belongs_to_its_person(setup):
    app, client, token, _home, _shared = setup
    run_id = client.post("/search/runs", json={"q": "presupuesto"}, headers={"X-CSRF-Token": token}).get_json()["id"]
    other, _ = signed_in(app, "luis")
    assert other.get(f"/search/runs/{run_id}").status_code == 404
    assert client.post(f"/search/runs/{run_id}/cancel", headers={"X-CSRF-Token": token}).status_code == 200
    assert client.post("/search/runs", json={"q": ""}, headers={"X-CSRF-Token": token}).status_code == 400


def test_a_search_is_not_forgotten_while_it_saves_its_history(setup, monkeypatch):
    """Ya está terminada, pero aún no se sabe cuándo acabó: con varios procesos, se olvidaba y los demás la veían «en
    marcha» para siempre."""
    _app, client, token, _home, _shared = setup
    save = runs.history.found

    def save_while_someone_looks(*args) -> None:
        runs._mine()
        save(*args)

    monkeypatch.setattr(runs.history, "found", save_while_someone_looks)
    monkeypatch.setattr(runs, "KEEP_SECONDS", 1)
    run = client.post("/search/runs", json={"q": "presupuesto"}, headers={"X-CSRF-Token": token}).get_json()
    assert client.get(f"/search/runs/{run['id']}").get_json()["state"] == "done"


def _history_order(html: str, *queries: str) -> list[int]:
    return [html.index(f'data-fold="{q}"') for q in queries]


def test_search_history(setup):
    app, client, token, _home, _shared = setup
    for q in ("presupuesto", "ext:md", "presupuesto"):          # la repetida sube, no se duplica
        client.get(f"/search?q={q}")
    client.get("/search?q=acta&match=any&search_content=1")
    html = client.get("/search/history").get_data(as_text=True)              # la pestaña Historial
    a, p, e = _history_order(html, "acta", "presupuesto", "ext:md")
    assert a < p < e
    assert html.count('data-fold="presupuesto"') == 1             # sin repetir
    assert "2 veces" in visible(html)                             # la contó dos veces (no estaba arriba)
    # la consulta con las fichas de Buscar: los filtros como ficha, las opciones aparte
    assert 'class="finder-query-key">Extensión</span> <b>md</b>' in html
    assert "alguna" in visible(html) and "también dentro" in visible(html)
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    assert client.post("/search/history/remove", json={"q": "ext:md"}, headers=headers).get_json() == {"ok": True}
    assert 'data-fold="ext:md"' not in client.get("/search/history").get_data(as_text=True)
    other, _ = signed_in(app, "luis")                           # el de cada uno
    assert "Aún no hay búsquedas" in visible(other.get("/search/history").get_data(as_text=True))
    assert client.post("/search/history/clear", headers=headers).status_code == 200
    assert 'data-fold="' not in client.get("/search/history").get_data(as_text=True)


def test_search_history_counts_found_and_reloads(setup):
    _app, client, token, _home, _shared = setup
    client.get("/search?q=presupuesto")
    client.get("/search?q=presupuesto")                           # recargar la misma: no cuenta otra vez
    run = client.post("/search/runs", json={"q": "presupuesto"}, headers={"X-CSRF-Token": token}).get_json()
    assert client.get(f"/search/runs/{run['id']}").get_json()["state"] == "done"
    page = visible(client.get("/search/history").get_data(as_text=True))
    assert "veces" not in page                                    # una sola vez
    assert "2 resultados" in page                                 # lo que dio al acabar la búsqueda
    client.get("/search?q=nadaquecoincida&wait=1")                 # sin JavaScript: también apunta lo que dio
    assert "nada encontrado" in visible(client.get("/search/history").get_data(as_text=True))


def test_search_history_pinned(setup):
    from tests.helpers import update_settings
    app, client, token, _home, _shared = setup
    update_settings(app, finder={"max_history": 3})      # las no fijadas que se recuerdan
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    client.get("/search?q=presupuesto")
    answer = client.post("/search/history/pin", json={"q": "presupuesto", "pinned": True}, headers=headers).get_json()
    assert answer == {"ok": True, "message": "Fijada: se queda arriba."}
    for q in ("uno", "dos", "tres", "cuatro"):                    # las no fijadas, como mucho MAX
        client.get(f"/search?q={q}")
    html = client.get("/search/history").get_data(as_text=True)
    assert 'data-fold="uno"' not in html and 'data-fold="cuatro"' in html
    assert html.index('class="finder-history-pin"') < html.index('data-fold="presupuesto"') < html.index('class="finder-history-timeline"')
    assert "3 de 3 guardadas · 1 fijada" in visible(html)
    client.post("/search/history/clear", headers=headers)          # borrar el historial: la fijada se queda
    html = client.get("/search/history").get_data(as_text=True)
    assert 'data-fold="presupuesto"' in html and 'data-fold="cuatro"' not in html
    assert client.post("/search/history/pin", json={"q": "presupuesto"}, headers=headers).get_json()["ok"]
    html = client.get("/search/history").get_data(as_text=True)
    assert 'class="finder-history-pin"' not in html and 'data-fold="presupuesto"' in html     # suelta: a la línea de tiempo
    assert client.post("/search/history/pin", json={"q": "otra", "pinned": 1}, headers=headers).get_json() == {"ok": False}


def test_search_history_filter_and_search_page(setup):
    _app, client, _token, _home, _shared = setup
    for q in ("presupuesto", "ext:md", "acta"):
        client.get(f"/search?q={q}")
    html = client.get("/search/history?q=PRESU").get_data(as_text=True)        # sin JavaScript: ?q=
    assert 'data-fold="presupuesto"' in html and 'data-fold="acta"' not in html
    assert "Nada coincide" in visible(client.get("/search/history?q=zzz").get_data(as_text=True))
    page = client.get("/search").get_data(as_text=True)          # Buscar sin nada escrito: «Busca otra vez» y el desplegable
    assert 'class="finder-again"' in page and "data-finder-history-menu" in page
    assert page.index('data-fold="acta"') < page.index('data-fold="presupuesto"')
    assert 'aria-controls="finder-history-menu"' in page
    assert "data-finder-history-pop" not in page                  # el botón «Historial» de antes ya no está


# --------------------------------------------------------------------------- el índice (finder.engine)
def _index(app, by_hand=True):
    from storageweb.core import maintenance
    from storageweb.web.context import get_db, settings
    with app.test_request_context():
        run = maintenance.Run("finder_index", by_hand=by_hand)
        maintenance.run_task(get_db(), settings(), maintenance.find_task("finder_index"), run)
        return {f["key"]: f["value"] for f in run.figures}


def test_the_index_is_filled_and_searched(setup):
    app, client, token, home, _shared = setup
    update_settings(app, finder={"engine": "index"})
    figures = _index(app)
    assert figures["listed"] >= 4 and figures["texts"] >= 2        # carpetas listadas y el texto leído
    with app.test_request_context():
        from storageweb.core.finder import index
        from storageweb.web.context import get_db
        assert index.stats(get_db())["files"] >= 5
    # Lo mismo que en el momento, ahora del índice (también por dentro y con filtros)
    assert _run(client, token, "presupuesto")["count"] == 2
    state = _run(client, token, 'contenido:"fase 1"')
    assert state["count"] == 1 and "plan.docx" in state["html"] and state["read"] == 0     # sin abrir nada
    assert _run(client, token, "presupuesto ext:xlsx tamaño:>1KB")["count"] == 1
    assert _run(client, token, "presupuesto -equipo")["count"] == 1
    assert _run(client, token, "ext:md ext:jpg", match="any")["count"] == 2


def test_the_index_follows_what_changes_through_storageweb(setup):
    app, client, token, home, _shared = setup
    update_settings(app, finder={"engine": "index"})
    _index(app)
    up = client.post("/upload/home/", data={"_csrf": token, "files": (io.BytesIO(b"acta del lunes"), "acta-nueva.txt")},
                     content_type="multipart/form-data")
    assert up.status_code in (200, 302)
    assert _run(client, token, "acta-nueva")["count"] == 1          # sale ya, sin esperar a la tarea
    client.post("/delete/home/notas.md", data={"_csrf": token})
    assert _run(client, token, "notas")["count"] == 1              # solo la de la papelera
    # Lo cambiado directamente en el disco se coge en la vuelta siguiente
    (home / "externo.txt").write_text("x")
    assert _run(client, token, "externo")["count"] == 0
    _index(app)
    assert _run(client, token, "externo")["count"] == 1


@pytest.mark.parametrize("engine", ["live", "index"])
def test_without_download_nobody_reads_through_the_search(setup, engine):
    """Quien no puede descargar no abre un archivo; buscar en su contenido tampoco le dice qué pone, ni con un trozo ni
    con un sí o un no: en la página, en segundo plano y en la API, al momento y con el índice."""
    app, client, token, _home, shared = setup
    (shared / "nominas.txt").write_text("la nómina secreta de Luis", encoding="utf-8")
    update_settings(app, finder={"engine": engine})
    if engine == "index":
        _index(app)
    api = {"Authorization": "Bearer " + api_token(app, "ana", scope="read")}

    def found(q):
        """Si ``nominas.txt`` sale por cada camino, y si se ve algo de lo que dice."""
        page = visible(client.get(f"/search?q={q}&wait=1").get_data(as_text=True))
        run = visible(_run(client, token, q)["html"])
        items = app.test_client().get(f"/api/v1/search?q={q}", headers=api).get_json()["items"]
        names = [i["name"] for i in items]
        return ["nominas.txt" in page, "nominas.txt" in run, "nominas.txt" in names], "de Luis" in page + run

    assert found("contenido:secreta") == ([True] * 3, True)
    update_settings(app, permissions={"user": {"download": False}})
    assert client.get("/download/equipo/nominas.txt").status_code == 403
    assert found("contenido:secreta") == ([False] * 3, False)
    # Lo que no se lee no cumple ni deja de cumplir: con «-» sale igual, diga lo que diga. Por el nombre, como siempre
    assert found("-contenido:secreta") == found("-contenido:zzz") == ([True] * 3, False)
    assert found("nominas") == ([True] * 3, False)


def test_a_place_not_indexed_yet_is_searched_live(setup):
    app, client, token, _home, _shared = setup
    update_settings(app, finder={"engine": "index"})        # sin pasar la tarea: nada indexado aún
    assert _run(client, token, "presupuesto")["count"] == 2


def test_emptying_the_index(setup):
    app, _client, _token, _home, _shared = setup
    update_settings(app, finder={"engine": "index"})
    _index(app)
    with app.test_request_context():
        from storageweb.core.finder import index
        from storageweb.web.context import get_db
        index.CLEAR_BATCH, before = 3, index.CLEAR_BATCH          # tandas pequeñas: se ve avanzar
        try:
            total, seen = index.count_rows(get_db()), []
            gone = index.clear(get_db(), progress=lambda done, of: seen.append((done, of)))
        finally:
            index.CLEAR_BATCH = before
        assert gone == total and seen[0] == (0, total) and seen[-1] == (total, total) and len(seen) > 3
        assert index.stats(get_db())["files"] == 0 and not index.clearing()


def test_the_finder_settings_page(setup):
    app, _client, _token, _home, _shared = setup
    admin, token = signed_in(app, "root", role="admin")
    html = admin.get("/admin/settings/finder").get_data(as_text=True)
    for tab in ("Ahora", "Motor", "Dentro de los archivos", "Límites", "Huellas y duplicados"):
        assert f"<legend>{tab}</legend>" in html
    assert "Con índice" in html and "Indexado" in html and "Última ejecución" in html and 'id="finder-band"' in html
    assert "Cada carpeta" in html and "Lo que hizo la tarea" in html and "Qué se busca en cada sitio" in html
    from tests.helpers import settings_form
    form = settings_form(admin, "finder")
    form["finder_engine"] = ["index"]
    assert admin.post("/admin/settings/finder", data=form).status_code == 302
    with app.test_request_context():
        from storageweb.web.context import settings
        assert settings()["finder"]["engine"] == "index"
    signed_in(app, "luis")                                     # una cuenta sin carpeta personal en el disco aún
    _index(app)
    html = admin.get("/admin/settings/finder").get_data(as_text=True)
    assert '<span class="stat-value">100 %</span>' in html and 'data-index-poll="slow"' in html    # vuelta entera; la tarea ya no está en marcha
    from storageweb.core import maintenance
    with maintenance.holding("finder_index"):                  # la tarea en marcha: no se vacía, se dice que espere
        resp = admin.post("/admin/settings/finder/clear-index", headers={"X-CSRF-Token": token, "Accept": "application/json"})
        assert resp.get_json()["ok"] is False and "espera a que termine" in resp.get_json()["message"]
        assert 'data-index-poll="fast"' in admin.get("/admin/settings/finder").get_data(as_text=True)
        # Otro administrador, a la vez, desde Mantenimiento: tampoco arranca (la tarea está retenida o en marcha)
        other, other_token = signed_in(app, "root2", role="admin")
        started = other.post("/jobs", json={"action": "maintenance", "task": "finder_index"},
                             headers={"X-CSRF-Token": other_token, "Accept": "application/json"})
        assert started.status_code == 409
    resp = admin.post("/admin/settings/finder/clear-index", headers={"X-CSRF-Token": token, "Accept": "application/json"})
    assert resp.get_json()["ok"] is True
    with app.test_request_context():
        from storageweb.core.finder import index
        from storageweb.web.context import get_db
        assert index.stats(get_db())["files"] == 0
    # Archivos ya no tiene la pestaña de buscar
    assert "Motor de búsqueda" not in admin.get("/admin/settings/files").get_data(as_text=True)


def test_a_location_can_be_left_out_of_the_search():
    from storageweb.core.finder import index
    cfg = {"storage": {"locations": [
        {"uid": "a", "search_mode": "off"}, {"uid": "b", "search_mode": "names"}, {"uid": "c", "search_mode": "content"}]}, "finder": {"content": True}}
    root = lambda uid: {"location_uid": uid}                  # noqa: E731
    assert not index.searchable(cfg, root("a")) and index.searchable(cfg, root("b"))
    assert not index.text_allowed(cfg, root("b")) and index.text_allowed(cfg, root("c"))
    assert index.text_allowed(cfg, {"location_uid": ""})            # el disco del servidor, siempre



def test_search_stops_at_the_configured_results(make_app, home):
    app = make_app({"finder": {"max_results": 10}})
    client, _ = signed_in(app, "ana", csrf_url=None)
    home.mkdir(parents=True, exist_ok=True)
    for i in range(15):
        (home / f"informe-{i:02d}.txt").write_text("x", encoding="utf-8")
    data = client.get("/search?q=informe", headers={"Accept": "application/json"}).get_json()
    assert len(data["items"]) == 10 and data["truncated"]


def test_the_finder_page_story_and_where_it_searches(setup):
    """*Sistema → Buscador*: la cronología junta las vueltas seguidas de la tarea con lo que hicieron, y dice quién vació el
    índice, resolvió duplicados o cambió los ajustes (los de otras páginas, no); *Motor* dice qué se busca en cada sitio
    (el disco del servidor en una fila y cada ubicación)."""
    from storageweb.core import audit
    from storageweb.core.finder import page as finder_page
    app, _client, _token, _home, _shared = setup
    from storageweb.web.context import get_db
    _index(app, by_hand=False)
    _index(app, by_hand=False)
    with app.test_request_context():
        conn = get_db()
        audit.log(conn, "finder_index_cleared", None, username="root", detail="count=120")
        audit.log(conn, "duplicates_resolved", None, username="ana", detail="group_count=3 removed_count=5 trashed_count=5 error_count=0")
        audit.log(conn, "settings_updated", None, username="root", detail="section=finder")
        audit.log(conn, "settings_updated", None, username="root", detail="section=files")        # otra página: no sale
        from storageweb.web.context import settings
        story = finder_page.story(conn, settings(), 15, "24h")
        chart = finder_page.task_columns(conn, settings(), "24h")
        where = finder_page.where_searched(settings(), 3, "content")
    items = [it for day in story for it in day["items"]]
    kinds = [it["kind"] for it in items]
    assert kinds.count("settings") == 1 and "cleared" in kinds and "resolved" in kinds
    assert next(it for it in items if it["kind"] == "runs")["count"] == 2              # las dos vueltas seguidas, juntas
    resolved = next(it for it in items if it["kind"] == "resolved")
    assert resolved["detail"] == {"group_count": 3, "removed_count": 5, "trashed_count": 5, "error_count": 0}
    assert next(it for it in items if it["kind"] == "cleared")["detail"] == {"count": 120}
    assert chart["run_count"] >= 1 and len(chart["columns"]) == 24 and set(chart["totals"]) == set(finder_page.FIGURES)
    assert sum(c["total"] for c in chart["columns"]) == sum(chart["totals"].values()) and not chart["partial"]
    assert where[0] == {"label": None, "kind": "disk", "folders": 3, "mode": "content", "edit": None}
