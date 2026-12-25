"""Recorrido de rutas y nombres especiales de Windows en la web, la API v1 y WebDAV."""
from __future__ import annotations

import io
import os
import subprocess

import pytest

from tests.helpers import update_settings

WIN = os.name == "nt"

# Rutas que intentan salir de la home de luis hacia la de ana (data/homes/ana/secreto.txt)
ESCAPES = [
    "../ana/secreto.txt",
    "..%2fana%2fsecreto.txt",
    "%2e%2e/ana/secreto.txt",
    "%2e%2e%2fana%2fsecreto.txt",
    "..%5cana%5csecreto.txt",
    "..\\ana\\secreto.txt",
    "a/../../ana/secreto.txt",
    "./../ana/secreto.txt",
    "%252e%252e/ana/secreto.txt",
]


def _abs_variants(world):
    target = str(world.home("ana") / "secreto.txt")
    fwd = target.replace("\\", "/")
    raw = [target, fwd, "/" + fwd, "//localhost/" + fwd.replace(":", "$"), "\\\\?\\" + target,
           "\\\\.\\" + target, "file:///" + fwd]
    return [v.replace("?", "%3F").replace("#", "%23") for v in raw]


def test_web_traversal(world):
    luis, _ = world.client("luis")
    for raw in ESCAPES + _abs_variants(world):
        for prefix in ("/download/home/", "/view/home/", "/inline/home/", "/f/home/", "/zip/home/"):
            r = luis.get(prefix + raw)
            assert r.status_code in (400, 403, 404, 301, 308), (prefix, raw, r.status_code)
            assert b"ANA-SECRETO" not in r.data, (prefix, raw)


def test_api_v1_traversal(world):
    c = world.app.test_client()
    h = world.token("luis")
    for raw in ESCAPES + _abs_variants(world):
        for prefix in ("/api/v1/content/home/", "/api/v1/files/home/", "/api/v1/zip/home/"):
            r = c.get(prefix + raw, headers=h)
            assert r.status_code in (400, 403, 404, 301, 308), (prefix, raw, r.status_code)
            assert b"ANA-SECRETO" not in r.data
        r = c.put("/api/v1/content/home/" + raw, data=b"pwned", headers=h)
        assert r.status_code in (400, 403, 404, 405, 308, 409), (raw, r.status_code)
    assert (world.home("ana") / "secreto.txt").read_text() == "ANA-SECRETO"
    assert sorted(p.name for p in world.home("ana").iterdir()) == ["docs", "secreto.txt"]


def test_dav_traversal(world):
    c = world.app.test_client()
    h = world.dav("luis")
    for raw in ESCAPES + _abs_variants(world):
        r = c.get("/dav/home/" + raw, headers=h)
        assert r.status_code in (400, 403, 404, 301, 308), (raw, r.status_code)
        assert b"ANA-SECRETO" not in r.data
        r = c.put("/dav/home/" + raw, data=b"pwned", headers=h)
        assert r.status_code in (400, 403, 404, 405, 409, 308), (raw, r.status_code)
    assert (world.home("ana") / "secreto.txt").read_text() == "ANA-SECRETO"


def test_upload_filenames_cannot_escape(world):
    luis, tok = world.client("luis")
    names = ["../ana/x.txt", "..\\..\\ana\\x.txt", "C:\\x.txt", "/etc/x.txt", ".sw-trash", ".SW-TRASH",
             ".sw-upload-abc.part", "CON", "nul.txt", "a.txt::$DATA", "a.txt.", "a.txt "]
    for name in names:
        luis.post("/upload/home/", data={"_csrf": tok, "files": (io.BytesIO(b"pwned"), name)},
                  content_type="multipart/form-data")
    assert sorted(p.name for p in world.home("ana").iterdir()) == ["docs", "secreto.txt"]
    created = sorted(p.name for p in world.home("luis").iterdir())
    bad_names = [".sw-trash", ".SW-TRASH", "a.txt::$DATA"]
    if WIN:
        # Nombres de dispositivo y puntos o espacios al final: solo se rechazan en un servidor Windows
        # (security.windows_reserved); en Linux y macOS son nombres de archivo normales e inofensivos
        bad_names += ["CON", "nul.txt", "a.txt.", "a.txt "]
    for bad in bad_names:
        assert bad not in created, created
    # Subida por partes con nombre/carpetas malos
    for body in ({"address": "home", "path": "../ana", "name": "x.txt", "size": 1},
                 {"address": "home", "path": "", "name": "x.txt", "size": 1, "subpath": "../../ana"},
                 {"address": "home", "path": "", "name": "x.txt", "size": 1, "subpath": ".sw-trash"},
                 {"address": "home", "path": ".sw-trash", "name": "x.txt", "size": 1}):
        r = luis.post("/api/uploads", json=body, headers={"X-CSRF-Token": tok})
        assert r.status_code in (400, 404), (body, r.status_code)
    assert sorted(p.name for p in world.home("ana").iterdir()) == ["docs", "secreto.txt"]


