"""Guardar con cuatro procesos a la vez: ni pasan la cuota, ni se pisan, ni se saltan un bloqueo de la unidad de red. Es
lo mismo que prueban con uno ``files/test_quota_at_once.py``, ``files/test_saving_at_once.py`` y
``files/test_webdav_locks.py``. Guardar tarda a propósito, para que se crucen."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.core import backends, processes, quota
from storageweb.core.backends.local import LocalBackend
from storageweb.db.repositories import processes as repo

from tests.helpers import S, add_user, api_token, basic_auth, signed_in
from tests.servers import one_of_many, serving

SIZE = 300 * 1024            # en 1 MB caben tres
AT_ONCE = 8                  # dos en cada proceso
LOCK = ('<?xml version="1.0"?><d:lockinfo xmlns:d="DAV:"><d:lockscope><d:exclusive/></d:lockscope><d:locktype>'
        "<d:write/></d:locktype></d:lockinfo>").encode()


@pytest.fixture
def app(make_app, tmp_path):
    folder = tmp_path / "team"
    folder.mkdir()
    app = make_app({"storage": {"shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(folder), "users": ["*"],
         "quota_mb": 1}]}})
    add_user(app, "ana")
    return app


@pytest.fixture
def folder(app, tmp_path):
    return tmp_path / "team"


@pytest.fixture
def four(app):
    with serving(app, 4, store=0.3) as all_of_them:
        yield all_of_them


def _all(servers, action) -> list:
    """``action(n, el servidor que le toca)``, todas a la vez."""
    gate = threading.Barrier(AT_ONCE)

    def run(n):
        gate.wait()
        return action(n, servers[n % len(servers)])
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(run, range(AT_ONCE)))


def test_the_quota_is_for_all_of_them(app, four, folder):
    token = api_token(app, "ana")
    drive, api = basic_auth("ana", token), {"Authorization": f"Bearer {token}"}

    def put(n, server):
        path, headers = ("/dav/equipo", drive) if n % 2 else ("/api/v1/content/equipo", api)
        return server.send("PUT", f"{path}/{n}.bin", b"x" * SIZE, headers).status
    assert sorted(_all(four, put)) == [201] * 3 + [507] * 5
    kept = list(folder.iterdir())
    assert [p.stat().st_size for p in kept] == [SIZE] * 3
    # Lo que se libera en uno lo puede usar otro, y ninguno se queda con sitio apartado
    assert four[0].send("DELETE", f"/dav/equipo/{kept[0].name}", headers=drive).status == 204
    assert four[1].send("PUT", "/dav/equipo/otro.bin", b"x" * SIZE, drive).status == 201
    assert four[2].send("PUT", "/dav/equipo/uno-mas.bin", b"x" * SIZE, drive).status == 507


def test_a_version_is_replaced_once(app, four, folder):
    headers = basic_auth("ana", api_token(app, "ana"))
    first = four[0].send("PUT", "/dav/equipo/a.txt", b"original", headers)
    headers["If-Match"] = first.headers["ETag"]
    found = _all(four, lambda n, server: server.send("PUT", "/dav/equipo/a.txt", b"de la %d" % n, headers).status)
    assert sorted(found) == [204] + [412] * 7
    assert (folder / "a.txt").read_bytes() == b"de la %d" % found.index(204)
    assert [p.name for p in folder.iterdir()] == ["a.txt"]


def test_the_same_name_keeps_every_file(app, four, folder):
    client, token = signed_in(app, "ana", create=False)

    def send(n, server):
        parts = [f'--x\r\nContent-Disposition: form-data; name="files"; filename="a.txt"\r\n\r\nde la {n}\r\n--x--\r\n']
        cookies = "; ".join(f"{c.key}={c.value}" for c in client._cookies.values())
        return server.send("POST", "/upload/equipo/", "".join(parts).encode(), {
            "Cookie": cookies, "X-CSRF-Token": token, "Accept": "application/json",
            "Content-Type": "multipart/form-data; boundary=x"}).status
    assert _all(four, send) == [200] * AT_ONCE
    assert sorted(p.read_text() for p in folder.iterdir()) == [f"de la {n}" for n in range(AT_ONCE)]


def test_only_one_gets_the_lock_and_the_others_respect_it(app, four, folder):
    """Y quien ya estaba guardando acaba antes: nadie cambia el archivo con el bloqueo dado."""
    headers = basic_auth("ana", api_token(app, "ana"))
    (folder / "a.txt").write_text("original")
    assert {server.send("GET", "/dav/equipo/a.txt", headers=headers).status for server in four} == {200}

    def ask(n, server):
        if n < 4:
            return server.send("PUT", "/dav/equipo/a.txt", b"de la %d" % n, headers).status, time.monotonic()
        time.sleep(0.15)                 # a la mitad de guardar el primero
        done = server.send("LOCK", "/dav/equipo/a.txt", LOCK, {**headers, "Depth": "0", "Content-Type": "text/xml"})
        return done.status, time.monotonic(), (folder / "a.txt").read_bytes()
    found = _all(four, ask)
    locks = [each for each in found if len(each) == 3]
    assert sorted(each[0] for each in locks) == [200] + [423] * 3
    given = next(each for each in locks if each[0] == 200)
    assert all(status in (204, 423) for status, *_rest in found[:4])
    assert (folder / "a.txt").read_bytes() == given[2], "se guardó con el bloqueo ya dado"
    assert {server.send("PUT", "/dav/equipo/a.txt", b"otra", headers).status for server in four} == {423}


# --------------------------------------------------------------------------- lo que se devuelve

@pytest.fixture
def sharing(tmp_path):
    with one_of_many(str(tmp_path / "sw.db")) as conn:
        yield conn


def test_what_a_dead_process_had_is_given_back(sharing, tmp_path, monkeypatch):
    """Murió guardando: ni el sitio ni el hueco de la cuota se quedan cogidos."""
    (tmp_path / "files").mkdir()
    backend = LocalBackend(tmp_path / "files", tmp_path / "staging")
    root = {"address": "c", "label": "C", "quota_key": "c", "quota_mb": 1, "backend": backend}
    cfg = {"quotas": {"enforce": True}}
    repo.join(sharing, "otro", 1)
    with monkeypatch.context() as as_other:
        as_other.setattr(processes, "ID", "otro")
        assert processes.claim_place(backend.place_key("docs/a.txt"), 0)
        quota.reserve(root, cfg, 900 * 1024)
    with pytest.raises(backends.BusyError):
        with backend.claim("docs/a.txt", wait=0.1):
            pass
    assert backends.claimed_inside(backend.place_key("docs"))
    assert not backends.claimed_inside(backend.place_key("doc"))
    with pytest.raises(quota.QuotaExceeded):
        quota.check(root, cfg, 300 * 1024)
    processes.leave("otro")
    with backend.claim("docs/a.txt", wait=0):
        quota.check(root, cfg, 900 * 1024)


def test_what_could_not_be_given_back_is_given_back_later(sharing, tmp_path, monkeypatch):
    """El archivo común no contesta justo al acabar: lo guardado está bien, y se devuelve en la siguiente vuelta."""
    root = {"address": "c", "label": "C", "quota_key": "c", "quota_mb": 1,
            "backend": LocalBackend(tmp_path, tmp_path / "staging")}
    quota._store(root, 0, True)

    def busy(*_args):
        raise OSError("database is locked")
    with monkeypatch.context() as down:
        with backends.claim("a"), quota.reserve(root, {"quotas": {}}, 1000):
            down.setattr(processes, "open_shared", busy)
    assert sharing.execute("SELECT COUNT(*) FROM place_claims").fetchone()[0] == 1
    processes.turn(lambda: None)
    assert sharing.execute("SELECT COUNT(*) FROM place_claims").fetchone()[0] == 0
    assert sharing.execute("SELECT COUNT(*) FROM quota_reservations").fetchone()[0] == 0
    assert quota.usage(root) == (1000, True)
