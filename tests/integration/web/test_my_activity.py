"""*Mi perfil → Mi actividad*: la página (tabla y línea de tiempo), que solo sale lo de cada persona, lo de un
administrador sin su nombre, exportar y el ajuste ``audit.own_activity_enabled``."""
import csv
import io
import json
import re

from tests.helpers import signed_in, update_settings, visible

from storageweb.db.repositories import audit


def _log(app, action, target=None, username="ana", detail=None, ip="10.0.0.1"):
    with app.app_context():
        from storageweb.web.context import get_db
        audit.log(get_db(), action, target, username=username, detail=detail, ip=ip)


def _detail(html: str) -> dict:
    """Los datos del diálogo del detalle (el <script id="activity-data"> de la tabla)."""
    start = html.index('id="activity-data"')
    return json.loads(html[html.index(">", start) + 1:html.index("</script>", start)])


def test_both_views_show_only_what_is_hers(app, logged):
    client, _csrf = logged
    for name in ("uno.txt", "dos.txt", "tres.txt"):
        _log(app, "upload", f"home:/Fotos/{name}")
    _log(app, "upload", "home:/secreto-de-beto.txt", username="beto")
    _log(app, "user_disabled", "ana", username="jefa-admin")
    _log(app, "link_downloaded", "home:/Fotos/uno.txt", username=None, detail="link=abcd1234 owner=ana")
    page = client.get("/profile/activity?view=table&period=all")
    assert page.status_code == 200
    text = visible(page.get_data(as_text=True))
    assert "Mi actividad" in text and "uno.txt" in text and "Subiste" in text
    assert "secreto-de-beto" not in text and "jefa-admin" not in text
    assert "Un administrador deshabilitó tu cuenta" in text
    assert "Alguien descargó" in text
    page = client.get("/profile/activity?view=timeline")
    assert page.status_code == 200
    text = visible(page.get_data(as_text=True))
    assert "Subiste 3 archivos" in text and "Hoy" in text
    assert "jefa-admin" not in text
    # La vista elegida se recuerda
    assert "Subiste 3 archivos" in visible(client.get("/profile/activity").get_data(as_text=True))


def test_filters_and_pages(app, logged):
    client, _csrf = logged
    _log(app, "upload", "home:/Año/informe.pdf")
    _log(app, "login")
    text = visible(client.get("/profile/activity?view=table&topic=files&period=all").get_data(as_text=True))
    assert "informe.pdf" in text and "Iniciaste sesión" not in text
    text = visible(client.get("/profile/activity?view=table&q=ANO&period=all").get_data(as_text=True))
    assert "informe.pdf" in text
    text = visible(client.get("/profile/activity?view=table&q=nada-de-esto").get_data(as_text=True))
    assert "Nada coincide con estos filtros" in text
    assert client.get("/profile/activity?topic=raro&period=raro&page=999").status_code == 200


