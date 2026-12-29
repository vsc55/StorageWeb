"""Unidad de red (WebDAV en /dav/): autenticación, permisos, métodos y compatibilidad con un cliente real.

El último test usa el backend WebDAV de StorageWeb (el que conecta ubicaciones externas) como cliente
contra este servidor y le pasa la misma batería que a los demás almacenamientos.
"""
import io
import re

import pytest

from storageweb.core import shares as share_core
from storageweb.core.backends.local import LocalBackend
from storageweb.core.storage import listing
from storageweb.db.repositories import audit
from storageweb.settings.errors import ConfigError
from storageweb.settings.loader import normalize
from storageweb.web.context import get_db

from tests.helpers import S, PASSWORD, add_user, signed_in, api_token, basic_auth, update_settings

PROPFIND = b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:allprop/></d:propfind>'


@pytest.fixture
def dav(make_app, tmp_path):
    shared = tmp_path / "compartida"
    shared.mkdir()
    (shared / "leeme.txt").write_bytes(b"compartido")
    app = make_app({"storage": {"shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"]},
        {"uid": S("lectura"), "address": "lectura", "path": str(tmp_path / "ro"), "users": ["*"], "read_only": True},
    ], "create_shares": True}})
    add_user(app, "ana")
    client = app.test_client()
    headers = basic_auth("ana", api_token(app, "ana"))

    def call(method, path, data=b"", extra=None, **kw):
        return client.open(path, method=method, data=data, headers={**headers, **(extra or {})}, **kw)
    return app, client, call, tmp_path


def test_auth(dav):
    app, client, call, _tmp = dav
    resp = client.open("/dav/", method="PROPFIND")
    assert resp.status_code == 401 and resp.headers["WWW-Authenticate"].startswith("Basic")
    assert client.open("/dav/", method="OPTIONS").headers["DAV"] == "1"
    assert "DAV" in client.open("/", method="OPTIONS").headers  # Windows pregunta antes en la raíz del sitio
    # La contraseña de la cuenta no vale por defecto; un token de otro usuario tampoco
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD)).status_code == 401
    add_user(app, "beto")
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", api_token(app, "beto"))).status_code == 401
    with app.app_context():
        assert audit.recent(get_db(), 1)[0]["detail"] == "reason=token_invalid via=webdav"
    # Con «Bearer» también (rclone, scripts) y la cookie del navegador no sirve aquí
    plain = api_token(app, "ana")
    assert client.open("/dav/", method="PROPFIND", headers={"Authorization": f"Bearer {plain}"}).status_code == 207
    from tests.helpers import login
    browser = app.test_client()
    login(browser, "ana")
    assert browser.open("/dav/", method="PROPFIND").status_code == 401
    assert call("PROPFIND", "/dav/", PROPFIND, {"Depth": "1"}).status_code == 207


def _paths(resp) -> list[str]:
    return re.findall(r"<d:href>([^<]+)</d:href>", resp.get_data(as_text=True))


def test_a_folder_with_everything_inside(dav):
    """``Depth: infinity``: todo lo de dentro de una vez, igual que carpeta a carpeta, y 412 si nada ha cambiado."""
    app, _client, call, tmp = dav
    update_settings(app, storage={"hidden_patterns": ["*.secreto"]})
    folder = tmp / "compartida"
    for rel in ("a/b/c.txt", "a/.punto", "a/x.secreto", "z.txt"):
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(rel)
    whole = call("PROPFIND", "/dav/equipo/", b"", {"Depth": "infinity"})
    assert whole.status_code == 207
    one_by_one, pending = ["/dav/equipo/"], ["/dav/equipo/"]
    while pending:
        inside = _paths(call("PROPFIND", pending.pop(), b"", {"Depth": "1"}))[1:]
        one_by_one += inside
        pending += [p for p in inside if p.endswith("/")]
    assert sorted(_paths(whole)) == sorted(one_by_one) and "/dav/equipo/a/b/c.txt" in one_by_one
    assert "/dav/equipo/a/.punto" in one_by_one and "secreto" not in whole.get_data(as_text=True)
    # Con la versión de antes: nada que mandar; al cambiar algo muy adentro, entera otra vez
    known = {"Depth": "infinity", "If-None-Match": whole.headers["ETag"]}
    same = call("PROPFIND", "/dav/equipo/", b"", known)
    assert (same.status_code, same.data, same.headers["ETag"]) == (412, b"", whole.headers["ETag"])
    (folder / "a" / "b" / "c.txt").write_text("otro contenido")
    assert call("PROPFIND", "/dav/equipo/", b"", known).status_code == 207
    # Solo una subcarpeta, y un archivo suelto
    inner = call("PROPFIND", "/dav/equipo/a/b/", b"", {"Depth": "infinity"})
    assert _paths(inner) == ["/dav/equipo/a/b/", "/dav/equipo/a/b/c.txt"]
    assert _paths(call("PROPFIND", "/dav/equipo/z.txt", b"", {"Depth": "infinity"})) == ["/dav/equipo/z.txt"]


