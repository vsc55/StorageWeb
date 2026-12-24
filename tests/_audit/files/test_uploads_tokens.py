"""Subidas por partes de otro (por su id) y el alcance de los tokens de solo lectura."""
from __future__ import annotations

import io

import pytest

from storageweb.web.context import get_db
from tests.helpers import PU, S


def _start(world, user="ana", root="home", path="", name="grande.bin", size=10):
    c, tok = world.client(user)
    r = c.post("/api/uploads", json={"address": root, "path": path, "name": name, "size": size},
               headers={"X-CSRF-Token": tok})
    assert r.status_code == 201, r.data
    return r.get_json()["upload_id"]


def test_upload_ids_are_per_user(world):
    upload_id = _start(world)
    luis, tok = world.client("luis")
    h = {"X-CSRF-Token": tok}
    assert luis.get(f"/api/uploads/{upload_id}").status_code == 404
    assert luis.put(f"/api/uploads/{upload_id}?offset=0", data=b"0123456789", headers=h).status_code == 404
    assert luis.post(f"/api/uploads/{upload_id}/complete", headers=h).status_code == 404
    assert luis.delete(f"/api/uploads/{upload_id}", headers=h).status_code == 404
    c = world.app.test_client()
    t = world.token("luis")
    assert c.get(f"/api/v1/uploads/{upload_id}", headers=t).status_code == 404
    assert c.put(f"/api/v1/uploads/{upload_id}?offset=0", data=b"0123456789", headers=t).status_code == 404
    assert c.post(f"/api/v1/uploads/{upload_id}/complete", headers=t).status_code == 404
    assert c.delete(f"/api/v1/uploads/{upload_id}", headers=t).status_code == 404
    # La subida de ana sigue y la termina ella
    ana, atok = world.client("ana")
    assert ana.put(f"/api/uploads/{upload_id}?offset=0", data=b"0123456789",
                   headers={"X-CSRF-Token": atok}).status_code == 200
    assert ana.post(f"/api/uploads/{upload_id}/complete", headers={"X-CSRF-Token": atok}).status_code == 200
    assert (world.home("ana") / "grande.bin").read_bytes() == b"0123456789"


