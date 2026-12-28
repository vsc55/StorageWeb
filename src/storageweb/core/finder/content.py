"""El texto de dentro de un archivo, para buscar en él: texto plano (lo que abre el visor como texto y lo que no tiene
bytes nulos), Office (``.docx``, ``.xlsx``, ``.pptx``) y OpenDocument (``.odt``, ``.ods``, ``.odp``) —ZIP con XML,
leídos con la biblioteca estándar por :mod:`storageweb.xmlsafe`— y PDF con ``pypdf`` si está instalado (el extra
``[search]``; sin él, los PDF solo por el nombre).

Todo con límites: el archivo como mucho ``max_bytes`` (lo más grande no se lee), lo descomprimido de cada parte de un
ZIP como mucho :data:`MAX_UNZIPPED` (una «bomba» no llena la memoria) y el texto que se devuelve, :data:`READ_TEXT_BYTES`.
Nada de esto lanza: lo que no se puede leer devuelve ``""``."""
from __future__ import annotations

import importlib.util
import io
import logging
import re
from xml.etree.ElementTree import ParseError
import zipfile

from ... import xmlsafe
from ...text import fold
from .. import preview


_log = logging.getLogger(__name__)

MAX_UNZIPPED = 64 * 1024 * 1024      # de cada parte de un Office u OpenDocument
READ_TEXT_BYTES = 8 * 1024 * 1024           # el texto que se mira de un archivo
MAX_PDF_PAGES = 500

OOXML = {"docx": ("word/document.xml", "word/header", "word/footer", "word/footnotes.xml", "word/endnotes.xml"),
         "docm": ("word/document.xml",),
         "xlsx": ("xl/sharedStrings.xml", "xl/worksheets/sheet"), "xlsm": ("xl/sharedStrings.xml", "xl/worksheets/sheet"),
         "pptx": ("ppt/slides/slide", "ppt/notesSlides/notesSlide")}
ODF = frozenset({"odt", "ods", "odp", "odg"})
# Binarios conocidos que no merece la pena leer como texto (lo demás se mira: si no tiene bytes nulos, es texto)
BINARY = frozenset({"zip", "rar", "7z", "gz", "tgz", "bz2", "xz", "zst", "iso", "exe", "dll", "so", "bin", "dmg",
                    "msi", "jar", "class", "o", "a", "lib", "pyc", "db", "sqlite", "mdb", "accdb", "doc", "xls", "ppt",
                    "mp3", "mp4", "m4a", "m4v", "mov", "avi", "mkv", "wmv", "webm", "ogg", "flac", "wav", "png", "jpg",
                    "jpeg", "gif", "webp", "bmp", "ico", "avif", "heic", "tif", "tiff", "psd", "ttf", "otf", "woff",
                    "woff2"})


def pdf_available() -> bool:
    """Si ``pypdf`` (el extra ``[search]``) está instalado. Sin importarlo: lo pregunta la página de Buscar al pintarse
    e importarlo tarda ~0,4 s (se importa al leer un PDF)."""
    return importlib.util.find_spec("pypdf") is not None


def readable(name: str) -> bool:
    """Si de un archivo con este nombre se puede sacar texto (sin abrirlo)."""
    ext = preview.extension(name)
    if ext == "pdf":
        return pdf_available()
    return ext in OOXML or ext in ODF or ext not in BINARY


def extract(backend, rel: str, name: str, size: int, max_bytes: int) -> str:
    """El texto de ``rel`` sin mayúsculas ni tildes (:func:`storageweb.text.fold`), para buscar; ``""`` si no tiene
    texto, es más grande que ``max_bytes`` o no se puede leer."""
    return fold(text_of(backend, rel, name, size, max_bytes))


def text_of(backend, rel: str, name: str, size: int, max_bytes: int) -> str:
    """El texto de ``rel`` tal cual (para enseñar las líneas que coinciden); ``""`` si no se puede."""
    if size > max_bytes or not readable(name):
        return ""
    ext = preview.extension(name)
    try:
        if ext in OOXML or ext in ODF or ext == "pdf":
            data = _read(backend, rel, max_bytes)
            if ext == "pdf":
                return _pdf(data)
            return _office(data, ext)
        content = preview.read_text(backend, rel, size, max_bytes)
        return (content.text or "")[:READ_TEXT_BYTES]
    except Exception:  # noqa: BLE001 (un archivo raro o roto no para la búsqueda)
        _log.debug("Could not read the text of %s", rel, exc_info=True)
        return ""


_read = preview._read                # el principio del archivo (un byte más que el límite)


