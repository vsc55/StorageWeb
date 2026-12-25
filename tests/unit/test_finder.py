"""La consulta de Buscar (core/finder/query.py) y el texto de dentro de los archivos (core/finder/content.py)."""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timezone

import pytest

from storageweb.core.finder import content, parse, token
from storageweb.core.finder import query as finder_query
from storageweb.core.finder.query import parse_size
from storageweb.i18n import set_locale

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
MB = 1024 * 1024


def entry(name, size=0, days=0, is_dir=False):
    return {"name": name, "is_dir": is_dir, "size": size, "mtime": NOW.timestamp() - days * 86400}


def test_words_and_filters_are_read():
    q = parse('presupuesto -borrador ext:pdf,DOCX tamaño:1-5MB modificado:<7d en:"Mi carpeta/Acme" papelera:no '
              'tipo:imagen,hoja "fase 1" 10:30 contenido:"orden de compra"', now=NOW)
    got = [(t.key, t.value, t.negate) for t in q.terms]
    assert ("name", "presupuesto", False) in got and ("name", "borrador", True) in got
    assert ("ext", ("pdf", "docx"), False) in got and ("size", (MB, 5 * MB), False) in got
    assert ("kind", ("image", "sheet"), False) in got and ("name", "fase 1", False) in got
    assert ("name", "10:30", False) in got                      # una clave que no se conoce: una palabra más
    assert ("content", "orden de compra", False) in got
    assert q.places == ["Mi carpeta/Acme"] and q.trash == "without" and not q.problems
    assert q.wants_text


@pytest.mark.parametrize("locale, size", [("en", "size:>1MB"), ("es", "tamaño:>1MB")])
def test_the_query_is_written_in_the_language_of_who_looks(locale, size):
    """Las fichas y los ejemplos escriben en el idioma de la web, y todo lo que escriben se entiende."""
    set_locale(locale)
    assert token("size", ">1MB") == size
    for kind, word in finder_query.written(finder_query.WRITE_KIND).items():
        q = parse(token("kind", word), now=NOW)
        assert [t.value for t in q.terms] == [(kind,)] and not q.problems, word
    for mode, word in finder_query.written(finder_query.WRITE_TRASH).items():
        q = parse(token("trash", word), now=NOW)
        assert q.trash == mode and not q.problems, word
    today = parse(token("modified", finder_query.written(finder_query.WRITE_TODAY)), now=NOW)
    assert [t.key for t in today.terms] == ["modified"] and not today.problems
    for key in ("name", "ext", "content"):
        assert [t.key for t in parse(token(key, "acta"), now=NOW).terms] == [key]


def test_what_is_not_understood_is_said_and_does_not_filter():
    q = parse("informe tamaño:mucho tipo:raro modificado:ayerx", now=NOW)
    assert [t.key for t in q.terms] == ["name"] and len(q.problems) == 3


@pytest.mark.parametrize("text, expected", [
    (">10MB", (10 * MB + 1, None)), (">=10MB", (10 * MB, None)), ("<1KB", (None, 1023)), ("1-5MB", (MB, 5 * MB)),
    ("500KB-2MB", (500 * 1024, 2 * MB)), ("1,5GB", (int(1.5 * 1024 ** 3), None)), ("10mb", (10 * MB, None))])
def test_sizes(text, expected):
    assert parse_size(text) == expected


def test_all_any_and_negation():
    pdf_big = entry("Presupuesto final.pdf", 3 * MB, days=2)
    old_txt = entry("notas.txt", 100, days=400)
    folder = entry("Presupuestos", is_dir=True)
    q = parse("presupuesto ext:pdf tamaño:>1MB modificado:<30d", now=NOW)
    assert q.check(pdf_big, now=NOW) is True and q.check(old_txt, now=NOW) is False
    assert q.check(folder, now=NOW) is False                  # una carpeta no tiene extensión ni tamaño
    q = parse("ext:txt modificado:<30d", match="any", now=NOW)
    assert q.check(pdf_big, now=NOW) and q.check(old_txt, now=NOW)
    assert parse("presupuesto -final", now=NOW).check(pdf_big, now=NOW) is False
    assert parse("tipo:carpeta", now=NOW).check(folder, now=NOW) is True


def test_dates():
    q = parse("modificado:2026-11", now=NOW)
    assert q.check(entry("a", days=10), now=NOW) and not q.check(entry("a", days=40), now=NOW)
    q = parse("modificado:>30d", now=NOW)
    assert q.check(entry("a", days=40), now=NOW) and not q.check(entry("a", days=10), now=NOW)
    q = parse("modificado:hoy", now=NOW)
    assert q.check(entry("a", days=0), now=NOW) and not q.check(entry("a", days=2), now=NOW)
    q = parse("modificado:2026-01..2026-03", now=NOW)
    assert not q.check(entry("a", days=10), now=NOW)


