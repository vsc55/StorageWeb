"""Aislamiento por carpeta de StorageWeb: la home de cada uno, compartidas sin acceso y de solo lectura."""
from __future__ import annotations

import io
import json
import zipfile


# --------------------------------------------------------------------------- web

def test_home_is_per_user(world):
    luis, _ = world.client("luis")
    r = luis.get("/f/home/")
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and "luis.txt" in body and "secreto.txt" not in body
    # La misma ruta que en la home de ana: no existe en la de luis
    assert luis.get("/download/home/secreto.txt").status_code == 404
    assert luis.get("/view/home/docs/nota.md").status_code == 404
    assert luis.get("/zip/home/docs").status_code == 404


def test_positive_owner_reads_own(world):
    ana, _ = world.client("ana")
    r = ana.get("/download/home/secreto.txt")
    assert r.status_code == 200 and r.data == b"ANA-SECRETO"


def test_no_access_to_private_share(world):
    luis, tok = world.client("luis")
    for url in ("/f/privada/", "/download/privada/p.txt", "/view/privada/p.txt", "/inline/privada/p.txt",
                "/zip/privada/", "/thumb/privada/p.txt", "/search?q=p&address=privada"):
        assert luis.get(url).status_code == 404, url
    for url, data in (("/upload/privada/", {"files": (io.BytesIO(b"x"), "x.txt")}),
                      ("/mkdir/privada/", {"name": "nueva"}),
                      ("/rename/privada/p.txt", {"name": "q.txt"}),
                      ("/delete/privada/p.txt", {}),
                      ("/edit/privada/p.txt", {"text": "x", "version": "x"})):
        r = luis.post(url, data={"_csrf": tok, **data}, content_type="multipart/form-data")
        assert r.status_code == 404, (url, r.status_code)
    assert (world.privada / "p.txt").read_text() == "PRIVADA"
    assert sorted(p.name for p in world.privada.iterdir()) == ["p.txt"]


def test_eve_sees_only_home(world):
    eve, _ = world.client("eve")
    roots = eve.get("/roots").get_json()["roots"]
    assert [r["address"] for r in roots] == ["home"]
    assert eve.get("/f/equipo/").status_code == 404


def test_search_and_zip_do_not_cross(world):
    luis, tok = world.client("luis")
    r = luis.get("/search?q=secreto", headers={"Accept": "application/json"})
    assert r.status_code == 200 and r.get_json()["items"] == []
    r = luis.get("/search?q=p.txt", headers={"Accept": "application/json"})
    assert all(i["address"] != "privada" for i in r.get_json()["items"])
    # ZIP de selección con root ajeno
    r = luis.post("/zip", data={"_csrf": tok, "address": "privada", "items": ["p.txt"]})
    assert r.status_code == 404


def test_read_only_share_blocks_writes(world):
    luis, tok = world.client("luis")
    assert luis.get("/download/lectura/solo.txt").data == b"SOLO-LECTURA"
    for url, data in (("/upload/lectura/", {"files": (io.BytesIO(b"x"), "x.txt")}),
                      ("/mkdir/lectura/", {"name": "nueva"}),
                      ("/rename/lectura/solo.txt", {"name": "q.txt"}),
                      ("/delete/lectura/solo.txt", {}),
                      ("/edit/lectura/solo.txt", {"text": "x", "version": "x"})):
        r = luis.post(url, data={"_csrf": tok, **data}, content_type="multipart/form-data")
        assert r.status_code == 403, (url, r.status_code)
    assert sorted(p.name for p in world.lectura.iterdir()) == ["solo.txt"]
    assert (world.lectura / "solo.txt").read_text() == "SOLO-LECTURA"
    # ana sí escribe
    ana, atok = world.client("ana")
    assert ana.post("/mkdir/lectura/", data={"_csrf": atok, "name": "de-ana"}).status_code == 302
    assert (world.lectura / "de-ana").is_dir()


def test_transfer_into_foreign_or_read_only(world):
    luis, tok = world.client("luis")
    (world.home("luis") / "m.txt").write_text("m")
    # a una compartida sin acceso
    r = luis.post("/transfer", data={"_csrf": tok, "action": "copy", "address": "home", "items": ["m.txt"],
                                     "dest_address": "privada", "dest_path": ""})
    assert r.status_code == 404
    # a una de solo lectura
    r = luis.post("/transfer", data={"_csrf": tok, "action": "copy", "address": "home", "items": ["m.txt"],
                                     "dest_address": "lectura", "dest_path": ""})
    assert r.status_code == 403
    # sacar de solo lectura moviendo (borra el origen): no
    r = luis.post("/transfer", data={"_csrf": tok, "action": "move", "address": "lectura", "items": ["solo.txt"],
                                     "dest_address": "home", "dest_path": ""})
    assert r.status_code == 403
    assert (world.lectura / "solo.txt").exists()
    assert not (world.privada / "m.txt").exists() and not (world.lectura / "m.txt").exists()
    # copiar desde solo lectura a su home: sí (positivo)
    r = luis.post("/transfer", data={"_csrf": tok, "action": "copy", "address": "lectura", "items": ["solo.txt"],
                                     "dest_address": "home", "dest_path": ""})
    assert r.status_code == 302 and (world.home("luis") / "solo.txt").read_text() == "SOLO-LECTURA"


