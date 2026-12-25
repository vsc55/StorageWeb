"""Papelera: lo que borra uno no lo ve, descarga, restaura ni purga otro (home y compartida)."""
from __future__ import annotations

import pytest

from storageweb.web.context import get_db
from tests.helpers import S, update_settings


def _uid(world, rel, root=None):
    with world.app.app_context():
        q = "SELECT uid FROM trash_items WHERE rel = ?" + (" AND root_key = ?" if root else "") + " ORDER BY id DESC"   # «root»: su clave
        row = get_db().execute(q, (rel, root) if root else (rel,)).fetchone()
    return row["uid"]


def _state(world, uid):
    with world.app.app_context():
        row = get_db().execute("SELECT state FROM trash_items WHERE uid = ?", (uid,)).fetchone()
    return row["state"] if row else None


@pytest.fixture
def trashed(world):
    """ana borra un archivo de su home y otro de la compartida «equipo»."""
    ana, tok = world.client("ana")
    (world.equipo / "de-ana.txt").write_text("ANA-EN-EQUIPO", encoding="utf-8")
    assert ana.post("/delete/home/secreto.txt", data={"_csrf": tok}).status_code == 302
    assert ana.post("/delete/equipo/de-ana.txt", data={"_csrf": tok}).status_code == 302
    return {"home": _uid(world, "secreto.txt"), "share": _uid(world, "de-ana.txt")}


def test_other_user_cannot_touch_trash_web(world, trashed):
    luis, tok = world.client("luis")
    page = luis.get("/trash").get_data(as_text=True)
    assert "secreto.txt" not in page and "de-ana.txt" not in page
    for uid in trashed.values():
        assert luis.get(f"/trash/{uid}").status_code == 404
        assert luis.get(f"/trash/{uid}/rows").status_code == 404
        assert luis.get(f"/trash/{uid}/download").status_code == 404
        assert luis.get(f"/trash?view=explorer&uid={uid}").status_code == 200
        assert "secreto.txt" not in luis.get(f"/trash?view=explorer&uid={uid}").get_data(as_text=True)
        assert luis.post(f"/trash/{uid}/restore", data={"_csrf": tok}).status_code == 404
        assert luis.post(f"/trash/{uid}/restore-to", data={"_csrf": tok, "dest_address": "home",
                                                           "dest_path": ""}).status_code == 404
        assert luis.post(f"/trash/{uid}/purge", data={"_csrf": tok}).status_code == 404
        assert _state(world, uid) == "trash"
    # Filtro por carpeta de otro: home:<id de ana>
    with world.app.app_context():
        ana_id = get_db().execute("SELECT id FROM users WHERE username='ana'").fetchone()["id"]
    r = luis.get(f"/trash?root_key=home:{ana_id}")
    assert "secreto.txt" not in r.get_data(as_text=True)
    # Jobs de la papelera con uids ajenos
    r = luis.post("/jobs", json={"action": "purge", "items": list(trashed.values())},
                  headers={"X-CSRF-Token": tok})
    assert r.status_code == 202 and r.get_json()["done"] == 0
    r = luis.post("/jobs", json={"action": "restore", "items": list(trashed.values())},
                  headers={"X-CSRF-Token": tok})
    assert r.status_code == 202 and r.get_json()["done"] == 0
    # Vaciar «la de ana»
    r = luis.post("/jobs", json={"action": "empty", "root_key": f"home:{ana_id}"}, headers={"X-CSRF-Token": tok})
    r = luis.post("/jobs", json={"action": "empty", "root_key": "equipo"}, headers={"X-CSRF-Token": tok})
    r = luis.post("/jobs", json={"action": "empty"}, headers={"X-CSRF-Token": tok})
    for uid in trashed.values():
        assert _state(world, uid) == "trash"
    assert not (world.home("luis") / "secreto.txt").exists()


def test_other_user_cannot_touch_trash_api(world, trashed):
    c = world.app.test_client()
    h = world.token("luis")
    items = c.get("/api/v1/trash", headers=h).get_json()["items"]
    assert items == []
    for uid in trashed.values():
        assert c.get(f"/api/v1/trash/{uid}", headers=h).status_code == 404
        assert c.get(f"/api/v1/trash/{uid}/content", headers=h).status_code == 404
        assert c.post(f"/api/v1/trash/{uid}/restore", json={}, headers=h).status_code == 404
        assert c.post(f"/api/v1/trash/{uid}/restore", json={"destination": {"address": "home", "path": ""}},
                      headers=h).status_code == 404
        assert c.delete(f"/api/v1/trash/{uid}", headers=h).status_code == 404
        assert _state(world, uid) == "trash"
    assert c.post("/api/v1/trash/empty", json={"root_key": "equipo"}, headers=h).status_code in (202, 400)
    for uid in trashed.values():
        assert _state(world, uid) == "trash"


def test_positive_owner_restores(world, trashed):
    ana, tok = world.client("ana")
    assert ana.post(f"/trash/{trashed['home']}/restore", data={"_csrf": tok}).status_code == 302
    assert (world.home("ana") / "secreto.txt").read_text() == "ANA-SECRETO"


def test_restore_to_cannot_target_foreign_or_read_only(world):
    luis, tok = world.client("luis")
    assert luis.post("/delete/home/luis.txt", data={"_csrf": tok}).status_code == 302
    uid = _uid(world, "luis.txt")
    for root, path, status in (("privada", "", 404), ("lectura", "", 403), ("home", "../ana", 302),
                               ("home", ".sw-trash", 302)):
        r = luis.post(f"/trash/{uid}/restore-to", data={"_csrf": tok, "dest_address": root, "dest_path": path})
        assert r.status_code == status, (root, path, r.status_code)
    assert _state(world, uid) == "trash"
    assert not (world.home("ana") / "luis.txt").exists()
    assert sorted(p.name for p in world.privada.iterdir()) == ["p.txt"]