def test_content_needs_the_text():
    q = parse('contenido:"fase 1"', now=NOW)
    doc = entry("plan.docx", 1000)
    assert q.check(doc, None, now=NOW) is None                 # sin leer: no se sabe
    assert q.check(doc, "el plan de la fase 1", now=NOW) is True
    assert q.check(doc, "", now=NOW) is False
    inside = parse("acme", search_content=True, now=NOW)
    assert inside.check(entry("x.txt"), None, now=NOW) is None and inside.check(entry("x.txt"), "cliente acme", now=NOW)
    assert inside.check(entry("acme.txt"), None, now=NOW) is True     # en el nombre: no hace falta leerlo


def test_tokens_are_written_back():
    assert token("ext", "pdf") == "ext:pdf" and token("content", "orden de compra") == 'contenido:"orden de compra"'
    assert token("name", "fase 1", negate=True) == '-"fase 1"' and token("in", "Mi carpeta/A") == 'en:"Mi carpeta/A"'
    q = parse('a ext:pdf "b c"')
    assert q.without(q.terms[1]) == 'a "b c"'


class FakeBackend:
    def __init__(self, data):
        self.data = data

    def local_path(self, rel):
        return None

    def open(self, rel):
        return io.BytesIO(self.data), len(self.data), 0


def _zip(parts: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return out.getvalue()


def test_office_and_open_document_text():
    docx = _zip({"word/document.xml": '<w:document xmlns:w="w"><w:body><w:p><w:r><w:t>Presupuesto de la </w:t></w:r>'
                                      '<w:r><w:t>fase 1</w:t></w:r></w:p></w:body></w:document>'})
    assert "Presupuesto de la fase 1" in content.text_of(FakeBackend(docx), "a.docx", "a.docx", len(docx), 10 * MB)
    xlsx = _zip({"xl/sharedStrings.xml": '<sst xmlns="x"><si><t>Total anual</t></si></sst>'})
    assert "Total anual" in content.text_of(FakeBackend(xlsx), "a.xlsx", "a.xlsx", len(xlsx), 10 * MB)
    odt = _zip({"content.xml": '<office:document-content xmlns:office="o" xmlns:text="t"><office:body><text:p>'
                               'Acta de la <text:span>reunión</text:span></text:p></office:body></office:document-content>'})
    assert "Acta de la reunión" in content.text_of(FakeBackend(odt), "a.odt", "a.odt", len(odt), 10 * MB)
    # Un XML con DTD (entidades) no se lee: nada de «billion laughs»
    evil = _zip({"content.xml": '<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'})
    assert content.text_of(FakeBackend(evil), "a.odt", "a.odt", len(evil), 10 * MB) == ""
    # Lo roto o demasiado grande: vacío, sin fallar
    assert content.text_of(FakeBackend(b"no es un zip"), "a.docx", "a.docx", 12, 10 * MB) == ""
    assert content.text_of(FakeBackend(docx), "a.docx", "a.docx", 20 * MB, 10 * MB) == ""


def test_plain_text_and_snippets():
    data = "línea uno\nEl Presupuesto aprobado\notra".encode()
    text = content.text_of(FakeBackend(data), "n.txt", "n.txt", len(data), MB)
    assert content.snippet(text, ["presupuesto"]) == ("línea uno El ", "Presupuesto", " aprobado otra")
    lines = content.matching_lines(text, ["presupuesto"], context=0)
    assert lines == [{"n": 2, "parts": [("El ", False), ("Presupuesto", True), (" aprobado", False)], "hit": True}]
    assert not content.readable("foto.jpg") and content.readable("notas.md") and content.readable("x.docx")


def _pdf(text: str) -> bytes:
    """Un PDF mínimo con una línea de texto (Helvetica), escrito a mano con sus desplazamientos."""
    stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def test_pdf_text_when_pypdf_is_installed():
    pytest.importorskip("pypdf")
    data = _pdf("El presupuesto de la fase 1")
    assert "presupuesto de la fase 1" in content.text_of(FakeBackend(data), "a.pdf", "a.pdf", len(data), MB)
    assert content.readable("a.pdf")
    assert content.text_of(FakeBackend(b"%PDF roto"), "b.pdf", "b.pdf", 9, MB) == ""      # roto: vacío, sin fallar


# --------------------------------------------------------------------------- huellas y duplicados

def test_the_duplicates_term():
    q = parse("duplicados: tamaño:>1MB informe")
    assert q.duplicates and not q.empty and [t.key for t in q.filters] == ["size", "name"]
    assert parse("duplicados:si").duplicates and parse("repetidos:").duplicates
    assert not parse("-duplicados:").duplicates
    assert parse("duplicados:quizá").problems
    assert token("duplicates", "") == "duplicados:"


def test_what_each_storage_gives_when_listing(tmp_path):
    """Lo que dan gratis al listar: el inodo del disco, el ETag de S3 (también como huella «s3-etag») y, de WebDAV,
    getetag, oc:fileid y la mejor de oc:checksums."""
    from storageweb.core.backends.local import LocalBackend
    from storageweb.core.backends.s3 import etag_hash
    from storageweb.core.backends.webdav import _parse_multistatus
    (tmp_path / "a.txt").write_text("a")
    disk = LocalBackend(tmp_path, tmp_path)
    entry = next(e for e in disk.listdir_ids("") if e.name == "a.txt")
    assert entry.storage_id and entry.storage_id != "0:0"
    (tmp_path / "a.txt").rename(tmp_path / "b.txt")                  # renombrado: el mismo id
    assert next(e for e in disk.listdir_ids("") if e.name == "b.txt").storage_id == entry.storage_id
    assert etag_hash("9f2c" * 8) == {"hash": "9f2c" * 8, "hash_kind": "s3-etag"} and etag_hash("abc") == {}
    xml = ('<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:response>'
           '<d:href>/dav/x.pdf</d:href><d:propstat><d:prop><d:getcontentlength>3</d:getcontentlength>'
           '<d:getetag>"abc123"</d:getetag><oc:fileid>00042</oc:fileid><oc:checksums><oc:checksum>SHA1:DEADBEEF '
           'MD5:CAFE</oc:checksum></oc:checksums></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>'
           '<d:propstat><d:prop><oc:x/></d:prop><d:status>HTTP/1.1 404 Not Found</d:status></d:propstat>'
           '</d:response></d:multistatus>').encode()
    (_href, dav), = _parse_multistatus(xml)
    assert (dav.etag, dav.storage_id, dav.hash, dav.hash_kind) == ("abc123", "00042", "deadbeef", "sha1")


def test_two_folders_of_storageweb_seeing_one_file_count_once(tmp_path):
    """Una carpeta compartida dentro de otra ve el mismo archivo dos veces: es una copia, no dos."""
    from storageweb.core.finder.duplicates import _physical
    outer = _physical(f"local|{tmp_path}", "equipo/a.pdf")
    inner = _physical(f"local|{tmp_path / 'equipo'}", "a.pdf")
    assert outer == inner
    assert _physical(r"smb|\\nas\files\sw", "A/b.pdf") == _physical(r"smb|\\NAS\files\sw\a", "b.pdf")
    assert _physical("s3|s3://b/sw", "a/b") != _physical("s3|s3://b/sw", "a/B")


def test_a_moved_file_without_id_is_recognised_by_size_date_and_name(db_conn):
    """Sin id (S3, SFTP…): lo que se fue y aparece con el mismo tamaño, fecha y marca y el mismo nombre (movido) o
    carpeta (renombrado) es el mismo; con otro nombre en otra carpeta, no."""
    from storageweb.db.repositories import finder_index as repo
    repo.upsert_file(db_conn, "s3|x", "a/informe.pdf", "a", "informe.pdf", "informe.pdf", "pdf", False, 10, 5.0, "",
                     etag="e1")
    repo.mark_gone(db_conn, "s3|x", "a/informe.pdf", "2026-12-05T10:00:00Z")
    assert repo.gone_like(db_conn, "s3|x", 10, 5.0, "e1", "informe.pdf", "b")["rel"] == "a/informe.pdf"   # movido
    assert repo.gone_like(db_conn, "s3|x", 10, 5.0, "e1", "otro.pdf", "a") is not None                   # renombrado
    assert repo.gone_like(db_conn, "s3|x", 10, 5.0, "e1", "otro.pdf", "b") is None                       # otro archivo
    assert repo.gone_like(db_conn, "s3|x", 10, 5.0, "e2", "informe.pdf", "b") is None                    # otra marca
    repo.move_row(db_conn, "s3|x", "a/informe.pdf", "b/informe.pdf", "b", "informe.pdf", "informe.pdf", "pdf")
    row = repo.file_at(db_conn, "s3|x", "b/informe.pdf")
    assert row is not None and row["gone_at"] is None and row["etag"] == "e1"
