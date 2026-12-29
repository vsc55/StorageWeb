"""Los bloqueos de la unidad de red (``LOCK``/``UNLOCK``, RFC 4918; ADR 0028): lo que uno tiene en uso no se lo cambia
nadie, por ningún camino, y se acaba cuando toca."""
from __future__ import annotations

import io
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb import changes
from storageweb.core import backends, files
from storageweb.core.files import locks
from storageweb.db import connect

from tests.helpers import S, add_user, api_token, basic_auth, signed_in, update_settings

INFO = ('<?xml version="1.0"?><d:lockinfo xmlns:d="DAV:"><d:lockscope><d:{scope}/></d:lockscope><d:locktype><d:write/>'
        "</d:locktype><d:owner><d:href>EQUIPO\\ana</d:href></d:owner></d:lockinfo>")


class Drive:
    """La unidad de red de una persona."""

    def __init__(self, app, name: str, scope: str = "write"):
        self.client = app.test_client()
        self.auth = basic_auth(name, api_token(app, name, scope=scope, name=f"{name}-{scope}"))

    def __call__(self, method: str, path: str, data=None, lock: str | None = None, **headers):
        if lock:
            headers["If"] = f"(<{lock}>)"
        return self.client.open(f"/dav/{path}", method=method, data=data,
                                headers={**self.auth, **{k.replace("_", "-"): v for k, v in headers.items()}})

    def lock(self, path: str, *, shared: bool = False, depth: str = "0", timeout: str = "Second-600", **headers):
        return self("LOCK", path, INFO.format(scope="shared" if shared else "exclusive"), Depth=depth, Timeout=timeout,
                    **headers)

    def hold(self, path: str, **options) -> str:
        done = self.lock(path, **options)
        assert done.status_code in (200, 201), done.text
        return done.headers["Lock-Token"].strip("<>")


@pytest.fixture
def office(make_app, tmp_path):
    """``ana`` y ``luis`` en la carpeta ``team``; ``whole`` lleva a la que la contiene."""
    folder = tmp_path / "shared" / "team"
    (folder / "docs").mkdir(parents=True)
    (folder / "a.txt").write_text("a")
    (folder / "docs" / "b.txt").write_text("b")
    app = make_app({"permissions": {"user": {"edit": True, "view_trash": True}}, "storage": {"shares": [
        {"uid": S("team"), "address": "team", "label": "Team", "path": str(folder), "users": ["*"]},
        {"uid": S("whole"), "address": "whole", "label": "Whole", "path": str(folder.parent), "users": ["*"]}]}})
    for name in ("ana", "luis"):
        add_user(app, name)
    return app, folder, Drive(app, "ana"), Drive(app, "luis")


def _locks(app) -> list:
    conn = connect(app.config["SW"]["database"])
    try:
        return conn.execute("SELECT * FROM file_locks ORDER BY id").fetchall()
    finally:
        conn.close()


# --------------------------------------------------------------------------- lo básico

def test_the_server_says_it_locks(office):
    app, _folder, ana, _luis = office
    said = ana("OPTIONS", "team/a.txt").headers
    assert said["DAV"] == "1, 2" and "LOCK" in said["Allow"] and "UNLOCK" in said["Allow"]
    assert app.test_client().options("/").headers["DAV"] == "1, 2"
    update_settings(app, security={"webdav_read_only": True})
    assert ana("OPTIONS", "team/a.txt").headers["DAV"] == "1", "en solo lectura nadie puede bloquear"
    assert ana.lock("team/a.txt").status_code == 403


def test_only_who_has_it_can_save(office):
    _app, folder, ana, luis = office
    token = ana.hold("team/a.txt")
    assert luis("PUT", "team/a.txt", b"luis").status_code == 423
    assert luis("PUT", "team/a.txt", b"luis", lock=token).status_code == 423, "el token de otra persona no vale"
    assert ana("PUT", "team/a.txt", b"ana").status_code == 423, "hay que presentarlo"
    assert ana("PUT", "team/a.txt", b"ana", lock=token).status_code == 204
    assert (folder / "a.txt").read_bytes() == b"ana"
    assert luis("GET", "team/a.txt").data == b"ana", "leer se puede siempre"
    assert ana("UNLOCK", "team/a.txt", Lock_Token=f"<{token}>").status_code == 204
    assert luis("PUT", "team/a.txt", b"luis").status_code == 204