def test_what_is_not_listed_at_once_is_asked_folder_by_folder(dav, monkeypatch):
    _app, _client, call, tmp = dav

    def refused(headers) -> bool:
        resp = call("PROPFIND", "/dav/equipo/", b"", headers)
        return (resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "finite_depth"
                and "propfind-finite-depth" in resp.get_data(as_text=True))
    assert refused({})                                       # quien no dice la profundidad no pide miles de archivos
    assert not refused({"Depth": "infinity"})
    with monkeypatch.context() as m:                         # una ubicación remota
        m.setattr(LocalBackend, "local_path", lambda self, rel: None)
        assert refused({"Depth": "infinity"})
    with monkeypatch.context() as m:
        m.setattr(listing, "MAX_WHOLE_ENTRIES", 0)
        assert refused({"Depth": "infinity"})
    # Una subcarpeta que no se puede leer es un error, nunca un listado al que le falta lo suyo: parecería borrado
    (tmp / "compartida" / "cerrada").mkdir()
    real = LocalBackend._scan

    def scan(self, folder, rel, with_ids=False):
        if rel == "cerrada":
            raise PermissionError(rel)
        return real(self, folder, rel, with_ids)
    monkeypatch.setattr(LocalBackend, "_scan", scan)
    assert call("PROPFIND", "/dav/equipo/", b"", {"Depth": "infinity"}).status_code == 502


def test_audit_says_which_token(dav):
    """Los cambios por la unidad de red (y la extensión de VS Code, que la usa) dicen con qué token se hicieron."""
    app, _client, call, _tmp = dav
    assert call("PUT", "/dav/equipo/nota.txt", b"hola").status_code == 201
    assert call("MOVE", "/dav/equipo/nota.txt", extra={"Destination": "/dav/equipo/nota2.txt"}).status_code == 201
    assert call("MKCOL", "/dav/equipo/sub").status_code == 201
    assert call("MOVE", "/dav/equipo/nota2.txt", extra={"Destination": "/dav/equipo/sub/nota2.txt"}).status_code == 201
    assert call("COPY", "/dav/equipo/sub/nota2.txt", extra={"Destination": "/dav/equipo/copia.txt"}).status_code == 201
    assert call("DELETE", "/dav/equipo/copia.txt").status_code == 204
    with app.app_context():
        details = [(r["action"], r["target"], r["detail"]) for r in audit.recent(get_db(), 6)]
    # Renombrar en su carpeta es «rename»; a otra carpeta, «move» (donde estaba → a dónde fue); copiar, «copy» (la
    # copia nueva ← de dónde viene)
    assert details == [("delete", "equipo:/copia.txt", 'mode=trash via=webdav token="dav"'),
                       ("copy", "equipo:/copia.txt", 'from="equipo:/sub/nota2.txt" via=webdav token="dav"'),
                       ("move", "equipo:/nota2.txt", 'to="equipo:/sub/nota2.txt" via=webdav token="dav"'),
                       ("mkdir", "equipo:/sub", 'via=webdav token="dav"'),
                       ("rename", "equipo:/nota.txt", 'to="nota2.txt" via=webdav token="dav"'),
                       ("upload", "equipo:/nota.txt", 'size=4 via=webdav token="dav"')]


def test_passwords_when_allowed(make_app):
    app = make_app({"security": {"webdav_passwords_enabled": True}})
    add_user(app, "ana")
    client = app.test_client()
    for _ in range(3):  # la segunda y la tercera salen de la caché
        assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD)).status_code == 207
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("EQUIPO\\ana", PASSWORD)).status_code == 207
    assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", "mala")).status_code == 401
    assert client.open("/dav/home/con-clave.txt", method="PUT", data=b"x",
                       headers=basic_auth("ana", PASSWORD)).status_code == 201
    with app.app_context():                     # con la contraseña de la cuenta no hay token que anotar
        assert audit.recent(get_db(), 1, action="upload")[0]["detail"] == "size=1 via=webdav"


