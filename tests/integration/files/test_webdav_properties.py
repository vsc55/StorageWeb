"""Las propiedades que un programa pone por la unidad de red (``PROPPATCH``, RFC 4918; core/files/properties.py): lo que
se confirma está guardado, y sigue al archivo."""
from __future__ import annotations

import shutil
import threading
import xml.etree.ElementTree as ET

import pytest

from storageweb.core import maintenance
from storageweb.core.files import properties
from storageweb.web.context import get_db, settings
from tests.helpers import S, api_token, basic_auth, signed_in

MS = "urn:schemas-microsoft-com:"
MINE = "urn:example"
CHANGED = "Win32LastModifiedTime"


@pytest.fixture
def drive(make_app, tmp_path):
    """La unidad de ana, con su carpeta personal y la compartida ``team``; ``b`` es otra dirección de una carpeta de
    ``team``."""
    team = tmp_path / "team"
    (team / "b").mkdir(parents=True)
    shares = [{"uid": S(name), "address": name, "path": str(path), "users": ["*"]}
              for name, path in (("team", team), ("b", team / "b"))]
    app = make_app({"storage": {"shares": shares}, "permissions": {"user": {"view_trash": True}}})
    web = signed_in(app, "ana")
    return Drive(app, web, tmp_path / "data" / "homes" / "ana", team)


class Drive:
    def __init__(self, app, web, home, team):
        self.app, self.web, self.home, self.team = app, web, home, team
        self.client, self.headers = app.test_client(), basic_auth("ana", api_token(app, "ana"))

    def call(self, method, path, data=b"", **headers):
        extra = {name.replace("_", "-"): value for name, value in headers.items()}
        return self.client.open(f"/dav/{path}", method=method, data=data, headers={**self.headers, **extra})

    def put(self, path, data=b"x"):
        assert self.call("PUT", path, data).status_code in (201, 204)

    def patch(self, path, body):
        """``{propiedad: código}``."""
        resp = self.call("PROPPATCH", path, f'<d:propertyupdate xmlns:d="DAV:" xmlns:z="{MS}" xmlns:m="{MINE}">'
                                            f"{body}</d:propertyupdate>".encode())
        assert resp.status_code == 207, resp.status
        return {prop.tag: int(stat.findtext("{DAV:}status").split()[1])
                for stat in ET.fromstring(resp.data).iter("{DAV:}propstat") for prop in stat.find("{DAV:}prop")}

    def set(self, path, **values):
        props = "".join(f"<m:{name}>{value}</m:{name}>" for name, value in values.items())
        assert set(self.patch(path, f"<d:set><d:prop>{props}</d:prop></d:set>").values()) == {200}

    def find(self, path, body=b"", depth="0"):
        """``{ruta: {propiedad: elemento}}`` de lo que se encuentra."""
        resp = self.call("PROPFIND", path, body, Depth=depth)
        assert resp.status_code == 207, resp.status
        return {item.findtext("{DAV:}href"): {prop.tag: prop for stat in item.iter("{DAV:}propstat")
                                             if " 200 " in stat.findtext("{DAV:}status")
                                             for prop in stat.find("{DAV:}prop")}
                for item in ET.fromstring(resp.data).iter("{DAV:}response")}

    def mine(self, path, body=b""):
        """Las de ``urn:example`` de ``path``: ``{nombre: texto}``."""
        [found] = self.find(path, body).values()
        return {tag.partition("}")[2]: prop.text for tag, prop in found.items() if tag.startswith(f"{{{MINE}}}")}

    def rows(self):
        with self.app.app_context():
            return get_db().execute("SELECT COUNT(*) FROM file_properties").fetchone()[0]


