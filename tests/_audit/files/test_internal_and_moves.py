"""Subidas a medias (``.sw-upload-*.part``) y papelera de una compartida, vistas por otro miembro; y la papelera
cuando la carpeta compartida cambia de ruta."""
from __future__ import annotations

import pytest

from storageweb.web.context import get_db
from tests.helpers import PU, S, update_settings


def test_foreign_partial_upload_not_reachable(world):
    ana, atok = world.client("ana")
    r = ana.post("/api/uploads", json={"address": "equipo", "path": "", "name": "big.bin", "size": 8},
                 headers={"X-CSRF-Token": atok})
    upload_id = r.get_json()["upload_id"]
    assert ana.put(f"/api/uploads/{upload_id}?offset=0", data=b"ANA-PART", headers={"X-CSRF-Token": atok}
                   ).status_code == 200
    part = f".sw-upload-{upload_id}.part"
    assert (world.equipo / part).exists()
    luis, ltok = world.client("luis")
    c = world.app.test_client()
    dav = world.dav("luis")
    tok = world.token("luis")
    for variant in (part, part.upper()):
        for r in (luis.get(f"/download/equipo/{variant}"), luis.get(f"/view/equipo/{variant}"),
                  c.get(f"/api/v1/content/equipo/{variant}", headers=tok), c.get(f"/dav/equipo/{variant}", headers=dav)):
            assert r.status_code == 404 and b"ANA-PART" not in r.data, (variant, r.status_code)
        assert c.put(f"/dav/equipo/{variant}", data=b"PWN", headers=dav).status_code in (403, 404)
        assert c.delete(f"/dav/equipo/{variant}", headers=dav).status_code == 404
        assert luis.post(f"/delete/equipo/{variant}", data={"_csrf": ltok}).status_code == 404
        assert luis.post(f"/rename/equipo/{variant}", data={"_csrf": ltok, "name": "x"}).status_code == 404
    assert "sw-upload" not in luis.get("/f/equipo/").get_data(as_text=True)
    assert "sw-upload" not in c.open("/dav/equipo/", method="PROPFIND", headers={**dav, "Depth": "1"}
                                     ).get_data(as_text=True)
    z = luis.get("/zip/equipo/")
    assert b"ANA-PART" not in z.data
    assert (world.equipo / part).read_bytes() == b"ANA-PART"


def test_share_root_link_cannot_reach_trash(world):
    ana, tok = world.client("ana")
    (world.equipo / "borrar.txt").write_text("BORRADO-POR-ANA", encoding="utf-8")
    assert ana.post("/delete/equipo/borrar.txt", data={"_csrf": tok}).status_code == 302
    inner = next((world.equipo / ".sw-trash").rglob("borrar.txt")).relative_to(world.equipo).as_posix()
    luis, ltok = world.client("luis")
    r = luis.post("/links", data={"_csrf": ltok, "address": "equipo", "path": ""})
    token = r.get_json()["url"].rsplit("/s/", 1)[1]
    c = world.app.test_client()
    for p in (inner, inner.upper(), ".sw-trash"):
        for url in (f"/s/{token}/download", f"/s/{token}/zip", f"/s/{token}"):
            r = c.get(url, query_string={"path": p})
            assert r.status_code == 404 and b"BORRADO-POR-ANA" not in r.data, (url, p)
    z = c.get(f"/s/{token}/zip")
    assert b"BORRADO-POR-ANA" not in z.data
    # Y luis por la web, la API y WebDAV
    assert luis.get(f"/download/equipo/{inner}").status_code == 404
    assert luis.get(f"/zip/equipo/.sw-trash").status_code == 404


def test_restore_after_share_path_change_writes_into_foreign_folder(world, tmp_path):
    luis, tok = world.client("luis")
    (world.equipo / "mio.txt").write_text("DE-LUIS", encoding="utf-8")
    assert luis.post("/delete/equipo/mio.txt", data={"_csrf": tok}).status_code == 302
    with world.app.app_context():
        uid = get_db().execute("SELECT uid FROM trash_items WHERE rel='mio.txt'").fetchone()["uid"]
    # El administrador mueve «equipo» a otra carpeta y la antigua pasa a ser «archivo», solo de ana
    nueva = tmp_path / "equipo2"
    nueva.mkdir()
    update_settings(world.app, storage={"shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(nueva), "users": [PU("ana"), PU("luis")]},
        {"uid": S("archivo"), "address": "archivo", "label": "Archivo", "path": str(world.equipo), "users": [PU("ana")]},
        {"uid": S("privada"), "address": "privada", "label": "Privada", "path": str(world.privada), "users": [PU("ana")]},
    ]})
    assert luis.get("/f/archivo/").status_code == 404                 # luis no tiene acceso a «archivo»
    luis.post(f"/trash/{uid}/restore", data={"_csrf": tok})
    assert not (world.equipo / "mio.txt").exists(), "luis escribió en «archivo», donde no tiene acceso"


def test_copy_folder_does_not_leak_hidden_for_everyone(world):
    (world.equipo / "dir").mkdir()
    (world.equipo / "dir" / "clave.txt").write_text("CLAVE-OCULTA", encoding="utf-8")
    (world.equipo / "dir" / "normal.txt").write_text("normal", encoding="utf-8")
    update_settings(world.app, storage={"hidden_patterns": ["/dir/clave.txt"]})
    luis, tok = world.client("luis")
    assert luis.get("/download/equipo/dir/clave.txt").status_code == 404       # oculto: bien
    z = luis.get("/zip/equipo/dir")
    assert b"CLAVE-OCULTA" not in z.data                                         # el ZIP lo salta: bien
    (world.home("luis") / "sub").mkdir()
    r = luis.post("/transfer", data={"_csrf": tok, "action": "copy", "address": "equipo", "items": ["dir"],
                                     "dest_address": "home", "dest_path": "sub"})
    assert r.status_code == 302
    c = world.app.test_client()
    r2 = c.open("/dav/equipo/dir", method="COPY", headers={**world.dav("luis"), "Destination": "/dav/home/otro"})
    assert r2.status_code == 201
    web = luis.get("/download/home/sub/dir/clave.txt").get_data()
    dav = c.get("/dav/home/otro/clave.txt", headers=world.dav("luis")).get_data()
    assert b"CLAVE-OCULTA" not in web and b"CLAVE-OCULTA" not in dav, (web, dav)
