"""Papelera (core/trash.py, web/views/trash.py): borrar se puede deshacer."""
from __future__ import annotations

import io
import re
import zipfile

import pytest

from storageweb.core import quota, trash
from storageweb.core.backends import TooSlowError, UnreachableError
from storageweb.core.safe_paths import TRASH_DIR
from storageweb.core.trash import checking
from storageweb.web.context import get_db, settings
from tests.helpers import PU, S, L, add_user, basic_auth, api_token, last_audit, login, get_csrf, signed_in, update_settings, visible

SHARE = "equipo"


@pytest.fixture
def app(make_app, tmp_path):
    (tmp_path / "compartida").mkdir()
    return make_app({"permissions": {"user": {"view_trash": True}},
                     "storage": {"shares": [{"uid": S(SHARE), "address": SHARE, "label": "Equipo", "path": str(tmp_path / "compartida"),
                                             "users": ["*"]}]}})


@pytest.fixture
def shared(tmp_path):
    return tmp_path / "compartida"


def _items(app, **filters):
    with app.app_context():
        rows = get_db().execute("SELECT * FROM trash_items ORDER BY id").fetchall()
    return [r for r in rows if all(r[k] == v for k, v in filters.items())]


def _delete(client, token, root, rel):
    return client.post(f"/delete/{root}/{rel}", data={"_csrf": token})


def _visible(home):
    return sorted(p.name for p in home.iterdir() if p.name != TRASH_DIR)


# --------------------------------------------------------------------------- borrar y restaurar

def test_delete_moves_to_the_trash_and_restore_brings_it_back(app, logged, home):
    client, token = logged
    (home / "docs" / "sub").mkdir(parents=True)
    (home / "docs" / "sub" / "a.txt").write_text("hola")
    (home / "b.txt").write_text("b")
    resp = _delete(client, token, "home", "docs")
    assert resp.status_code == 302
    assert _visible(home) == ["b.txt"]
    [item] = _items(app, state="trash")
    assert item["rel"] == "docs" and item["is_dir"] == 1 and item["size"] == 4 and item["deleted_by"] == "ana"
    assert (home / TRASH_DIR / item["stored_rel"] / "docs" / "sub" / "a.txt").read_text() == "hola"   # con su estructura
    assert last_audit(app, "delete")["detail"] == "mode=trash"
    # El explorador no la enseña y la papelera sí
    assert TRASH_DIR not in client.get("/f/home/").get_data(as_text=True)
    page = client.get("/trash").get_data(as_text=True)
    assert "docs" in page and "Mi carpeta" in page
    resp = client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token})
    assert resp.status_code == 302
    assert (home / "docs" / "sub" / "a.txt").read_text() == "hola"
    assert not (home / TRASH_DIR / item["stored_rel"]).exists()
    assert _items(app) == []
    assert last_audit(app, "trash_restored")["target"] == "home:/docs"


def test_two_files_with_the_same_name_are_two_items(app, logged, home):
    client, token = logged
    for text in ("primero", "segundo"):
        (home / "file1.txt").write_text(text)
        _delete(client, token, "home", "file1.txt")
    first, second = _items(app, state="trash")
    assert first["uid"] != second["uid"]
    assert (home / TRASH_DIR / first["stored_rel"] / "file1.txt").read_text() == "primero"
    assert client.get("/trash").get_data(as_text=True).count("file1.txt") >= 2


def test_restore_over_an_existing_one_asks_keep_or_replace(app, logged, home):
    client, token = logged
    (home / "a.txt").write_text("viejo")
    _delete(client, token, "home", "a.txt")
    (home / "a.txt").write_text("nuevo")
    [old] = _items(app, state="trash")
    asked = client.post(f"/trash/{old['uid']}/restore", data={"_csrf": token})
    assert asked.status_code == 409 and "Conservar los dos" in asked.get_data(as_text=True)
    assert "a (restaurado).txt" in asked.get_data(as_text=True)
    client.post(f"/trash/{old['uid']}/restore", data={"_csrf": token, "on_conflict": "keep"})
    assert (home / "a (restaurado).txt").read_text() == "viejo" and (home / "a.txt").read_text() == "nuevo"
    # Reemplazar: lo que hay va a la papelera (tampoco se pierde)
    _delete(client, token, "home", "a (restaurado).txt")
    [again] = _items(app, state="trash")
    client.post(f"/trash/{again['uid']}/restore", data={"_csrf": token, "on_conflict": "replace"})
    assert (home / "a (restaurado).txt").read_text() == "viejo"
    _delete(client, token, "home", "a.txt")
    [current] = [i for i in _items(app, state="trash") if i["name"] == "a.txt"]
    (home / "a.txt").write_text("otro")
    client.post(f"/trash/{current['uid']}/restore", data={"_csrf": token, "on_conflict": "replace"})
    assert (home / "a.txt").read_text() == "nuevo"
    [replaced] = [i for i in _items(app, state="trash") if i["name"] == "a.txt"]
    assert (home / TRASH_DIR / replaced["stored_rel"] / "a.txt").read_text() == "otro"


def test_restore_makes_the_missing_folders_again(app, logged, home):
    client, token = logged
    (home / "x" / "y").mkdir(parents=True)
    (home / "x" / "y" / "f.txt").write_text("f")
    _delete(client, token, "home", "x/y/f.txt")
    _delete(client, token, "home", "x")
    f = next(i for i in _items(app, state="trash") if i["name"] == "f.txt")
    client.post(f"/trash/{f['uid']}/restore", data={"_csrf": token})
    assert (home / "x" / "y" / "f.txt").read_text() == "f"
    # Donde iba su carpeta hay ahora un archivo: no se puede
    _delete(client, token, "home", "x/y/f.txt")
    import shutil
    shutil.rmtree(home / "x")
    (home / "x").write_text("soy un archivo")
    f = next(i for i in _items(app, state="trash") if i["name"] == "f.txt")
    resp = client.post(f"/trash/{f['uid']}/restore", data={"_csrf": token}, follow_redirects=True)
    assert "ahora es un archivo" in resp.get_data(as_text=True)
    assert _items(app, uid=f["uid"])[0]["state"] == "trash"


def test_an_empty_folder_also_goes_to_the_trash(app, logged, home):
    client, token = logged
    (home / "vacia").mkdir()
    _delete(client, token, "home", "vacia")
    [item] = _items(app, state="trash")
    assert item["is_dir"] == 1 and item["size"] == 0 and (home / TRASH_DIR / item["stored_rel"] / "vacia").is_dir()


