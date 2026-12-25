"""Sistema → Vista previa: la página con una pestaña por cosa. Ahora (solo datos: lo abierto en el visor por tipo, lo
descargado que se podría haber visto, lo más descargado que no se puede ver, la cronología: ``core/preview/page``),
Visor, Qué archivos (con «¿Se abre este archivo?» sobre lo escrito), Miniaturas y Diagramas y colores."""
from __future__ import annotations

from storageweb.core import audit
from storageweb.core.preview import page as preview_page
from storageweb.web.context import get_db, settings
from tests.helpers import add_user, visible

URL = "/admin/settings/preview"


def test_the_page(admin):
    client, _token = admin
    html = client.get(URL).get_data(as_text=True)
    page = visible(html)
    for tab in ("Ahora", "Visor", "Qué archivos", "Miniaturas", "Diagramas y colores"):
        assert f"<legend>{tab}" in html, tab
    assert 'id="pv-band"' in html and "¿Se abre este archivo?" in page
    for name in ("preview_enabled", "preview_max_mb", "preview_extensions", "preview_blocked_extensions",
                 "preview_thumbnails", "preview_thumbnail_cache_mb", "preview_diagrams"):
        assert f'name="{name}"' in html, name
    assert 'id="pv-run-thumbnail_cleanup"' in html and "data-pv-probe=" in html


def _log(app, target, detail, username="ana"):
    with app.app_context():
        audit.log(get_db(), "download", target, username=username, detail=detail)


def test_now_counts_what_opened_and_what_could_not(app, admin):
    client, _token = admin
    add_user(app, "ana")
    _log(app, "home:/docs/leeme.md", "mode=view")
    _log(app, "home:/docs/foto.jpg", "mode=view")
    _log(app, "home:/docs/foto.jpg", "mode=view")
    _log(app, "home:/docs/nota.txt", "")                    # se podía ver
    _log(app, "home:/docs/conf.cnf", "")                    # .cnf no está en la lista: se ofrece
    _log(app, "home:/docs/conf.cnf", "")
    _log(app, "home:/docs/hoja.xlsx", "")                   # no tiene sentido como texto
    _log(app, "home:/docs/otro.txt", "via=webdav")              # no es la web: no cuenta
    with app.app_context():
        found = preview_page.overview(get_db(), settings(), "24h")
    assert found["opened_count"] == 3 and found["file_count"] == 2 and found["user_count"] == 1
    assert found["by_kind"]["markdown"] == 1 and found["by_kind"]["image"] == 2
    assert found["downloaded"] == 4 and found["viewable_count"] == 1 and found["viewable_percent"] == 25
    states = {u["ext"]: u["state"] for u in found["unviewable"]}
    assert states == {"cnf": "offer", "xlsx": "binary"} and found["unviewable"][0]["ext"] == "cnf"
    assert found["top"][0]["name"] == "foto.jpg" and found["users"][0]["username"] == "ana"
    kinds = [it["kind"] for day in found["story"] for it in day["items"]]
    assert "opened" in kinds and "unviewable" in kinds
    page = visible(client.get(URL + "?period=24h").get_data(as_text=True))
    assert "Lo más abierto" in page and "Quién usa más el visor" in page and "foto.jpg" in page


def test_does_this_file_open():
    options = {"enabled": True, "extensions": ["md", "txt"], "blocked_extensions": ["env"], "images": False,
               "pdf": True, "video": True, "audio": True}
    got = {r["name"]: r for r in preview_page.test_names(options, ["a.md", "b.ini", ".env", "c.jpg", "README",
                                                                     "x/y.pdf", "d.docx", " "])}
    assert got["a.md"]["state"] == "open" and got["a.md"]["kind"] == "markdown"
    assert got["b.ini"]["state"] == "download" and got["b.ini"]["reason"] == "not_listed" and got["b.ini"]["offer"]
    assert got[".env"]["state"] == "blocked" and not got[".env"]["offer"]
    assert got["c.jpg"]["reason"] == "media_off" and not got["c.jpg"]["offer"]
    assert got["README"]["state"] == "open" and got["README"]["name_rule"]
    assert got["y.pdf"]["kind"] == "pdf"
    assert not got["d.docx"]["offer"] and len(got) == 7
    off = preview_page.test_names({**options, "enabled": False}, ["a.md"])
    assert off[0]["state"] == "download" and off[0]["reason"] == "off"


def test_the_probe_uses_what_is_written(admin):
    client, token = admin
    answer = client.post(URL.replace("/preview", "/preview/check"),
                         data={"_csrf": token, "preview_enabled": "1", "preview_extensions": "md, .CNF", "preview_blocked_extensions": "",
                               "preview_images": "1", "preview_pdf": "1", "preview_video": "1", "preview_audio": "1", "name": ["conf.cnf", "z.log"]},
                         headers={"Accept": "application/json"})
    results = answer.get_json()["results"]
    assert [r["state"] for r in results] == ["open", "download"]
    assert results[1]["reason"] == "not_listed"


def test_media_cards_and_probe_examples(app):
    with app.app_context():
        cards = preview_page.media({"images": True, "pdf": False, "video": True, "audio": True},
                                   {"image": 3, "pdf": 0, "video": 0, "audio": 1})
        examples = preview_page.probe_examples({"blocked_extensions": ["pem", "env"]},
                                               [{"ext": "xlsx", "state": "binary"}, {"ext": "cnf", "state": "offer"}])
    assert [c["kind"] for c in cards] == ["image", "pdf", "video", "audio"]
    assert cards[0]["field"] == "preview.images" and cards[0]["opened_count"] == 3 and cards[0]["has_more"]
    assert cards[1]["on"] is False and cards[1]["exts"] == ["pdf"] and not cards[1]["has_more"]
    assert examples == ["informe.cnf", "README", "plano.png", "produccion.env"]
