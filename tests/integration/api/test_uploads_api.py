"""Subidas por partes (chunked/reanudables) y descargas parciales (Range)."""
import io
import json
from collections import namedtuple

import pytest

from storageweb.core import uploads as core
from storageweb.core.backends import local as local_backend
from storageweb.db.repositories import uploads as repo
from storageweb.web.context import get_db
from tests.helpers import S, signed_in


API = "/api/uploads"


def api(client, token, method, url, body=None, **kw):
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    if isinstance(body, (bytes, bytearray)):
        return client.open(url, method=method, data=bytes(body), headers=headers,
                           content_type="application/octet-stream", **kw)
    return client.open(url, method=method, data=json.dumps(body) if body is not None else None,
                       headers=headers, content_type="application/json", **kw)


def init(client, token, name="grande.bin", size=10, root="home", path=""):
    return api(client, token, "POST", API, {"address": root, "path": path, "name": name, "size": size})


def upload_all(client, token, data: bytes, chunk: int, **kw):
    resp = init(client, token, size=len(data), **kw)
    assert resp.status_code == 201, resp.get_json()
    uid = resp.get_json()["upload_id"]
    for off in range(0, len(data), chunk):
        r = api(client, token, "PUT", f"{API}/{uid}?offset={off}", data[off:off + chunk])
        assert r.status_code == 200, r.get_json()
    return uid, api(client, token, "POST", f"{API}/{uid}/complete")


def test_full_chunked_upload(app, logged, home):
    client, token = logged
    data = bytes(range(256)) * 4000  # ~1 MB
    uid, resp = upload_all(client, token, data, chunk=100_000)
    assert resp.status_code == 200 and resp.get_json() == {"name": "grande.bin", "size": len(data)}
    assert (home / "grande.bin").read_bytes() == data
    assert [p.name for p in home.iterdir()] == ["grande.bin"]  # sin .part
    with app.app_context():
        assert repo.get(get_db(), uid) is None


def test_file_bigger_than_request_limit(app, logged, home):
    """max_request_mb=5 en los tests: un archivo de 7 MB entra porque va por partes."""
    client, token = logged
    data = b"\x01" * (7 * core.MB)
    chunk = init(client, token, size=len(data)).get_json()["chunk_size"]
    assert chunk < 5 * core.MB
    _, resp = upload_all(client, token, data, chunk=chunk, name="siete.bin")
    assert resp.status_code == 200
    assert (home / "siete.bin").stat().st_size == len(data)


def test_zero_byte_file(logged, home):
    client, token = logged
    uid = init(client, token, name="vacio.txt", size=0).get_json()["upload_id"]
    assert api(client, token, "POST", f"{API}/{uid}/complete").status_code == 200
    assert (home / "vacio.txt").read_bytes() == b""


def test_resume_status_and_wrong_offset(logged):
    client, token = logged
    uid = init(client, token, size=10).get_json()["upload_id"]
    api(client, token, "PUT", f"{API}/{uid}?offset=0", b"12345")
    st = api(client, token, "GET", f"{API}/{uid}").get_json()
    assert st["received"] == 5 and st["size"] == 10 and st["name"] == "grande.bin"
    # El cliente reintenta una parte ya enviada: 409 con el offset correcto
    r = api(client, token, "PUT", f"{API}/{uid}?offset=0", b"12345")
    assert r.status_code == 409 and r.get_json()["received"] == 5
    assert api(client, token, "PUT", f"{API}/{uid}?offset=5", b"67890").get_json()["received"] == 10


def test_more_data_than_declared(logged, home):
    client, token = logged
    uid = init(client, token, size=4).get_json()["upload_id"]
    r = api(client, token, "PUT", f"{API}/{uid}?offset=0", b"123456")
    assert r.status_code == 400
    assert api(client, token, "GET", f"{API}/{uid}").get_json()["received"] == 0


def test_complete_incomplete(logged):
    client, token = logged
    uid = init(client, token, size=10).get_json()["upload_id"]
    api(client, token, "PUT", f"{API}/{uid}?offset=0", b"123")
    r = api(client, token, "POST", f"{API}/{uid}/complete")
    assert r.status_code == 409 and r.get_json()["received"] == 3


