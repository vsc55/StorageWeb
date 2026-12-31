"""Dos personas que guardan a la vez, por cada vía: la unidad de red, la API, el editor y los formularios. Se fuerza que
las dos pasen las primeras comprobaciones antes de que ninguna guarde."""
from __future__ import annotations

import io
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.web import writing
from storageweb.web.views import editor

from tests.helpers import S, add_user, api_token, basic_auth, signed_in, update_settings


@pytest.fixture
def team(make_app, tmp_path):
    """Una carpeta compartida y ``ana``, que puede editar en ella."""
    folder = tmp_path / "team"
    folder.mkdir()
    app = make_app({"permissions": {"user": {"edit": True}}, "storage": {"shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(folder), "users": ["*"]}]}})
    add_user(app, "ana")
    return app, folder


def _together(*actions) -> list:
    with ThreadPoolExecutor(len(actions)) as pool:
        return [f.result() for f in [pool.submit(action) for action in actions]]


@pytest.mark.parametrize("path", ["/dav/equipo/a.txt", "/api/v1/content/equipo/a.txt"])
@pytest.mark.parametrize("condition", ["If-Match", "If-None-Match"])
def test_a_condition_is_met_by_one(team, monkeypatch, path, condition):
    app, folder = team
    token = api_token(app, "ana")
    headers = basic_auth("ana", token) if path.startswith("/dav/") else {"Authorization": f"Bearer {token}"}
    if condition == "If-Match":
        first = app.test_client().put(path, data=b"original", headers=headers)
        headers[condition] = first.headers["ETag"]
    else:
        headers[condition] = "*"
    gate, check_space = threading.Barrier(2), writing.check_space

    def both(*args):
        gate.wait(10)
        check_space(*args)
    monkeypatch.setattr(writing, "check_space", both)

    def put(text: bytes):
        return lambda: app.test_client().put(path, data=text, headers=headers)
    found = _together(put(b"de la primera"), put(b"de la segunda, mayor"))
    assert sorted(r.status_code for r in found)[1] == 412 and min(r.status_code for r in found) in (200, 201, 204)
    good = next(r for r in found if r.status_code != 412)
    assert (folder / "a.txt").read_bytes() == (b"de la primera" if good is found[0] else b"de la segunda, mayor")
    # La versión que se le da es la suya, no la de otro
    now = app.test_client().open(path, method="HEAD", headers={k: v for k, v in headers.items() if k != condition})
    assert good.headers["ETag"] == now.headers["ETag"]
    assert [p.name for p in folder.iterdir()] == ["a.txt"]


def test_a_file_that_appears_meanwhile_needs_the_permission_to_delete(team, monkeypatch):
    app, folder = team
    update_settings(app, permissions={"user": {"delete": False}})
    headers = basic_auth("ana", api_token(app, "ana"))
    check_space = writing.check_space

    def meanwhile(*args):
        (folder / "a.txt").write_bytes(b"de otra persona")
        check_space(*args)
    monkeypatch.setattr(writing, "check_space", meanwhile)
    assert app.test_client().put("/dav/equipo/a.txt", data=b"de ana", headers=headers).status_code == 403
    assert (folder / "a.txt").read_bytes() == b"de otra persona" and len(list(folder.iterdir())) == 1


def test_the_editor_does_not_overwrite_what_changed_while_saving(team, monkeypatch):
    app, folder = team
    (folder / "nota.txt").write_text("original")
    client, token = signed_in(app, "ana", create=False)
    page = client.get("/edit/equipo/nota.txt").get_data(as_text=True)
    version = page.split('name="version" value="')[1].split('"')[0]
    encode = editor.preview.encode_text

    def meanwhile(*args, **kwargs):
        (folder / "nota.txt").write_text("lo cambió otra persona")
        return encode(*args, **kwargs)
    monkeypatch.setattr(editor.preview, "encode_text", meanwhile)
    resp = client.post("/edit/equipo/nota.txt", data={"_csrf": token, "version": version, "text": "mío"})
    assert resp.status_code == 409 and "mío" in resp.get_data(as_text=True)
    assert (folder / "nota.txt").read_text() == "lo cambió otra persona"


def test_forms_with_the_same_name_keep_both(team):
    app, folder = team
    headers = {"Authorization": f"Bearer {api_token(app, 'ana')}"}
    gate = threading.Barrier(6)

    def send(i: int):
        def run():
            gate.wait(10)
            return app.test_client().post("/api/v1/files/equipo/", headers=headers,
                                          data={"files": (io.BytesIO(b"x" * (i + 1)), "foto.jpg")})
        return run
    found = _together(*(send(i) for i in range(6)))
    assert {r.status_code for r in found} == {201}, [r.get_data(as_text=True) for r in found]
    assert sorted(p.stat().st_size for p in folder.iterdir()) == [1, 2, 3, 4, 5, 6]
