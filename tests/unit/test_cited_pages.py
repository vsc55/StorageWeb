"""Un texto que manda a otra página («Sistema → Almacenamiento → Disco del servidor») la nombra como se llama: la zona,
la página (``web/nav.py``) y, detrás, una pestaña o un campo que existe con ese nombre. Se miran los textos de la
aplicación, en los dos idiomas, la documentación y la referencia de la API."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from storageweb.i18n import set_locale
from storageweb.web import nav

ROOT = Path(__file__).resolve().parents[2]
LOCALE = ROOT / "src" / "storageweb" / "locale"
HISTORY = ("proyecto", "adr")                    # cuentan cómo se llamaba entonces


def _catalog(path: Path, key: str) -> set[str]:
    text = path.read_text(encoding="utf-8")
    blocks = re.findall(rf'^{key}(?:_plural|\[\d\])? ((?:".*"\n)+)', text, re.M)
    return {"".join(re.findall(r'"((?:[^"\\]|\\.)*)"', block)).replace('\\"', '"') for block in blocks} - {""}


def _texts(locale: str) -> tuple[set[str], list[tuple[str, str]]]:
    if locale == "en":
        known = _catalog(LOCALE / "messages.pot", "msgid")
        return known, [("messages.pot", text) for text in known]
    known = _catalog(LOCALE / "es" / "LC_MESSAGES" / "messages.po", "msgstr")
    pages = [p for p in (ROOT / "docs").rglob("*.md") if not set(p.parts) & set(HISTORY)]
    pages.append(ROOT / "src" / "storageweb" / "web" / "api" / "openapi.yaml")
    links = re.compile(r"\[([^\]]*)\]\([^)]*\)")
    return known, [("messages.po", text) for text in known] + [
        (p.relative_to(ROOT).as_posix(), links.sub(r"\1", p.read_text(encoding="utf-8"))) for p in pages]


def _named(text: str, names) -> bool:
    """``text`` es uno de los nombres, o empieza por él y sigue la frase."""
    return any(text == name or text.startswith(name + " ") for name in names)


def wrong(texts, known, zones) -> list[str]:
    cite = re.compile(rf"(?<!\w)(?<!→ )({'|'.join(map(re.escape, zones))})((?: → [^→.,;:()«»\"“”%*<|]+)+)")
    found = set()
    for where, text in texts:
        for m in cite.finditer(re.sub(r"\s+", " ", text)):
            page, *rest = [part.strip() for part in m[2].split("→")[1:]]
            if not _named(page, zones[m[1]]) or (rest and not _named(rest[0], known)):
                found.add(f"{where}: {m[0].strip()[:120]}")
    return sorted(found)


@pytest.mark.parametrize("locale", ["en", "es"])
def test_every_cited_page_exists(locale):
    set_locale(locale)
    zones = {str(zone.label): [str(page.label) for page in zone.pages] for zone in nav.ZONES}
    known, texts = _texts(locale)
    assert wrong([("x", f"{next(iter(zones))} → Nada")], known, zones), "el test ya no encuentra nada"
    assert not wrong(texts, known, zones)
