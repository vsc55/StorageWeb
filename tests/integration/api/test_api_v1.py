"""La API REST versionada (/api/v1) usada como un script: solo con un token, sin cookie ni CSRF.

Es lo que cuentan docs/uso/api.md y docs/referencia/openapi.yaml.
"""
import io
import json
import zipfile

import pytest

from storageweb.core import people
from storageweb.core.audit.details import detail_pairs
from storageweb.core.uploads import UploadError
from storageweb.web import writing
from storageweb.web.context import get_db
from tests.helpers import S, add_user, api_token, get_user, last_audit, update_settings

V1 = "/api/v1"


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

    def call(method, url, token=write, js=None, **kw):
        headers = {"Authorization": f"Bearer {token}", **kw.pop("headers", {})}
        if js is not None:
            kw.update(data=json.dumps(js), content_type="application/json")
        return client.open(V1 + url, method=method, headers=headers, **kw)
    call.app = app
    return call, read, tmp_path


def test_read(api):
    call, _read, _tmp = api
    roots = call("GET", "/roots").get_json()["roots"]
    assert {r["address"]: r["key"] for r in roots} == {"home": "home", "equipo": S("equipo"), "lectura": S("lectura")}
    folder = call("GET", "/files/equipo/").get_json()
    assert folder["type"] == "dir" and folder["total"] == 1 and folder["offset"] == 0
    entry = folder["entries"][0]
    assert {k: entry[k] for k in ("name", "type", "size", "address", "path")} == \
        {"name": "informe.txt", "type": "file", "size": 10, "address": "equipo", "path": "informe.txt"}
    assert entry["etag"]
    assert call("GET", "/files/equipo/informe.txt").get_json()["etag"] == entry["etag"]       # un archivo: sus datos
    resp = call("GET", "/content/equipo/informe.txt", headers={"Range": "bytes=2-5"})
    assert resp.status_code == 206 and resp.data == b"2345"
    resp.close()
    resp = call("GET", "/content/equipo/informe.txt", headers={"If-None-Match": f'"{entry["etag"]}"'})
    assert resp.status_code == 304
    resp.close()
    found = call("GET", "/search?q=INFORME").get_json()
    assert [(i["address"], i["path"]) for i in found["items"]] == [("equipo", "informe.txt")]
    assert call("GET", "/search").status_code == 400                                           # sin q
    names = zipfile.ZipFile(io.BytesIO(call("GET", "/zip/equipo/").data)).namelist()
    assert names == ["Equipo/", "Equipo/informe.txt"]


def test_pagination(api):
    call, _read, tmp = api
    for i in range(5):
        (tmp / "equipo" / f"f{i}.txt").write_bytes(b"x")
    page = call("GET", "/files/equipo/?limit=2&offset=1&sort=name").get_json()
    assert page["total"] == 6 and page["offset"] == 1 and [e["name"] for e in page["entries"]] == ["f1.txt", "f2.txt"]
    assert call("GET", "/files/equipo/?sort=nada").status_code == 400


def test_write(api):
    call, _read, tmp = api
    resp = call("POST", "/files/home/", js={"folder": "Proyectos"})
    assert resp.status_code == 201 and resp.headers["Location"].endswith("/api/v1/files/home/Proyectos")
    assert resp.get_json()["path"] == "Proyectos" and resp.get_json()["type"] == "dir"
    assert call("POST", "/files/home/", js={"folder": "Proyectos"}).status_code == 409
    resp = call("POST", "/files/home/Proyectos", data={"files": [(io.BytesIO(b"hola"), "nota.txt")]},
                content_type="multipart/form-data")
    assert resp.status_code == 201 and resp.get_json()["saved"][0]["path"] == "Proyectos/nota.txt"
    # PUT: crear en una ruta exacta, sustituir con If-Match y no pisar con If-None-Match: *
    resp = call("PUT", "/content/home/Proyectos/datos.csv", data=b"a,b\n")
    assert resp.status_code == 201 and resp.headers["ETag"]
    version = resp.get_json()["etag"]
    assert call("PUT", "/content/home/Proyectos/datos.csv", data=b"x", headers={"If-None-Match": "*"}).status_code == 412
    assert call("PUT", "/content/home/Proyectos/datos.csv", data=b"x", headers={"If-Match": '"otra"'}).status_code == 412
    resp = call("PUT", "/content/home/Proyectos/datos.csv", data=b"a,b\n1,2\n", headers={"If-Match": f'"{version}"'})
    assert resp.status_code == 200 and (tmp / "data" / "homes" / "ana" / "Proyectos" / "datos.csv").read_bytes() == b"a,b\n1,2\n"
    assert call("PUT", "/content/home/no-existe/x.txt", data=b"x").status_code == 409
    # Renombrar, mover, copiar y eliminar
    call("PATCH", "/files/home/Proyectos/nota.txt", js={"name": "una api token=x.txt"})       # nombres con espacios y marcas
    detail = last_audit(call.app, "rename")["detail"]
    assert detail_pairs(detail)["to"] == "una api token=x.txt" and detail_pairs(detail)["via"] == "api"
    resp = call("PATCH", "/files/home/Proyectos/una api token=x.txt", js={"name": "notas.txt"})
    assert resp.status_code == 200 and resp.get_json()["path"] == "Proyectos/notas.txt"
    resp = call("PATCH", "/files/home/Proyectos/notas.txt", js={"destination": {"address": "equipo", "path": ""}})
    assert resp.status_code == 200 and resp.get_json()["address"] == "equipo" and (tmp / "equipo" / "notas.txt").exists()
    assert call("PATCH", "/files/home/Proyectos", js={"name": "a", "destination": {"address": "home"}}).status_code == 400
    resp = call("POST", "/transfers", js={"action": "copy", "items": [{"address": "equipo", "path": "notas.txt"},
                                                                       {"address": "equipo", "path": "no-esta.txt"}],
                                          "destination": {"address": "home", "path": "Proyectos"}})
    body = resp.get_json()
    assert resp.status_code == 200 and [d["path"] for d in body["transferred"]] == ["Proyectos/notas.txt"]
    assert body["errors"][0]["path"] == "no-esta.txt"
    resp = call("DELETE", "/files/equipo/notas.txt")
    assert resp.status_code == 200 and resp.get_json() == {"address": "equipo", "path": "notas.txt", "trashed": True}
    resp = call("POST", "/zip", js={"items": [{"address": "home", "path": "Proyectos/datos.csv"},
                                              {"address": "equipo", "path": "informe.txt"}]})
    assert sorted(zipfile.ZipFile(io.BytesIO(resp.data)).namelist()) == ["datos.csv", "informe.txt"]