def test_disabled(make_app):
    app = make_app({"security": {"webdav_enabled": False}})
    add_user(app, "ana")
    assert app.test_client().open("/dav/", method="PROPFIND",
                                  headers=basic_auth("ana", api_token(app, "ana"))).status_code == 404


def test_listing_and_files(dav):
    _app, _client, call, tmp = dav
    resp = call("PROPFIND", "/dav/", PROPFIND, {"Depth": "1"})
    body = resp.get_data(as_text=True)
    assert resp.status_code == 207 and "/dav/home/" in body and "/dav/equipo/" in body and "Equipo" in body
    body = call("PROPFIND", "/dav/equipo/", PROPFIND, {"Depth": "1"}).get_data(as_text=True)
    assert "/dav/equipo/leeme.txt" in body and "<d:getcontentlength>10</d:getcontentlength>" in body
    # Propiedades pedidas: las que no existen, en un propstat 404
    asked = (b'<d:propfind xmlns:d="DAV:" xmlns:z="urn:x"><d:prop><d:getetag/><z:raro/></d:prop></d:propfind>')
    body = call("PROPFIND", "/dav/equipo/leeme.txt", asked, {"Depth": "0"}).get_data(as_text=True)
    assert "getetag" in body and "404 Not Found" in body and "raro" in body

    # Subir, leer por rangos, sobrescribir, crear carpetas, mover, copiar y borrar
    assert call("PUT", "/dav/home/nota%20%C3%B1.txt", b"hola mundo").status_code == 201
    resp = call("GET", "/dav/home/nota%20%C3%B1.txt", extra={"Range": "bytes=5-"})
    assert resp.status_code == 206 and resp.data == b"mundo"
    assert resp.headers["Content-Security-Policy"] == "sandbox" and "attachment" in resp.headers["Content-Disposition"]
    resp.close()  # en Windows no se puede sustituir un archivo abierto
    head = call("HEAD", "/dav/home/nota%20%C3%B1.txt")
    assert head.data == b"" and head.headers["Content-Length"] == "10"
    head.close()
    assert call("PUT", "/dav/home/nota%20%C3%B1.txt", b"nuevo").status_code == 204
    assert call("MKCOL", "/dav/home/docs").status_code == 201
    assert call("MKCOL", "/dav/home/docs").status_code == 405
    assert call("MKCOL", "/dav/home/no/existe").status_code == 409
    assert call("PUT", "/dav/home/no/existe.txt", b"x").status_code == 409
    home = tmp / "data" / "homes" / "ana"
    dest = {"Destination": "http://localhost/dav/home/docs/nota.txt"}
    assert call("MOVE", "/dav/home/nota%20%C3%B1.txt", extra=dest).status_code == 201
    assert (home / "docs" / "nota.txt").read_bytes() == b"nuevo"
    assert call("COPY", "/dav/home/docs", extra={"Destination": "/dav/home/docs2"}).status_code == 201
    assert (home / "docs2" / "nota.txt").exists()
    assert call("COPY", "/dav/home/docs", extra={"Destination": "/dav/home/docs2", "Overwrite": "F"}).status_code == 412
    assert call("COPY", "/dav/home/docs", extra={"Destination": "/dav/home/docs2"}).status_code == 204
    # Entre carpetas (de la personal a una compartida) y dentro de sí misma no
    assert call("MOVE", "/dav/home/docs2", extra={"Destination": "/dav/equipo/docs2"}).status_code == 201
    assert (tmp / "compartida" / "docs2" / "nota.txt").exists() and not (home / "docs2").exists()
    assert call("MOVE", "/dav/home/docs", extra={"Destination": "/dav/home/docs/dentro"}).status_code == 403
    assert call("DELETE", "/dav/equipo/docs2").status_code == 204
    assert not (tmp / "compartida" / "docs2").exists()
    # PROPPATCH dice que sí
    assert call("PUT", "/dav/home/office.docx", b"").status_code == 201
    patch = (b'<d:propertyupdate xmlns:d="DAV:" xmlns:z="urn:schemas-microsoft-com:"><d:set><d:prop>'
             b"<z:Win32LastModifiedTime>x</z:Win32LastModifiedTime></d:prop></d:set></d:propertyupdate>")
    assert call("PROPPATCH", "/dav/home/office.docx", patch).status_code == 207