def test_internal_trash_dir_not_reachable(world):
    """``.sw-trash`` (también en mayúsculas o como 8.3) nunca se abre."""
    ana, tok = world.client("ana")
    assert ana.post("/delete/home/secreto.txt", data={"_csrf": tok}).status_code == 302
    trash_dir = world.home("ana") / ".sw-trash"
    assert trash_dir.is_dir()
    inner = next(trash_dir.rglob("secreto.txt"))
    rel = inner.relative_to(world.home("ana")).as_posix()
    variants = [rel, rel.replace(".sw-trash", ".SW-TRASH"), rel.replace(".sw-trash", ".Sw-Trash")]
    if WIN:
        variants += [rel.replace(".sw-trash", ".sw-trash."), rel.replace(".sw-trash", ".sw-trash "),
                     rel.replace(".sw-trash", "SW-TRA~1")]
        out = subprocess.run(["cmd", "/c", "dir", "/x", "/a", str(world.home("ana"))], capture_output=True,
                             encoding="oem").stdout
        short = [tok_ for line in out.splitlines() if ".sw-trash" in line for tok_ in line.split()
                 if "~" in tok_]
        variants += [rel.replace(".sw-trash", s) for s in short]
    h = world.token("ana")
    dav = world.dav("ana")
    c = world.app.test_client()
    for v in variants:
        for url, headers in ((f"/download/home/{v}", {}), (f"/view/home/{v}", {}), (f"/f/home/{v}", {}),
                             (f"/api/v1/content/home/{v}", h), (f"/dav/home/{v}", dav)):
            client = c if headers else ana
            r = client.get(url, headers=headers)
            assert r.status_code in (400, 403, 404), (url, r.status_code)
            assert b"ANA-SECRETO" not in r.data
    # Crear algo dentro
    assert c.put("/dav/home/.SW-TRASH/x.txt", data=b"x", headers=dav).status_code in (403, 404, 409)
    r = ana.post("/mkdir/home/", data={"_csrf": tok, "name": ".SW-TRASH"})
    assert not (world.home("ana") / ".SW-TRASH" / "x.txt").exists()


@pytest.mark.skipif(not WIN, reason="nombres especiales de Windows")
def test_windows_special_names_bypass_hidden(world):
    """``storage.hidden_patterns`` no se salta con flujos NTFS, punto/espacio final, 8.3 ni dispositivos."""
    update_settings(world.app, storage={"hidden_patterns": ["secreto.txt"]})
    ana, _ = world.client("ana")
    assert ana.get("/download/home/secreto.txt").status_code == 404
    out = subprocess.run(["cmd", "/c", "dir", "/x", str(world.home("ana"))], capture_output=True, encoding="oem").stdout
    shorts = [t for line in out.splitlines() if "secreto.txt" in line for t in line.split() if "~" in t]
    variants = ["secreto.txt.", "secreto.txt ", "secreto.txt::$DATA", "secreto.txt:$DATA", "SECRETO.TXT",
                "secreto.txt...", "secreto.txt. .", *shorts]
    h = world.token("ana")
    dav = world.dav("ana")
    c = world.app.test_client()
    for v in variants:
        for url, headers in ((f"/download/home/{v}", None), (f"/api/v1/content/home/{v}", h),
                             (f"/dav/home/{v}", dav)):
            r = (ana.get(url) if headers is None else c.get(url, headers=headers))
            assert r.status_code in (400, 404), (url, r.status_code)
            assert b"ANA-SECRETO" not in r.data
    for dev in ("CON", "NUL", "con.txt", "COM1", "LPT1.log", "CONIN$"):
        r = c.get(f"/dav/home/{dev}", headers=dav)
        assert r.status_code in (400, 404), (dev, r.status_code)