def test_export_csv_and_json(app, logged):
    client, _csrf = logged
    _log(app, "upload", "home:/informe.pdf")
    _log(app, "upload", "home:/ajeno.pdf", username="beto")
    answer = client.get("/profile/activity/export?format=csv&topic=files&period=all")
    assert answer.status_code == 200 and answer.mimetype == "text/csv"
    assert "attachment" in answer.headers["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(answer.get_data(as_text=True).lstrip("﻿"))))
    assert [r[1] for r in rows[1:]] == ["upload"] and "ajeno" not in answer.get_data(as_text=True)
    answer = client.get("/profile/activity/export?format=json&topic=files&period=all")
    assert answer.mimetype == "application/json"
    assert [e["text"] for e in json.loads(answer.get_data())] == ["Subiste informe.pdf"]
    assert client.get("/profile/activity/export?format=xlsx").status_code == 404
    with app.app_context():
        from storageweb.web.context import get_db
        row = get_db().execute("SELECT detail FROM audit_log WHERE action = 'activity_exported' "
                               "ORDER BY id DESC LIMIT 1").fetchone()
    assert row["detail"] == "format=json count=1"


def test_setting_off_hides_the_section(app):
    update_settings(app, audit={"own_activity_enabled": False})
    client, _csrf = signed_in(app, "ana")
    assert client.get("/profile/activity").status_code == 404
    assert client.get("/profile/activity/export?format=csv").status_code == 404
    assert "/profile/activity" not in client.get("/profile").get_data(as_text=True)


def test_sign_in_needed(client):
    answer = client.get("/profile/activity")
    assert answer.status_code in (302, 401)


def test_home_widget(app, logged):
    client, csrf = logged
    _log(app, "upload", "home:/Fotos/uno.txt")
    page = visible(client.get("/home").get_data(as_text=True))
    assert "Mi actividad" in page                                   # se ofrece (en la bandeja de Personalizar)
    answer = client.post("/home/widgets", json={"widgets": ["activity"]}, headers={"X-CSRF-Token": csrf})
    assert answer.status_code == 200 and answer.get_json()["widgets"] == ["activity"]
    html = client.get("/home").get_data(as_text=True)
    assert "Subiste <strong>uno.txt</strong>" in html and "/profile/activity" in html
    update_settings(app, audit={"own_activity_enabled": False})
    assert "Subiste <strong>uno.txt</strong>" not in client.get("/home").get_data(as_text=True)


def test_detail_data(app, logged):
    client, _csrf = logged
    _log(app, "upload", "home:/Fotos/uno.txt", detail="size=2048")
    _log(app, "delete", "home:/Fotos/dos.txt", detail="mode=trash")
    _log(app, "user_disabled", "ana", username="jefa-admin", ip="192.0.2.99")
    html = client.get("/profile/activity?view=table&period=all").get_data(as_text=True)
    data = _detail(html)
    by_text = {d["text"]: d for d in data.values()}
    assert by_text["Subiste uno.txt"]["size_text"] == "2,0 KB"
    deleted = by_text["Eliminaste dos.txt (a la papelera)"]
    assert deleted["trash_url"] and deleted["note"] == "Fue a la papelera: se puede recuperar"
    admin_row = by_text["Un administrador deshabilitó tu cuenta"]
    assert admin_row["ip"] == "" and "jefa-admin" not in html


def test_deleted_items_do_not_offer_their_folder(app, logged):
    client, _csrf = logged
    _log(app, "delete", "home:/Docs/viejo.txt", detail="mode=trash")
    html = client.get("/profile/activity?view=table&topic=files&period=all").get_data(as_text=True)
    data = _detail(html)
    (entry,) = data.values()
    assert entry["folder_url"] == "" and entry["trash_url"] and entry["where"] == "Mi carpeta / Docs"
    assert 'href="/f/home/Docs' not in html and "Mi carpeta / Docs" in html


def test_timeline_shows_more_without_pages(app, logged):
    client, _csrf = logged
    for i in range(70):
        _log(app, "upload", f"home:/{'AB'[i % 2]}/f{i:02d}.txt")
    html = client.get("/profile/activity?view=timeline&topic=files&period=all").get_data(as_text=True)
    assert "data-more-url=" in html and 'class="pager' not in html
    more = html.split('data-more-url="', 1)[1].split('"', 1)[0].replace("&amp;", "&")
    assert "offset=50" in more and "fragment=timeline" in more
    part = client.get(more)
    assert part.status_code == 200
    text = part.get_data(as_text=True)
    assert "<html" not in text and text.count('class="act-item"') == 20 and "data-more-url=" not in text
    assert 'class="act-data"' in text


def test_page_watches_her_activity(app, logged):
    """Se pone al día sola: la página vigila su actividad y un registro nuevo cambia la versión (live.js)."""
    client, _csrf = logged
    html = client.get("/profile/activity?view=table").get_data(as_text=True)
    start = html.index('id="live-config">') + len('id="live-config">')
    config = json.loads(html[start:html.index("</script>", start)])
    query = "&".join(f"id={i}" for i in config["ids"])
    before = client.get(f"/changes?{query}").get_json()
    _log(app, "upload", "home:/nuevo.txt")
    after = client.get(f"/changes?{query}").get_json()
    assert after != before
    _log(app, "upload", "home:/de-otro.txt", username="beto")
    assert client.get(f"/changes?{query}").get_json() == after


def test_table_sorts_on_the_server(app, logged):
    client, _csrf = logged
    for name in ("b.txt", "c.txt", "a.txt"):
        _log(app, "upload", f"home:/{name}")
    html = client.get("/profile/activity?view=table&topic=files&period=all&sort=target&order=asc").get_data(as_text=True)
    assert html.index("a.txt") < html.index("b.txt") < html.index("c.txt")
    assert 'data-sort-key="target"' in html and 'data-sort-order="asc"' in html
    assert re.search(r'href="[^"]*topic=links[^"]*sort=target', html)   # los filtros (y las páginas) lo conservan
    html = client.get("/profile/activity?view=table&topic=files&period=all&sort=nada").get_data(as_text=True)
    assert html.index("a.txt") < html.index("c.txt") < html.index("b.txt")   # lo de siempre: lo más nuevo primero