def test_transfer_items_cannot_escape_root(world):
    luis, tok = world.client("luis")
    for raw in ("../ana/secreto.txt", "..\\ana\\secreto.txt", "/../ana/secreto.txt", "C:/Windows/win.ini",
                ".sw-trash", "%2e%2e/ana/secreto.txt"):
        r = luis.post("/transfer", data={"_csrf": tok, "action": "copy", "address": "home", "items": [raw],
                                         "dest_address": "equipo", "dest_path": ""},
                      headers={"Accept": "application/json"})
        assert r.status_code == 400, (raw, r.status_code, r.data)
    assert sorted(p.name for p in world.equipo.iterdir()) == ["comun.txt"]


# --------------------------------------------------------------------------- jobs

def test_jobs_with_foreign_roots(world):
    luis, tok = world.client("luis")
    h = {"X-CSRF-Token": tok}
    r = luis.post("/jobs", json={"action": "delete", "address": "privada", "items": ["p.txt"]}, headers=h)
    assert r.status_code == 404
    r = luis.post("/jobs", json={"action": "delete", "address": "lectura", "items": ["solo.txt"]}, headers=h)
    assert r.status_code == 403
    r = luis.post("/jobs", json={"action": "copy", "address": "home", "items": ["luis.txt"], "dest_address": "privada",
                                 "dest_path": ""}, headers=h)
    assert r.status_code == 404
    # Items con escapes en un job de borrado propio: ninguno sale de su home
    r = luis.post("/jobs", json={"action": "delete", "address": "home",
                                 "items": ["../ana/secreto.txt", "..\\ana\\secreto.txt", ".sw-trash", "C:/x"]},
                  headers=h)
    assert r.status_code == 202
    body = r.get_json()
    assert body["done"] == 0 and body["failed"] == 4
    assert (world.home("ana") / "secreto.txt").exists()
    assert (world.privada / "p.txt").exists() and (world.lectura / "solo.txt").exists()


def test_job_ids_are_per_user(world):
    ana, atok = world.client("ana")
    luis, ltok = world.client("luis")
    r = ana.post("/jobs", json={"action": "copy", "address": "home", "items": ["secreto.txt"], "dest_address": "privada",
                                "dest_path": ""}, headers={"X-CSRF-Token": atok})
    assert r.status_code == 202
    job_id = r.get_json()["id"]
    assert luis.get(f"/jobs/{job_id}").status_code == 404
    assert luis.post(f"/jobs/{job_id}/cancel", headers={"X-CSRF-Token": ltok}).status_code == 404
    assert luis.post(f"/jobs/{job_id}/dismiss", headers={"X-CSRF-Token": ltok}).status_code == 404
    assert job_id not in json.dumps(luis.get("/jobs").get_json())
    # API v1
    h = world.token("luis")
    assert luis.get(f"/api/v1/jobs/{job_id}", headers=h).status_code == 404
    assert luis.post(f"/api/v1/jobs/{job_id}/cancel", headers=h).status_code == 404
    # positivo: ana la ve
    assert ana.get(f"/jobs/{job_id}").status_code == 200


# --------------------------------------------------------------------------- API v1

def test_api_v1_roots_isolation(world):
    c = world.app.test_client()
    h = world.token("luis")
    assert c.get("/api/v1/files/privada/", headers=h).status_code == 404
    assert c.get("/api/v1/content/privada/p.txt", headers=h).status_code == 404
    assert c.get("/api/v1/content/home/secreto.txt", headers=h).status_code == 404
    assert c.put("/api/v1/content/lectura/nuevo.txt", data=b"x", headers=h).status_code == 403
    assert c.put("/api/v1/content/lectura/solo.txt", data=b"x", headers=h).status_code == 403
    assert c.delete("/api/v1/files/lectura/solo.txt", headers=h).status_code == 403
    assert c.patch("/api/v1/files/lectura/solo.txt", json={"name": "x.txt"}, headers=h).status_code == 403
    r = c.post("/api/v1/transfers", json={"action": "move", "items": [{"address": "lectura", "path": "solo.txt"}],
                                          "destination": {"address": "home", "path": ""}}, headers=h)
    assert r.status_code == 403
    r = c.post("/api/v1/transfers", json={"action": "copy", "items": [{"address": "home", "path": "luis.txt"}],
                                          "destination": {"address": "privada", "path": ""}}, headers=h)
    assert r.status_code == 404
    r = c.post("/api/v1/zip", json={"items": [{"address": "privada", "path": "p.txt"}]}, headers=h)
    assert r.status_code == 404
    assert (world.lectura / "solo.txt").read_text() == "SOLO-LECTURA"
    assert sorted(p.name for p in world.privada.iterdir()) == ["p.txt"]
    # positivo
    assert c.get("/api/v1/content/home/luis.txt", headers=h).data == b"LUIS"