def test_purge_and_empty(app, logged, home):
    client, token = logged
    for name in ("a.txt", "b.txt", "c.txt"):
        (home / name).write_text(name)
        _delete(client, token, "home", name)
    a = _items(app, name="a.txt")[0]
    client.post(f"/trash/{a['uid']}/purge", data={"_csrf": token})
    assert not (home / TRASH_DIR / a["stored_rel"]).exists()
    assert _items(app, uid=a["uid"])[0]["state"] == "purged" and _items(app, uid=a["uid"])[0]["purge_reason"] == "user"
    resp = client.post("/trash/empty", data={"_csrf": token}, follow_redirects=True)
    assert "2 elementos eliminados para siempre" in resp.get_data(as_text=True)
    assert _items(app, state="trash") == [] and not [p for p in (home / TRASH_DIR).rglob("*") if p.is_file()]
    assert last_audit(app, "trash_emptied")["detail"] == "count=2"


# --------------------------------------------------------------------------- quién ve qué

def test_without_the_permission_only_administrators_see_it(make_app, tmp_path):
    app = make_app()                        # el rol user sin «Ver la papelera» (de serie)
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    (home / "a.txt").write_text("a")
    _delete(client, token, "home", "a.txt")
    assert _items(app, state="trash")       # la papelera funciona igual
    assert client.get("/trash").status_code == 403
    assert 'href="/trash"' not in client.get("/f/home/").get_data(as_text=True)
    item = _items(app, state="trash")[0]
    assert client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token}).status_code == 403
    admin = app.test_client()
    add_user(app, "root", role="admin")
    login(admin, "root")
    page = admin.get("/trash").get_data(as_text=True)
    assert "a.txt" in page and "Carpeta personal de ana" in page
    admin.post(f"/trash/{item['uid']}/restore", data={"_csrf": get_csrf(admin, "/trash")})
    assert (home / "a.txt").read_text() == "a"


def test_in_a_shared_folder_each_one_sees_what_they_deleted(app, shared):
    ana, ana_token = signed_in(app, "ana")
    luis, luis_token = signed_in(app, "luis")
    (shared / "de-ana.txt").write_text("a")
    (shared / "de-luis.txt").write_text("l")
    _delete(ana, ana_token, SHARE, "de-ana.txt")
    _delete(luis, luis_token, SHARE, "de-luis.txt")
    page = ana.get("/trash").get_data(as_text=True)
    assert "de-ana.txt" in page and "de-luis.txt" not in page
    theirs = _items(app, name="de-luis.txt")[0]
    assert ana.post(f"/trash/{theirs['uid']}/restore", data={"_csrf": ana_token}).status_code == 404
    assert ana.post(f"/trash/{theirs['uid']}/purge", data={"_csrf": ana_token}).status_code == 404
    # Vaciar solo vacía lo suyo
    ana.post("/trash/empty", data={"_csrf": ana_token})
    assert _items(app, name="de-luis.txt")[0]["state"] == "trash"


def test_another_ones_home_trash_is_not_visible(app, tmp_path):
    ana, ana_token = signed_in(app, "ana")
    luis, _luis_token = signed_in(app, "luis")
    (tmp_path / "data" / "homes" / "ana" / "privado.txt").write_text("p")
    _delete(ana, ana_token, "home", "privado.txt")
    assert "privado.txt" not in luis.get("/trash").get_data(as_text=True)


def test_read_only_folder_trash_cannot_be_restored(app, shared):
    client, token = signed_in(app, "ana")
    (shared / "a.txt").write_text("a")
    _delete(client, token, SHARE, "a.txt")
    update_settings(app, storage={"shares": [{"uid": S(SHARE), "address": SHARE, "label": "Equipo", "path": str(shared), "users": ["*"],
                                              "read_only": True}]})
    client.get("/f/home/")                                                  # el aviso del borrado
    assert "a.txt" not in client.get("/trash").get_data(as_text=True)       # solo lectura: sin papelera que ver


# --------------------------------------------------------------------------- sin papelera

@pytest.mark.parametrize("change", [
    {"trash": {"enabled": False}},
    {"trash": {"home_enabled": False}},
])
def test_without_trash_deleting_is_for_good(app, logged, home, change):
    update_settings(app, **change)
    client, token = logged
    (home / "a.txt").write_text("a")
    resp = _delete(client, token, "home", "a.txt")
    assert not (home / "a.txt").exists() and not (home / TRASH_DIR).exists()
    [row] = _items(app)
    assert row["state"] == "purged" and row["purge_reason"] == "direct"
    assert "eliminado" in client.get(resp.headers["Location"]).get_data(as_text=True)


def test_a_shared_folder_without_trash(app, shared, logged):
    update_settings(app, storage={"shares": [{"uid": S(SHARE), "address": SHARE, "label": "Equipo", "path": str(shared), "users": ["*"],
                                              "trash_enabled": False}]})
    client, token = logged
    (shared / "a.txt").write_text("a")
    _delete(client, token, SHARE, "a.txt")
    assert list(shared.iterdir()) == []
    (tmp_home := shared.parent / "data" / "homes" / "ana").mkdir(parents=True, exist_ok=True)
    (tmp_home / "b.txt").write_text("b")
    _delete(client, token, "home", "b.txt")
    assert _items(app, name="b.txt")[0]["state"] == "trash"              # la personal sí tiene


# --------------------------------------------------------------------------- .sw-trash no existe para nadie

def test_the_trash_folder_cannot_be_reached(app, logged, home):
    client, token = logged
    (home / "a.txt").write_text("secreto")
    _delete(client, token, "home", "a.txt")
    [item] = _items(app)
    inside = f"{TRASH_DIR}/{item['stored_rel']}/a.txt"
    for url in (f"/f/home/{TRASH_DIR}", f"/download/home/{inside}", f"/view/home/{inside}", f"/f/home/{TRASH_DIR.upper()}"):
        assert client.get(url).status_code == 404, url
    assert client.post("/mkdir/home/", data={"_csrf": token, "name": TRASH_DIR}).status_code == 302
    assert not (home / TRASH_DIR / "x").exists() and len(list((home / TRASH_DIR).iterdir())) == 1
    up = client.post("/upload/home/", data={"_csrf": token, "files": (io.BytesIO(b"x"), TRASH_DIR)},
                     content_type="multipart/form-data")
    assert up.status_code in (302, 400)
    assert client.post(f"/delete/home/{TRASH_DIR}", data={"_csrf": token}).status_code == 404
    assert client.post(f"/rename/home/{TRASH_DIR}", data={"_csrf": token, "name": "x"}).status_code == 404
    found = client.get("/search?q=a.txt&wait=1").get_data(as_text=True)
    assert TRASH_DIR not in found and "/download/home/" not in found
    # El ZIP de toda la carpeta no la lleva
    (home / "b.txt").write_text("b")
    resp = client.post("/zip", data={"_csrf": token, "address": "home", "items": ["b.txt"]})
    if resp.status_code == 200:
        assert all(TRASH_DIR not in n for n in zipfile.ZipFile(io.BytesIO(resp.data)).namelist())
    # Por la unidad de red tampoco
    tok = api_token(app, "ana")
    listing = client.open("/dav/home/", method="PROPFIND", headers={**basic_auth("ana", tok), "Depth": "1"})
    assert listing.status_code == 207 and TRASH_DIR not in listing.get_data(as_text=True)
    assert client.get(f"/dav/home/{inside}", headers=basic_auth("ana", tok)).status_code in (403, 404)
    assert client.open(f"/dav/home/{TRASH_DIR}", method="DELETE", headers=basic_auth("ana", tok)).status_code in (403, 404)