def test_what_is_confirmed_is_kept(drive):
    drive.put("home/a.txt")
    drive.set("home/a.txt", color="rojo", note="ñ &amp; 😀")
    assert drive.mine("home/a.txt") == {"color": "rojo", "note": "ñ & 😀"}
    asked = f'<d:propfind xmlns:d="DAV:" xmlns:m="{MINE}"><d:prop><m:color/><m:no/></d:prop></d:propfind>'
    assert drive.mine("home/a.txt", asked.encode()) == {"color": "rojo"}
    resp = drive.call("PROPFIND", "home/a.txt", asked.encode(), Depth="0").get_data(as_text=True)
    assert "404 Not Found" in resp
    # Quitar una que hay y otra que no: las dos bien (RFC 4918, 9.2)
    done = drive.patch("home/a.txt", "<d:remove><d:prop><m:color/><m:never/></d:prop></d:remove>")
    assert set(done.values()) == {200} and drive.mine("home/a.txt") == {"note": "ñ & 😀"}
    drive.patch("home/a.txt", "<d:remove><d:prop><m:note/></d:prop></d:remove>")
    assert drive.rows() == 0


def test_the_order_and_the_value(drive):
    """En el orden en que se piden; el valor puede ser XML, sin espacio de nombres y con la lengua que hereda."""
    drive.put("home/a.txt")
    remove = "<d:remove><d:prop><m:p/></d:prop></d:remove>"
    drive.patch("home/a.txt", "<d:set><d:prop><m:p>1</m:p></d:prop></d:set>" + remove)
    assert drive.mine("home/a.txt") == {}
    drive.patch("home/a.txt", remove + "<d:set><d:prop><m:p>2</m:p></d:prop></d:set>")
    assert drive.mine("home/a.txt") == {"p": "2"}
    drive.patch("home/a.txt", '<d:set><d:prop xml:lang="es"><m:tree><in k="v">a<b/>c</in></m:tree><plain>p</plain>'
                              "</d:prop></d:set>")
    [found] = drive.find("home/a.txt").values()
    tree = found[f"{{{MINE}}}tree"]
    assert tree.get("{http://www.w3.org/XML/1998/namespace}lang") == "es"
    assert tree[0].get("k") == "v" and tree[0].text == "a" and tree[0][0].tail == "c" and found["plain"].text == "p"


def test_all_or_nothing(drive):
    drive.put("home/a.txt")
    done = drive.patch("home/a.txt", "<d:set><d:prop><m:p>1</m:p><d:getetag>x</d:getetag></d:prop></d:set>")
    assert done == {f"{{{MINE}}}p": 424, "{DAV:}getetag": 403} and drive.mine("home/a.txt") == {}
    assert drive.patch("home/", '<d:set><d:prop><s:root-key xmlns:s="urn:storageweb">x</s:root-key></d:prop></d:set>'
                       ) == {"{urn:storageweb}root-key": 403}
    many = "".join(f"<m:p{n}/>" for n in range(properties.MAX_PER_ITEM + 1))
    assert set(drive.patch("home/a.txt", f"<d:set><d:prop>{many}</d:prop></d:set>").values()) == {507}
    long = "x" * properties.MAX_CHARS
    assert set(drive.patch("home/a.txt", f"<d:set><d:prop><m:p>{long}</m:p></d:prop></d:set>").values()) == {507}
    assert drive.rows() == 0
    for body in (b"", b"<no", b'<d:propertyupdate xmlns:d="DAV:"/>', b'<d:propfind xmlns:d="DAV:"/>'):
        assert drive.call("PROPPATCH", "home/a.txt", body).status_code == 400
    assert drive.call("PROPPATCH", "home/no.txt", b"").status_code == 404


def _windows(drive, path):
    return drive.patch(path, f"<d:set><d:prop><z:{CHANGED}>Mon, 01 Jan 2024 10:00:00 GMT</z:{CHANGED}>"
                             "<z:Win32FileAttributes>00000022</z:Win32FileAttributes></d:prop></d:set>")


