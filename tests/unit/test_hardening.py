"""Endurecimientos de la auditoría de seguridad: CSV sin fórmulas, XML sin DTD, cabeceras de proxy solo de proxies
de confianza, nombres cortos 8.3 en servidores Windows remotos y enlaces que salen de la carpeta."""
import os
import subprocess
import xml.etree.ElementTree as ET

import pytest

from storageweb import xmlsafe
from storageweb.core import files as files_core
from storageweb.core.backends import LocalBackend
from storageweb.core.backends.smb import SMBBackend
from storageweb.core.security import PathError, check_short_names
from storageweb.text import csv_cell
from storageweb.web.proxy import TrustedProxyFix

from tests.fakes import FakeSMB


def test_csv_cells_never_start_a_formula():
    for evil in ("=HYPERLINK(\"https://evil/\")", "+1", "-1+cmd|' /C calc'!A0", "@SUM(1)", "\tx", "\rx"):
        assert csv_cell(evil).startswith("'")
    assert csv_cell("ana") == "ana" and csv_cell(5) == 5 and csv_cell("") == ""


BOMB = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE d [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]>'
        '<d:multistatus xmlns:d="DAV:"><d:response><d:href>&b;</d:href></d:response></d:multistatus>')


def test_xml_without_dtd_in_any_encoding():
    for data in (BOMB.encode("utf-16"), BOMB.replace("UTF-16", "UTF-8").encode(), b"<a><b></a>"):
        with pytest.raises(ET.ParseError):
            xmlsafe.parse(data)
    assert xmlsafe.parse('<?xml version="1.0" encoding="UTF-16"?><a x="1"/>'.encode("utf-16")).get("x") == "1"
    from storageweb.core.backends.webdav import _parse_multistatus      # el cliente de las ubicaciones WebDAV
    with pytest.raises(ET.ParseError):
        _parse_multistatus(BOMB.encode("utf-16"))


def _forwarded_app():
    seen = {}

    def app(environ, start_response):
        seen.update(addr=environ.get("REMOTE_ADDR"), proto=environ.get("wsgi.url_scheme"),
                    xff=environ.get("HTTP_X_FORWARDED_FOR"))
        start_response("200 OK", [])
        return [b""]
    return app, seen


@pytest.mark.parametrize("peer, trusted", [("127.0.0.1", True), ("10.1.2.3", True), ("::ffff:192.168.1.5", True),
                                           ("::1", True), ("203.0.113.5", False), ("2001:db8::1", False)])
def test_forwarded_headers_only_from_trusted_proxies(peer, trusted):
    inner, seen = _forwarded_app()
    app = TrustedProxyFix(inner, 1, ["127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                     "fc00::/7"])
    environ = {"REMOTE_ADDR": peer, "REQUEST_METHOD": "GET", "PATH_INFO": "/", "SERVER_NAME": "x", "SERVER_PORT": "80",
               "wsgi.url_scheme": "http", "HTTP_X_FORWARDED_FOR": "127.0.0.1", "HTTP_X_FORWARDED_PROTO": "https"}
    app(environ, lambda *a: None)
    if trusted:
        assert seen["addr"] == "127.0.0.1" and seen["proto"] == "https"
    else:   # quien llega directo no puede decir que es el propio servidor
        assert seen["addr"] == peer and seen["proto"] == "http" and seen["xff"] is None


def test_trusted_proxies_are_validated(tmp_path):
    from storageweb.settings.errors import ConfigError
    from storageweb.settings.loader import normalize
    with pytest.raises(ConfigError) as err:
        normalize({"network": {"trusted_proxies": ["no-es-una-red"]}}, tmp_path / "config.json")
    assert err.value.field == "network.trusted_proxies"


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
    root = {"name": "r", "label": "R", "backend": backend, "path": root_dir, "permissions": frozenset()}
    cfg = {"storage": {"show_hidden": True, "hidden": []}}
    data = b"".join(files_core.zip_stream(cfg, [(root, "")]))   # antes se cortaba a medias
    assert b"a.txt" in data and b"SECRETO" not in data


def test_an_admin_acting_with_a_file_token_keeps_its_files_but_not_the_administration(db_conn):
    """``permissions.without_admin``: con un token de lectura o escritura, la cuenta de un admin conserva sus permisos
    sobre los archivos (y sus carpetas), pero no los poderes de administrador; ``tokens.administers`` dice cuándo
    un token sí los da."""
    from storageweb.core import tokens
    from storageweb.core.permissions import WithoutAdmin, is_admin, permissions_for, without_admin
    from storageweb.db.repositories import users
    from storageweb.settings.defaults import PERMISSIONS

    admin = users.get_by_id(db_conn, users.create(db_conn, username="root", source="local", role="admin"))
    person = users.get_by_id(db_conn, users.create(db_conn, username="ana", source="local"))
    acting = without_admin(admin)
    assert isinstance(acting, WithoutAdmin) and not is_admin(acting) and is_admin(admin)
    # todos los de los archivos (los que solo da un rol, como el de cuarentena, no: ser administrador no los da)
    assert permissions_for(acting, {}) == frozenset(PERMISSIONS) - {"quarantine"} and acting["username"] == "root"
    assert without_admin(person) is person and without_admin(acting) is acting and without_admin(None) is None
    on, off = {"security": {"admin_tokens": True}}, {"security": {"admin_tokens": False}}
    assert tokens.administers(on, {"scope": "admin"}) and not tokens.administers(off, {"scope": "admin"})
    assert not tokens.administers(on, {"scope": "write"}) and not tokens.administers(on, None)


def test_being_an_admin_does_not_give_the_quarantine_permission_a_group_role_does():
    """Integridad: descargar lo que está en cuarentena no viene con ser administrador (BY_ROLE_ONLY); lo da un rol que
    lo lleve en uno de sus grupos, y a quien no es administrador no le sirve (integrity.can_analyse)."""
    from storageweb.core import integrity
    from storageweb.core.permissions import permissions_for
    cfg = {"roles": {"quarantine": {"label": "Analista", "permissions": ["quarantine"]}},
           "group_roles": {"g-analistas": "quarantine"}, "permissions": {"user": {}}}
    admin = {"role": "admin", "groups": "", "username": "root"}
    analyst = {"role": "admin", "groups": "g-analistas", "username": "ana"}
    user = {"role": "user", "groups": "g-analistas", "username": "pepe"}
    assert "quarantine" not in permissions_for(admin, cfg) and not integrity.can_analyse(cfg, admin)
    assert "quarantine" in permissions_for(analyst, cfg) and integrity.can_analyse(cfg, analyst)
    assert not integrity.can_analyse(cfg, user)
