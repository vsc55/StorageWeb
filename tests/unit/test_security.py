import os
import subprocess

import pytest

from storageweb.core import files as files_core
from storageweb.core import safe_paths
from storageweb.core.backends import LocalBackend
from storageweb.core.backends.smb import SMBBackend
from storageweb.core.safe_paths import (NameNotAllowed, PathError, check_short_names, resolve_entry, resolve_inside,
                                        safe_filename, safe_username_for_path)
from storageweb.web.guards import safe_next
from tests.fakes import FakeSMB


@pytest.mark.parametrize("raw, expected", [
    ("informe año.pdf", "informe año.pdf"),
    ("../../etc/passwd", "passwd"),
    ("C:\\Users\\x\\doc.txt", "doc.txt"),
    ("a<b>c:d|e?.txt", "a_b_c_d_e_.txt"),
    ("tab\there.txt", "tab_here.txt"),
    ("final. ", "final"),
    (".bashrc", ".bashrc"),
    ("e\u0301.txt", "\u00e9.txt"),  # normaliza a NFC
])
def test_safe_filename(raw, expected):
    assert safe_filename(raw) == expected


@pytest.mark.parametrize("raw", ["", ".", "..", "   ", "/", safe_paths.UPLOAD_TMP_PREFIX + "x.part"])
def test_safe_filename_rejects(raw):
    with pytest.raises(NameNotAllowed):
        safe_filename(raw)


def test_safe_filename_truncates_to_255_bytes_keeping_extension():
    name = safe_filename("ñ" * 300 + ".pdf")
    assert len(name.encode("utf-8")) <= 255
    assert name.endswith(".pdf")


def test_safe_filename_windows_reserved(monkeypatch):
    monkeypatch.setattr(safe_paths, "IS_WINDOWS", True)
    with pytest.raises(NameNotAllowed):
        safe_filename("CON.txt")
    assert safe_filename("CONSOLA.txt") == "CONSOLA.txt"


def test_safe_username_for_path():
    assert safe_username_for_path("Juan@Contoso.com") == "juan@contoso.com"
    assert safe_username_for_path("a/b\\c") == "a_b_c"
    with pytest.raises(NameNotAllowed):
        safe_username_for_path("..")


def test_resolve_inside_ok(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    assert resolve_inside(tmp_path, "a/b") == (tmp_path / "a" / "b").resolve()
    assert resolve_inside(tmp_path, "") == tmp_path.resolve()
    assert resolve_inside(tmp_path, "./a//b/") == (tmp_path / "a" / "b").resolve()


@pytest.mark.parametrize("sub", ["..", "a/../..", "../x", "a/../../x"])
def test_resolve_inside_rejects_dotdot(tmp_path, sub):
    (tmp_path / "a").mkdir()
    with pytest.raises(PathError):
        resolve_inside(tmp_path / "a", sub)


def test_resolve_inside_absolute_never_escapes(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    # Una ruta absoluta se rechaza (Windows, por la unidad) o se trata como relativa a base (POSIX)
    try:
        result = resolve_inside(base, str(tmp_path / "otro"))
    except PathError:
        return
    assert base.resolve() in result.parents


def _symlink(link, target, is_dir=False):
    try:
        os.symlink(target, link, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("El sistema no permite crear symlinks")


def test_resolve_inside_rejects_symlink_escape(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    (tmp_path / "secreto").mkdir()
    _symlink(base / "fuga", tmp_path / "secreto", is_dir=True)
    with pytest.raises(PathError):
        resolve_inside(base, "fuga")


def test_safe_next(app):
    with app.test_request_context():
        assert safe_next("/f/home/x") == "/f/home/x"
        for bad in ["//evil.com", "https://evil.com", "/\\evil.com", "", None, "javascript:alert(1)"]:
            assert safe_next(bad) == "/"


def test_resolve_entry(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "f.txt").write_text("x")
    assert resolve_entry(tmp_path, "a/f.txt") == tmp_path.resolve() / "a" / "f.txt"
    for bad in ["", "a/no-existe", "a/..", "../x"]:
        with pytest.raises(PathError):
            resolve_entry(tmp_path, bad)


def test_short_names_on_remote_windows(tmp_path):
    for name in ("SW-TRA~1", "INFORM~1.PDF", "abc~12"):
        with pytest.raises(PathError):
            check_short_names([name])
    check_short_names(["informe~final.pdf", "x~1.html", "nota~.txt"])
    (tmp_path / "smb" / "nas" / "files" / "base").mkdir(parents=True)
    smb = SMBBackend(FakeSMB(tmp_path / "smb"), "nas", "files", "base", tmp_path / "staging")
    with pytest.raises(PathError):
        smb.stat("SW-TRA~1/x.txt")
    disk = LocalBackend(tmp_path / "remoto", tmp_path / "staging")
    disk.windows_names = True                       # SFTP, FTP o WebDAV con «Servidor Windows»
    with pytest.raises(PathError):
        disk._clean("carpeta/INFORM~1.PDF")


def _link(target, link) -> bool:
    """Un enlace a una carpeta: symlink, o en Windows un junction (no pide permisos de administrador)."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        return subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                              capture_output=True, check=False).returncode == 0
    return False


def test_links_outside_the_root_are_not_listed_and_zip_goes_on(tmp_path):
    root_dir, outside = tmp_path / "raiz", tmp_path / "fuera"
    (root_dir / "dentro").mkdir(parents=True)
    outside.mkdir()
    (outside / "clave.txt").write_text("SECRETO")
    (root_dir / "a.txt").write_text("a")
    if not _link(outside, root_dir / "atajo") or not _link(root_dir / "dentro", root_dir / "interno"):
        pytest.skip("El sistema no deja crear enlaces")
    backend = LocalBackend(root_dir, tmp_path / "staging")
    names = sorted(e.name for e in backend.listdir(""))
    assert "atajo" not in names and "interno" in names           # el que se queda dentro, sí
    root = {"address": "r", "key": "r", "label": "R", "backend": backend, "path": root_dir, "permissions": frozenset()}
    cfg = {"storage": {"show_dotfiles": True, "hidden_patterns": []}}
    data = b"".join(files_core.zip_stream(cfg, [(root, "")]))   # antes se cortaba a medias
    assert b"a.txt" in data and b"SECRETO" not in data


def test_the_whole_listing_does_not_leave_the_root_by_a_link(tmp_path):
    """``LocalBackend.walk`` no resuelve cada subcarpeta: los enlaces sí, también muy adentro."""
    root_dir, outside = tmp_path / "raiz", tmp_path / "fuera"
    (root_dir / "a" / "b").mkdir(parents=True)
    (root_dir / "z").mkdir()
    (root_dir / "z" / "uno.txt").write_text("1")
    (outside / "mas").mkdir(parents=True)
    (outside / "mas" / "clave.txt").write_text("SECRETO")
    deep = root_dir / "a" / "b"
    if not _link(outside, deep / "atajo") or not _link(root_dir / "z", deep / "interno"):
        pytest.skip("El sistema no deja crear enlaces")
    backend = LocalBackend(root_dir, tmp_path / "staging")
    assert sorted(rel for rel, _entry in backend.walk("", lambda rel, entry: True)) == [
        "a", "a/b", "a/b/interno", "a/b/interno/uno.txt", "z", "z/uno.txt"]
    # Lo que no se quiere, fuera con todo lo suyo
    assert sorted(rel for rel, _entry in backend.walk("", lambda rel, entry: rel != "a")) == ["z", "z/uno.txt"]
    with pytest.raises(PathError):
        list(backend.walk("../fuera", lambda rel, entry: True))