def test_permissions(make_app, tmp_path):
    app = make_app({"permissions": {"user": {"upload": True, "download": True, "mkdir": True, "rename": False,
                                             "delete": False}},
                    "storage": {"shares": [{"uid": S("lectura"), "address": "lectura", "path": str(tmp_path / "ro"), "users": ["*"],
                                            "read_only": True}], "create_shares": True}})
    add_user(app, "ana")
    client = app.test_client()
    write, read = basic_auth("ana", api_token(app, "ana")), basic_auth("ana", api_token(app, "ana", scope="read"))

    def call(method, path, headers, data=b"", extra=None):
        return client.open(path, method=method, data=data, headers={**headers, **(extra or {})})
    assert call("PUT", "/dav/home/a.txt", write, b"1").status_code == 201
    assert call("PUT", "/dav/home/a.txt", write, b"2").status_code == 403    # sobrescribir = borrar: sin permiso
    assert call("DELETE", "/dav/home/a.txt", write).status_code == 403
    assert call("MOVE", "/dav/home/a.txt", write, extra={"Destination": "/dav/home/b.txt"}).status_code == 403
    assert call("PUT", "/dav/home/b.txt", read, b"1").status_code == 403     # token de solo lectura
    assert call("GET", "/dav/home/a.txt", read).status_code == 200
    assert call("PUT", "/dav/lectura/x.txt", write, b"1").status_code == 403  # carpeta de solo lectura
    assert call("MKCOL", "/dav/lectura/x", write).status_code == 403
    assert call("COPY", "/dav/home/a.txt", write, extra={"Destination": "/dav/lectura/a.txt"}).status_code == 403


@pytest.mark.parametrize("path", ["/dav/home/../../etc/passwd", "/dav/home/%2e%2e/%2e%2e/x", "/dav/..%2fhome",
                                  "/dav/home/a%00b", "/dav/home/C:%5cWindows", "/dav/otro-usuario/"])
def test_paths_stay_inside(dav, path):
    _app, _client, call, _tmp = dav
    assert call("PROPFIND", path, b"", {"Depth": "0"}).status_code in (400, 404)
    assert call("PUT", path, b"x").status_code in (400, 404, 405)


def test_a_folder_by_its_uid(dav):
    """Una carpeta va también por su uid (la extensión de VS Code se vincula así: no cambia con su dirección), con las
    rutas de la respuesta como se pidieron y los mismos permisos; la auditoría dice su dirección."""
    app, _client, call, tmp = dav
    team, readonly = f"/dav/{S('equipo')}", f"/dav/{S('lectura')}"
    top = call("PROPFIND", "/dav/", PROPFIND, {"Depth": "1"}).get_data(as_text=True)
    assert "<d:href>/dav/equipo/</d:href>" in top                                  # el listado, con las direcciones…
    assert re.findall("<sw:root-key>(.*?)</sw:root-key>", top) == ["home", S("equipo"), S("lectura")]    # … y su clave
    inside = call("PROPFIND", f"{team}/", PROPFIND, {"Depth": "1"}).get_data(as_text=True)
    assert re.findall("<d:href>(.*?)</d:href>", inside) == [f"{team}/", f"{team}/leeme.txt"]
    assert inside.count("<sw:root-key>") == 1                                      # solo la carpeta misma
    asked = (b'<d:propfind xmlns:d="DAV:" xmlns:s="urn:storageweb"><d:prop><s:root-key/><s:otra/><d:displayname/>'
             b"</d:prop></d:propfind>")
    own = call("PROPFIND", "/dav/home/", asked, {"Depth": "0"}).get_data(as_text=True)
    assert "<sw:root-key>home</sw:root-key>" in own and '<x:otra xmlns:x="urn:storageweb"/>' in own

    assert call("MKCOL", f"{team}/Codigo").status_code == 201
    assert call("PUT", f"{team}/Codigo/a.txt", b"hola").status_code == 201
    assert call("GET", "/dav/equipo/Codigo/a.txt").data == b"hola"
    assert call("GET", f"/dav/{S('equipo').upper()}/Codigo/a.txt").data == b"hola"
    # Mover entre las dos formas de nombrar la misma carpeta es mover dentro de ella (y sobre sí mismo, no)
    assert call("MOVE", f"{team}/Codigo/a.txt", extra={"Destination": "/dav/equipo/Codigo/b.txt"}).status_code == 201
    assert call("MOVE", f"{team}/Codigo/b.txt", extra={"Destination": "/dav/equipo/Codigo/b.txt"}).status_code == 403
    assert call("COPY", f"{team}/Codigo/b.txt", extra={"Destination": f"{team}/c.txt"}).status_code == 201
    assert call("DELETE", f"{team}/c.txt").status_code == 204
    with app.app_context():
        events = [(r["action"], r["target"]) for r in reversed(audit.recent(get_db(), 20)) if ":/" in (r["target"] or "")]
    assert events == [("mkdir", "equipo:/Codigo"), ("upload", "equipo:/Codigo/a.txt"), ("download", "equipo:/Codigo/a.txt"),
                      ("download", "equipo:/Codigo/a.txt"), ("rename", "equipo:/Codigo/a.txt"), ("copy", "equipo:/c.txt"),
                      ("delete", "equipo:/c.txt")]
    assert call("PUT", f"{readonly}/x.txt", b"x").status_code == 403
    assert call("PROPFIND", f"/dav/{S('no-existe')}/", PROPFIND, {"Depth": "0"}).status_code == 404
    assert (tmp / "compartida" / "Codigo" / "b.txt").read_bytes() == b"hola"


