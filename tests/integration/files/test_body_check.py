"""Lo que se sube se comprueba con las cabeceras, antes de recibirlo (web/body_check.py y web/receiving.py), con un
servidor de verdad."""
from __future__ import annotations

import http.client
import os
import re
import socket
import threading
import time

import pytest

from storageweb.web import body_check
from storageweb.cli.server import waitress_options
from storageweb.core import tokens
from storageweb.web import receiving
from tests.helpers import (add_user, api_token, basic_auth, get_csrf, last_audit, serve_in_thread, signed_in,
                           update_settings)

MB = 1024 * 1024
BODY = os.urandom(3 * MB)
NOTHING = 400 * MB               # lo que dice que va a mandar quien no manda nada


@pytest.fixture
def app(make_app):
    return make_app({"server": {"max_request_mb": 500}})


@pytest.fixture
def server(app, home):
    home.mkdir(parents=True)
    add_user(app, "ana")
    with serve_in_thread(app, **{**waitress_options(app.config["SW"]["server"]), "threads": 4}) as port:
        yield port, basic_auth("ana", api_token(app, "ana"))


def _head(method: str, path: str, headers: dict) -> bytes:
    lines = [f"{method} {path} HTTP/1.1", "Host: localhost", *(f"{k}: {v}" for k, v in headers.items())]
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


def _open(port: int) -> socket.socket:
    return socket.create_connection(("127.0.0.1", port), timeout=10)


def _all(sock: socket.socket) -> bytes:
    data = b""
    while chunk := sock.recv(65536):
        data += chunk
    return data


def _only_headers(port: int, method: str, path: str, headers: dict, size: int = NOTHING) -> bytes:
    """Lo que contesta el servidor sin haber recibido nada del cuerpo."""
    with _open(port) as sock:
        sock.sendall(_head(method, path, {**headers, "Content-Length": size}))
        return sock.recv(65536)


def _chunked(data: bytes) -> bytes:
    parts = [data[i:i + 60000] for i in range(0, len(data), 60000)]
    return b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in parts) + b"0\r\n\r\n"


def _put(port: int, path: str, body, headers: dict) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        conn.request("PUT", path, body, headers)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def _form(fields: dict, name: str, data: bytes) -> tuple[bytes, str]:
    """Un formulario con un archivo en ``files``, y su tipo."""
    parts = [f'--limite\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items()]
    parts.append(f'--limite\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n\r\n')
    return "".join(parts).encode() + data + b"\r\n--limite--\r\n", "multipart/form-data; boundary=limite"


def _post_form(port: int, path: str, client, fields: dict, name: str, headers: dict | None = None) -> int:
    body, kind = _form(fields, name, BODY)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        cookie = client.get_cookie("storageweb_session").value
        conn.request("POST", path, body, {"Content-Type": kind, "Cookie": f"storageweb_session={cookie}",
                                          **(headers or {})})
        return conn.getresponse().status
    finally:
        conn.close()


def _held(app) -> int:
    return receiving.receiving_of(app).held()


def _wait_for(what) -> None:
    deadline = time.monotonic() + 10
    while not what():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def _nothing_held(app) -> None:
    """El sitio se suelta justo después de contestar."""
    _wait_for(lambda: _held(app) == 0)


# --------------------------------------------------------------------------- sin recibir nada


@pytest.mark.parametrize(("method", "path"), [
    ("PUT", "/dav/home/a.bin"), ("PUT", "/api/uploads/" + "0" * 32), ("POST", "/api/v1/files/home/"),
    ("POST", "/upload/home/"), ("POST", "/login"), ("POST", "/s/nada/upload"), ("GET", "/login"), ("POST", "/nada")])
def test_whoever_has_not_signed_in_sends_nothing(server, app, method, path):
    port, _ = server
    answer = _only_headers(port, method, path, {"Content-Type": "multipart/form-data; boundary=x"})
    assert int(answer.split()[1]) in (302, 400, 401, 404, 405, 413), answer[:200]
    _nothing_held(app)


def test_the_answer_is_the_usual_one(server, app, home):
    port, ana = server
    (home / "carpeta").mkdir()
    assert b" 401 " in _only_headers(port, "PUT", "/dav/home/a.bin", {}).split(b"\r\n")[0]
    assert b"WWW-Authenticate: Basic" in _only_headers(port, "PUT", "/dav/home/a.bin", {}).replace(b"Www", b"WWW")
    for path, status in (("/dav/home/carpeta", 405), ("/dav/home/no/a.bin", 409), ("/dav/nada/a.bin", 404)):
        assert int(_only_headers(port, "PUT", path, ana).split()[1]) == status, path
    assert b" 412 " in _only_headers(port, "PUT", "/dav/home/a.bin", {**ana, "If-Match": '"x"'}).split(b"\r\n")[0]
    assert not list(home.glob("*.bin"))
    _nothing_held(app)


def test_what_does_not_fit_is_refused_before_it_arrives(server, app, home, monkeypatch):
    port, ana = server
    free = type("Usage", (), {"free": 100 * MB, "total": 1000 * MB, "used": 900 * MB})
    monkeypatch.setattr(receiving.shutil, "disk_usage", lambda _path: free)
    assert b" 507 " in _only_headers(port, "PUT", "/dav/home/a.bin", ana).split(b"\r\n")[0]
    with _open(port) as first:           # 20 MB de los 36 que se pueden usar, y no llega nada todavía
        first.sendall(_head("PUT", "/dav/home/b.bin", {**ana, "Content-Length": 20 * MB, "Expect": "100-continue"}))
        assert first.recv(99).startswith(b"HTTP/1.1 100")
        assert _held(app) == 20 * MB
        assert b" 503 " in _only_headers(port, "PUT", "/dav/home/c.bin", ana, 20 * MB).split(b"\r\n")[0]
    _nothing_held(app)   # se fue sin mandarlo: su sitio vuelve a estar libre
    assert _put(port, "/dav/home/c.bin", BODY, ana)[0] == 201


def test_too_large_for_the_settings(server, app, monkeypatch):
    port, ana = server
    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 2 * MB)
    receiving.receiving_of(app).max_bytes = 2 * MB
    assert b" 413 " in _only_headers(port, "PUT", "/dav/home/a.bin", ana, 5 * MB).split(b"\r\n")[0]