@pytest.mark.parametrize("name", [TRASH_DIR, TRASH_DIR.upper(), ".Sw-Trash"])
def test_nobody_can_make_something_called_like_the_trash(app, logged, home, name):
    """Crear, subir (un archivo o una carpeta entera), renombrar o mover algo que se llame como la papelera, en la
    raíz o dentro de otra carpeta, con cualquier mezcla de mayúsculas: siempre rechazado, nunca se crea."""
    client, token = logged
    (home / "docs").mkdir()
    (home / "a.txt").write_text("a")
    for where in ("", "docs/"):
        client.post(f"/mkdir/home/{where}", data={"_csrf": token, "name": name})
        client.post(f"/upload/home/{where}", data={"_csrf": token, "files": (io.BytesIO(b"x"), name)},
                    content_type="multipart/form-data")
        for folders, file in ((name, "dentro.txt"), (f"sub/{name}", "dentro.txt"), ("", name)):
            resp = client.post("/api/uploads", json={"address": "home", "path": where.rstrip("/"), "subpath": folders,
                                                     "name": file, "size": 1}, headers={"X-CSRF-Token": token})
            assert resp.status_code in (400, 404), (where, folders, file, resp.status_code)
    client.post("/rename/home/a.txt", data={"_csrf": token, "name": name})
    client.post("/rename/home/docs", data={"_csrf": token, "name": name})
    client.post("/transfer", data={"_csrf": token, "action": "move", "address": "home", "items": ["a.txt"],
                                   "dest_address": "home", "dest_path": name})
    tok = api_token(app, "ana")
    dav = basic_auth("ana", tok)
    assert client.open(f"/dav/home/{name}", method="MKCOL", headers=dav).status_code == 403
    assert client.open(f"/dav/home/docs/{name}", method="MKCOL", headers=dav).status_code == 403
    assert client.put(f"/dav/home/{name}", data=b"x", headers=dav).status_code == 403
    assert client.open("/dav/home/a.txt", method="MOVE",
                       headers={**dav, "Destination": f"http://localhost/dav/home/{name}"}).status_code in (400, 403)
    created = {p.relative_to(home).as_posix() for p in home.rglob("*")}
    # Nada con ese nombre, en ningún sitio («sub», la carpeta de antes en «sub/.sw-trash/…», sí se crea)
    assert not [c for c in created if any(part.casefold() == TRASH_DIR for part in c.split("/"))], created
    assert {"docs", "a.txt"} <= created


def test_webdav_delete_goes_to_the_trash(app, logged, home):
    tok = api_token(app, "ana")
    client, _token = logged
    (home / "a.txt").write_text("a")
    assert client.open("/dav/home/a.txt", method="DELETE", headers=basic_auth("ana", tok)).status_code == 204
    [item] = _items(app, state="trash")
    assert item["via"] == "webdav" and (home / TRASH_DIR / item["stored_rel"] / "a.txt").exists()
    assert last_audit(app, "delete")["detail"].startswith("mode=trash via=webdav")


# --------------------------------------------------------------------------- lo que acompaña

def test_favorites_come_back_and_links_stay_revoked(app, logged, home, shared):
    client, token = logged
    luis, luis_token = signed_in(app, "luis")
    (shared / "proyecto" / "docs").mkdir(parents=True)
    (shared / "proyecto" / "docs" / "f.txt").write_text("f")
    client.post("/favorites", data={"_csrf": token, "address": SHARE, "path": "proyecto"})
    luis.post("/favorites", data={"_csrf": luis_token, "address": SHARE, "path": "proyecto/docs"})
    link = client.post("/links", json={"address": SHARE, "path": "proyecto/docs/f.txt", "mode": "download", "days": 7},
                       headers={"X-CSRF-Token": token})
    _delete(client, token, SHARE, "proyecto")
    with app.app_context():
        favs = get_db().execute("SELECT * FROM favorites").fetchall()
        assert favs == []
        assert len(get_db().execute("SELECT * FROM trash_favorites").fetchall()) == 2
    [item] = _items(app, state="trash")
    client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token})
    with app.app_context():
        favs = {(r["user_id"], r["rel"]) for r in get_db().execute("SELECT * FROM favorites")}
        assert {rel for _uid, rel in favs} == {"proyecto", "proyecto/docs"}
        if link.status_code == 200:
            row = get_db().execute("SELECT revoked_at, revoke_reason FROM share_links").fetchone()
            assert row["revoked_at"] and row["revoke_reason"] == "deleted"


def test_recent_marks_what_is_in_the_trash(app, logged, home):
    client, token = logged
    (home / "informe.txt").write_text("x")
    client.get("/download/home/informe.txt")
    assert "En la papelera" not in visible(client.get("/recent").get_data(as_text=True))
    _delete(client, token, "home", "informe.txt")
    page = client.get("/recent").get_data(as_text=True)
    assert "informe.txt" in page and "En la papelera" in page and "/restore" in page
    [item] = _items(app, state="trash")
    client.post(f"/trash/{item['uid']}/purge", data={"_csrf": token})
    client.get("/trash")                                                          # el aviso de eliminarlo
    assert "informe.txt" not in client.get("/recent").get_data(as_text=True)      # eliminado: ya no sale
    # Uno nuevo con el mismo nombre, después: sale normal
    (home / "informe.txt").write_text("nuevo")
    client.get("/download/home/informe.txt")
    page = visible(client.get("/recent").get_data(as_text=True))
    assert "informe.txt" in page and "En la papelera" not in page


# --------------------------------------------------------------------------- cuota