def test_the_uid_needs_the_same_access(make_app, tmp_path):
    app = make_app({"storage": {"create_shares": True, "shares": [
        {"uid": S("rrhh"), "address": "rrhh", "path": str(tmp_path / "rrhh"), "users": []}]}})
    add_user(app, "ana")
    headers = basic_auth("ana", api_token(app, "ana"))
    for ref in ("rrhh", S("rrhh")):
        assert app.test_client().open(f"/dav/{ref}/", method="PROPFIND", headers={**headers, "Depth": "0"}).status_code == 404
        assert app.test_client().put(f"/dav/{ref}/x.txt", data=b"x", headers=headers).status_code == 404


def test_the_uid_follows_a_new_address(dav):
    """El administrador cambia la dirección y otra carpeta se queda con la de antes: el uid sigue llevando a la suya."""
    app, _client, call, tmp = dav
    update_settings(app, storage={"shares": [
        {"uid": S("equipo"), "address": "shared", "path": str(tmp / "compartida"), "users": ["*"]},
        {"uid": S("otra"), "address": "equipo", "path": str(tmp / "otra"), "users": ["*"]}]})
    assert call("GET", f"/dav/{S('equipo')}/leeme.txt").data == b"compartido"
    assert call("GET", "/dav/shared/leeme.txt").data == b"compartido"
    assert call("GET", "/dav/equipo/leeme.txt").status_code == 404                # esa dirección es ya de otra


def test_an_address_cannot_look_like_a_uid(tmp_path):
    """Si pudiera, ``/dav/<uid>/`` podría ser dos carpetas."""
    share = {"uid": S("a"), "address": S("b").upper(), "path": str(tmp_path), "users": []}
    with pytest.raises(ConfigError, match="no puede tener forma de uid"):
        normalize({"storage": {"shares": [share]}}, tmp_path / "config.json")
    assert share_core.address_for(S("b"), []) == f"{S('b')}-2"


def test_destination_outside(dav):
    _app, _client, call, tmp = dav
    call("PUT", "/dav/home/a.txt", b"1")
    for dest in ("http://otro.example/dav/home/b.txt", "/files/home/b.txt", "/dav/home/../../fuera.txt",
                 "/dav/home/sub/..%2f..%2f..%2ffuera.txt", "/dav/home/b\x00.txt"):
        assert call("COPY", "/dav/home/a.txt", extra={"Destination": dest}).status_code in (400, 403, 404, 409, 502)
    assert not list(tmp.rglob("fuera.txt"))


def test_overwrite_never_takes_the_source(dav):
    """Con «Overwrite: T» el destino se borra antes de mover o copiar: nunca puede ser el origen ni contenerlo (se
    perdía todo: la carpeta madre con el origen dentro, o el archivo al cambiarle solo las mayúsculas en Windows)."""
    from storageweb.core.backends.base import CASELESS_DISK
    _app, _client, call, tmp = dav
    home = tmp / "data" / "homes" / "ana"
    assert call("MKCOL", "/dav/home/a").status_code == 201
    assert call("MKCOL", "/dav/home/a/b").status_code == 201
    assert call("PUT", "/dav/home/a/b/dato.txt", b"importante").status_code == 201
    for method in ("MOVE", "COPY"):
        resp = call(method, "/dav/home/a/b", extra={"Destination": "/dav/home/a", "Overwrite": "T"})
        assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "same_path"
    assert (home / "a" / "b" / "dato.txt").read_bytes() == b"importante"
    # El mismo archivo con otras mayúsculas: en el disco de Windows (y SMB) es él mismo. En Linux son dos:
    # COPY crea CASO.txt (201) y MOVE lo sustituye (204: el destino ya existía)
    assert call("PUT", "/dav/home/caso.txt", b"caso").status_code == 201
    for method, created in (("COPY", 201), ("MOVE", 204)):
        resp = call(method, "/dav/home/caso.txt", extra={"Destination": "/dav/home/CASO.txt", "Overwrite": "T"})
        assert resp.status_code == (403 if CASELESS_DISK else created), method
    assert [p.read_bytes() for p in home.iterdir() if p.name.lower() == "caso.txt"] == [b"caso"]