def test_api_v1_patch_destination_escape(world):
    c = world.app.test_client()
    h = world.token("luis")
    for dest in ({"address": "home", "path": "../ana"}, {"address": "home", "path": "..\\ana"},
                 {"address": "home", "path": ".sw-trash"}, {"address": "privada", "path": ""}):
        r = c.patch("/api/v1/files/home/luis.txt", json={"destination": dest}, headers=h)
        assert r.status_code == 404, (dest, r.status_code)
    assert (world.home("luis") / "luis.txt").exists()
    assert not (world.home("ana") / "luis.txt").exists()


# --------------------------------------------------------------------------- WebDAV

PROPFIND = b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:allprop/></d:propfind>'


def test_dav_roots(world):
    c = world.app.test_client()
    h = world.dav("luis")
    r = c.open("/dav/", method="PROPFIND", data=PROPFIND, headers={**h, "Depth": "1"})
    body = r.get_data(as_text=True)
    assert r.status_code == 207 and "/dav/privada/" not in body and "/dav/equipo/" in body
    assert c.get("/dav/privada/p.txt", headers=h).status_code == 404
    assert c.get("/dav/home/secreto.txt", headers=h).status_code == 404
    assert c.put("/dav/lectura/x.txt", data=b"x", headers=h).status_code == 403
    assert c.delete("/dav/lectura/solo.txt", headers=h).status_code == 403
    assert c.open("/dav/lectura/n", method="MKCOL", headers=h).status_code == 403
    # LOCK en algo que no existe lo crea: no en solo lectura
    assert c.open("/dav/lectura/lock.txt", method="LOCK", headers=h).status_code == 403
    assert c.open("/dav/lectura/solo.txt", method="PROPPATCH", headers=h).status_code == 403
    assert sorted(p.name for p in world.lectura.iterdir()) == ["solo.txt"]


def test_dav_destination_tricks(world):
    c = world.app.test_client()
    h = world.dav("luis")
    host = "localhost"
    cases = [
        ("http://localhost/dav/privada/x.txt", 404),        # sin acceso
        ("http://localhost/dav/lectura/x.txt", 403),        # solo lectura
        ("http://evil.example/dav/equipo/x.txt", 502),      # otro servidor
        ("http://localhost/dav/home/../privada/x.txt", 404),
        ("http://localhost/dav/home/%2e%2e/privada/x.txt", 404),
        ("http://localhost/dav/home/%2E%2E%2Fprivada%2Fx.txt", 404),
        ("http://localhost/dav/home/..%5c..%5cprivada%5cx.txt", 404),
        ("http://localhost/dav/home/.sw-trash/x.txt", 403),
        ("http://localhost/dav/home/.SW-TRASH/x.txt", 403),
        ("http://localhost/admin/x", 502),
        ("/dav/home/C:/x.txt", 404),
    ]
    for dest, status in cases:
        r = c.open("/dav/home/luis.txt", method="COPY", headers={**h, "Destination": dest, "Host": host})
        assert r.status_code == status, (dest, r.status_code)
    assert sorted(p.name for p in world.privada.iterdir()) == ["p.txt"]
    assert sorted(p.name for p in world.lectura.iterdir()) == ["solo.txt"]
    assert not (world.home("luis") / ".sw-trash").exists()
    # MOVE de solo lectura a su home: borra el origen, no
    r = c.open("/dav/lectura/solo.txt", method="MOVE",
               headers={**h, "Destination": "http://localhost/dav/home/solo.txt"})
    assert r.status_code == 403 and (world.lectura / "solo.txt").exists()
    # COPY sobrescribiendo algo de la compartida: positivo (luis puede borrar en equipo)
    r = c.open("/dav/home/luis.txt", method="COPY",
               headers={**h, "Destination": "http://localhost/dav/equipo/comun.txt", "Overwrite": "T"})
    assert r.status_code == 204


def test_dav_zipless_get_root(world):
    c = world.app.test_client()
    h = world.dav("eve")
    for root in ("equipo", "lectura", "privada"):
        assert c.open(f"/dav/{root}/", method="PROPFIND", data=PROPFIND,
                      headers={**h, "Depth": "1"}).status_code == 404