def test_a_form_that_uploads_nothing_has_a_limit(server):
    port, ana = server
    assert b" 413 " in _only_headers(port, "PROPFIND", "/dav/home/", ana, receiving.MAX_FORM_BYTES + 1).split(b"\r\n")[0]


def test_a_wrong_password_counts_once(server, app):
    port, _ = server
    from storageweb.web.context import get_db

    def failures() -> int:
        with app.app_context():
            return get_db().execute("SELECT COUNT(*) FROM login_failures WHERE key LIKE '%:user:%'").fetchone()[0]
    assert _put(port, "/dav/home/a.bin", b"poco", basic_auth("ana", tokens.PREFIX + "mala"))[0] == 401
    assert failures() == 1
    assert b" 401 " in _only_headers(port, "PUT", "/dav/home/a.bin", basic_auth("ana", tokens.PREFIX + "otra"))
    assert failures() == 2
    assert last_audit(app, "login_failed")["username"] == "ana"


# --------------------------------------------------------------------------- lo que se acepta


def test_what_is_accepted_arrives_whole(server, app, home):
    port, ana = server
    assert _put(port, "/dav/home/a.bin", BODY, ana)[0] == 201
    assert _put(port, "/dav/home/a.bin", BODY[:-1], ana)[0] == 204
    assert _put(port, "/dav/home/b.bin", iter([BODY[:MB], BODY[MB:]]), ana)[0] == 201
    assert _put(port, "/dav/home/c.txt", b"hola", ana)[0] == 201
    assert ((home / "a.bin").read_bytes(), (home / "b.bin").read_bytes()) == (BODY[:-1], BODY)
    _nothing_held(app)


