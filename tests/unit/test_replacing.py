"""Sustituir un archivo o una carpeta sin perder lo que había: un corte en cualquier paso deja lo de antes entero, en
cada tipo de almacenamiento (``Backend.store``, ``Backend.replace`` y ``files.place``)."""
from __future__ import annotations

import pytest

from storageweb.core import backends
from storageweb.core.backends import base
from storageweb.core.backends.ftp import FTPBackend, FTPConnector
from storageweb.core.backends.sftp import SFTPBackend
from storageweb.core.backends.smb import SMBBackend
from storageweb.core.backends.webdav import WebDAVBackend, WebDAVError
from storageweb.core.files import place

from tests.fakes import FakeFTP, FakeSFTP, FakeSFTPSession, FakeSMB, fake_webdav_client
from tests.unit.test_backends import backend  # noqa: F401 (la misma batería de almacenamientos)

STAGED = ["smb", "sftp", "sftp-old", "ftp", "ftp-windows", "webdav"]


@pytest.fixture(params=STAGED)
def staged(request, tmp_path, monkeypatch):
    """Los que escriben con otro nombre y renombran, también donde renombrar no sustituye."""
    remote, staging = tmp_path / "remote", tmp_path / "staging"
    (remote / "nas" / "files").mkdir(parents=True)
    kind = request.param
    if kind == "smb":
        made = SMBBackend(FakeSMB(remote), "nas", "files", "", staging)
    elif kind.startswith("sftp"):
        monkeypatch.setattr(FakeSFTP, "has_posix_rename", kind == "sftp")
        made = SFTPBackend(FakeSFTPSession(remote), "/base", staging)
    elif kind.startswith("ftp"):
        monkeypatch.setattr(FakeFTP, "renames_over", kind == "ftp")
        made = FTPBackend(FTPConnector({"host": "ftp", "tls": False}, ftp_class=FakeFTP(remote)), "/base", staging)
    else:
        made = WebDAVBackend(fake_webdav_client(remote, {"url": "https://nas.example/dav/"}), "base", staging)
    made.ensure_root()
    return made


def _put(where, rel: str, text: str) -> None:
    path = where.staging_file("")
    path.write_text(text)
    where.save(path, rel)


def _read(where, rel: str) -> str:
    return backends.read_at(where, rel).decode()


def _names(where, rel: str = "") -> list[str]:
    return sorted(e.name for e in where.listdir(rel))


def _root(where, key: str = "one") -> dict:
    return {"key": key, "backend": where}


def test_a_cut_while_sending_leaves_the_file_as_it_was(staged, monkeypatch):
    _put(staged, "a.txt", "el de antes")

    def cut(local, rel):
        send(local, rel)
        raise backends.BackendError("la conexión se cortó")
    send = staged._send
    monkeypatch.setattr(staged, "_send", cut)
    path = staged.staging_file("")
    path.write_text("a medias")
    for rel in ("a.txt", "nuevo.txt"):
        with pytest.raises(backends.BackendError):
            staged.save(path, rel)
    assert _read(staged, "a.txt") == "el de antes" and _names(staged) == ["a.txt"]
    assert path.read_text() == "a medias"          # lo local no se pierde: quien llama decide


def test_a_file_is_replaced_and_nothing_is_left(staged):
    _put(staged, "a.txt", "uno")
    _put(staged, "a.txt", "dos")
    assert _read(staged, "a.txt") == "dos" and _names(staged) == ["a.txt"]


def test_a_failure_while_swapping_puts_the_old_one_back(staged):
    _put(staged, "a.txt", "el de antes")
    _put(staged, "b.txt", "el nuevo")

    def rename(old, new):
        if old == "b.txt":
            raise backends.BackendError("sin permiso")
        staged.move(old, new)
    with pytest.raises(backends.BackendError, match="sin permiso"):
        staged._swap("b.txt", "a.txt", rename)
    assert _read(staged, "a.txt") == "el de antes" and _names(staged) == ["a.txt", "b.txt"]


def test_nextcloud_is_written_directly(tmp_path):
    """Ya guarda sin cortes, y moviendo encima se perderían las versiones y los enlaces de ese archivo."""
    (tmp_path / "remote").mkdir()
    client = fake_webdav_client(tmp_path / "remote")
    made = WebDAVBackend(client, "", tmp_path / "staging")
    client.requests.clear()
    _put(made, "a.txt", "hola")
    assert [m for m, _url in client.requests if m != "PROPFIND"] == ["PUT"]


