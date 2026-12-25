"""API v1, lo de cada persona: su papelera, sus enlaces y sus tareas (docs/uso/api.md)."""
import io
import json
import zipfile

import pytest

from tests.helpers import add_user, api_token

V1 = "/api/v1"


@pytest.fixture
def api(make_app, tmp_path):
    app = make_app({"permissions": {"user": {"upload": True, "download": True, "mkdir": True, "rename": True,
                                             "delete": True, "view_trash": True, "share_links": True}}})
    add_user(app, "ana")
    add_user(app, "beto")
    client = app.test_client()
    tokens = {"ana": api_token(app, "ana"), "read": api_token(app, "ana", scope="read"), "beto": api_token(app, "beto")}

    def call(method, url, who="ana", js=None, **kw):
        if js is not None:
            kw.update(data=json.dumps(js), content_type="application/json")
        return client.open(V1 + url, method=method, headers={"Authorization": f"Bearer {tokens[who]}"}, **kw)
    home = tmp_path / "data" / "homes" / "ana"
    return call, home


def _deleted(call, path, content=b"x"):
    folder, _sep, name = path.rpartition("/")
    call("POST", f"/files/home/{folder}", data={"files": [(io.BytesIO(content), name)]},
         content_type="multipart/form-data")
    assert call("DELETE", f"/files/home/{path}").get_json()["trashed"] is True
    items = call("GET", "/trash?q=" + name).get_json()["items"]
    return next(i for i in items if i["path"] == path)


def test_trash(api):
    call, home = api
    call("POST", "/files/home/", js={"folder": "Docs"})
    item = _deleted(call, "Docs/plan.txt", b"plan")
    assert item["type"] == "file" and item["address"] == "home" and item["deleted_by"] == "ana"
    listing = call("GET", "/trash").get_json()
    assert listing["folders"][0]["count"] == 1 and listing["has_more"] is False
    assert call("GET", f"/trash/{item['uid']}/content").data == b"plan"
    # Restaurar: a su sitio; si ya hay algo, 409 hasta decir keep o replace
    (home / "Docs" / "plan.txt").write_bytes(b"otro")
    resp = call("POST", f"/trash/{item['uid']}/restore", js={})
    assert resp.status_code == 409 and resp.get_json()["name"] == "plan.txt"
    resp = call("POST", f"/trash/{item['uid']}/restore", js={"on_conflict": "keep"})
    assert resp.status_code == 200 and resp.get_json()["path"] != "Docs/plan.txt"
    # A otra carpeta, y eliminar para siempre
    other = _deleted(call, "Docs/nota.txt", b"nota")
    resp = call("POST", f"/trash/{other['uid']}/restore", js={"destination": {"address": "home", "path": ""}})
    assert resp.get_json() == {"address": "home", "path": "nota.txt", "name": "nota.txt"}
    gone = _deleted(call, "Docs/borrar.txt")
    assert call("DELETE", f"/trash/{gone['uid']}", who="read").status_code == 403         # token de lectura
    assert call("DELETE", f"/trash/{gone['uid']}").status_code == 204
    assert call("GET", f"/trash/{gone['uid']}").status_code == 404
    # Una carpeta borrada: lo de dentro, y vaciar con una tarea
    call("POST", "/files/home/", js={"folder": "Vieja"})
    call("POST", "/files/home/Vieja", data={"files": [(io.BytesIO(b"a"), "a.txt")]}, content_type="multipart/form-data")
    call("DELETE", "/files/home/Vieja")
    folder = next(i for i in call("GET", "/trash").get_json()["items"] if i["name"] == "Vieja")
    assert [e["path"] for e in call("GET", f"/trash/{folder['uid']}").get_json()["entries"]] == ["a.txt"]
    assert zipfile.ZipFile(io.BytesIO(call("GET", f"/trash/{folder['uid']}/content").data)).namelist()
    job = call("POST", "/trash/empty", js={})
    assert job.status_code == 202 and call("GET", f"/jobs/{job.get_json()['id']}").status_code == 200
    assert call("GET", "/trash").get_json()["items"] == []


def test_trash_of_others_is_invisible(api):
    call, _home = api
    item = _deleted(call, "secreto.txt")
    for method, url in (("GET", f"/trash/{item['uid']}"), ("GET", f"/trash/{item['uid']}/content"),
                        ("DELETE", f"/trash/{item['uid']}"), ("POST", f"/trash/{item['uid']}/restore")):
        assert call(method, url, who="beto", js={} if method == "POST" else None).status_code == 404
    assert call("GET", "/trash", who="beto").get_json()["items"] == []


def test_links(api):
    call, _home = api
    call("POST", "/files/home/", data={"files": [(io.BytesIO(b"x"), "c.txt")]}, content_type="multipart/form-data")
    resp = call("POST", "/links", js={"address": "home", "path": "c.txt", "days": 7, "password": "una-clave-larga"})
    assert resp.status_code == 201
    link = resp.get_json()
    assert link["state"] == "ok" and link["has_password"] is True and "/s/" in link["url"]
    assert call("GET", f"/links/{link['uid']}").get_json()["url"] == link["url"]          # el dueño la ve otra vez
    assert [row["uid"] for row in call("GET", "/links").get_json()["links"]] == [link["uid"]]
    assert call("GET", f"/links/{link['uid']}", who="beto").status_code == 404           # no es suyo
    assert call("GET", "/links", who="beto").get_json() == {"links": []}                 # solo los suyos
    assert call("DELETE", f"/links/{link['uid']}", who="beto").status_code == 404
    assert call("POST", "/links", who="read", js={"address": "home", "path": "c.txt"}).status_code == 403
    assert call("POST", "/links", js={"address": "home", "path": "c.txt", "days": "siete"}).status_code == 400
    events = call("GET", f"/links/{link['uid']}/activity").get_json()["events"]
    assert events[0]["event"] == "created"
    assert call("DELETE", f"/links/{link['uid']}").status_code == 204
    assert call("GET", f"/links/{link['uid']}").get_json()["state"] == "revoked"
    assert call("DELETE", f"/links/{link['uid']}").status_code == 409