def test_trash_sub_path_escape(world):
    """``p``/``sub``/``path`` dentro de una carpeta borrada no sale de ella."""
    luis, tok = world.client("luis")
    (world.home("luis") / "carpeta").mkdir()
    (world.home("luis") / "carpeta" / "a.txt").write_text("a")
    assert luis.post("/delete/home/carpeta", data={"_csrf": tok}).status_code == 302
    uid = _uid(world, "carpeta")
    for sub in ("../../ana/secreto.txt", "..\\..\\..\\ana\\secreto.txt", "../../../../ana/secreto.txt",
                "/../ana", ".sw-trash", "C:/Windows/win.ini"):
        r = luis.get(f"/trash/{uid}/download", query_string={"path": sub})
        assert r.status_code == 404 and b"ANA-SECRETO" not in r.data, sub
        r = luis.post(f"/trash/{uid}/purge", data={"_csrf": tok, "path": sub})
        r = luis.post(f"/trash/{uid}/restore", data={"_csrf": tok, "path": sub})
    assert (world.home("ana") / "secreto.txt").read_text() == "ANA-SECRETO"
    assert _state(world, uid) == "trash"


def test_shared_trash_not_visible_to_co_member(world, trashed):
    """luis entra en «equipo» con permiso de papelera, pero no ve lo que borró ana allí."""
    luis, _ = world.client("luis")
    r = luis.get("/trash?root_key=equipo")
    assert "de-ana.txt" not in r.get_data(as_text=True)
    # Y por el disco: .sw-trash de la compartida no se lista ni se abre
    assert ".sw-trash" not in luis.get("/f/equipo/").get_data(as_text=True)
    c = world.app.test_client()
    r = c.open("/dav/equipo/", method="PROPFIND", headers={**world.dav("luis"), "Depth": "1"})
    assert ".sw-trash" not in r.get_data(as_text=True)
    assert c.get("/api/v1/files/equipo/.sw-trash", headers=world.token("luis")).status_code == 404


def test_restore_replace_bypasses_missing_delete_permission(world):
    """Quien tiene «Ver la papelera» pero NO «Eliminar» en una compartida: restaurar con «reemplazar» manda a la
    papelera el archivo de OTRA persona (a su nombre) y luego lo puede purgar. Es borrar sin el permiso."""
    luis, tok = world.client("luis")
    (world.equipo / "informe.txt").write_text("VERSION-LUIS", encoding="utf-8")
    assert luis.post("/delete/equipo/informe.txt", data={"_csrf": tok}).status_code == 302
    uid = _uid(world, "informe.txt", S("equipo"))
    # ana deja ahí su versión
    (world.equipo / "informe.txt").write_text("VERSION-ANA", encoding="utf-8")
    # Se le quita a luis el permiso de eliminar (conserva papelera y subir)
    perms = {p: True for p in ("upload", "download", "mkdir", "rename", "edit", "share_links", "view_trash")}
    perms["delete"] = False
    update_settings(world.app, permissions={"user": perms})
    assert luis.post("/delete/equipo/comun.txt", data={"_csrf": tok}).status_code == 403   # sin permiso: bien
    luis.post(f"/trash/{uid}/restore", data={"_csrf": tok, "mode": "replace"})
    # El archivo de ana tiene que seguir en su sitio (sin permiso de eliminar no se puede sustituir)
    assert (world.equipo / "informe.txt").read_text() == "VERSION-ANA"


def test_restore_replace_then_purge_destroys_foreign_file(world):
    """Continuación del anterior: lo de ana, ya en la papelera a nombre de luis, lo purga luis para siempre."""
    luis, tok = world.client("luis")
    (world.equipo / "informe.txt").write_text("VERSION-LUIS", encoding="utf-8")
    luis.post("/delete/equipo/informe.txt", data={"_csrf": tok})
    uid = _uid(world, "informe.txt", S("equipo"))
    (world.equipo / "informe.txt").write_text("VERSION-ANA", encoding="utf-8")
    perms = {p: True for p in ("upload", "download", "mkdir", "rename", "edit", "share_links", "view_trash")}
    perms["delete"] = False
    update_settings(world.app, permissions={"user": perms})
    luis.post(f"/trash/{uid}/restore", data={"_csrf": tok, "mode": "replace"})
    with world.app.app_context():
        rows = get_db().execute("SELECT uid, deleted_by, state FROM trash_items WHERE rel='informe.txt' AND "
                                "state='trash'").fetchall()
    for row in rows:
        luis.post(f"/trash/{row['uid']}/purge", data={"_csrf": tok})
    found = list(world.equipo.rglob("informe.txt"))
    contents = {p.read_text(encoding="utf-8") for p in found}
    assert "VERSION-ANA" in contents, contents


def test_restore_requires_upload_permission(world):
    luis, tok = world.client("luis")
    assert luis.post("/delete/equipo/comun.txt", data={"_csrf": tok}).status_code == 302
    uid = _uid(world, "comun.txt", S("equipo"))
    perms = {p: True for p in ("download", "mkdir", "rename", "delete", "edit", "share_links", "view_trash")}
    perms["upload"] = False
    update_settings(world.app, permissions={"user": perms})
    assert luis.post("/upload/equipo/", data={"_csrf": tok}).status_code == 403     # sin permiso de subir
    luis.post(f"/trash/{uid}/restore", data={"_csrf": tok})
    assert not (world.equipo / "comun.txt").exists()