def test_the_answer_of_a_lock(office):
    _app, _folder, ana, luis = office
    done = ana.lock("team/a.txt", timeout="Infinite, Second-4100000000")
    token = done.headers["Lock-Token"].strip("<>")
    for part in ("<d:exclusive/>", "<d:depth>0</d:depth>", f"<d:href>{token}</d:href>", "EQUIPO\\ana",
                 "<d:lockroot><d:href>/dav/team/a.txt</d:href>"):
        assert part in done.text
    left = int(re.search(r"Second-(\d+)", done.text)[1])
    assert 3500 < left <= 3600, "como mucho, security.webdav_lock_minutes"
    seen = luis("PROPFIND", "team/a.txt", Depth="0").text
    assert "<d:activelock>" in seen and "supportedlock" in seen and token not in seen, "el token, solo a quien lo tiene"
    assert token in ana("PROPFIND", "team/", Depth="1").text
    whole = ana("PROPFIND", "team/", Depth="infinity").text
    assert "supportedlock" not in whole, "en un árbol entero, solo si se pide"


@pytest.mark.parametrize("method,path,headers", [
    ("DELETE", "team/a.txt", {}), ("DELETE", "team/docs", {}),
    ("MOVE", "team/a.txt", {"Destination": "/dav/team/c.txt"}),
    ("MOVE", "team/docs", {"Destination": "/dav/team/other"}),
    ("COPY", "team/docs/b.txt", {"Destination": "/dav/team/a.txt"}),
    ("PROPPATCH", "team/a.txt", {}),
])
def test_what_is_in_use_is_not_touched(office, method, path, headers):
    _app, folder, ana, luis = office
    ana.hold("team/a.txt")
    ana.hold("team/docs/b.txt")
    body = (b'<d:propertyupdate xmlns:d="DAV:"><d:set><d:prop><x xmlns="urn:x">1</x></d:prop></d:set>'
            b"</d:propertyupdate>" if method == "PROPPATCH" else b"")
    assert luis(method, path, body, **headers).status_code == 423
    assert (folder / "a.txt").read_text() == "a" and (folder / "docs" / "b.txt").read_text() == "b"


def test_copying_what_someone_has_is_fine(office):
    _app, folder, ana, luis = office
    ana.hold("team/a.txt")
    assert luis("COPY", "team/a.txt", Destination="/dav/team/c.txt").status_code == 201
    assert luis("PUT", "team/c.txt", b"x").status_code == 204, "la copia no hereda el bloqueo"


# --------------------------------------------------------------------------- choques

def test_exclusive_and_shared(office):
    _app, _folder, ana, luis = office
    ana.hold("team/a.txt")
    assert luis.lock("team/a.txt").status_code == 423
    assert luis.lock("team/a.txt", shared=True).status_code == 423
    assert ana.lock("team/a.txt").status_code == 423, "tampoco otro de la misma persona"
    one = ana.hold("team/docs/b.txt", shared=True)
    two = luis.hold("team/docs/b.txt", shared=True)
    assert ana.lock("team/docs/b.txt").status_code == 423
    assert ana("PUT", "team/docs/b.txt", b"1", lock=one).status_code == 204
    assert luis("PUT", "team/docs/b.txt", b"2", lock=two).status_code == 204
    assert luis("PUT", "team/docs/b.txt", b"2").status_code == 423


def test_a_whole_folder(office):
    _app, _folder, ana, luis = office
    token = ana.hold("team/docs", depth="infinity")
    for method, path, extra in (("PUT", "team/docs/b.txt", {}), ("PUT", "team/docs/new.txt", {}),
                                ("MKCOL", "team/docs/sub", {}),
                                ("DELETE", "team/docs/b.txt", {}), ("DELETE", "team/docs", {}),
                                ("MOVE", "team/a.txt", {"Destination": "/dav/team/docs/a.txt"})):
        assert luis(method, path, **extra).status_code == 423, (method, path)
    assert luis.lock("team/docs/b.txt").status_code == 423
    assert luis("PUT", "team/c.txt", b"x").status_code == 201, "fuera de la carpeta, sí"
    assert ana("PUT", "team/docs/new.txt", b"x", If=f"</dav/team/docs> (<{token}>)").status_code == 201
    assert ana("UNLOCK", "team/docs/b.txt", Lock_Token=f"<{token}>").status_code == 204, "vale desde algo de dentro"