def test_forms_from_the_web_and_from_a_link(server, app, home):
    """El token CSRF puede ir dentro del formulario, así que se mira al llegar; el de la cabecera, antes."""
    port, _ = server
    client, csrf = signed_in(app, create=False)
    assert _post_form(port, "/upload/home/", client, {"_csrf": csrf}, "a.bin") == 302
    assert _post_form(port, "/upload/home/", client, {}, "b.bin", {"X-CSRF-Token": csrf}) == 302
    assert _post_form(port, "/upload/home/", client, {"_csrf": "otro"}, "no.bin") == 400
    assert _post_form(port, "/upload/home/", client, {"_csrf": csrf}, "no.bin", {"X-CSRF-Token": "otro"}) == 400
    (home / "buzon").mkdir()
    update_settings(app, permissions={"user": {"upload": True, "download": True, "share_links": True}})
    made = client.post("/links", data={"address": "home", "path": "buzon", "mode": "upload"},
                       headers={"X-CSRF-Token": csrf, "Accept": "application/json"})
    link = "/s/" + made.get_json()["url"].rsplit("/s/", 1)[1]
    anyone = app.test_client()
    fields = {"_csrf": get_csrf(anyone, link)}
    assert _post_form(port, link + "/upload", anyone, fields, "c.bin") == 302
    assert (home / "a.bin").read_bytes() == (home / "b.bin").read_bytes() == (home / "buzon/c.bin").read_bytes() == BODY
    assert not (home / "no.bin").exists()
    _nothing_held(app)


def test_a_part_that_does_not_belong_is_refused_before_it_arrives(server, app, home):
    port, _ = server
    client, csrf = signed_in(app, create=False)
    made = client.post("/api/uploads", json={"address": "home", "path": "", "name": "a.bin", "size": len(BODY)},
                       headers={"X-CSRF-Token": csrf}).get_json()
    ask = {"X-CSRF-Token": csrf, "Cookie": f"storageweb_session={client.get_cookie('storageweb_session').value}"}
    part = f"/api/uploads/{made['upload_id']}?offset="
    assert b" 409 " in _only_headers(port, "PUT", part + "5", ask, 2 * MB).split(b"\r\n")[0]
    assert b" 400 " in _only_headers(port, "PUT", part + "0", ask, 9 * MB).split(b"\r\n")[0]
    assert _put(port, part + "0", BODY, ask)[0] == 200
    _nothing_held(app)


def test_whoever_waits_for_permission_gets_it_or_the_answer(server, home):
    port, ana = server
    for size in ({"Content-Length": len(BODY)}, {"Transfer-Encoding": "chunked"}):
        ask = {**size, "Expect": "100-continue", "Connection": "close"}
        with _open(port) as sock:
            sock.sendall(_head("PUT", "/dav/home/no.bin", ask))
            assert sock.recv(65536).startswith(b"HTTP/1.1 401")
        with _open(port) as sock:
            sock.sendall(_head("PUT", "/dav/home/si.bin", {**ana, **ask}))
            assert sock.recv(65536) == b"HTTP/1.1 100 Continue\r\n\r\n"
            sock.sendall(BODY if "Content-Length" in size else _chunked(BODY))
            assert int(_all(sock).split()[1]) in (201, 204)
        assert (home / "si.bin").read_bytes() == BODY
    assert not (home / "no.bin").exists()


def test_several_requests_in_one_connection_keep_their_order(server, home):
    port, ana = server
    get = _head("GET", "/healthz", {})
    put = _head("PUT", "/dav/home/a.bin", {**ana, "Content-Length": len(BODY)}) + BODY
    with _open(port) as sock:
        sock.sendall(get + put + _head("GET", "/healthz", {"Connection": "close"}))
        answers = re.findall(rb"HTTP/1\.1 (\d+)", _all(sock))
    assert [int(a) for a in answers] == [200, 201, 200]
    assert (home / "a.bin").read_bytes() == BODY
    refused = _head("PUT", "/dav/home/b.bin", {"Content-Length": len(BODY)}) + BODY
    with _open(port) as sock:            # la primera que se rechaza es la última: el resto no se sabe dónde empieza
        sock.sendall(get + refused + get)
        answers = re.findall(rb"HTTP/1\.1 (\d+)", _all(sock))
    assert [int(a) for a in answers] == [200, 401]


def test_whoever_keeps_sending_can_read_the_answer(server):
    """Sin esperar permiso: manda los 40 MB y lee la respuesta entera, no una conexión cortada."""
    port, _ = server
    with _open(port) as sock:
        sock.sendall(_head("PUT", "/dav/home/a.bin", {"Content-Length": 40 * MB}))
        for _i in range(40):
            sock.sendall(b"x" * MB)
        assert _all(sock).startswith(b"HTTP/1.1 401")