def test_replaced_folder_goes_to_the_trash(dav):
    """«Reemplazar» una carpeta (Overwrite: T) la elimina entera: va a la papelera (trash.keep_replaced_folders, de serie)
    para que lo que solo estaba en ella se pueda recuperar; un archivo sustituido, no."""
    from tests.helpers import last_audit, update_settings
    app, _client, call, tmp = dav
    home = tmp / "data" / "homes" / "ana"
    for path in ("/dav/home/viejo", "/dav/home/nuevo"):
        assert call("MKCOL", path).status_code == 201
    call("PUT", "/dav/home/viejo/A.txt", b"solo aqui")
    call("PUT", "/dav/home/nuevo/B.txt", b"b")
    resp = call("COPY", "/dav/home/nuevo", extra={"Destination": "/dav/home/viejo", "Overwrite": "T"})
    assert resp.status_code == 204
    assert [p.name for p in (home / "viejo").iterdir()] == ["B.txt"]
    assert [p.read_bytes() for p in (home / ".sw-trash").rglob("A.txt")] == [b"solo aqui"]
    assert last_audit(app, "delete")["detail"].startswith("mode=trash reason=replaced via=webdav")
    # Un archivo sustituido no va a la papelera (como subir o guardar encima)
    call("PUT", "/dav/home/f1.txt", b"1")
    call("PUT", "/dav/home/f2.txt", b"2")
    assert call("COPY", "/dav/home/f1.txt", extra={"Destination": "/dav/home/f2.txt"}).status_code == 204
    assert (home / "f2.txt").read_bytes() == b"1" and not list((home / ".sw-trash").rglob("f2.txt"))
    # Apagado: se elimina para siempre, pero queda en la auditoría
    update_settings(app, trash={"keep_replaced_folders": False})
    call("PUT", "/dav/home/viejo/C.txt", b"c")
    resp = call("MOVE", "/dav/home/nuevo", extra={"Destination": "/dav/home/viejo", "Overwrite": "T"})
    assert resp.status_code == 204 and not list((home / ".sw-trash").rglob("C.txt"))
    assert last_audit(app, "delete")["detail"].startswith("reason=replaced via=webdav")


def test_xml_bodies(dav):
    """Los cuerpos XML: sin DTD en ninguna codificación (bombas de entidades, entidades externas) y cortos."""
    _app, _client, call, _tmp = dav
    bomb = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE d [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;">]>'
            '<d:propfind xmlns:d="DAV:"><d:prop><d:displayname>&b;</d:displayname></d:prop></d:propfind>')
    for body in (bomb.encode("utf-16"), bomb.replace("UTF-16", "UTF-8").encode()):
        assert call("PROPFIND", "/dav/home/", body, {"Depth": "0"}).status_code == 400
    call("PUT", "/dav/home/a.txt", b"1")
    patch = bomb.replace("propfind", "propertyupdate").encode("utf-16")
    assert call("PROPPATCH", "/dav/home/a.txt", patch).status_code == 400
    big = b" " * (2 * 1024 * 1024)  # se leía entero en memoria (hasta server.max_request_mb)
    for method, path in (("PROPFIND", "/dav/home/"), ("PROPPATCH", "/dav/home/a.txt"), ("MKCOL", "/dav/home/x")):
        assert call(method, path, big, {"Depth": "0"}).status_code == 413
    assert call("PROPFIND", "/dav/home/", PROPFIND, {"Depth": "0"}).status_code == 207


def test_no_lock_is_announced_nor_confirmed(dav):
    """Mientras no haya bloqueos de verdad: clase 1, y quien pide uno sabe que no lo tiene."""
    _app, _client, call, tmp = dav
    call("PUT", "/dav/home/a.txt", b"1")
    options = call("OPTIONS", "/dav/home/")
    assert options.headers["DAV"] == "1" and "LOCK" not in options.headers["Allow"]
    lock = (b'<d:lockinfo xmlns:d="DAV:"><d:lockscope><d:exclusive/></d:lockscope><d:locktype><d:write/></d:locktype>'
            b"</d:lockinfo>")
    for path in ("/dav/", "/dav/home/a.txt", "/dav/home/nuevo.txt"):
        for method in ("LOCK", "UNLOCK"):
            resp = call(method, path, lock)
            assert resp.status_code == 405 and "Lock-Token" not in resp.headers and "PUT" in resp.headers["Allow"]
    assert call("PROPFIND", "/dav/home/nuevo.txt", extra={"Depth": "0"}).status_code == 404       # ni lo crea
    listing = call("PROPFIND", "/dav/home/a.txt", extra={"Depth": "0"})
    assert "lock" not in listing.get_data(as_text=True)


