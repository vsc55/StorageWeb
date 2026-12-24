"""Las páginas que se ponen al día solas (storageweb/changes.py, web/live.py): lo que vigila cada una, que cambie al
escribir por cualquier camino (la web, la unidad de red, la papelera) o fuera de StorageWeb, y que preguntar no
mantenga viva la sesión."""
from __future__ import annotations

import json
import re

import pytest

from storageweb import changes
from storageweb.web.context import get_db
from tests.helpers import add_user, api_token, basic_auth, login, signed_in


@pytest.fixture(autouse=True)
def _fresh():
    changes.clear_cache()
    yield
    changes.clear_cache()


def _live(html: str) -> dict | None:
    m = re.search(r'<script type="application/json" id="live-config">(.*?)</script>', html, re.S)
    return json.loads(m.group(1)) if m else None


def _version(client, cfg: dict, scan: bool = True) -> str:
    args = [("watch", ident) for ident in cfg["ids"]]
    if scan and cfg.get("scan"):
        args += [("address", cfg["scan"]["address"]), ("path", cfg["scan"]["path"])]
    answer = client.get(cfg["url"], query_string=args)
    assert answer.status_code == 200 and answer.headers["Cache-Control"] == "no-store"
    return answer.get_json()["version"]


def test_counter():
    ids = [changes.watch_id("folder|local|D:/datos/secreto|"), changes.watch_id("b")]
    first = changes.version(ids)
    changes.bump("c")
    assert changes.version(ids) == first                     # otra cosa: lo de esta página sigue igual
    changes.bump("b")
    assert changes.version(ids) != first and changes.version(ids).startswith(changes.BOOT)
    assert len(ids[0]) == 20 and "secreto" not in ids[0]      # opaco: no lleva la clave (rutas del servidor)


def test_the_folder_page_follows_web_and_network_drive_changes(app, logged, home):
    client, token = logged
    cfg = _live(client.get("/f/home/").get_data(as_text=True))
    assert cfg and cfg["interval_seconds"] == 5 and cfg["scan"] == {"address": "home", "path": ""}
    start = _version(client, cfg)
    assert _version(client, cfg) == start                    # sin cambios, la misma
    client.post("/mkdir/home/", data={"name": "Proyectos", "_csrf": token})
    after_web = _version(client, cfg)
    assert after_web != start
    # Por la unidad de red (lo que usa la extensión de VS Code)
    dav = app.test_client()
    headers = basic_auth("ana", api_token(app, "ana"))
    assert dav.open("/dav/home/nota.txt", method="PUT", data=b"hola", headers=headers).status_code == 201
    after_dav = _version(client, cfg)
    assert after_dav != after_web
    # Dentro de otra carpeta: la de arriba no cambia (su página no se recarga por nada)
    inner = _live(client.get("/f/home/Proyectos").get_data(as_text=True))
    assert dav.open("/dav/home/Proyectos/a.txt", method="PUT", data=b"x", headers=headers).status_code == 201
    assert _version(client, cfg) == after_dav and _version(client, inner) != inner["version"]


def test_changes_made_outside_are_found_by_the_slow_look(make_app, home, monkeypatch):
    app = make_app({"storage": {"live_scan_seconds": 30}})
    client, _token = signed_in(app, "ana")
    cfg = _live(client.get("/f/home/").get_data(as_text=True))
    clock = {"now": 1000.0}
    monkeypatch.setattr(changes.time, "monotonic", lambda: clock["now"])
    first = _version(client, cfg)                            # la primera mirada apunta lo que hay
    (home / "de-fuera.txt").write_text("escrito directamente en el disco")
    clock["now"] += 10
    assert _version(client, cfg) == first                    # aún no toca mirar otra vez
    clock["now"] += 30
    assert _version(client, cfg) != first                    # ahora sí: lo encuentra
    second = _version(client, cfg)
    clock["now"] += 60
    (home / ".sw-upload-abc.part").write_bytes(b"subida a medias")      # lo interno no cuenta
    assert _version(client, cfg) == second


def test_trash_and_recent_pages(app, admin):
    client, token = admin                                    # ver la papelera es un permiso (los admin, de serie)
    client.post("/mkdir/home/", data={"name": "Tirar", "_csrf": token})
    trash_cfg = _live(client.get("/trash").get_data(as_text=True))
    recent_cfg = _live(client.get("/recent").get_data(as_text=True))
    assert trash_cfg and recent_cfg and "scan" not in trash_cfg
    before_trash, before_recent = _version(client, trash_cfg), _version(client, recent_cfg)
    assert client.post("/delete/home/Tirar", data={"_csrf": token}).status_code in (200, 302)
    assert _version(client, trash_cfg) != before_trash
    assert _version(client, recent_cfg) != before_recent     # lo de la papelera sale en gris en Recientes


def test_off(make_app, home):
    app = make_app({"storage": {"live_seconds": 0}})
    client, _token = signed_in(app, "ana")
    assert _live(client.get("/f/home/").get_data(as_text=True)) is None


def test_what_cannot_be_asked(app, logged, home):
    client, _token = logged
    cfg = _live(client.get("/f/home/").get_data(as_text=True))
    assert client.get(cfg["url"]).status_code == 400                                     # sin nada que mirar
    assert client.get(cfg["url"], query_string={"watch": "x", "address": "no-existe", "path": ""}).status_code == 404
    assert client.get(cfg["url"], query_string={"watch": "x", "address": "home", "path": "../fuera"}).status_code == 404
    anonymous = app.test_client()
    assert anonymous.get(cfg["url"], query_string={"watch": "x"}, headers={"Accept": "application/json"}).status_code == 401


def test_asking_does_not_keep_the_session_alive(app, logged, home):
    client, _token = logged
    cfg = _live(client.get("/f/home/").get_data(as_text=True))
    with client.session_transaction() as s:
        sid = s["session_id"]
    with app.app_context():
        get_db().execute("UPDATE sessions SET last_seen_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (sid,))
        get_db().commit()
    _version(client, cfg)
    with app.app_context():
        assert get_db().execute("SELECT last_seen_at FROM sessions WHERE id = ?", (sid,)).fetchone()[0].startswith("2000")
    client.get("/f/home/")                                   # lo que hace la persona, sí
    with app.app_context():
        assert not get_db().execute("SELECT last_seen_at FROM sessions WHERE id = ?", (sid,)).fetchone()[0].startswith("2000")