def test_a_folder_without_what_is_inside(office):
    """``Depth: 0``: lo que hay en ella no cambia, pero sus archivos se pueden guardar."""
    _app, _folder, ana, luis = office
    ana.hold("team/docs")
    assert luis("PUT", "team/docs/b.txt", b"x").status_code == 204
    assert luis("PUT", "team/docs/new.txt", b"x").status_code == 423
    assert luis("DELETE", "team/docs/b.txt").status_code == 423


def test_a_folder_with_something_in_use_inside(office):
    _app, _folder, ana, luis = office
    ana.hold("team/docs/b.txt")
    done = luis.lock("team/docs", depth="infinity")
    assert done.status_code == 207 and "/dav/team/docs/b.txt" in done.text and "423 Locked" in done.text
    assert luis.lock("team/docs").status_code == 200


def test_the_same_file_through_two_folders(office):
    _app, _folder, ana, luis = office
    token = ana.hold("team/a.txt")
    assert luis("PUT", "whole/team/a.txt", b"x").status_code == 423
    assert luis.lock("whole/team", depth="infinity").status_code == 207
    assert "<d:href>/dav/whole/team/a.txt</d:href></d:lockroot>" in luis("PROPFIND", "whole/team/a.txt", Depth="0").text
    assert ana("PUT", "whole/team/a.txt", b"x", lock=token).status_code == 204


def test_two_at_once_and_only_one_gets_it(office):
    app, _folder, *_ = office
    names = [f"p{n}" for n in range(6)]
    for name in names:
        add_user(app, name)
    drives = [Drive(app, name) for name in names]
    gate = threading.Barrier(len(drives))

    def ask(drive):
        gate.wait(10)
        return drive.lock("team/a.txt").status_code
    with ThreadPoolExecutor(len(drives)) as pool:
        assert sorted(pool.map(ask, drives)) == [200] + [423] * 5


# --------------------------------------------------------------------------- lo que dura

def test_renewing(office):
    app, _folder, ana, luis = office
    token = ana.hold("team/a.txt", timeout="Second-60")
    before = _locks(app)[0]["expires_at"]
    done = ana("LOCK", "team/a.txt", lock=token, Timeout="Second-1200")
    assert done.status_code == 200 and "Lock-Token" not in done.headers and _locks(app)[0]["expires_at"] > before
    assert luis("LOCK", "team/a.txt", lock=token).status_code == 412, "solo quien lo tiene"
    assert ana("LOCK", "team/a.txt").status_code == 412, "sin decir cuál"


def test_it_runs_out(office):
    app, _folder, ana, luis = office
    token = ana.hold("team/a.txt")
    conn = connect(app.config["SW"]["database"])
    conn.execute("UPDATE file_locks SET expires_at = '2026-01-01T00:00:00+00:00'")
    conn.commit()
    conn.close()
    assert ana("PUT", "team/a.txt", b"x", lock=token).status_code == 412, "ya no lo tiene"
    assert luis("PUT", "team/a.txt", b"x").status_code == 204
    luis.hold("team/a.txt")
    assert len(_locks(app)) == 1, "los caducados se borran"


def test_it_survives_a_restart(office):
    from storageweb import create_app
    app, folder, ana, _luis = office
    token = ana.hold("team/a.txt")
    again = create_app(str(folder.parents[1] / "config.json"))
    again.testing = True
    ana.client = again.test_client()
    assert ana("PUT", "team/a.txt", b"x").status_code == 423
    assert ana("PUT", "team/a.txt", b"x", lock=token).status_code == 204