def test_internal_names_any_case(dav):
    """La papelera y las subidas a medias con otras mayúsculas (en Windows y SMB abren las de verdad)."""
    _app, _client, call, _tmp = dav
    for name in (".SW-TRASH", ".Sw-Trash", ".SW-UPLOAD-abc.part"):
        assert call("PUT", f"/dav/home/{name}", b"x").status_code in (400, 403, 404)
        assert call("MKCOL", f"/dav/home/{name}").status_code in (400, 403, 404)
    # Una ruta que el disco rechaza (flujo de NTFS, nombre de dispositivo…) responde en texto, como el resto
    resp = call("GET", "/dav/equipo/leeme.txt::$DATA")
    assert resp.status_code in (400, 404) and resp.mimetype == "text/plain"


def test_our_webdav_client_against_our_server(dav, tmp_path):
    """El backend WebDAV de StorageWeb como cliente de este servidor: la misma batería que los demás."""
    from storageweb.core.backends.webdav import Response, WebDAVBackend, WebDAVClient
    _app, client, _call, _tmp = dav
    plain = api_token(_app, "ana")

    class TestClient(WebDAVClient):
        def send(self, method, url, headers, body=None, stream=False):
            data = body.read() if hasattr(body, "read") else body
            resp = client.open(url.replace("http://localhost", ""), method=method, data=data or b"",
                               headers={**self.headers, **headers})
            return Response(resp.status_code, dict(resp.headers), io.BytesIO(resp.data) if stream else resp.data)

    backend = WebDAVBackend(TestClient({"url": "http://localhost/dav/home/", "username": "ana", "password": plain}),
                            "prueba", tmp_path / "staging")
    from tests.unit import test_backends as battery
    for test in (battery.test_root_and_mkdir, battery.test_store_list_open_and_seek,
                 battery.test_unique_rel_rename_and_delete, battery.test_move_and_copy):
        backend.ensure_root()
        test(backend, tmp_path)
        for entry in backend.listdir(""):
            backend.delete(entry.name)


def test_profile_and_settings(make_app):
    from tests.helpers import login
    app = make_app()
    add_user(app, "ana")
    add_user(app, "root", role="admin")
    client = app.test_client()
    login(client, "ana")
    page = client.get("/profile/drive").get_data(as_text=True)
    assert "WebDAV" in page and "http://localhost/dav/" in page and "<code>ana</code>" in page
    admin = app.test_client()
    login(admin, "root")
    page = admin.get("/admin/settings/apps").get_data(as_text=True)     # Seguridad → API y unidad de red
    assert 'name="security_webdav_enabled"' in page and 'name="security_webdav_passwords_enabled"' in page


def test_profile_without_webdav(make_app):
    app = make_app({"security": {"webdav_enabled": False}})
    client, _ = signed_in(app, "ana", csrf_url=None)
    assert 'href="/profile/drive"' not in client.get("/profile").get_data(as_text=True)    # sin su apartado WebDAV


def test_failures_do_not_lock_the_web_login(make_app):
    """Una unidad mal configurada reintenta sola: no debe dejar al usuario sin entrar en la web."""
    from tests.helpers import login
    app = make_app()
    add_user(app, "ana")
    client = app.test_client()
    # Contraseña de la cuenta con la opción desactivada: no cuenta como intento fallido
    for _ in range(10):
        assert client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", PASSWORD)).status_code == 401
    good = basic_auth("ana", api_token(app, "ana"))
    assert client.open("/dav/", method="PROPFIND", headers=good).status_code == 207
    # Tokens erróneos sí cuentan: bloquean la unidad, pero no el inicio de sesión en la web
    for _ in range(6):
        client.open("/dav/", method="PROPFIND", headers=basic_auth("ana", "sw_malo"))
    assert client.open("/dav/", method="PROPFIND", headers=good).status_code == 401  # bloqueada un rato
    assert login(app.test_client(), "ana").status_code == 302                     # la web, no
    with app.app_context():
        details = {r["detail"] for r in audit.recent(get_db(), 30)}
    assert {"reason=password_not_allowed via=webdav", "reason=token_invalid via=webdav"} <= details