def _xml_text(data: bytes) -> str:
    """El texto de un XML de Office u OpenDocument: los trozos de texto, con un salto entre párrafos y celdas."""
    try:
        root = xmlsafe.parse(data)
    except ParseError:
        return ""
    parts = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in ("p", "tr", "br", "h", "si", "row", "tab"):
            parts.append("\n")
        if el.text and tag in ("t", "v", "p", "h", "span", "s", "a", "is", "text"):
            parts.append(el.text)
        if el.tail and tag in ("span", "s", "a", "tab", "line-break"):
            parts.append(el.tail)
    return re.sub(r"\n{2,}", "\n", "".join(parts)).strip()


def _office(data: bytes, ext: str) -> str:
    """El texto de un documento de Office o de OpenDocument (``ext``), como mucho ``READ_TEXT_BYTES`` caracteres. Las
    partes que descomprimidas pasan de ``MAX_UNZIPPED`` se saltan, digan lo que digan del tamaño que tienen (una
    bomba ZIP)."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if ext in ODF:
            wanted = ["content.xml"]
        else:
            prefixes = OOXML[ext]
            wanted = sorted(n for n in archive.namelist() if n.endswith(".xml") and n.startswith(prefixes))
        out, total = [], 0
        for part in wanted:
            try:
                info = archive.getinfo(part)
            except KeyError:
                continue
            if info.file_size > MAX_UNZIPPED:
                continue
            with archive.open(info) as fh:
                chunk = fh.read(MAX_UNZIPPED + 1)
            if len(chunk) > MAX_UNZIPPED:
                continue
            text = _xml_text(chunk)
            out.append(text)
            total += len(text)
            if total > READ_TEXT_BYTES:
                break
    return "\n".join(out)[:READ_TEXT_BYTES]


def _pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader  # noqa: PLC0415
    except ImportError:
        return ""
    # Un PDF roto o raro se trata como «sin texto»: los avisos de pypdf («EOF marker not found»…) no van al registro
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    reader = PdfReader(io.BytesIO(data))
    out, total = [], 0
    for page in reader.pages[:MAX_PDF_PAGES]:
        text = page.extract_text() or ""
        out.append(text)
        total += len(text)
        if total > READ_TEXT_BYTES:
            break
    return "\n".join(out)[:READ_TEXT_BYTES]


# --- lo que se enseña de la coincidencia ---------------------------------------------------------------------------------

def _find(folded: str, needles: list[str]) -> tuple[int, int] | None:
    best = None
    for needle in needles:
        i = folded.find(needle)
        if i >= 0 and (best is None or i < best[0]):
            best = (i, i + len(needle))
    return best


def snippet(text: str, needles: list[str], width: int = 70) -> tuple[str, str, str] | None:
    """El trozo de ``text`` alrededor de la primera coincidencia: (antes, lo que coincide, después), sin saltos de
    línea y con «…» si se corta. ``needles`` ya sin tildes (:func:`fold`); ``fold`` conserva la longitud en lo
    habitual, y si no, se busca en el texto original sin mayúsculas."""
    if not text or not needles:
        return None
    folded = fold(text)
    if len(folded) != len(text):
        folded = text.casefold() if len(text.casefold()) == len(text) else None
        if folded is None:
            return None
    hit = _find(folded, needles)
    if hit is None:
        return None
    start, end = hit
    before = text[max(0, start - width):start].replace("\n", " ")
    after = text[end:end + width].replace("\n", " ")
    return (("…" if start > width else "") + before.lstrip(), text[start:end],
            after.rstrip() + ("…" if end + width < len(text) else ""))


def matching_lines(text: str, needles: list[str], limit: int = 200, context: int = 1) -> list[dict]:
    """Las líneas que coinciden (y ``context`` alrededor) para el panel del resultado: ``{n, parts, hit}``, donde
    ``parts`` son trozos (texto, coincide) para resaltar sin HTML; ``gap`` marca un salto entre grupos."""
    lines = text.split("\n")
    hits = []
    for i, line in enumerate(lines):
        folded = fold(line)
        if len(folded) == len(line) and any(n in folded for n in needles):
            hits.append(i)
        if len(hits) >= limit:
            break
    shown, out, last = set(), [], None
    for i in hits:
        for j in range(max(0, i - context), min(len(lines), i + context + 1)):
            if j in shown:
                continue
            shown.add(j)
            if last is not None and j > last + 1:
                out.append({"gap": True})
            out.append({"n": j + 1, "parts": highlight(lines[j], needles), "hit": j == i})
            last = j
    return out


def highlight(line: str, needles: list[str]) -> list[tuple[str, bool]]:
    """``line`` en trozos (texto, coincide) para marcar lo buscado sin HTML (nombres, líneas del panel)."""
    folded = fold(line)
    if len(folded) != len(line):
        return [(line, False)]
    out, pos = [], 0
    while True:
        hit = _find(folded[pos:], needles)
        if hit is None or hit[1] == hit[0]:
            break
        a, b = pos + hit[0], pos + hit[1]
        if a > pos:
            out.append((line[pos:a], False))
        out.append((line[a:b], True))
        pos = b
    if pos < len(line):
        out.append((line[pos:], False))
    return out