def test_unlocking(office):
    app, _folder, ana, luis = office
    token = ana.hold("team/a.txt")
    assert luis("UNLOCK", "team/a.txt", Lock_Token=f"<{token}>").status_code == 403
    assert ana("UNLOCK", "team/docs/b.txt", Lock_Token=f"<{token}>").status_code == 409, "es de otro archivo"
    assert ana("UNLOCK", "team/a.txt").status_code == 400
    assert ana("UNLOCK", "team/a.txt", Lock_Token="<opaquelocktoken:1>").status_code == 409
    assert len(_locks(app)) == 1


def test_it_ends_with_what_was_locked(office):
    app, _folder, ana, luis = office
    token = ana.hold("team/a.txt")
    assert ana("MOVE", "team/a.txt", Destination="/dav/team/c.txt", lock=token).status_code == 201
    assert _locks(app) == [], "al moverlo no va con él (RFC 4918, 7.6)"
    token = ana.hold("team/docs/b.txt")
    assert ana("DELETE", "team/docs", If=f"</dav/team/docs/b.txt> (<{token}>)").status_code == 204
    assert _locks(app) == []
    assert luis("PUT", "team/c.txt", b"x").status_code == 204


def test_deleting_the_account_lets_it_go(office):
    app, _folder, ana, _luis = office
    ana.hold("team/a.txt")
    conn = connect(app.config["SW"]["database"])
    conn.execute("DELETE FROM users WHERE username = 'ana'")
    conn.commit()
    conn.close()
    assert _locks(app) == []


# --------------------------------------------------------------------------- un documento nuevo, y quién puede

def test_locking_what_is_not_there(office):
    """Office reserva así un documento nuevo: queda vacío hasta que lo guarda."""
    _app, folder, ana, luis = office
    done = ana.lock("team/new.docx")
    assert done.status_code == 201 and (folder / "new.docx").read_bytes() == b""
    assert luis("PUT", "team/new.docx", b"x").status_code == 423
    assert ana("PUT", "team/new.docx", b"x", lock=done.headers["Lock-Token"].strip("<>")).status_code == 204
    assert ana.lock("team/nowhere/new.docx").status_code == 409
    assert [p.name for p in folder.iterdir() if p.name.startswith(".sw-upload")] == []


def test_who_cannot_save_cannot_lock(office):
    app, folder, *_ = office
    reader = Drive(app, "luis", scope="read")
    assert reader.lock("team/a.txt").status_code == 403
    update_settings(app, permissions={"user": {"upload": True, "delete": False}})
    luis = Drive(app, "luis")
    assert luis.lock("team/a.txt").status_code == 403, "guardar encima pide poder eliminar"
    assert luis.lock("team/new.txt").status_code == 201
    assert _locks(app)[0]["rel"] == "new.txt" and (folder / "new.txt").exists()


@pytest.mark.parametrize("body,depth,expected", [
    ("<x/>", "0", 422), ("<no", "0", 400), (INFO.format(scope="exclusive"), "1", 400),
    ('<d:lockinfo xmlns:d="DAV:"><d:lockscope><d:exclusive/></d:lockscope></d:lockinfo>', "0", 422),
])
def test_what_is_not_a_lock(office, body, depth, expected):
    app, _folder, ana, _luis = office
    assert ana("LOCK", "team/a.txt", body, Depth=depth).status_code == expected
    assert ana.lock("team").status_code == 403, "una carpeta de StorageWeb entera, no"
    assert _locks(app) == []


def test_a_person_cannot_fill_the_table(office, monkeypatch):
    _app, _folder, ana, _luis = office
    monkeypatch.setattr(locks, "MAX_PER_USER", 1)
    ana.hold("team/a.txt")
    assert ana.lock("team/docs/b.txt").status_code == 507


# --------------------------------------------------------------------------- la cabecera If