def test_the_date_of_windows_is_of_that_content(drive):
    """Si el archivo cambia después, la fecha que apuntó Windows ya no es la suya: quien sincroniza no lo vería."""
    drive.put("home/a.txt", b"uno")
    assert set(_windows(drive, "home/a.txt").values()) == {200}
    [found] = drive.find("home/a.txt").values()
    assert found[f"{{{MS}}}{CHANGED}"].text.startswith("Mon, 01 Jan 2024")
    drive.put("home/a.txt", b"otra cosa")
    for props in (drive.find("home/a.txt"), drive.find("home/", depth="1")):
        assert f"{{{MS}}}{CHANGED}" not in props["/dav/home/a.txt"]
        assert props["/dav/home/a.txt"][f"{{{MS}}}Win32FileAttributes"].text == "00000022"
    drive.set("home/a.txt", p="1")                    # apuntar otra no la revive
    assert f"{{{MS}}}{CHANGED}" not in drive.find("home/a.txt")["/dav/home/a.txt"]


@pytest.mark.parametrize("depth", ["1", "infinity"])
def test_a_folder_gives_those_of_each_one(drive, depth, monkeypatch):
    from storageweb.web.views import dav
    monkeypatch.setattr(dav, "_NOTED_BATCH", 3)
    drive.call("MKCOL", "home/d")
    for n in range(10):
        drive.put(f"home/d/{n} á&.txt")
        if n % 2:
            drive.set(f"home/d/{n} á&.txt", p=str(n))
    drive.set("home/d", p="d")
    for body in (b"", f'<d:propfind xmlns:d="DAV:"><d:prop><d:getetag/><m:p xmlns:m="{MINE}"/></d:prop></d:propfind>'
                 .encode()):
        found = drive.find("home/d/", body, depth)
        values = [props[f"{{{MINE}}}p"].text for props in found.values() if f"{{{MINE}}}p" in props]
        # Primero la carpeta; lo de dentro, en el orden que dé el disco
        assert len(found) == 11 and values[0] == "d" and sorted(values[1:]) == ["1", "3", "5", "7", "9"]
        assert all("{DAV:}getetag" in props for href, props in found.items() if href.endswith(".txt"))


def test_changing_one_changes_the_version_of_the_folder(drive):
    """Quien pide la carpeta entera con su versión se entera de que hay una propiedad nueva."""
    drive.put("home/a.txt")
    version = drive.call("PROPFIND", "home/", Depth="infinity").headers["ETag"]
    assert drive.call("PROPFIND", "home/", Depth="infinity", If_None_Match=version).status_code == 412
    drive.set("home/a.txt", p="1")
    assert drive.call("PROPFIND", "home/", Depth="infinity", If_None_Match=version).status_code == 207


def test_they_follow_the_file(drive):
    drive.call("MKCOL", "home/d")
    drive.put("home/d/a.txt")
    drive.set("home/d", p="d")
    drive.set("home/d/a.txt", p="a")
    assert drive.call("COPY", "home/d", Destination="/dav/team/c").status_code == 201
    assert drive.call("MOVE", "home/d", Destination="/dav/home/e").status_code == 201
    for folder in ("team/c", "home/e"):
        assert (drive.mine(folder), drive.mine(f"{folder}/a.txt")) == ({"p": "d"}, {"p": "a"})
    assert drive.rows() == 4
    # Encima de otra: las suyas, no las de lo que había
    drive.put("home/z.txt")
    drive.set("home/z.txt", old="z")
    assert drive.call("COPY", "home/e/a.txt", Destination="/dav/home/z.txt").status_code == 204
    assert drive.mine("home/z.txt") == {"p": "a"}
    drive.put("home/plain.txt")
    assert drive.call("MOVE", "home/plain.txt", Destination="/dav/home/z.txt").status_code == 204
    assert drive.mine("home/z.txt") == {}


def test_two_addresses_of_the_same_file(drive):
    drive.put("team/b/a.txt")
    drive.set("team/b/a.txt", p="1")
    assert drive.mine("b/a.txt") == {"p": "1"}


def test_to_the_trash_and_back(drive):
    drive.put("home/a.txt")
    drive.set("home/a.txt", p="1")
    assert drive.call("DELETE", "home/a.txt").status_code == 204
    drive.put("home/a.txt", b"otro")
    assert drive.mine("home/a.txt") == {}
    client, token = drive.web
    with drive.app.app_context():
        uid = get_db().execute("SELECT uid FROM trash_items").fetchone()["uid"]
    client.post(f"/trash/{uid}/restore", data={"_csrf": token, "on_conflict": "replace"})
    assert drive.mine("home/a.txt") == {"p": "1"}
    drive.call("DELETE", "home/a.txt")
    with drive.app.app_context():
        uids = [row["uid"] for row in get_db().execute("SELECT uid FROM trash_items WHERE state = 'trash'")]
    for uid in uids:
        client.post(f"/trash/{uid}/purge", data={"_csrf": token})
    assert drive.rows() == 0