def test_quota_is_freed_and_restoring_needs_room(make_app, tmp_path):
    app = make_app({"permissions": {"user": {"view_trash": True}}, "quotas": {"home_quota_mb": 1}})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    (home / "grande.bin").write_bytes(b"x" * 700_000)
    with app.test_request_context():
        root = next(r for r in __import__("storageweb.core.storage", fromlist=["x"]).available_roots(
            get_db().execute("SELECT * FROM users WHERE username='ana'").fetchone(), settings()) if r["address"] == "home")
        quota.clear_cache()
        assert quota.usage(root)[0] == 700_000
    _delete(client, token, "home", "grande.bin")
    with app.test_request_context():
        assert quota.usage(root)[0] == 0                                    # la papelera no cuenta
    (home / "otro.bin").write_bytes(b"y" * 700_000)
    quota.clear_cache()
    [item] = _items(app, state="trash")
    resp = client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token}, follow_redirects=True)
    assert "cuota" in resp.get_data(as_text=True).lower()
    assert _items(app, uid=item["uid"])[0]["state"] == "trash"
    quota.clear_cache()


def test_the_trash_can_count_for_the_quota(make_app, tmp_path):
    app = make_app({"trash": {"counts_quota": True}, "quotas": {"home_quota_mb": 1}})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    (home / "a.bin").write_bytes(b"x" * 1000)
    _delete(client, token, "home", "a.bin")
    with app.test_request_context():
        from storageweb.core import storage
        user = get_db().execute("SELECT * FROM users WHERE username='ana'").fetchone()
        root = next(r for r in storage.available_roots(user, settings()) if r["address"] == "home")
        quota.clear_cache()
        assert quota.usage(root)[0] == 1000
    quota.clear_cache()


# --------------------------------------------------------------------------- limpieza y comprobación

def test_cleanup_by_days_and_by_size(app, logged, home):
    client, token = logged
    for i, size in enumerate((300_000, 300_000, 300_000)):
        (home / f"f{i}.bin").write_bytes(b"x" * size)
        _delete(client, token, "home", f"f{i}.bin")
    with app.app_context():
        get_db().execute("UPDATE trash_items SET deleted_at = '2000-01-01T00:00:00+00:00' WHERE name = 'f0.bin'")
        get_db().commit()
        assert trash.cleanup(get_db(), settings()) == {"days": 1, "size": 0}
    assert not list((home / TRASH_DIR).glob("*/f0.bin"))
    update_settings(app, trash={"max_mb": 0, "max_percent": 0, "keep_days": 0})
    with app.app_context():
        assert trash.cleanup(get_db(), settings()) == {"days": 0, "size": 0}     # todo a 0: no se borra nada solo
    update_settings(app, trash={"max_mb": 1, "keep_days": 0})
    (home / "f3.bin").write_bytes(b"x" * 600_000)
    _delete(client, token, "home", "f3.bin")                              # pasa de 1 MB: se va lo más antiguo
    left = {i["name"] for i in _items(app, state="trash")}
    assert left == {"f2.bin", "f3.bin"} and _items(app, name="f1.bin")[0]["purge_reason"] == "size"


def test_check_removes_what_is_gone_and_adopts_what_is_not_listed(app, logged, home):
    client, token = logged
    for name in ("borrado-a-mano.txt", "sigue.txt"):
        (home / name).write_text(name)
        _delete(client, token, "home", name)
    gone = _items(app, name="borrado-a-mano.txt")[0]
    import shutil
    shutil.rmtree(home / TRASH_DIR / gone["stored_rel"])
    # Una carpeta de la papelera sin fila (p. ej. tras restaurar una copia de la base de datos), en su trozo «01/<uid>»
    orphan = home / TRASH_DIR / "01" / "0123456789abcdef0123456789abcdef"
    (orphan / "recuperado.txt").parent.mkdir(parents=True)
    (orphan / "recuperado.txt").write_text("r")
    stamp = __import__("time").time() - 7200                  # de hace un rato (lo recién llegado no se adopta)
    for p in orphan.rglob("*"):
        __import__("os").utime(p, (stamp, stamp))
    __import__("os").utime(orphan, (stamp, stamp))
    # Algo puesto ahí a mano con otro nombre (no es de StorageWeb): no se toca
    (home / TRASH_DIR / "de-otro" / "suyo.txt").parent.mkdir()
    (home / TRASH_DIR / "de-otro" / "suyo.txt").write_text("s")
    with app.app_context():
        found = trash.check(get_db(), settings())
    assert found["missing"] == 1 and found["adopted"] == 1
    assert (home / TRASH_DIR / "de-otro" / "suyo.txt").exists() and not _items(app, rel="suyo.txt")
    assert _items(app, uid=gone["uid"])[0]["purge_reason"] == "missing"
    assert _items(app, name="sigue.txt")[0]["state"] == "trash"
    adopted = _items(app, uid="0123456789abcdef0123456789abcdef")[0]
    assert adopted["state"] == "trash" and adopted["root_key"] == "home" and adopted["owner"] == "ana"
    assert last_audit(app, "trash_missing")["level"] == "warning"
    # Restaurar lo recuperado: a la raíz de la carpeta
    client.post("/trash/0123456789abcdef0123456789abcdef/restore", data={"_csrf": token})
    assert (home / "recuperado.txt").read_text() == "r"


@pytest.mark.parametrize(("error", "asked", "skipped"), [(UnreachableError, 1, 1), (TooSlowError, 256, 0)])
def test_check_leaves_for_later_a_location_that_stops(app, logged, home, monkeypatch, caplog, error, asked, skipped):
    """No se le pregunta por los 256 trozos, uno detrás de otro. Si solo tarda, los demás trozos sí se miran."""
    client, token = logged
    (home / "a.txt").write_text("a")
    _delete(client, token, "home", "a.txt")
    parts = []

    def broken(_conn, _root, prefix, *_args):
        parts.append(prefix)
        raise error("NAS", "timed out")
    monkeypatch.setattr(checking, "_check_part", broken)
    with app.app_context():
        assert trash.check(get_db(), settings())["skipped"] == skipped
    assert len(parts) == asked and "timed out" in caplog.text and "Traceback" not in caplog.text


def test_check_does_not_touch_a_folder_that_is_not_there(app, logged, home):
    client, token = logged
    (home / "a.txt").write_text("a")
    _delete(client, token, "home", "a.txt")
    import shutil
    moved = home.parent / "fuera"
    shutil.move(str(home), str(moved))                                    # desmontada, por ejemplo
    with app.app_context():
        assert trash.check(get_db(), settings())["missing"] == 0
    assert _items(app, state="trash")


# --------------------------------------------------------------------------- ajustes