def test_conditions(office):
    _app, _folder, ana, _luis = office
    version = ana("GET", "team/a.txt").headers["ETag"]
    assert ana("PUT", "team/a.txt", b"1", If='(["otra"])').status_code == 412
    assert ana("PUT", "team/a.txt", b"1", If="(<DAV:no-lock>)").status_code == 412
    assert ana("PUT", "team/a.txt", b"1", If="(((").status_code == 400
    assert ana("PUT", "team/a.txt", b"1", If=f"([{version}])").status_code == 204
    token = ana.hold("team/a.txt")
    now = ana("GET", "team/a.txt").headers["ETag"]
    assert ana("PUT", "team/a.txt", b"2", If=f"(<{token}> [{version}])").status_code == 412
    assert ana("PUT", "team/a.txt", b"2", If=f"(<{token}> [{now}])").status_code == 204
    assert ana("PUT", "team/a.txt", b"3", If="(Not <DAV:no-lock>)").status_code == 423, "no presenta nada"
    assert ana("PUT", "team/a.txt", b"3", If=f"<http://localhost/dav/team/nada> (Not <{token}>)").status_code == 204


# --------------------------------------------------------------------------- las demás vías

def test_the_web_does_not_touch_it(office):
    app, folder, ana, _luis = office
    ana.hold("team/a.txt")
    client, csrf = signed_in(app, "luis", create=False)
    json = {"Accept": "application/json"}
    for url, data in (("/rename/team/a.txt", {"name": "z.txt"}), ("/delete/team/a.txt", {})):
        done = client.post(url, data={"_csrf": csrf, **data}, headers=json)
        assert done.status_code == 423 and "ana" in done.json["error"], url
    done = client.post("/transfer", data={"_csrf": csrf, "action": "move", "address": "team", "items": "a.txt",
                                          "dest_address": "home", "dest_path": ""}, headers=json)
    assert done.status_code == 400 and "ana" in done.json["errors"][0]["error"]
    page = client.get("/edit/team/a.txt").text
    version = re.search(r'name="version" value="([^"]+)"', page)[1]
    done = client.post("/edit/team/a.txt", data={"_csrf": csrf, "version": version, "text": "lo de luis"})
    assert "lo de luis" in done.text and "ana" in done.text, "el texto no se pierde"
    done = client.post("/delete/team/a.txt", data={"_csrf": csrf})
    assert done.status_code == 423 and "ana" in done.text and "cuarentena" not in done.text
    assert (folder / "a.txt").read_text() == "a"


def test_the_web_does_not_add_to_a_folder_in_use(office):
    app, folder, ana, _luis = office
    ana.hold("team/docs", depth="infinity")
    client, csrf = signed_in(app, "luis", create=False)
    json = {"Accept": "application/json"}
    assert client.post("/mkdir/team/docs", data={"_csrf": csrf, "name": "sub"}, headers=json).status_code == 423
    client.post("/upload/team/docs", data={"_csrf": csrf, "files": (io.BytesIO(b"x"), "n.txt")})
    done = client.post("/api/uploads", json={"address": "team", "path": "docs", "name": "n.txt", "size": 1},
                       headers={"X-CSRF-Token": csrf})
    assert done.status_code == 423
    assert sorted(p.name for p in (folder / "docs").iterdir()) == ["b.txt"]


def test_the_api_does_not_touch_it(office):
    app, folder, ana, _luis = office
    ana.hold("team/a.txt")
    client, auth = app.test_client(), {"Authorization": f"Bearer {api_token(app, 'luis')}"}
    for method, url, body in (("PUT", "/api/v1/content/team/a.txt", {"data": b"x"}),
                              ("DELETE", "/api/v1/files/team/a.txt", {}),
                              ("PATCH", "/api/v1/files/team/a.txt", {"json": {"name": "z.txt"}}),
                              ("PATCH", "/api/v1/files/team/a.txt",
                               {"json": {"destination": {"address": "home", "path": ""}}})):
        done = client.open(url, method=method, headers=auth, **body)
        assert done.status_code == 423 and "ana" in done.json["error"], (method, url)
    assert (folder / "a.txt").read_text() == "a"


def test_restoring_from_the_trash_into_a_folder_in_use(office):
    app, folder, ana, luis = office
    assert luis("DELETE", "team/docs/b.txt").status_code == 204
    ana.hold("team/docs", depth="infinity")
    conn = connect(app.config["SW"]["database"])
    uid = conn.execute("SELECT uid FROM trash_items WHERE state = 'trash'").fetchone()["uid"]
    conn.close()
    client, csrf = signed_in(app, "luis", create=False)
    client.post(f"/trash/{uid}/restore", data={"_csrf": csrf})
    assert list((folder / "docs").iterdir()) == []