def test_a_file_that_does_not_fit_answers_507_with_the_reason(api, monkeypatch):
    """``PUT /content`` sin sitio, en la cuota o en el disco: 507 con el motivo, y lo que había sigue como estaba."""
    call, _read, _tmp = api
    assert call("PUT", "/content/home/datos.bin", data=b"antes").status_code == 201
    with call.app.app_context():
        people.update(get_db(), get_user(call.app)["id"], home_quota_mb=1)
    resp = call("PUT", "/content/home/datos.bin", data=b"0" * (2 * 1024 * 1024))
    assert resp.status_code == 507 and "2,0 MB" in resp.get_json()["error"]
    assert last_audit(call.app, "quota_exceeded")["username"] == "ana"

    def full(*_args):
        raise UploadError("lleno", 507)
    monkeypatch.setattr(writing, "check_space", full)
    resp = call("PUT", "/content/home/datos.bin", data=b"nuevo")
    assert resp.status_code == 507 and resp.get_json()["error"]
    resp = call("GET", "/content/home/datos.bin")
    assert resp.data == b"antes"
    resp.close()


def test_post_files_respects_the_maximum_size(api):
    """``POST /files``: lo que pasa de ``uploads.max_file_size_mb`` va en ``errors`` y en la auditoría."""
    call, _read, tmp = api
    update_settings(call.app, uploads={"max_file_size_mb": 1})
    big = b"0" * (1024 * 1024 + 1)
    resp = call("POST", "/files/home/", data={"files": [(io.BytesIO(big), "grande.bin"), (io.BytesIO(b"x"), "a.txt")]},
                content_type="multipart/form-data")
    body = resp.get_json()
    assert resp.status_code == 201 and [s["name"] for s in body["saved"]] == ["a.txt"]
    assert body["errors"] == [{"name": "grande.bin", "error": "Ocupa más de 1,0 MB."}]
    assert not (tmp / "data" / "homes" / "ana" / "grande.bin").exists()
    event = last_audit(call.app, "upload_failed")
    assert "grande.bin" in event["target"] and detail_pairs(event["detail"])["status"] == "413"
    resp = call("POST", "/files/home/", data={"files": [(io.BytesIO(big), "grande.bin")]},
                content_type="multipart/form-data")
    assert resp.status_code == 400
    resp = call("POST", "/files/home/", data={"files": [(io.BytesIO(big[:-1]), "justo.bin")]},
                content_type="multipart/form-data")
    assert resp.status_code == 201


def test_chunked_upload(api):
    call, _read, tmp = api
    data = b"z" * 300_000
    start = call("POST", "/uploads", js={"address": "home", "path": "", "name": "grande.bin", "size": len(data)})
    assert start.status_code == 201
    up = start.get_json()["upload_id"]
    assert call("PUT", f"/uploads/{up}?offset=0", data=data[:100_000],
                content_type="application/octet-stream").get_json() == {"received": 100_000}
    assert call("GET", f"/uploads/{up}").get_json()["received"] == 100_000          # reanudar: desde aquí
    resp = call("PUT", f"/uploads/{up}?offset=5", data=b"x", content_type="application/octet-stream")
    assert resp.status_code == 409 and resp.get_json()["received"] == 100_000
    call("PUT", f"/uploads/{up}?offset=100000", data=data[100_000:], content_type="application/octet-stream")
    assert call("POST", f"/uploads/{up}/complete").get_json() == {"name": "grande.bin", "size": len(data)}
    assert (tmp / "data" / "homes" / "ana" / "grande.bin").read_bytes() == data


def test_errors(api):
    call, read, _tmp = api
    resp = call("GET", "/files/home/no-existe")
    assert resp.status_code == 404 and "error" in resp.get_json()
    resp = call("PUT", "/content/lectura/x.txt", data=b"x")
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "read_only" and resp.is_json
    resp = call("POST", "/files/home/", token=read, js={"folder": "x"})
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "token_read_only"
    assert call("DELETE", "/files/home/").status_code == 400                         # la carpeta entera, no
    assert call("POST", "/files/home/", data="no es json", content_type="text/plain").status_code == 400
    for bad in ("/files/home/../../etc", "/content/home/%2e%2e/x", "/files/otro-usuario/"):
        assert call("GET", bad).status_code == 404
    resp = call("GET", "/roots", token="sw_" + "x" * 40)
    assert resp.status_code == 401 and resp.is_json and resp.headers["X-StorageWeb-Reason"] == "token_invalid"
    resp = call("GET", "/roots", token=None, headers={"Authorization": ""})
    assert resp.status_code == 401 and resp.is_json                                   # sin token ni sesión