def test_settings_page_and_share_switch(app, tmp_path):
    client, token = signed_in(app, "root", role="admin")
    page = client.get("/admin/settings/trash")
    assert page.status_code == 200 and "Conservar lo borrado (días)" in page.get_data(as_text=True)
    resp = client.post("/admin/settings/trash", data={"_csrf": token, "trash_enabled": "on", "trash_home_enabled": "on",
                                                      "trash_keep_days": "7", "trash_max_percent": "10",
                                                      "trash_max_mb": "0"})
    assert resp.status_code == 302
    with app.app_context():
        cfg = settings()["trash"]
        assert cfg["keep_days"] == 7 and cfg["max_percent"] == 10 and cfg["counts_quota"] is False
    bad = client.post("/admin/settings/trash", data={"_csrf": token, "trash_keep_days": "-1", "trash_max_percent": "0",
                                                     "trash_max_mb": "0"})
    assert bad.status_code == 400
    folder = client.get(f"/admin/access/shares/{S(SHARE)}").get_data(as_text=True)
    assert 'name="trash_enabled"' in folder


def test_slow_storage_warns(make_app, s3):
    app = make_app({"storage": {"locations": [{"uid": L("nube"), "label": "nube", "type": "s3", "bucket": "bucket", "prefix": "",
                                               "access_key": "AK", "secret_key": "S"}],
                                "shares": [{"uid": S("s3"), "address": "s3", "label": "S3", "location_uid": L("nube"), "path": "datos",
                                            "users": ["*"]}]}})
    s3.put("datos/a.txt", b"hola")
    s3.put("datos/dir/b.txt", b"b")
    client, token = signed_in(app, "ana")
    page = client.get("/f/s3/").get_data(as_text=True)
    assert 'data-trash="slow"' in page and "Puede tardar" in page
    _delete(client, token, "s3", "dir")
    [item] = _items(app, state="trash")
    assert f"datos/{TRASH_DIR}/{item['stored_rel']}/dir/b.txt" in s3.objects and "datos/dir/b.txt" not in s3.objects


# --------------------------------------------------------------------------- dentro de una carpeta borrada

def test_browse_a_deleted_folder_and_restore_or_delete_one_item(app, logged, home):
    client, token = logged
    (home / "Repo" / "src").mkdir(parents=True)
    (home / "Repo" / "src" / "main.py").write_text("print(1)")
    (home / "Repo" / "README.md").write_text("hola")
    (home / "Repo" / "viejo.log").write_text("x" * 100)
    client.post("/favorites", data={"_csrf": token, "address": "home", "path": "Repo/src/main.py"})
    _delete(client, token, "home", "Repo")
    [item] = _items(app, state="trash")
    assert f'data-rows-url="/trash/{item["uid"]}/rows"' in client.get("/trash?view=list").get_data(as_text=True)
    page = client.get(f"/trash/{item['uid']}").get_data(as_text=True)
    assert "src" in page and "README.md" in page and "viejo.log" in page
    inner = client.get(f"/trash/{item['uid']}?path=src").get_data(as_text=True)
    assert 'class="back-link" href="/trash"' in inner              # volver, la flecha junto al título, como en todas
    assert "main.py" in inner and "README.md" not in inner
    # Restaurar solo un archivo de dentro: vuelve a donde estaba (con sus carpetas) y lo demás sigue en la papelera
    client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token, "path": "src/main.py"})
    assert (home / "Repo" / "src" / "main.py").read_text() == "print(1)"
    row = _items(app, uid=item["uid"])[0]
    assert row["state"] == "trash" and row["size"] == item["size"] - len("print(1)")
    with app.app_context():
        assert get_db().execute("SELECT rel FROM favorites").fetchone()["rel"] == "Repo/src/main.py"   # su estrella
    # Eliminar para siempre solo uno de dentro
    client.post(f"/trash/{item['uid']}/purge", data={"_csrf": token, "path": "viejo.log"})
    assert not (home / TRASH_DIR / item["stored_rel"] / "Repo" / "viejo.log").exists()
    assert _items(app, uid=item["uid"])[0]["size"] == item["size"] - len("print(1)") - 100
    assert (home / TRASH_DIR / item["stored_rel"] / "Repo" / "README.md").exists()
    assert last_audit(app, "trash_purged")["target"] == "home:/Repo/viejo.log"


def test_inside_paths_cannot_escape(app, logged, home):
    client, token = logged
    (home / "Repo").mkdir()
    (home / "Repo" / "a.txt").write_text("a")
    (home / "fuera.txt").write_text("f")
    _delete(client, token, "home", "Repo")
    [item] = _items(app, state="trash")
    for bad in ("../..", "../../fuera.txt", f"{TRASH_DIR}/x", "/etc"):
        resp = client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token, "path": bad}, follow_redirects=True)
        assert resp.status_code == 200, bad
        client.post(f"/trash/{item['uid']}/purge", data={"_csrf": token, "path": bad})
    assert (home / "fuera.txt").exists() and (home / TRASH_DIR / item["stored_rel"] / "Repo" / "a.txt").exists()
    other, _t = signed_in(app, "luis")
    assert other.get(f"/trash/{item['uid']}").status_code == 404


# --------------------------------------------------------------------------- eliminar para siempre

def test_delete_for_good_only_for_who_could_purge_it_anyway(make_app, tmp_path):
    app = make_app()                                   # «user» sin «Ver la papelera»
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    (home / "a.txt").write_text("a")
    assert "data-confirm-forever" not in client.get("/f/home/").get_data(as_text=True)
    assert client.post("/delete/home/a.txt", data={"_csrf": token, "forever": "1"}).status_code == 403
    assert (home / "a.txt").exists()
    assert client.post("/jobs", json={"action": "delete", "address": "home", "items": ["a.txt"], "forever": True},
                       headers={"X-CSRF-Token": token}).status_code == 403
    assert (home / "a.txt").exists()


def test_delete_for_good_skips_the_trash(app, logged, home):
    client, token = logged                             # con «Ver la papelera» (el fixture)
    (home / "a.txt").write_text("a")
    (home / "b.txt").write_text("b")
    page = client.get("/f/home/").get_data(as_text=True)
    assert 'data-confirm-forever="Eliminar para siempre"' in page and 'data-can-skip-trash="1"' in page
    assert 'data-confirm-ok="Mover a la papelera"' in page
    client.post("/delete/home/a.txt", data={"_csrf": token, "forever": "1"})
    assert not (home / "a.txt").exists() and _items(app, name="a.txt")[0]["purge_reason"] == "forever"
    assert last_audit(app, "delete")["detail"] == "mode=forever"
    job = client.post("/jobs", json={"action": "delete", "address": "home", "items": ["b.txt"], "forever": True},
                      headers={"X-CSRF-Token": token}).get_json()
    assert job["done"] == 1 and job["trashed"] == 0 and not (home / "b.txt").exists()
    assert not _items(app, state="trash")


# --------------------------------------------------------------------------- las tres vistas (se está eligiendo)

def _mark(client, token, home, names):
    for name in names:
        (home / name).write_text(name)