def test_conditional_writes(dav):
    """If-Match / If-None-Match: un cliente no pisa lo que cambió otro."""
    _app, _client, call, _tmp = dav
    resp = call("PUT", "/dav/home/c.txt", b"uno", {"If-None-Match": "*"})
    assert resp.status_code == 201
    v1 = resp.headers["ETag"]
    assert call("PUT", "/dav/home/c.txt", b"otro", {"If-None-Match": "*"}).status_code == 412  # ya existe
    import time
    time.sleep(0.01)
    resp = call("PUT", "/dav/home/c.txt", b"dos", {"If-Match": v1})
    assert resp.status_code == 204 and resp.headers["ETag"] != v1
    assert call("PUT", "/dav/home/c.txt", b"tres", {"If-Match": v1}).status_code == 412      # versión vieja
    assert call("DELETE", "/dav/home/c.txt", extra={"If-Match": v1}).status_code == 412
    assert call("GET", "/dav/home/c.txt").data == b"dos"
    body = call("PROPFIND", "/dav/home/c.txt", b"", {"Depth": "0"}).get_data(as_text=True)
    assert resp.headers["ETag"] in body
    assert call("DELETE", "/dav/home/c.txt", extra={"If-Match": resp.headers["ETag"]}).status_code == 204


def test_hidden_files_are_listed(dav):
    """Los que empiezan por punto se listan aunque la web los oculte: un cliente que sincroniza tiene que
    ver lo que subió (si no, cree que se borró en el servidor)."""
    app, client, call, _tmp = dav
    assert call("PUT", "/dav/home/.gitignore", b"x").status_code == 201
    assert call("MKCOL", "/dav/home/.venv").status_code == 201
    body = call("PROPFIND", "/dav/home/", b"", {"Depth": "1"}).get_data(as_text=True)
    assert "/dav/home/.gitignore" in body and "/dav/home/.venv/" in body
    assert ".sw-upload-" not in body


def test_a_cached_password_stops_working_when_its_sign_in_method_is_turned_off(make_app):
    """La caché de contraseñas de la unidad de red (``DAV_CACHE_SECONDS``) no alarga la vida de un método apagado:
    con *Usuario y contraseña* desactivado, la contraseña deja de valer en la siguiente petición."""
    from tests.helpers import PASSWORD, add_user, basic_auth, update_settings
    from tests.sso_helpers import entraid_auth, entraid_cfg
    app = make_app({"security": {"webdav_passwords_enabled": True}, "network": {"public_url": "https://files.ejemplo.com"},
                    "auth": entraid_auth(**entraid_cfg())})       # con otro método: apagar el local es una configuración válida
    add_user(app, "ana")
    client = app.test_client()
    auth = {**basic_auth("ana", PASSWORD), "Depth": "0"}
    assert client.open("/dav/", method="PROPFIND", headers=auth).status_code == 207     # ya en la caché
    update_settings(app, auth={"local": {"enabled": False}})
    assert client.open("/dav/", method="PROPFIND", headers=auth).status_code == 401


def test_every_answer_says_which_server(dav, make_app, monkeypatch):
    """El identificador del servidor (core/server_id.py) en cada respuesta, también en un error: la extensión de VS Code
    sabe así si una dirección nueva es el mismo servidor. Se guarda: el mismo tras reiniciar."""
    app, client, call, _tmp = dav
    ident = call("PROPFIND", "/dav/", PROPFIND, {"Depth": "1"}).headers["X-StorageWeb-Server"]
    assert len(ident) == 32 and client.open("/dav/", method="PROPFIND").headers["X-StorageWeb-Server"] == ident
    assert call("GET", "/dav/home/no-existe.txt").headers["X-StorageWeb-Server"] == ident
    from storageweb.core import server_id
    from storageweb.db.connection import connect
    conn = connect(app.config["SW"]["database"])
    try:
        assert server_id.server_id(conn, app.config["SW"]) == ident                      # guardado: el mismo
    finally:
        conn.close()


def test_server_id_from_config_or_env(make_app, monkeypatch):
    monkeypatch.setenv("STORAGEWEB_SERVER__ID", "mi-servidor-01")
    app = make_app()
    assert app.config["SW_SERVER_ID"] == "mi-servidor-01"
    monkeypatch.setenv("STORAGEWEB_SERVER__ID", "no vale!")
    import pytest
    from storageweb.settings.errors import ConfigError
    with pytest.raises(ConfigError):
        make_app()