def test_upload_rechecks_access_on_each_chunk(world):
    """Si a luis le quitan la compartida a mitad, no puede seguir ni terminar."""
    upload_id = _start(world, "luis", root="equipo", name="mitad.bin", size=4)
    from tests.helpers import update_settings
    update_settings(world.app, storage={"shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(world.equipo), "users": [PU("ana")]}]})
    luis, tok = world.client("luis")
    assert luis.put(f"/api/uploads/{upload_id}?offset=0", data=b"abcd",
                    headers={"X-CSRF-Token": tok}).status_code == 404
    assert luis.post(f"/api/uploads/{upload_id}/complete", headers={"X-CSRF-Token": tok}).status_code == 404
    assert not (world.equipo / "mitad.bin").exists()


# --------------------------------------------------------------------------- token de lectura

def test_read_token_cannot_write_v1(world):
    c = world.app.test_client()
    h = world.token("luis", "read")
    (world.home("luis") / "carpeta").mkdir()
    checks = [
        c.post("/api/v1/files/home/", json={"folder": "x"}, headers=h),
        c.post("/api/v1/files/home/", data={"files": (io.BytesIO(b"x"), "x.txt")}, headers=h,
               content_type="multipart/form-data"),
        c.patch("/api/v1/files/home/luis.txt", json={"name": "y.txt"}, headers=h),
        c.patch("/api/v1/files/home/luis.txt", json={"destination": {"address": "home", "path": "carpeta"}}, headers=h),
        c.delete("/api/v1/files/home/luis.txt", headers=h),
        c.delete("/api/v1/files/home/luis.txt?forever=true", headers=h),
        c.put("/api/v1/content/home/luis.txt", data=b"x", headers=h),
        c.put("/api/v1/content/home/nuevo.txt", data=b"x", headers=h),
        c.post("/api/v1/transfers", json={"action": "copy", "items": [{"address": "home", "path": "luis.txt"}],
                                          "destination": {"address": "equipo", "path": ""}}, headers=h),
        c.post("/api/v1/uploads", json={"address": "home", "path": "", "name": "u.bin", "size": 1}, headers=h),
        c.post("/api/v1/links", json={"address": "home", "path": "luis.txt"}, headers=h),
        c.post("/api/v1/trash/empty", json={}, headers=h),
    ]
    for r in checks:
        assert r.status_code == 403, (r.request.method, r.request.path, r.status_code)
    assert sorted(p.name for p in world.home("luis").iterdir()) == ["carpeta", "luis.txt"]
    assert (world.home("luis") / "luis.txt").read_text() == "LUIS"
    assert sorted(p.name for p in world.equipo.iterdir()) == ["comun.txt"]
    # positivo: lee
    assert c.get("/api/v1/content/home/luis.txt", headers=h).data == b"LUIS"


def test_read_token_cannot_write_web_and_dav(world):
    c = world.app.test_client()
    h = world.token("luis", "read")
    checks = [
        c.post("/upload/home/", data={"files": (io.BytesIO(b"x"), "x.txt")}, headers=h,
               content_type="multipart/form-data"),
        c.post("/mkdir/home/", data={"name": "x"}, headers=h),
        c.post("/rename/home/luis.txt", data={"name": "y.txt"}, headers=h),
        c.post("/delete/home/luis.txt", data={}, headers=h),
        c.post("/delete/home/luis.txt", data={"forever": "1"}, headers=h),
        c.post("/edit/home/luis.txt", data={"text": "x", "version": "x"}, headers=h),
        c.post("/transfer", data={"action": "copy", "address": "home", "items": ["luis.txt"], "dest_address": "equipo",
                                  "dest_path": ""}, headers=h),
        c.post("/jobs", json={"action": "delete", "address": "home", "items": ["luis.txt"]}, headers=h),
        c.post("/links", data={"address": "home", "path": "luis.txt"}, headers=h),
    ]
    for r in checks:
        assert r.status_code == 403, (r.request.method, r.request.path, r.status_code)
    d = world.dav("luis", "read")
    for r in (c.put("/dav/home/x.txt", data=b"x", headers=d), c.delete("/dav/home/luis.txt", headers=d),
              c.open("/dav/home/n", method="MKCOL", headers=d),
              c.open("/dav/home/luis.txt", method="MOVE", headers={**d, "Destination": "/dav/home/z.txt"}),
              c.open("/dav/home/luis.txt", method="COPY", headers={**d, "Destination": "/dav/home/z.txt"}),
              c.open("/dav/home/lock.txt", method="LOCK", headers=d)):
        assert r.status_code == 403, (r.request.method, r.request.path, r.status_code)
    assert sorted(p.name for p in world.home("luis").iterdir()) == ["luis.txt"]
    assert (world.home("luis") / "luis.txt").read_text() == "LUIS"


def test_read_token_cannot_cancel_upload(world):
    upload_id = _start(world, "luis", name="medio.bin", size=10)
    c = world.app.test_client()
    r = c.delete(f"/api/v1/uploads/{upload_id}", headers=world.token("luis", "read"))
    assert r.status_code == 403
    with world.app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM uploads WHERE id = ?", (upload_id,)).fetchone()[0] == 1


def test_read_token_cannot_change_favorites_or_recent(world):
    c = world.app.test_client()
    h = world.token("luis", "read")
    r1 = c.post("/favorites", data={"address": "home", "path": "luis.txt"}, headers=h)
    r2 = c.post("/recent/clear", headers=h)
    r3 = c.post("/recent/remove", data={"root_key": "home", "path": "luis.txt"}, headers=h)
    with world.app.app_context():
        favs = get_db().execute("SELECT COUNT(*) FROM favorites").fetchone()[0]
    assert (r1.status_code, r2.status_code, r3.status_code) == (403, 403, 403) and favs == 0