def test_the_two_views_render_and_are_remembered(app, logged, home):
    client, token = logged
    (home / "Repo" / "src").mkdir(parents=True)
    (home / "Repo" / "src" / "a.py").write_text("a")
    _delete(client, token, "home", "Repo")
    for view, marker in (("list", 'id="trash-table"'), ("explorer", 'class="trash-explorer"')):
        page = client.get(f"/trash?view={view}").get_data(as_text=True)
        assert marker in page and "Repo" in page, view
    assert 'class="trash-explorer"' in client.get("/trash").get_data(as_text=True)     # la última elegida
    assert client.get("/trash?view=ops").status_code == 200                           # ya no existe: la última
    # Lista: las filas de dentro, para desplegarla sin cambiar de página
    [item] = _items(app, state="trash")
    rows = client.get(f"/trash/{item['uid']}/rows").get_data(as_text=True)
    assert "src" in rows and f'value="{item["uid"]}/src"' in rows
    assert "a.py" in client.get(f"/trash/{item['uid']}/rows?path=src").get_data(as_text=True)
    assert client.get(f"/trash/{item['uid']}/rows?path=../..").status_code == 400
    # Explorador: dentro de una carpeta borrada
    inside = client.get(f"/trash?view=explorer&uid={item['uid']}&path=src").get_data(as_text=True)
    assert "a.py" in inside and 'data-path="src/a.py"' in inside


def test_a_multiple_delete_is_recorded_as_one_operation(app, logged, home):
    """Lo que se borra junto en una tarea queda apuntado con su operación (trash.job_ids: para poder deshacerla entera
    más adelante) y se puede devolver de una vez con una tarea de restaurar."""
    client, token = logged
    _mark(client, token, home, ["a.txt", "b.txt", "c.txt", "suelto.txt"])
    job = client.post("/jobs", json={"action": "delete", "address": "home", "items": ["a.txt", "b.txt", "c.txt"]},
                      headers={"X-CSRF-Token": token}).get_json()
    _delete(client, token, "home", "suelto.txt")
    job_ids = {r["job_id"] for r in _items(app, state="trash") if r["name"] != "suelto.txt"}
    assert job_ids == {job["id"]} and _items(app, name="suelto.txt")[0]["job_id"] is None
    # Devolverlos todos de una vez (una tarea)
    uids = [r["uid"] for r in _items(app, state="trash") if r["job_id"]]
    done = client.post("/jobs", json={"action": "restore", "items": uids}, headers={"X-CSRF-Token": token}).get_json()
    assert done["done"] == 3 and done["state"] == "done"
    assert all((home / n).exists() for n in ("a.txt", "b.txt", "c.txt"))


def test_restore_and_delete_many_from_the_trash(app, logged, home):
    client, token = logged
    (home / "Repo").mkdir()
    (home / "Repo" / "x.txt").write_text("x")
    (home / "Repo" / "y.txt").write_text("y")
    _mark(client, token, home, ["a.txt"])
    _delete(client, token, "home", "Repo")
    _delete(client, token, "home", "a.txt")
    repo = _items(app, name="Repo")[0]
    a = _items(app, name="a.txt")[0]
    job = client.post("/jobs", json={"action": "restore", "items": [f"{repo['uid']}/x.txt", "no-existe"]},
                      headers={"X-CSRF-Token": token}).get_json()
    assert job["done"] == 1 and job["failed"] == 1 and (home / "Repo" / "x.txt").exists()
    job = client.post("/jobs", json={"action": "purge", "items": [a["uid"], f"{repo['uid']}/y.txt"]},
                      headers={"X-CSRF-Token": token}).get_json()
    assert job["done"] == 2 and _items(app, uid=a["uid"])[0]["state"] == "purged"
    assert not (home / TRASH_DIR / repo["stored_rel"] / "Repo" / "y.txt").exists()
    # Sin «Ver la papelera», no
    from tests.helpers import signed_in
    other, other_token = signed_in(app, "luis")
    assert other.post("/jobs", json={"action": "restore", "items": [repo["uid"]]},
                      headers={"X-CSRF-Token": other_token}).get_json()["failed"] == 1      # no es suyo


def test_restore_to_another_folder(app, logged, home, shared):
    client, token = logged
    (home / "Repo" / "src").mkdir(parents=True)
    (home / "Repo" / "src" / "a.py").write_text("a")
    (home / "destino").mkdir()
    _delete(client, token, "home", "Repo")
    item = _items(app, name="Repo")[0]
    # Algo de dentro, a otra carpeta de la misma carpeta de StorageWeb
    client.post(f"/trash/{item['uid']}/restore-to", data={"_csrf": token, "path": "src/a.py", "dest_address": "home",
                                                          "dest_path": "destino"})
    assert (home / "destino" / "a.py").read_text() == "a"
    # Entera, a una carpeta compartida (otra carpeta de StorageWeb: se copia y se quita de la papelera)
    client.post(f"/trash/{item['uid']}/restore-to", data={"_csrf": token, "dest_address": SHARE, "dest_path": ""})
    assert (shared / "Repo" / "src").is_dir() and not _items(app, uid=item["uid"])
    assert last_audit(app, "trash_restored")["target"] == f"{SHARE}:/Repo"
    # Con el mismo nombre allí: se restaura con otro (aquí no se reemplaza nada)
    (home / "otra.txt").write_text("1")
    _delete(client, token, "home", "otra.txt")
    (shared / "otra.txt").write_text("ya estaba")
    other = _items(app, name="otra.txt")[0]
    client.post(f"/trash/{other['uid']}/restore-to", data={"_csrf": token, "dest_address": SHARE, "dest_path": ""})
    assert (shared / "otra.txt").read_text() == "ya estaba" and (shared / "otra (restaurado).txt").read_text() == "1"
    # A una carpeta que no existe u oculta: no
    resp = client.post(f"/trash/{item['uid']}/restore-to", data={"_csrf": token, "dest_address": "home",
                                                                 "dest_path": TRASH_DIR}, follow_redirects=True)
    assert resp.status_code in (200, 404)


def test_admin_summary_and_the_near_limit_alert(app, tmp_path):
    """La propuesta D, en Sistema → Papelera → Lo que hay: totales, cada carpeta frente a su límite y el aviso (también
    en el Resumen) de las que pasan del 90 %."""
    client, token = signed_in(app, "root", role="admin")
    home = tmp_path / "data" / "homes" / "root"
    (home / "grande.bin").write_bytes(b"x" * 950_000)
    _delete(client, token, "home", "grande.bin")
    update_settings(app, trash={"max_mb": 1, "keep_days": 30})
    page = client.get("/admin/settings/trash").get_data(as_text=True)
    assert "1 elemento" in page and 'data-percent="91"' in page and "1 papelera cerca de su límite" in page
    assert 'class="status-bar is-warn" id="trash-band"' in page and "Cerca del límite" in page
    overview = client.get("/admin/").get_data(as_text=True)
    assert "La papelera de 1 carpeta está casi llena" in overview