def test_a_new_file_does_not_take_those_of_one_deleted_outside(drive):
    drive.put("home/a.txt")
    drive.call("MKCOL", "home/d")
    for path in ("home/a.txt", "home/d"):
        drive.set(path, p="1")
    (drive.home / "a.txt").unlink()
    (drive.home / "d").rmdir()
    drive.put("home/a.txt")
    drive.call("MKCOL", "home/d")
    assert drive.mine("home/a.txt") == {} == drive.mine("home/d")


def test_the_daily_cleanup(drive, monkeypatch):
    """Quita las de lo que se borró fuera. Lo de una carpeta que ahora no está (un disco sin montar) se queda."""
    for path in ("home/a.txt", "home/b.txt", "team/a.txt"):
        drive.put(path)
        drive.set(path, p="1")
    (drive.home / "a.txt").unlink()
    away = drive.team.with_name("away")
    shutil.move(drive.team, away)
    with drive.app.test_request_context():
        run = maintenance.Run("property_cleanup")
        maintenance.run_task(get_db(), settings(), maintenance.find_task("property_cleanup"), run)
        assert [figure["value"] for figure in run.figures] == [1]
    shutil.move(away, drive.team)
    assert drive.mine("home/b.txt") == {"p": "1"} == drive.mine("team/a.txt")
    # Sin tiempo, sigue donde se quedó
    (drive.home / "b.txt").unlink()
    with drive.app.test_request_context():
        clock = iter(range(100))
        monkeypatch.setattr(properties.time, "monotonic", lambda: next(clock))
        removed, after = properties.clean(get_db(), settings(), 1.5)
        assert after and removed + properties.clean(get_db(), settings(), 60, after)[0] == 1


def test_who_can(drive, tmp_path):
    """Hace falta poder escribir, y que nadie lo tenga en uso."""
    drive.put("home/a.txt")
    body = (f'<d:propertyupdate xmlns:d="DAV:" xmlns:m="{MINE}"><d:set><d:prop><m:p>1</m:p></d:prop></d:set>'
            "</d:propertyupdate>")
    lock = ('<d:lockinfo xmlns:d="DAV:"><d:lockscope><d:exclusive/></d:lockscope><d:locktype><d:write/></d:locktype>'
            "</d:lockinfo>")
    reading = basic_auth("ana", api_token(drive.app, "ana", scope="read"))
    assert drive.client.open("/dav/home/a.txt", method="PROPPATCH", data=body, headers=reading).status_code == 403
    token = drive.call("LOCK", "home/a.txt", lock.encode()).headers["Lock-Token"]
    assert drive.call("PROPPATCH", "home/a.txt", body.encode()).status_code == 423 and drive.rows() == 0
    assert drive.call("PROPPATCH", "home/a.txt", body.encode(), If=f"({token})").status_code == 207
    assert drive.mine("home/a.txt") == {"p": "1"}


def test_many_at_once(drive):
    """Ocho que apuntan cada uno la suya al mismo archivo: quedan las ocho."""
    drive.put("home/a.txt")
    body = ('<d:propertyupdate xmlns:d="DAV:" xmlns:m="{1}"><d:set><d:prop><m:p{0}>{0}</m:p{0}></d:prop></d:set>'
            "</d:propertyupdate>")
    codes = []

    def one(n):
        codes.append(drive.app.test_client().open("/dav/home/a.txt", method="PROPPATCH", data=body.format(n, MINE),
                                                  headers=drive.headers).status_code)
    threads = [threading.Thread(target=one, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert codes == [207] * 8 and drive.mine("home/a.txt") == {f"p{n}": str(n) for n in range(8)}
