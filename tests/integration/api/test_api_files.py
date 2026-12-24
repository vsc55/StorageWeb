"""Las rutas de la web (/f/…, /download/…, /mkdir/…) con un token (``Authorization: Bearer``): no son la API (esa es
/api/v1, test_api_v1.py), pero un programa puede usarlas y tiene que saber qué ha pasado: JSON con su código HTTP,
también los errores, y no una redirección a la página.
"""
import io
import zipfile

import pytest

from tests.helpers import S, add_user, api_token


@pytest.fixture
def api(make_app, tmp_path):
    shared = tmp_path / "equipo"
    shared.mkdir()
    (shared / "informe.txt").write_bytes(b"0123456789")
    app = make_app({"storage": {"shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"]},
        {"uid": S("lectura"), "address": "lectura", "path": str(tmp_path / "ro"), "users": ["*"], "read_only": True}],
        "create_shares": True},
        "permissions": {"user": {"upload": True, "download": True, "mkdir": True, "rename": True, "delete": True,
                                 "view_trash": True}}})
    add_user(app, "ana")
    client = app.test_client()
    write, read = api_token(app, "ana"), api_token(app, "ana", scope="read")

    def call(method, url, token=write, **kw):
        return client.open(url, method=method, headers={"Authorization": f"Bearer {token}", **kw.pop("headers", {})},
                           **kw)
    return call, read, tmp_path


def test_list_roots_and_folders(api):
    call, _read, _tmp = api
    roots = call("GET", "/roots").get_json()["roots"]
    assert {r["address"] for r in roots} == {"home", "equipo", "lectura"}
    assert next(r for r in roots if r["address"] == "lectura")["read_only"] is True
    listing = call("GET", "/f/equipo/").get_json()
    assert listing["address"] == "equipo" and listing["path"] == "" and "upload" in listing["permissions"]
    entry = listing["entries"][0]
    assert entry == {"name": "informe.txt", "type": "file", "size": 10, "modified_at": entry["modified_at"],
                     "path": "informe.txt"}


def test_write_operations_answer_json(api):
    call, _read, tmp = api
    resp = call("POST", "/mkdir/home/", data={"name": "Proyectos"})
    assert resp.status_code == 201 and resp.get_json() == {"name": "Proyectos", "path": "Proyectos"}
    assert call("POST", "/mkdir/home/", data={"name": "Proyectos"}).status_code == 409   # ya existe
    resp = call("POST", "/mkdir/home/", data={"name": ""})                  # sin nombre
    assert resp.status_code == 400 and "error" in resp.get_json()
    resp = call("POST", "/upload/home/Proyectos", data={"files": [(io.BytesIO(b"hola"), "nota.txt")]},
                content_type="multipart/form-data")
    assert resp.status_code == 200 and resp.get_json() == {"saved": ["nota.txt"], "errors": []}
    resp = call("POST", "/rename/home/Proyectos/nota.txt", data={"name": "notas.txt"})
    assert resp.status_code == 200 and resp.get_json() == {"name": "notas.txt", "path": "Proyectos/notas.txt"}
    resp = call("POST", "/transfer", data={"action": "copy", "address": "home", "items": ["Proyectos/notas.txt"],
                                           "dest_address": "equipo", "dest_path": ""})
    assert resp.status_code == 200 and resp.get_json() == {"transferred": ["notas.txt"], "errors": []}
    resp = call("POST", "/delete/equipo/notas.txt")
    assert resp.status_code == 200 and resp.get_json() == {"path": "notas.txt", "trashed": True}
    assert not (tmp / "equipo" / "notas.txt").exists()


def test_download_range_zip_and_search(api):
    call, _read, _tmp = api
    resp = call("GET", "/download/equipo/informe.txt", headers={"Range": "bytes=2-5"})
    assert resp.status_code == 206 and resp.data == b"2345" and "attachment" in resp.headers["Content-Disposition"]
    resp.close()
    data = call("GET", "/zip/equipo/").data
    assert zipfile.ZipFile(io.BytesIO(data)).namelist() == ["Equipo/", "Equipo/informe.txt"]
    found = call("GET", "/search?q=INFORME").get_json()
    assert found["truncated"] is False and [(i["address"], i["path"]) for i in found["items"]] == [("equipo", "informe.txt")]


def test_errors_are_json_with_their_reason(api):
    call, read, _tmp = api
    resp = call("GET", "/f/home/no-existe/")
    assert resp.status_code == 404 and resp.is_json and "error" in resp.get_json()
    resp = call("POST", "/upload/lectura/", data={"files": [(io.BytesIO(b"x"), "x.txt")]},
                content_type="multipart/form-data")
    assert resp.status_code == 403 and resp.is_json and resp.headers["X-StorageWeb-Reason"] == "read_only"
    resp = call("POST", "/mkdir/home/", token=read, data={"name": "x"})
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "token_read_only"
    resp = call("GET", "/admin/", token=read)
    assert resp.status_code == 403 and resp.is_json                      # la administración, nunca con token
    resp = call("GET", "/f/home/", token="sw_" + "x" * 40)
    assert resp.status_code == 401 and resp.headers["X-StorageWeb-Reason"] == "token_invalid" and resp.is_json