# --------------------------------------------------------------------------- quién lo tiene, y soltarlo

def _audited(app) -> list[tuple]:
    conn = connect(app.config["SW"]["database"])
    try:
        return [tuple(row) for row in conn.execute(
            "SELECT username, target, detail FROM audit_log WHERE action = 'lock_released' ORDER BY id")]
    finally:
        conn.close()


def _bearer(app, name: str, scope: str = "write") -> dict:
    return {"Authorization": f"Bearer {api_token(app, name, scope=scope, name=f'{name}-api-{scope}')}"}


def test_the_api_says_who_has_it(office):
    app, _folder, ana, _luis = office
    ana.hold("team/a.txt")
    ana.hold("team/docs", depth="infinity")
    client, auth = app.test_client(), _bearer(app, "luis", "read")
    listed = client.get("/api/v1/files/team/", headers=auth).json
    assert listed["in_use"] is None
    assert [(e["name"], e["in_use"]["username"]) for e in listed["entries"]] == [("docs", "ana"), ("a.txt", "ana")]
    inside = client.get("/api/v1/files/team/docs/b.txt", headers=auth).json["in_use"]
    assert inside == {"username": "ana", "expires_at": _locks(app)[1]["expires_at"]}, "lo de dentro, también"
    assert client.get("/api/v1/files/whole/team", headers=auth).json["entries"][1]["in_use"], "por la otra carpeta"


def test_who_can_release_it_with_the_api(office):
    app, folder, ana, luis = office
    token = ana.hold("team/a.txt")
    client, url = app.test_client(), "/api/v1/locks/team/a.txt"
    done = client.delete(url, headers=_bearer(app, "luis"))
    assert done.status_code == 403 and "ana" in done.json["error"]
    assert done.headers["X-StorageWeb-Reason"] == "no_permission"
    assert client.delete(url, headers=_bearer(app, "ana", "read")).status_code == 403
    assert len(_locks(app)) == 1 and _audited(app) == []
    done = client.delete(url, headers=_bearer(app, "ana"))
    assert done.status_code == 200 and done.json == {"address": "team", "path": "a.txt", "released": 1}
    assert client.delete(url, headers=_bearer(app, "ana")).status_code == 404, "ya no está en uso"
    assert client.delete("/api/v1/locks/team/nada.txt", headers=_bearer(app, "ana")).status_code == 404
    (who, target, detail), = _audited(app)
    assert (who, target) == ("ana", "team:/a.txt") and "owner=ana" in detail
    assert luis("PUT", "team/a.txt", b"luis").status_code == 204
    assert ana("PUT", "team/a.txt", b"ana", lock=token).status_code == 412, "su token ya no vale: se entera"
    assert (folder / "a.txt").read_bytes() == b"luis"


def test_the_explorer_marks_it_and_an_administrator_releases_it(office):
    app, _folder, ana, _luis = office
    ana.hold("team/a.txt")
    row = re.compile(r'<tr class="file-row[^>]*data-name="a\.txt".*?</tr>', re.S)
    client, csrf = signed_in(app, "luis", create=False)
    seen = row.search(client.get("/f/team/").text)[0]
    assert "mark-in-use" in seen and 'data-in-use="En uso por ana hasta' in seen and "data-release-url" not in seen
    json = {"Accept": "application/json"}
    assert client.post("/release/team/a.txt", data={"_csrf": csrf}, headers=json).status_code == 403
    client, csrf = signed_in(app, "root", role="admin")
    assert 'data-release-url="/release/team/a.txt"' in row.search(client.get("/f/team/").text)[0]
    done = client.post("/release/team/a.txt", data={"_csrf": csrf}, headers=json)
    assert done.status_code == 200 and done.json["ok"] and _locks(app) == []
    assert _audited(app)[0][0] == "root" and "owner=ana" in _audited(app)[0][2]
    assert "mark-in-use" not in client.get("/f/team/").text
    assert client.post("/release/team/a.txt", data={"_csrf": csrf}, headers=json).json["ok"], "ya estaba suelto"