def test_settings_page_now_and_folders(app, tmp_path):
    """Sistema → Papelera con una pestaña por cosa: Ahora cuenta lo borrado (a la papelera o para siempre), lo
    restaurado y lo que salió, con la cronología; Carpetas lleva a la papelera de cada carpeta; General dice quién la ve
    y Limpieza, lo que eliminó cada límite y las tareas."""
    from storageweb.core import audit
    from storageweb.core.trash import page as trash_page
    client, token = signed_in(app, "root", role="admin")
    home = tmp_path / "data" / "homes" / "root"
    for name in ("a.txt", "b.txt"):
        (home / name).write_text("x")
        _delete(client, token, "home", name)
    with app.app_context():
        conn = get_db()
        audit.log(conn, "delete", "home:/c.txt", username="root", detail="mode=forever")
        audit.log(conn, "trash_restored", "home:/a.txt", username="root")
        audit.log(conn, "trash_cleaned", None, detail="count=5 old_count=4 oversize_count=1")
        audit.log(conn, "trash_emptied", None, username="root", detail='count=3')
        found = trash_page.overview(conn, settings(), "24h")
        places = trash_page.usage(conn, settings())
    assert found["deleted"] == 3 and found["trashed"] == 2 and found["forever"] == 1 and found["forever_hand"] == 1
    assert found["restored"] == 1 and found["restored_percent"] == 50
    assert found["why"]["clean_days"] == 4 and found["why"]["clean_size"] == 1 and found["why"]["emptied"] == 3
    assert found["left"] == 8 and found["people"][0]["count"] == 3
    kinds = [it["kind"] for day in found["story"] for it in day["items"]]
    assert {"delete", "forever", "restored", "cleaned", "emptied"} <= set(kinds)
    assert places and places[0]["root_key"].startswith("home:")
    html = client.get("/admin/settings/trash?period=24h").get_data(as_text=True)
    for tab in ("Ahora", "General", "Limpieza", "Carpetas"):
        assert f"<legend>{tab}</legend>" in html
    assert 'href="/trash?root_key=home' in html                      # Abrir: la papelera de esa carpeta
    assert "Quién la ve" in html and "Las tareas que lo hacen" in html and 'id="trash-run-trash_cleanup"' in html
    csv = client.get("/admin/settings/trash/usage/export?format=csv").get_data(as_text=True)
    assert csv.lstrip("\ufeff").startswith("root_label,count,size")          # (con la marca BOM, para Excel)


def test_folders_first_and_the_type_column(app, logged, home):
    """Como el explorador: primero las carpetas y luego los archivos, por nombre; y la columna Tipo (Carpeta o la
    extensión). Se ordena en el servidor (puede haber millones) por cualquier columna y las carpetas siguen arriba."""
    client, token = logged
    for name in ("b.pdf", "a.tar.gz", "sin-extension"):
        (home / name).write_text("x")
        _delete(client, token, "home", name)
    for name in ("Zeta", "Alfa"):
        (home / name).mkdir()
        _delete(client, token, "home", name)

    def names(url):
        return re.findall(r'class="trash-check" value="[0-9a-f]+" aria-label="Seleccionar ([^"]+)"',
                          client.get(url).get_data(as_text=True))
    page = client.get("/trash?view=list").get_data(as_text=True)
    assert names("/trash?view=list") == ["Alfa", "Zeta", "a.tar.gz", "b.pdf", "sin-extension"]
    assert 'data-sort-server="type"' in page and 'data-sort-key="name"' in page
    assert ">PDF<" in page and ">GZ<" in page and ">Carpeta<" in page and ">Archivo<" in page   # sin extensión: Archivo
    assert names("/trash?sort=type") == ["Alfa", "Zeta", "sin-extension", "a.tar.gz", "b.pdf"]
    assert names("/trash?sort=name&order=desc") == ["Zeta", "Alfa", "sin-extension", "b.pdf", "a.tar.gz"]
    assert names("/trash?sort=nada") == names("/trash")                          # una columna que no existe: por nombre
    explorer = client.get("/trash?view=explorer").get_data(as_text=True)
    assert 'data-sort-server="size"' in explorer and ">PDF<" in explorer


def test_recent_and_trash_in_the_rail_and_hidden_columns(make_app, tmp_path):
    """Recientes y Papelera, en la barra lateral debajo de Archivos (la papelera, solo si se puede ver); el
    explorador de la papelera no tiene botón Columnas (lo demás, en su panel de detalle): solo Recargar."""
    app = make_app()
    client, token = signed_in(app, "ana")                           # sin «Ver la papelera»
    rail = client.get("/f/home/").get_data(as_text=True).split('class="rail"', 1)[1].split("</nav>", 1)[0]
    assert 'href="/recent"' in rail and 'href="/trash"' not in rail
    page = client.get("/recent").get_data(as_text=True).split('class="rail"', 1)[1].split("</nav>", 1)[0]
    assert 'rail-item is-current" href="/recent"' in page                # Recientes marcada, Archivos no
    admin, admin_token = signed_in(app, "root", role="admin")
    home = tmp_path / "data" / "homes" / "root"
    (home / "a.txt").write_text("a")
    _delete(admin, admin_token, "home", "a.txt")
    trash_page = admin.get("/trash?view=explorer").get_data(as_text=True)
    assert 'rail-item is-current" href="/trash"' in trash_page
    assert "data-hidden" not in trash_page and 'data-table="trash-explorer" data-no-columns data-tools="#trash-tools"' in trash_page


# --------------------------------------------------------------------------- auditoría de seguridad: regresiones

