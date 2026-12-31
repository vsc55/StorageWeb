"""Guardar con Word o Excel por la unidad de red (core/files/saving.py): apartan el documento a un ``.tmp``, ponen otro
en su sitio y borran el ``.tmp``. El documento no pierde sus enlaces ni sus favoritos, y la papelera no se llena de
versiones. Las peticiones, y su orden, son las que manda Windows."""
from __future__ import annotations

import pytest

from storageweb.core.files import saving
from storageweb.db.repositories import one_time_values
from storageweb.web.context import get_db
from tests.helpers import S, api_token, basic_auth, signed_in, update_settings

DOC = "team/docs/informe.docx"


class Office:
    """Ana, con un documento de la carpeta ``team`` que tiene un enlace y es favorito suyo y de luis."""

    def __init__(self, app, folder):
        self.app, self.folder = app, folder
        self.drives = {}
        for name in ("ana", "luis"):
            web, token = signed_in(app, name)
            for url, extra in (("/favorites", {}), ("/links", {"mode": "download", "days": "7"})):
                if name == "luis" and url == "/links":
                    continue
                done = web.post(url, data={"address": "team", "path": "docs/informe.docx", **extra},
                                headers={"X-CSRF-Token": token, "Accept": "application/json"})
                assert done.status_code == 200, done.text
                self.link = (done.get_json() or {}).get("url", "")
                if url == "/links":
                    self.public = "/s/" + self.link.split("/s/")[1]
            self.drives[name] = (app.test_client(), basic_auth(name, api_token(app, name, name="unidad")))

    def __call__(self, method, path, data=b"", who="ana", **headers):
        client, auth = self.drives[who]
        return client.open(f"/dav/{path}", method=method, data=data, headers={**auth, **headers}).status_code

    def write(self, new="team/docs/BD876910.tmp", data=b"dos"):
        assert self("PUT", new, data) == 201

    def move(self, path, new, **kw):
        assert self("MOVE", path, Destination=f"/dav/{new}", Overwrite="T", **kw) == 201

    def save(self, data=b"dos", old="team/docs/D64CB5D1.tmp"):
        self.write(data=data)
        self.move(DOC, old)
        self.move("team/docs/BD876910.tmp", DOC)
        assert self("DELETE", old) == 204

    def rows(self, sql, *args):
        with self.app.app_context():
            return [tuple(row) for row in get_db().execute(sql, args)]

    def marks(self):
        """Dónde están el enlace y los favoritos, y si el enlace sigue abriendo."""
        links = self.rows("SELECT rel, revoke_reason FROM share_links")
        return links, self.rows("SELECT rel FROM favorites"), self.app.test_client().get(self.public).status_code

    def trash(self):
        return self.rows("SELECT name, state FROM trash_items ORDER BY id")


KEPT = ([("docs/informe.docx", None)], [("docs/informe.docx",)] * 2, 200)
LOST = ([("docs/D64CB5D1.tmp", "deleted")], [], 410)


@pytest.fixture
def office(make_app, tmp_path):
    folder = tmp_path / "team"
    (folder / "docs").mkdir(parents=True)
    (folder / "docs" / "informe.docx").write_bytes(b"uno")
    app = make_app({"permissions": {"user": {"share_links": True}}, "storage": {"shares": [
        {"uid": S("team"), "address": "team", "label": "Team", "path": str(folder), "users": ["*"]}]}})
    return Office(app, folder)


@pytest.mark.parametrize("trash", (True, False))
def test_saving_keeps_the_links_and_the_favorites(office, trash):
    if not trash:
        update_settings(office.app, storage={"shares": [
            {"uid": S("team"), "address": "team", "label": "Team", "path": str(office.folder), "users": ["*"],
             "trash_enabled": False}]})
    for turn, old in enumerate(("team/docs/D64CB5D1.tmp", "team/docs/529EB388.TMP")):
        office.save(b"v%d" % turn, old)
        assert office.marks() == KEPT
        assert [item.name for item in (office.folder / "docs").iterdir()] == ["informe.docx"]
        assert (office.folder / "docs" / "informe.docx").read_bytes() == b"v%d" % turn
    assert office.trash() == []
    assert office.rows("SELECT detail FROM audit_log WHERE action = 'delete'") == [
        ('reason=replaced via=webdav token="unidad"',)] * 2
    assert office.rows("SELECT COUNT(*) FROM one_time_values WHERE kind = ?", saving.SET_ASIDE.name) == [(0,)]