def test_missing_offset(logged):
    client, token = logged
    uid = init(client, token, size=3).get_json()["upload_id"]
    assert api(client, token, "PUT", f"{API}/{uid}", b"123").status_code == 400


def test_duplicate_name_and_sanitized(logged, home):
    client, token = logged
    (home / "a.txt").write_text("viejo")
    _, resp = upload_all(client, token, b"nuevo", chunk=5, name="../../a.txt")
    assert resp.get_json()["name"] == "a (1).txt"
    assert (home / "a.txt").read_text() == "viejo"


def test_invalid_requests(logged):
    client, token = logged
    assert init(client, token, name="..").status_code == 400
    assert init(client, token, size=-1).status_code == 400
    assert init(client, token, size="mucho").status_code == 400
    assert init(client, token, root="no-existe").status_code == 404
    assert init(client, token, path="../..").status_code == 404
    assert init(client, token, path="no/existe").status_code == 404


def test_max_file_size(make_app):
    app = make_app({"uploads": {"max_file_size_mb": 1}})
    client, token = signed_in(app, "ana")
    assert init(client, token, size=core.MB).status_code == 201
    r = init(client, token, size=core.MB + 1)
    assert r.status_code == 413 and "máximo" in r.get_json()["error"]
    assert "máx. 1 MB por archivo" in client.get("/f/home/").get_data(as_text=True)


def test_unlimited_size_shown(logged):
    client, _ = logged
    assert "sin límite de tamaño" in client.get("/f/home/").get_data(as_text=True)


def test_not_enough_space(logged, monkeypatch):
    client, token = logged
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(local_backend.shutil, "disk_usage", lambda p: Usage(100, 90, 10 * core.MB))
    r = init(client, token, size=core.MB)
    assert r.status_code == 507


def test_requires_login_and_csrf(app, client, logged):
    c, token = logged
    uid = init(c, token, size=3).get_json()["upload_id"]
    anon = app.test_client()
    assert anon.post(API, json={"address": "home", "name": "x", "size": 1}).status_code in (400, 401)
    r = c.put(f"{API}/{uid}?offset=0", data=b"123", content_type="application/octet-stream")
    assert r.status_code == 400  # sin cabecera CSRF


def test_other_user_cannot_touch_upload(app, logged):
    client, token = logged
    uid = init(client, token, size=3).get_json()["upload_id"]
    other, tok = signed_in(app, "beto")
    assert api(other, tok, "GET", f"{API}/{uid}").status_code == 404
    assert api(other, tok, "PUT", f"{API}/{uid}?offset=0", b"123").status_code == 404
    assert api(other, tok, "POST", f"{API}/{uid}/complete").status_code == 404
    assert api(other, tok, "DELETE", f"{API}/{uid}").status_code == 404


def test_cancel(app, logged, home):
    client, token = logged
    uid = init(client, token, size=10).get_json()["upload_id"]
    api(client, token, "PUT", f"{API}/{uid}?offset=0", b"123")
    assert api(client, token, "DELETE", f"{API}/{uid}").status_code == 204
    assert list(home.iterdir()) == []
    assert api(client, token, "GET", f"{API}/{uid}").status_code == 404


def test_part_files_hidden_in_listing(logged):
    client, token = logged
    init(client, token, name="en-curso.bin", size=10)
    html = client.get("/f/home/").get_data(as_text=True)
    assert ".sw-upload" not in html and "Esta carpeta está vacía" in html