@pytest.mark.skipif(not WIN, reason="junctions de Windows (mklink /J sin administrador)")
def test_junction_inside_home_to_other_home(world):
    """Un *junction* creado fuera de StorageWeb dentro de la home de luis, apuntando a la de ana: no da acceso."""
    link = world.home("luis") / "puente"
    out = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(world.home("ana"))],
                         capture_output=True, encoding="oem")
    if out.returncode != 0:
        pytest.skip(f"no se pudo crear el junction: {out.stderr or out.stdout}")
    try:
        luis, tok = world.client("luis")
        r = luis.get("/f/home/")
        assert "puente" not in r.get_data(as_text=True)
        for url in ("/download/home/puente/secreto.txt", "/view/home/puente/secreto.txt", "/f/home/puente/",
                    "/zip/home/puente"):
            r = luis.get(url)
            assert r.status_code == 404 and b"ANA-SECRETO" not in r.data, (url, r.status_code)
        z = luis.get("/zip/home/")
        assert b"ANA-SECRETO" not in z.data and b"secreto.txt" not in z.data
        c = world.app.test_client()
        assert c.get("/api/v1/content/home/puente/secreto.txt", headers=world.token("luis")).status_code == 404
        assert c.get("/dav/home/puente/secreto.txt", headers=world.dav("luis")).status_code == 404
        assert c.put("/dav/home/puente/nuevo.txt", data=b"x", headers=world.dav("luis")).status_code in (403, 404, 409)
        # Borrar el junction (a la papelera y para siempre) no toca lo de ana
        luis.post("/delete/home/puente", data={"_csrf": tok})
        luis.post("/delete/home/puente", data={"_csrf": tok, "forever": "1"})
        assert (world.home("ana") / "secreto.txt").read_text() == "ANA-SECRETO"
        assert not (world.home("ana") / "nuevo.txt").exists()
    finally:
        if link.exists() or os.path.lexists(link):
            os.rmdir(link)
    assert (world.home("ana") / "secreto.txt").read_text() == "ANA-SECRETO"


@pytest.mark.skipif(not WIN, reason="junctions de Windows")
def test_junction_in_deleted_folder_then_purge(world):
    """Una carpeta con un junction dentro se borra (papelera) y luego se vacía: el destino del junction sigue."""
    folder = world.home("luis") / "carpeta"
    folder.mkdir()
    link = folder / "puente"
    out = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(world.home("ana"))],
                         capture_output=True, encoding="oem")
    if out.returncode != 0:
        pytest.skip("no se pudo crear el junction")
    luis, tok = world.client("luis")
    assert luis.post("/delete/home/carpeta", data={"_csrf": tok}).status_code == 302
    from storageweb.web.context import get_db
    with world.app.app_context():
        uid = get_db().execute("SELECT uid FROM trash_items WHERE rel='carpeta'").fetchone()["uid"]
    # Descargar sin restaurar: el ZIP no trae lo de ana
    z = luis.get(f"/trash/{uid}/download")
    assert b"ANA-SECRETO" not in z.data
    assert luis.get(f"/trash/{uid}/download?path=puente/secreto.txt").status_code == 404
    luis.post(f"/trash/{uid}/purge", data={"_csrf": tok})
    assert (world.home("ana") / "secreto.txt").read_text() == "ANA-SECRETO"
    assert (world.home("ana") / "docs" / "nota.md").exists()


@pytest.mark.skipif(not WIN, reason="nombres cortos 8.3 de Windows")
def test_short_83_names_do_not_bypass_hidden(world):
    """Un nombre largo oculto (``storage.hidden_patterns``) pedido por su nombre corto 8.3 (``INFORM~1.TXT``)."""
    long_name = "informe-confidencial.txt"
    (world.home("ana") / long_name).write_text("ANA-SECRETO", encoding="utf-8")
    update_settings(world.app, storage={"hidden_patterns": [long_name]})
    out = subprocess.run(["cmd", "/c", "dir", "/x", str(world.home("ana"))], capture_output=True, encoding="oem").stdout
    shorts = [t for line in out.splitlines() if long_name in line for t in line.split() if "~" in t]
    if not shorts:
        pytest.skip("el volumen no genera nombres 8.3")
    ana, _ = world.client("ana")
    c = world.app.test_client()
    for s in shorts:
        for r in (ana.get(f"/download/home/{s}"), ana.get(f"/view/home/{s}"),
                  c.get(f"/api/v1/content/home/{s}", headers=world.token("ana")),
                  c.get(f"/dav/home/{s}", headers=world.dav("ana"))):
            assert r.status_code == 404 and b"ANA-SECRETO" not in r.data, (s, r.status_code)