def test_an_admins_read_or_write_token_does_not_reach_other_peoples_trash(app, logged, home):
    """Un token de lectura o escritura nunca da la administración: con el de un admin no se ve, descarga, restaura,
    purga ni vacía lo que borraron otros (sí con su sesión, y con un token de administración)."""
    client, token = logged
    home.mkdir(parents=True, exist_ok=True)
    (home / "nomina.txt").write_text("secreta")
    _delete(client, token, "home", "nomina.txt")
    [item] = _items(app, state="trash")
    add_user(app, "root", role="admin")
    api = app.test_client()
    for scope in ("read", "write"):
        auth = {"Authorization": f"Bearer {api_token(app, 'root', scope=scope, name=scope)}"}
        listed = api.get("/api/v1/trash", headers=auth).get_json()["items"]
        assert all(i["uid"] != item["uid"] for i in listed)
        assert api.get(f"/api/v1/trash/{item['uid']}", headers=auth).status_code == 404
        assert api.get(f"/api/v1/trash/{item['uid']}/content", headers=auth).status_code == 404
    write = {"Authorization": f"Bearer {api_token(app, 'root', scope='write', name='otro')}"}
    assert api.post(f"/api/v1/trash/{item['uid']}/restore", headers=write,
                    json={"destination": {"address": "home", "path": ""}}).status_code == 404
    assert api.delete(f"/api/v1/trash/{item['uid']}", headers=write).status_code == 404
    api.post("/api/v1/trash/empty", headers=write, json={})
    assert [i["uid"] for i in _items(app, state="trash")] == [item["uid"]]      # sigue ahí, intacto
    # Con la sesión de la web, el administrador sí (como siempre)
    admin_client, _csrf = signed_in(app, "root", create=False, csrf_url=None)
    assert "nomina.txt" in admin_client.get("/trash").get_data(as_text=True)
    # Y con un token de administración, con esos tokens encendidos
    update_settings(app, security={"admin_tokens_enabled": True})
    admin = {"Authorization": f"Bearer {api_token(app, 'root', scope='admin', name='adm', days=30)}"}
    assert any(i["uid"] == item["uid"] for i in api.get("/api/v1/trash", headers=admin).get_json()["items"])


def test_replacing_on_restore_needs_the_delete_permission(app, shared):
    """Restaurar sustituyendo lo que hay manda eso a la papelera (puede ser de otra persona): sin el permiso
    «Eliminar» en esa carpeta no se puede, ni desde la web ni desde la API (y la página no lo ofrece)."""
    luis, luis_csrf = signed_in(app, "luis")
    (shared / "informe.txt").write_text("de luis")
    _delete(luis, luis_csrf, SHARE, "informe.txt")
    [item] = _items(app, state="trash")
    (shared / "informe.txt").write_text("de ana")          # otra persona deja su versión en el mismo sitio
    update_settings(app, permissions={"user": {"upload": True, "download": True, "mkdir": True, "rename": True,
                                               "delete": False, "view_trash": True}})
    page = luis.post(f"/trash/{item['uid']}/restore", data={"_csrf": luis_csrf})
    assert page.status_code == 409 and 'value="replace"' not in page.get_data(as_text=True)
    resp = luis.post(f"/trash/{item['uid']}/restore", data={"_csrf": luis_csrf, "on_conflict": "replace"},
                     follow_redirects=True)
    assert "no se puede reemplazar" in resp.get_data(as_text=True)
    api = app.test_client()
    auth = {"Authorization": f"Bearer {api_token(app, 'luis', scope='write')}"}
    resp = api.post(f"/api/v1/trash/{item['uid']}/restore", headers=auth, json={"on_conflict": "replace"})
    assert resp.status_code == 409 and "no se puede reemplazar" in resp.get_json()["error"]
    assert (shared / "informe.txt").read_text() == "de ana"
    assert [i["uid"] for i in _items(app, state="trash")] == [item["uid"]]
    # «Conservar los dos» sí: no borra nada
    luis.post(f"/trash/{item['uid']}/restore", data={"_csrf": luis_csrf, "on_conflict": "keep"})
    assert (shared / "informe.txt").read_text() == "de ana" and not _items(app, state="trash")


def test_nothing_goes_back_to_a_folder_that_is_no_longer_there(app, logged, shared, tmp_path):
    """Si la carpeta compartida cambió de ruta después de borrar algo, en la ruta de antes puede haber ahora otra
    carpeta (de otra persona): no se restaura allí, solo «en otra carpeta»."""
    client, token = logged
    (shared / "doc.txt").write_text("de ana")
    _delete(client, token, SHARE, "doc.txt")
    [item] = _items(app, state="trash")
    (tmp_path / "nueva").mkdir()
    update_settings(app, storage={"shares": [
        {"uid": S(SHARE), "address": SHARE, "label": "Equipo", "path": str(tmp_path / "nueva"), "users": ["*"]},
        {"uid": S("archivo"), "address": "archivo", "label": "Archivo", "path": str(shared), "users": [PU("root")]}]})
    resp = client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token}, follow_redirects=True)
    assert "ya no está donde estaba" in resp.get_data(as_text=True)
    assert not (shared / "doc.txt").exists() and not (tmp_path / "nueva" / "doc.txt").exists()
    resp = client.post(f"/trash/{item['uid']}/restore-to", data={"_csrf": token, "dest_address": "home", "dest_path": ""})
    assert resp.status_code == 302 and not _items(app, state="trash")


def test_restoring_needs_the_upload_permission_and_mkdir_for_missing_folders(app, logged, home):
    """Restaurar es escribir: sin «Subir» en esa carpeta no se puede; y si hay que volver a crear las carpetas de
    encima (se borraron después), hace falta «Crear carpetas»."""
    client, token = logged
    (home / "docs").mkdir(parents=True)
    (home / "docs" / "a.txt").write_text("a")
    _delete(client, token, "home", "docs/a.txt")
    [item] = _items(app, state="trash")
    all_but = lambda *off: {p: p not in off for p in ("upload", "download", "mkdir", "rename", "delete", "view_trash")}  # noqa: E731
    update_settings(app, permissions={"user": all_but("upload")})
    resp = client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token}, follow_redirects=True)
    assert "No puedes subir archivos aquí" in resp.get_data(as_text=True) and _items(app, state="trash")
    (home / "docs").rmdir()
    update_settings(app, permissions={"user": all_but("mkdir")})
    resp = client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token}, follow_redirects=True)
    assert "no puedes crear carpetas aquí" in resp.get_data(as_text=True) and not (home / "docs").exists()
    update_settings(app, permissions={"user": all_but()})
    client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token})
    assert (home / "docs" / "a.txt").read_text() == "a" and not _items(app, state="trash")


def test_restore_says_when_replacing_deletes_for_good(app, logged, home):
    """Se borró con papelera y luego se apagó: al restaurar encima, *Reemplazar* elimina el de ahora, y lo dice."""
    client, token = logged
    (home / "a.txt").write_text("viejo")
    _delete(client, token, "home", "a.txt")
    (home / "a.txt").write_text("nuevo")
    [old] = _items(app, state="trash")
    asked = visible(client.post(f"/trash/{old['uid']}/restore", data={"_csrf": token}).get_data(as_text=True))
    assert "el que hay ahora va a la papelera" in asked and "para siempre" not in asked
    update_settings(app, trash={"home_enabled": False})
    asked = visible(client.post(f"/trash/{old['uid']}/restore", data={"_csrf": token}).get_data(as_text=True))
    assert "se elimina para siempre, porque esta carpeta no tiene papelera" in asked and "va a la papelera" not in asked