def test_a_real_delete_is_still_one(office):
    """Apartado y borrado, sin nada en su sitio: es un borrado, y va a la papelera."""
    office.move(DOC, "team/docs/D64CB5D1.tmp")
    assert office("DELETE", "team/docs/D64CB5D1.tmp") == 204
    assert office.marks() == LOST and office.trash() == [("D64CB5D1.tmp", "trash")]


def test_when_saving_fails_the_document_comes_back(office):
    """El nuevo no llega a ponerse: el programa devuelve el de antes a su sitio."""
    office.move(DOC, "team/docs/D64CB5D1.tmp")
    office.move("team/docs/D64CB5D1.tmp", DOC)
    assert office.marks() == KEPT and office.trash() == []


def test_only_whoever_set_it_aside(office):
    office.write()
    office.move(DOC, "team/docs/D64CB5D1.tmp")
    office.move("team/docs/BD876910.tmp", DOC)
    assert office("DELETE", "team/docs/D64CB5D1.tmp", who="luis") == 204
    assert office.marks() == LOST and office.trash() == [("D64CB5D1.tmp", "trash")]


def test_only_for_a_while(office):
    office.write()
    office.move(DOC, "team/docs/D64CB5D1.tmp")
    office.move("team/docs/BD876910.tmp", DOC)
    with office.app.app_context():
        get_db().execute("UPDATE one_time_values SET expires_at = '2020-01-01T00:00:00+00:00'")
        get_db().commit()
        assert one_time_values.count(get_db(), saving.SET_ASIDE.name) == 1
    assert office("DELETE", "team/docs/D64CB5D1.tmp") == 204
    assert office.marks() == LOST and office.trash() == [("D64CB5D1.tmp", "trash")]


def test_a_person_renaming_is_not_a_program_saving(office):
    """Con un nombre de verdad, o en otra carpeta, lo borrado va a la papelera aunque haya otro en su sitio."""
    for old in ("team/docs/informe viejo.docx", "team/D64CB5D1.tmp"):
        office.write()
        office.move(DOC, old)
        office.move("team/docs/BD876910.tmp", DOC)
        assert office("DELETE", old) == 204
    assert office.trash() == [("informe viejo.docx", "trash"), ("D64CB5D1.tmp", "trash")]
    assert office.marks()[2] == 410


def test_what_someone_has_in_use_is_not_removed(office):
    office.write()
    office.move(DOC, "team/docs/D64CB5D1.tmp")
    office.move("team/docs/BD876910.tmp", DOC)
    info = ('<d:lockinfo xmlns:d="DAV:"><d:lockscope><d:exclusive/></d:lockscope><d:locktype><d:write/></d:locktype>'
            "</d:lockinfo>")
    assert office("LOCK", "team/docs/D64CB5D1.tmp", info.encode(), who="luis") == 200
    assert office("DELETE", "team/docs/D64CB5D1.tmp") == 423
    assert (office.folder / "docs" / "D64CB5D1.tmp").read_bytes() == b"uno"
    assert office.marks()[0] == [("docs/D64CB5D1.tmp", None)]


def test_what_office_leaves_while_it_is_open(office):
    """``~$informe.docx`` se quita al cerrar: no va a la papelera. Algo más grande con ese nombre, sí."""
    assert office("PUT", "team/docs/~$informe.docx", b"x" * 162) == 201
    assert office("DELETE", "team/docs/~$informe.docx") == 204
    assert office.trash() == [("~$informe.docx", "purged")]
    assert office("PUT", "team/docs/~$otro.docx", b"x" * 5000) == 201
    assert office("DELETE", "team/docs/~$otro.docx") == 204
    assert office.trash()[1:] == [("~$otro.docx", "trash")]
