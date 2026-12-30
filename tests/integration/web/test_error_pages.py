"""Páginas de error (web/errors.py, templates/_status_frame.html): el número grande con el dibujo en lugar del 0, el
dibujo de cada código, los consejos, «Atrás» solo hacia una página de este servidor y el marco sin sesión."""
from __future__ import annotations

import re
from contextlib import closing

from flask import abort

from storageweb.db import connection
from tests import other_engine
from tests.helpers import add_user, api_token, basic_auth, login, signed_in


def _boom_app(make_app):
    app = make_app()
    app.add_url_rule("/__boom/<int:code>", "boom", lambda code: abort(code))
    return app


def _hero(html: str) -> str:
    return re.search(r'<div class="error-page-hero".*?</div>', html, re.S).group(0)


def test_404_signed_in_big_number_with_the_drawing(make_app):
    app = _boom_app(make_app)
    add_user(app, "ana")
    client = app.test_client()
    login(client, "ana")
    resp = client.get("/no-existe")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 404
    hero = _hero(html)
    # «4», el dibujo de «no encontrado» (la lupa) en lugar del 0, «4»
    assert re.findall(r'<span class="error-page-digit">(\d)</span>', hero) == ["4", "4"]
    assert 'class="error-page-art"' in hero and "empty-fill" in hero and 'aria-hidden="true"' in hero
    assert "No encontramos esta página" in html and "Error 404 · No encontrado" in html
    assert "Revisa que la dirección esté bien escrita." in html and "Volver al inicio" in html
    assert 'class="error-page"' in html                                   # dentro de la aplicación
    assert "Atrás" not in html                                              # sin página de la que venir


def test_each_code_has_its_drawing(make_app):
    app = _boom_app(make_app)
    add_user(app, "ana")
    client = app.test_client()
    login(client, "ana")
    shapes = {}
    for code in (403, 413, 429, 500, 503):
        html = client.get(f"/__boom/{code}").get_data(as_text=True)
        hero = _hero(html)
        digits = re.findall(r'<span class="error-page-digit">(\d)</span>', hero)
        # Con un 0 en medio, el número con el dibujo; si no (413, 429), el dibujo solo
        assert digits == ([str(code)[0], str(code)[2]] if str(code)[1] == "0" else []), code
        assert ("is-alone" in hero) == (str(code)[1] != "0"), code
        shapes[code] = re.search(r'<g class="empty-shape">(.*?)</g>', hero, re.S).group(1).strip()
    assert len(set(shapes.values())) == len(shapes)                         # uno distinto por código
    html = client.get("/__boom/500").get_data(as_text=True)
    assert "Algo ha fallado" in html and "M122 40l-10 20h12l-10 20" in html  # el rayo


def test_back_only_to_a_page_of_this_server(make_app):
    app = _boom_app(make_app)
    add_user(app, "ana")
    client = app.test_client()
    login(client, "ana")
    html = client.get("/no-existe", headers={"Referer": "http://localhost/recent"}).get_data(as_text=True)
    assert 'href="http://localhost/recent"' in html and "Atrás" in html
    html = client.get("/no-existe", headers={"Referer": "https://otro.example/x"}).get_data(as_text=True)
    assert "otro.example" not in html and "Atrás" not in html
    html = client.get("/no-existe", headers={"Referer": "javascript:alert(1)"}).get_data(as_text=True)
    assert "javascript:" not in html and "Atrás" not in html


def test_without_a_session_in_the_sign_in_frame(make_app):
    app = _boom_app(make_app)
    html = app.test_client().get("/__boom/404").get_data(as_text=True)
    assert 'class="error-page"' not in html and "error-page-panel" in html and "error-page-hero" in html
    assert "Iniciar sesión" in html and "Volver al inicio" not in html


def test_a_database_that_gives_no_turn_is_a_503(make_app, monkeypatch, home):
    """Otro lleva demasiado escribiendo: no es un fallo, y a un programa se le dice cuándo volver."""
    monkeypatch.setattr(connection, "WAIT_SECONDS", 0.05)
    if other_engine.URL:
        from storageweb.db import postgresql
        monkeypatch.setattr(postgresql, "WAIT_SECONDS", 0.05)
    app = make_app()
    client, token = signed_in(app, "ana")
    (home / "nota.txt").write_text("hola")
    api, drive = api_token(app), api_token(app, name="unidad")
    with closing(connection.connect(app.config["SW"]["database"])) as other, connection.write_lock(other, "file_locks"):
        page = client.post("/delete/home/nota.txt", data={"_csrf": token}, headers={"Accept": "text/html"})
        program = client.delete("/api/v1/files/home/nota.txt", headers={"Authorization": f"Bearer {api}"})
        dav = app.test_client().delete("/dav/home/nota.txt", headers=basic_auth("ana", drive))
    for answer in (page, program, dav):
        assert answer.status_code == 503 and answer.headers["Retry-After"] == "5", answer.get_data(as_text=True)[:300]
    assert "Demasiado que guardar a la vez" in page.get_data(as_text=True)
    assert "Demasiado que guardar a la vez" in program.json["error"]
    assert dav.mimetype == "text/plain" and (home / "nota.txt").exists()