def test_a_chunked_body_is_refused_halfway(server, app):
    """Sin decir cuánto ocupa se pregunta en cuanto deja de ser poco."""
    port, _ = server
    with _open(port) as sock:
        sock.sendall(_head("PUT", "/dav/home/a.bin", {"Transfer-Encoding": "chunked"}) + _chunked(BODY * 3))
        assert _all(sock).startswith(b"HTTP/1.1 401")
    _nothing_held(app)


def test_a_chunked_body_cannot_pass_what_it_was_given(server, app, home, monkeypatch):
    port, ana = server
    free = type("Usage", (), {"free": 68 * MB, "total": 1000 * MB, "used": 932 * MB})     # 4 MB utilizables: 2 para él
    monkeypatch.setattr(receiving.shutil, "disk_usage", lambda _path: free)
    with _open(port) as sock:
        sock.sendall(_head("PUT", "/dav/home/a.bin", {**ana, "Transfer-Encoding": "chunked", "Expect": "100-continue"}))
        assert sock.recv(99).startswith(b"HTTP/1.1 100")
        try:
            sock.sendall(_chunked(BODY))
            assert _all(sock).startswith(b"HTTP/1.1 413")
        except ConnectionError:
            pass                         # Waitress cierra al pasarse: la respuesta puede no llegar
    _nothing_held(app)
    assert not (home / "a.bin").exists()


# --------------------------------------------------------------------------- el servidor sigue atendiendo


def test_a_slow_check_makes_nobody_else_wait(server, app, home, monkeypatch):
    port, ana = server
    release, accept = threading.Event(), receiving.Receiving.accept

    def slow(self, check, size, copies=1):
        release.wait(10)
        accept(self, check, size, copies)
    monkeypatch.setattr(receiving.Receiving, "accept", slow)
    with _open(port) as one, _open(port) as two:
        for name, sock in (("one", one), ("two", two)):
            sock.sendall(_head("PUT", f"/dav/home/{name}.bin", {**ana, "Content-Length": len(BODY),
                                                                "Connection": "close"}) + BODY[:1000])
        time.sleep(0.2)
        started = time.monotonic()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/healthz")
        assert conn.getresponse().status == 200
        conn.close()
        assert time.monotonic() - started < 1
        release.set()
        for sock in (one, two):
            sock.sendall(BODY[1000:])
            assert _all(sock).startswith(b"HTTP/1.1 201")
    assert (home / "one.bin").read_bytes() == (home / "two.bin").read_bytes() == BODY


def test_if_the_check_fails_the_request_decides(server, home, monkeypatch):
    port, ana = server

    def broken(*_args):
        raise RuntimeError("boom")
    monkeypatch.setattr(receiving, "ask", broken)
    assert _put(port, "/dav/home/a.bin", BODY, ana)[0] == 201
    assert _put(port, "/dav/home/b.bin", BODY, {})[0] == 401
    assert not (home / "b.bin").exists()


def test_everything_is_checked_again_when_it_arrives(server, app, home):
    """Entre la comprobación y el cuerpo le quitan el acceso: no se guarda."""
    port, ana = server
    with _open(port) as sock:
        sock.sendall(_head("PUT", "/dav/home/a.bin", {**ana, "Content-Length": len(BODY), "Expect": "100-continue",
                                                      "Connection": "close"}))
        assert sock.recv(99).startswith(b"HTTP/1.1 100")
        from storageweb.web.context import get_db
        with app.app_context():
            get_db().execute("UPDATE users SET enabled = 0")
            get_db().commit()
        sock.sendall(BODY)
        assert _all(sock).startswith(b"HTTP/1.1 401")
    assert not (home / "a.bin").exists()


def test_an_unknown_version_of_waitress_works_without_it(app, home, monkeypatch, caplog):
    home.mkdir(parents=True)
    add_user(app, "ana")
    monkeypatch.setattr(body_check, "NEEDED", {body_check.channel.HTTPChannel: ("gone",)})
    with serve_in_thread(app, **waitress_options(app.config["SW"]["server"])) as port:
        assert _put(port, "/dav/home/a.bin", BODY, basic_auth("ana", api_token(app, "ana")))[0] == 201
        assert _put(port, "/dav/home/b.bin", BODY, {})[0] == 401
    assert "HTTPChannel.gone" in caplog.text
    assert (home / "a.bin").read_bytes() == BODY