def test_a_server_that_refuses_the_temporary_name_is_written_directly(tmp_path, monkeypatch):
    """Otro StorageWeb: ese nombre es suyo también. Se prueba una vez y no más."""
    (tmp_path / "remote").mkdir()
    client = fake_webdav_client(tmp_path / "remote", {"url": "https://other.example/dav/home/"})
    send = client.send

    def refuse(method, url, *args, **kwargs):
        if method == "PUT" and ".sw-upload-" in url:
            tried.append(url)
            raise WebDAVError(403)
        return send(method, url, *args, **kwargs)
    tried = []
    monkeypatch.setattr(client, "send", refuse)
    made = WebDAVBackend(client, "", tmp_path / "staging")
    for text in ("uno", "dos"):
        _put(made, "a.txt", text)
        assert _read(made, "a.txt") == text
    assert len(tried) == 1


def test_replace(backend):  # noqa: F811
    backend.ensure_root()
    backend.mkdir("d")
    _put(backend, "a.txt", "nuevo")
    _put(backend, "d/b.txt", "viejo")
    assert backend.replace("a.txt", "d/b.txt") == "d/b.txt"
    assert _read(backend, "d/b.txt") == "nuevo" and _names(backend) == ["d"] and _names(backend, "d") == ["b.txt"]
    with pytest.raises(FileNotFoundError):
        backend.replace("a.txt", "d/b.txt")
    with pytest.raises(FileExistsError):
        backend.replace("d/b.txt", "d")


@pytest.mark.parametrize("move", [False, True])
@pytest.mark.parametrize("other", [False, True])          # a otra carpeta de StorageWeb, o en la misma
@pytest.mark.parametrize("source", ["file", "folder"])
@pytest.mark.parametrize("target", ["file", "folder"])
def test_place_over(backend, move, other, source, target):  # noqa: F811
    src, dst = _fill(backend, source, target)
    place(_root(backend), src, _root(backend, "two" if other else "one"), dst, move=move, existing=backend.stat(dst))
    assert _read(backend, dst if source == "file" else f"{dst}/x.txt") == "nuevo"
    assert backend.exists(src) is not move
    assert _names(backend) == sorted([dst] if move else [src, dst])


@pytest.mark.parametrize("source,target", [("file", "file"), ("folder", "folder"), ("file", "folder")])
def test_a_copy_that_fails_leaves_the_destination(backend, monkeypatch, source, target):  # noqa: F811
    src, dst = _fill(backend, source, target)
    before = _names(backend)

    def cut(*_args):
        raise backends.BackendError("la conexión se cortó")
    monkeypatch.setattr(base, "download_to", cut)
    for move in (False, True):
        with pytest.raises(backends.BackendError):
            place(_root(backend), src, _root(backend, "two"), dst, move=move, existing=backend.stat(dst))
        assert _names(backend) == before
        assert _read(backend, dst if target == "file" else f"{dst}/old.txt") == "viejo"
        assert _read(backend, src if source == "file" else f"{src}/x.txt") == "nuevo"


def test_what_was_there_goes_to_the_trash_after_copying(backend, monkeypatch):  # noqa: F811
    src, dst = _fill(backend, "folder", "folder")
    seen, copied = [], []
    copy = backends.copy_between

    def noted(*args):
        copy(*args)
        copied.append(args[3])
    monkeypatch.setattr(backends, "copy_between", noted)

    def retire(rel):
        seen.append(rel)
        assert len(copied) == 1                   # la copia ya está al lado, entera
        backend.delete(rel)
    place(_root(backend), src, _root(backend, "two"), dst, move=False, existing=backend.stat(dst), retire=retire)
    assert seen == [dst] and _read(backend, f"{dst}/x.txt") == "nuevo" and len(_names(backend)) == 2


def _fill(where, source: str, target: str) -> tuple[str, str]:
    """Algo nuevo y algo viejo, archivo o carpeta. Los nombres, los mismos en todos."""
    where.ensure_root()
    if source == "file":
        _put(where, "src", "nuevo")
    else:
        where.mkdir("src")
        _put(where, "src/x.txt", "nuevo")
    if target == "file":
        _put(where, "dst", "viejo")
    else:
        where.mkdir("dst")
        _put(where, "dst/old.txt", "viejo")
    return "src", "dst"