def test_the_open_pages_find_out(office):
    """El explorador abierto en esa carpeta se pone al día al bloquear y al soltar; el de otra, no."""
    app, folder, ana, _luis = office
    here = backends.LocalBackend(folder, folder / "up")
    ids = [changes.watch_id(changes.folder_key(here, ""))]
    other = [changes.watch_id(changes.folder_key(here, "docs"))]
    before, apart = changes.version(ids), changes.version(other)
    token = ana.hold("team/a.txt")
    held = changes.version(ids)
    assert held != before
    assert ana("UNLOCK", "team/a.txt", Lock_Token=f"<{token}>").status_code == 204
    assert changes.version(ids) != held and changes.version(other) == apart


# --------------------------------------------------------------------------- a la vez que otras cosas

def test_what_is_being_moved_is_not_locked(office):
    """Entre mirar que nadie lo tiene y moverlo, nadie lo bloquea."""
    app, _folder, ana, luis = office
    from storageweb.core import people, storage
    from storageweb.web.context import settings
    conn = connect(app.config["SW"]["database"])
    with app.test_request_context("/"):
        cfg = settings()
    user = people.get_by_username(conn, "luis")
    team = next(r for r in storage.available_roots(user, cfg) if r["key"] == S("team"))
    with files.relocating(conn, user, team, "docs", team, "moved", move=True):
        assert ana.lock("team/docs/b.txt").status_code == 503
        assert ana.lock("team/a.txt").status_code == 200
        team["backend"].rename("docs", "moved")
    conn.close()
    assert ana.lock("team/moved/b.txt").status_code == 200


def test_a_save_that_had_started_ends_before_the_lock(office, monkeypatch):
    """``luis`` guarda y ``ana`` bloquea a la vez: o guarda antes de que se le conceda, o no guarda."""
    _app, folder, ana, luis = office
    from storageweb.core.backends.local import LocalBackend
    store, saving, go = LocalBackend.store, threading.Event(), threading.Event()

    def slow(self, local, rel):
        saving.set()
        assert go.wait(10)
        store(self, local, rel)
    monkeypatch.setattr(LocalBackend, "store", slow)
    with ThreadPoolExecutor(2) as pool:
        put = pool.submit(luis, "PUT", "team/a.txt", b"luis")
        assert saving.wait(10)
        asked = pool.submit(ana.hold, "team/a.txt")
        with pytest.raises(TimeoutError):
            asked.result(0.3)
        go.set()
        assert put.result(10).status_code == 204 and asked.result(10)
    assert (folder / "a.txt").read_bytes() == b"luis"


def test_a_long_listing_does_not_look_at_each_file(office, monkeypatch):
    """Los bloqueos de un listado, sin resolver la ruta de cada elemento: con miles se notaría."""
    app, folder, ana, _luis = office
    for i in range(40):
        (folder / "docs" / f"Archivo {i}.txt").write_text("x")
    ana.hold("team/docs/Archivo 7.txt")
    from storageweb.core.backends.local import LocalBackend
    asked, real = [], LocalBackend.place_key
    monkeypatch.setattr(LocalBackend, "place_key", lambda self, rel: asked.append(rel) or real(self, rel))
    client = app.test_client()
    listed = client.get("/api/v1/files/team/docs", headers=_bearer(app, "luis", "read")).json["entries"]
    assert [e["name"] for e in listed if e["in_use"]] == ["Archivo 7.txt"]
    assert len(asked) < 5, asked
    seen = ana("PROPFIND", "team/docs", Depth="1").text
    assert seen.count("<d:activelock>") == 1


def test_the_keys_of_a_place(tmp_path):
    made = backends.LocalBackend(tmp_path / "x", tmp_path / "up")
    key = made.place_key("a/b.txt")
    assert key.startswith("local|") and "\\" not in key.replace("\\\\", "") or key.startswith("local|/")
    assert locks.above(key)[0] == made.place_key("a") and locks.above(key)[1] == made.place_key("")
    assert made.place_inside(made.place_key("a"), "b.txt") == key and made.place_inside(key, "") == key
