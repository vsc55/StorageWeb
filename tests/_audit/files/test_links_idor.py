"""Enlaces para compartir: de quién son, sobre qué se crean y qué dejan ver los públicos."""
from __future__ import annotations

import io
import re
import zipfile

import pytest

from storageweb.web.context import get_db
from tests.helpers import PU, S, add_user, csrf_from, update_settings


def _create(world, user, root, path, **kw):
    c, tok = world.client(user)
    r = c.post("/links", data={"_csrf": tok, "address": root, "path": path, **kw})
    return r


def _token(resp):
    return resp.get_json()["url"].rsplit("/s/", 1)[1]


@pytest.fixture
def ana_link(world):
    (world.home("ana") / "pub").mkdir()
    (world.home("ana") / "pub" / "ok.txt").write_text("PUBLICO", encoding="utf-8")
    (world.home("ana") / "pub" / ".env").write_text("DOT-SECRET", encoding="utf-8")
    r = _create(world, "ana", "home", "pub")
    assert r.status_code == 200, r.data
    return r.get_json()["uid"], _token(r)


def test_cannot_revoke_or_read_foreign_link(world, ana_link):
    uid, token = ana_link
    luis, tok = world.client("luis")
    assert luis.post(f"/links/{uid}/revoke", data={"_csrf": tok}).status_code == 404
    assert luis.get(f"/links/{uid}/activity").status_code == 404
    assert luis.get(f"/links/{uid}/activity.csv").status_code == 404
    c = world.app.test_client()
    h = world.token("luis")
    assert c.get(f"/api/v1/links/{uid}", headers=h).status_code == 404
    assert c.delete(f"/api/v1/links/{uid}", headers=h).status_code == 404
    assert c.get(f"/api/v1/links/{uid}/activity", headers=h).status_code == 404
    assert uid not in str(c.get("/api/v1/links", headers=h).get_json())
    assert world.app.test_client().get(f"/s/{token}").status_code == 200     # sigue funcionando


def test_create_link_on_foreign_or_unshareable(world):
    # Sobre una compartida sin acceso
    assert _create(world, "luis", "privada", "p.txt").status_code == 404
    # Sobre la home de otro: «home» siempre es la suya
    r = _create(world, "luis", "home", "secreto.txt")
    assert r.status_code == 400
    # Escapes de la ruta
    for path in ("../ana/secreto.txt", "..\\ana\\secreto.txt", ".sw-trash", "C:/Windows"):
        assert _create(world, "luis", "home", path).status_code == 400, path
    # Buzón (subida) en una de solo lectura para él
    assert _create(world, "luis", "lectura", "", mode="upload").status_code == 400
    # Sin el permiso share
    perms = {p: True for p in ("upload", "download", "mkdir", "rename", "delete", "edit", "view_trash")}
    update_settings(world.app, permissions={"user": perms})
    assert _create(world, "luis", "home", "luis.txt").status_code == 400
    with world.app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM share_links").fetchone()[0] == 0


def test_api_read_token_cannot_create_links(world):
    c = world.app.test_client()
    r = c.post("/api/v1/links", json={"address": "home", "path": "luis.txt"}, headers=world.token("luis", "read"))
    assert r.status_code == 403


def test_public_link_stays_inside(world, ana_link):
    _uid, token = ana_link
    c = world.app.test_client()
    assert c.get(f"/s/{token}/download?path=ok.txt").data == b"PUBLICO"
    for p in ("../secreto.txt", "..\\secreto.txt", "../../luis/luis.txt", "/secreto.txt", "%2e%2e/secreto.txt",
              ".sw-trash", ".SW-TRASH", "C:/Windows/win.ini", "ok.txt/../../secreto.txt"):
        for url in (f"/s/{token}/download", f"/s/{token}/zip", f"/s/{token}"):
            r = c.get(url, query_string={"path": p})
            assert r.status_code in (404, 400), (url, p, r.status_code)
            assert b"ANA-SECRETO" not in r.data and b"LUIS" not in r.data
    # El ZIP de la carpeta no trae lo de fuera
    z = c.get(f"/s/{token}/zip")
    names = zipfile.ZipFile(io.BytesIO(z.data)).namelist()
    assert all(n.startswith("pub/") for n in names) and not any("secreto" in n for n in names)


def test_public_file_link_only_that_file(world):
    r = _create(world, "ana", "home", "docs/nota.md")
    token = _token(r)
    c = world.app.test_client()
    ok = c.get(f"/s/{token}/download")
    assert ok.status_code == 200 and ok.get_data() == b"# nota de ana"
    for p in ("x", "../secreto.txt", "nota.md"):
        assert c.get(f"/s/{token}/download", query_string={"path": p}).status_code == 404
    assert c.get(f"/s/{token}/zip").status_code == 404


def test_public_link_hidden_and_trash(world, ana_link):
    _uid, token = ana_link
    ana, tok = world.client("ana")
    assert ana.post("/delete/home/pub/ok.txt", data={"_csrf": tok}).status_code == 302
    c = world.app.test_client()
    # lo borrado ya no se descarga y la papelera de la home no se alcanza
    assert c.get(f"/s/{token}/download", query_string={"path": "ok.txt"}).status_code == 404
    page = c.get(f"/s/{token}").get_data(as_text=True)
    assert ".sw-trash" not in page
    update_settings(world.app, storage={"hidden_patterns": [".env"]})
    assert c.get(f"/s/{token}/download", query_string={"path": ".env"}).status_code == 404