def test_stale_uploads_cleaned(app, logged, home):
    client, token = logged
    old = init(client, token, size=10).get_json()["upload_id"]
    with app.app_context():
        conn = get_db()
        conn.execute("UPDATE uploads SET updated_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (old,))
        conn.commit()
    init(client, token, size=10)  # dispara la limpieza
    with app.app_context():
        assert repo.get(get_db(), old) is None
    assert not core.part_path(home, old).exists()


def test_permission_revoked_mid_upload(make_app, tmp_path):
    (tmp_path / "comun").mkdir()
    share = {"uid": S("comun"), "address": "comun", "path": str(tmp_path / "comun"), "users": ["*"]}
    app = make_app({"storage": {"shares": [share]}})
    client, token = signed_in(app, "ana")
    uid = init(client, token, root="comun", size=6).get_json()["upload_id"]
    api(client, token, "PUT", f"{API}/{uid}?offset=0", b"123")

    # El admin convierte la carpeta en solo lectura a mitad de la subida
    from storageweb.settings import runtime_view
    from storageweb.web.context import runtime, settings
    with app.test_request_context():
        new = runtime_view(settings())
        new["storage"] = {**new["storage"], "shares": [{**share, "read_only": True}]}
        runtime().save(get_db(), new, "root")
    assert api(client, token, "PUT", f"{API}/{uid}?offset=3", b"456").status_code == 403


@pytest.mark.parametrize("perm_app", [{"permissions": {"user": {"upload": False}}}])
def test_upload_permission_required(make_app, perm_app):
    app = make_app(perm_app)
    client, token = signed_in(app, "ana")
    assert init(client, token).status_code == 403


def test_read_only_share(make_app, tmp_path):
    (tmp_path / "docs").mkdir()
    app = make_app({"storage": {"shares": [{"uid": S("docs"), "address": "docs", "path": str(tmp_path / "docs"),
                                            "read_only": True, "users": ["*"]}]}})
    client, token = signed_in(app, "root", role="admin")
    assert init(client, token, root="docs").status_code == 403


def test_upload_audited(app, logged):
    from storageweb.db.repositories import audit

    client, token = logged
    upload_all(client, token, b"hola", chunk=4, name="x.txt")
    with app.app_context():
        row = audit.recent(get_db(), 1, action="upload")[0]
    assert row["target"] == "home:/x.txt" and row["detail"] == "size=4"


# --------------------------------------------------------------------------- descargas

def test_download_supports_range(logged, home):
    client, _ = logged
    (home / "datos.bin").write_bytes(b"0123456789")
    resp = client.get("/download/home/datos.bin", headers={"Range": "bytes=4-7"})
    assert resp.status_code == 206
    assert resp.data == b"4567"
    assert resp.headers["Content-Range"] == "bytes 4-7/10"
    assert resp.headers["Accept-Ranges"] == "bytes"


def test_download_is_streamed(logged, home):
    client, _ = logged
    (home / "grande.bin").write_bytes(b"x" * (3 * core.MB))
    resp = client.get("/download/home/grande.bin", buffered=False)
    assert resp.status_code == 200 and resp.is_streamed
    assert int(resp.headers["Content-Length"]) == 3 * core.MB
    resp.close()


# --------------------------------------------------------------------------- subir una carpeta entera

def test_folder_upload_creates_the_subfolders(app, logged, home):
    """Cada archivo de una carpeta lleva sus subcarpetas (subpath): se crean si faltan, también en paralelo."""
    client, token = logged
    for name, folders in (("a.txt", "Viaje"), ("b.txt", "Viaje/Fotos/2026"), ("c.txt", "Viaje/Fotos/2026")):
        resp = api(client, token, "POST", API, {"address": "home", "path": "", "subpath": folders, "name": name, "size": 2})
        assert resp.status_code == 201, resp.get_json()
        uid = resp.get_json()["upload_id"]
        api(client, token, "PUT", f"{API}/{uid}?offset=0", b"ok")
        assert api(client, token, "POST", f"{API}/{uid}/complete").status_code == 200
    assert (home / "Viaje" / "a.txt").read_bytes() == b"ok"
    assert (home / "Viaje" / "Fotos" / "2026" / "b.txt").exists() and (home / "Viaje" / "Fotos" / "2026" / "c.txt").exists()
    with app.app_context():
        from storageweb.db.repositories import audit
        made = [r["target"] for r in audit.recent(get_db(), 50, action="mkdir")]
    assert {"home:/Viaje", "home:/Viaje/Fotos", "home:/Viaje/Fotos/2026"} <= set(made)


@pytest.mark.parametrize("folders", ["../fuera", "Viaje/../../fuera", "a/" * 40])
def test_folder_upload_rejects_bad_paths(logged, home, folders):
    client, token = logged
    resp = api(client, token, "POST", API, {"address": "home", "path": "", "subpath": folders, "name": "x.txt", "size": 1})
    assert resp.status_code == 400
    assert not (home.parent / "fuera").exists()


def test_folder_upload_needs_mkdir_and_respects_hidden(make_app, home):
    app = make_app({"permissions": {"user": {"mkdir": False}}, "storage": {"hidden_patterns": ["secreto"]}})
    client, token = signed_in(app, "ana")
    body = {"address": "home", "path": "", "name": "x.txt", "size": 1}
    assert api(client, token, "POST", API, {**body, "subpath": "Nueva"}).status_code == 403   # sin crear carpetas
    (home / "Existe").mkdir(parents=True, exist_ok=True)
    assert api(client, token, "POST", API, {**body, "subpath": "Existe"}).status_code == 201  # ya estaba: vale
    assert api(client, token, "POST", API, {**body, "subpath": "Existe/secreto"}).status_code == 400   # oculta
    (home / "Existe" / "archivo").write_bytes(b"x")
    assert api(client, token, "POST", API, {**body, "subpath": "Existe/archivo"}).status_code in (403, 409)


def test_parallel_uploads_respect_the_quota(make_app):
    """Varias subidas a la vez: lo que ya está a medias cuenta al empezar otra, y al acabar se vuelve a mirar la
    cuota (antes, cinco de 900 KB entraban en una carpeta de 1 MB)."""
    app = make_app({"quotas": {"home_quota_mb": 1, "enforce": True}})
    client, token = signed_in(app, "ana")
    first = init(client, token, name="a.bin", size=600_000)
    assert first.status_code == 201
    assert init(client, token, name="b.bin", size=600_000).status_code == 507     # 600 KB a medias + 600 KB
    a = first.get_json()["upload_id"]
    api(client, token, "PUT", f"{API}/{a}?offset=0", b"x" * 600_000)
    # Mientras tanto la carpeta se llena por otro lado (otra pestaña, la unidad de red…)
    client.post("/upload/home/", data={"files": [(io.BytesIO(b"y" * 600_000), "otro.bin")]},
                headers={"X-CSRF-Token": token, "Accept": "application/json"}, content_type="multipart/form-data")
    resp = api(client, token, "POST", f"{API}/{a}/complete")
    assert resp.status_code == 507
    assert api(client, token, "GET", f"{API}/{a}").status_code == 404              # la subida se descarta


def test_unfinished_uploads_are_limited(logged):
    client, token = logged
    for i in range(core.MAX_PENDING):
        assert init(client, token, name=f"p{i}.bin", size=10).status_code == 201
    resp = init(client, token, name="una-mas.bin", size=10)
    assert resp.status_code == 429 and "a medias" in resp.get_json()["error"]


def test_a_read_token_cannot_cancel_an_upload(app, logged):
    """Cancelar una subida a medias borra lo recibido: un token de solo lectura no puede (403 ``token_read_only``),
    ni por ``/api/uploads`` ni por ``/api/v1/uploads``; uno de escritura sí."""
    from tests.helpers import api_token
    client, token = logged
    uid = init(client, token).get_json()["upload_id"]
    reader = {"Authorization": f"Bearer {api_token(app, 'ana', scope='read', name='lectura')}"}
    other = app.test_client()
    for url in (f"{API}/{uid}", f"/api/v1/uploads/{uid}"):
        resp = other.delete(url, headers=reader)
        assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "token_read_only"
    with app.app_context():
        assert repo.get(get_db(), uid) is not None
    writer = {"Authorization": f"Bearer {api_token(app, 'ana', scope='write', name='escritura')}"}
    assert other.delete(f"/api/v1/uploads/{uid}", headers=writer).status_code == 204



def test_upload_cleanup_uses_the_setting(make_app, monkeypatch):
    """La tarea de cada hora (upload_cleanup) borra las subidas a medias con más horas sin partes que el ajuste."""
    from storageweb.core import maintenance
    from storageweb.core import uploads as core
    from storageweb.web.context import get_db, settings
    asked = []
    monkeypatch.setattr(core.repo, "stale", lambda conn, hours: asked.append(hours) or [])
    app = make_app({"uploads": {"keep_unused_hours": 72}})
    with app.test_request_context():
        assert "upload_cleanup" in maintenance.run_due(get_db(), settings())
    assert asked == [72]