def test_public_dotfile_downloadable_when_not_hidden(world, ana_link):
    """Informativo: con ``storage.show_hidden`` apagado, el listado público no enseña los que empiezan por punto, pero
    se descargan por su nombre (igual que en la web: show_hidden es solo de presentación)."""
    _uid, token = ana_link
    c = world.app.test_client()
    page = c.get(f"/s/{token}").get_data(as_text=True)
    assert ".env" not in page
    assert c.get(f"/s/{token}/download", query_string={"path": ".env"}).data == b"DOT-SECRET"


def test_upload_mode_and_download_mode_are_separate(world, ana_link):
    _uid, token = ana_link
    c = world.app.test_client()
    csrf = csrf_from(c.get(f"/s/{token}").get_data(as_text=True))
    # Subir por un enlace de descarga: no
    r = c.post(f"/s/{token}/upload", data={"_csrf": csrf, "files": (io.BytesIO(b"x"), "x.txt")},
               content_type="multipart/form-data")
    assert r.status_code == 404 and not (world.home("ana") / "pub" / "x.txt").exists()
    # Buzón: no lista ni descarga
    r = _create(world, "ana", "home", "pub", mode="upload")
    box = _token(r)
    page = c.get(f"/s/{box}").get_data(as_text=True)
    assert "ok.txt" not in page
    assert c.get(f"/s/{box}/download", query_string={"path": "ok.txt"}).status_code == 404
    assert c.get(f"/s/{box}/zip").status_code == 404
    # Nombres maliciosos en el buzón
    for name in ("../../luis/x.txt", "..\\..\\x.txt", ".sw-trash", "CON", "a.txt::$DATA", "ok.txt"):
        c.post(f"/s/{box}/upload", data={"files": (io.BytesIO(b"pwn"), name)}, content_type="multipart/form-data")
    assert not (world.home("luis") / "x.txt").exists() and not (world.homes / "x.txt").exists()
    assert (world.home("ana") / "pub" / "ok.txt").read_text() == "PUBLICO"     # nunca sobrescribe


def test_link_password_and_owner_loses_access(world):
    (world.equipo / "e.txt").write_text("EQUIPO", encoding="utf-8")
    r = _create(world, "luis", "equipo", "e.txt", password="clave-larga-1")
    token = _token(r)
    c = world.app.test_client()
    assert c.get(f"/s/{token}/download").status_code == 404           # sin contraseña
    page = c.get(f"/s/{token}").get_data(as_text=True)
    assert "EQUIPO" not in page
    # Quitarle a luis la compartida: el enlace deja de funcionar
    update_settings(world.app, storage={"shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(world.equipo), "users": [PU("ana")]}]})
    c2 = world.app.test_client()
    c2.post(f"/s/{token}", data={"password": "clave-larga-1"})
    assert c2.get(f"/s/{token}/download").status_code == 404


def test_home_link_follows_owner_not_viewer(world):
    """Un enlace a «home» de luis siempre resuelve a la home de luis (no a la de quien lo abre)."""
    r = _create(world, "luis", "home", "luis.txt")
    token = _token(r)
    ana, _ = world.client("ana")         # ana con sesión abre el enlace de luis
    assert ana.get(f"/s/{token}/download").data == b"LUIS"


def test_moving_shared_file_into_home_does_not_retarget_others_links(world):
    """ana mueve a su home un archivo de «equipo» enlazado por luis: el enlace de luis NO pasa a apuntar a «home»
    (que para luis sería su home, ni a la de ana)."""
    (world.equipo / "mov.txt").write_text("MOV", encoding="utf-8")
    token = _token(_create(world, "luis", "equipo", "mov.txt"))
    ana, tok = world.client("ana")
    r = ana.post("/transfer", data={"_csrf": tok, "action": "move", "address": "equipo", "items": ["mov.txt"],
                                    "dest_address": "home", "dest_path": ""})
    assert r.status_code == 302 and (world.home("ana") / "mov.txt").exists()
    with world.app.app_context():
        row = get_db().execute("SELECT root_key, rel FROM share_links WHERE owner_id = "
                               "(SELECT id FROM users WHERE username='luis')").fetchone()
    assert row["root_key"] == S("equipo")                       # la carpeta, por su uid
    assert world.app.test_client().get(f"/s/{token}/download").status_code == 404


def test_deleted_link_history_not_inherited_by_new_account_with_same_name(world):
    from storageweb.core import accounts
    from storageweb.db.repositories import share_links as repo
    from storageweb.db.repositories import users as users_repo
    r = _create(world, "luis", "home", "luis.txt")
    uid = r.get_json()["uid"]
    world.app.test_client().get(f"/s/{_token(r)}")          # un acceso con IP y navegador
    with world.app.app_context():
        conn = get_db()
        link = repo.get_by_uid(conn, uid)
        repo.revoke(conn, link["id"], "luis", "owner")
        conn.execute("UPDATE share_links SET revoked_at = '2000-01-01T00:00:00+00:00' WHERE uid = ?", (uid,))
        conn.commit()
        repo.delete_before(conn, "2001-01-01T00:00:00+00:00")       # la limpieza diaria borra la fila
        accounts.delete_account(conn, users_repo.get_by_username(conn, "luis"), None)
    add_user(world.app, "luis")                                 # otra persona, mismo nombre
    world._clients.pop("luis", None)
    nuevo, _ = world.client("luis")
    assert nuevo.get(f"/links/{uid}/activity").status_code == 404
    page = nuevo.get("/profile/links?state=deleted").get_data(as_text=True)
    assert uid[:8] not in page
