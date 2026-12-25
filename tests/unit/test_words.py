"""Una cosa, una palabra: los textos que ve la gente no usan las que se descartaron.

El diccionario es ``docs/desarrollo/TERMINOLOGY.md``. Aquí están solo las palabras que ya tuvieron otra y volverían
solas (se escriben sin pensar): se miran los textos de la aplicación en los dos idiomas, los de la extensión de
VS Code, la documentación, lo que explica cada ajuste y la referencia de la API."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from tests.unit.test_cited_pages import _catalog

ROOT = Path(__file__).resolve().parents[2]
LOCALE = ROOT / "src" / "storageweb" / "locale"
EXTENSION = ROOT / "clients" / "vscode"
# Cuentan cómo era antes, o hablan de las palabras mismas
NOT_CHECKED = {"proyecto", "decisiones", "TERMINOLOGY.md"}

# Lo que no se escribe → lo que se escribe
SPANISH = {
    r"deshabilit\w+|\bhabilitad[oa]s?": "desactivado (cuentas, grupos, proveedores) o apagado (funciones, ajustes)",
    r"\bficheros?\b": "archivo",
    r"\bordenador(?:es)?\b": "equipo",
    r"\bpor defecto\b": "predeterminado (lo que viene con StorageWeb y no se elimina: de serie)",
    r"\blibrer[ií]as?\b": "biblioteca",
    r"\blíneas? de órdenes\b": "línea de comandos",
    r"\binválid[oa]s?\b": "no válido",
    r"\bnombres? públicos?\b": "dirección pública",
    r"\b(?:ubicaci(?:ón|ones)|almacenamientos?) extern[oa]s?\b": "ubicación remota, almacenamiento remoto",
    r"\bapp de verificación\b": "aplicación de autenticación",
    r"\banonimato k\b": "k-anonimato",
    r"\beventos?\b": "suceso",
    r"\benlaces? compartidos?\b": "enlace para compartir",
    r"\bpantallas? de entrada\b": "página de inicio de sesión",
    r"\blimpiar\b": "vaciar (una lista), quitar (los filtros) o eliminar (lo antiguo)",
    r"\bquitar (?:la|una|el|un) (?:ubicación|credencial|proveedor|directorio|carpeta compartida)\b": "eliminar (deja de existir)",
    r"\d%(?![0-9A-F]{2})": "«90 %», con espacio",
}
ENGLISH = {
    r"\brefresh\b": "reload",
    r"\bpublic (?:name|URL)\b": "public address",
    r"\bexternal (?:location|storage)s?\b": "remote location, remote storage",
    r"\bshared links?\b": "share link",
    r"\binteger\b": "whole number",
    r"\bsign-?in screen\b": "sign-in page",
    r"\benrol\b": "enroll",
    r"\d %%?(?![(\w])": "«90%», without a space",
}
# Los nombres de otros se escriben como ellos
LITERAL = re.compile(r"[Vv]isor de eventos|«?(?:Habilitada|Deshabilitada)»?|`[^`\n]*`|```.*?```|refresh tokens?|están deshabilitadas|deshabilitadas quitan", re.S)


def _json(path: Path) -> list[str]:
    return list(json.loads(path.read_text(encoding="utf-8")).values())


def _spanish() -> list[tuple[str, str]]:
    found = [("messages.po", text) for text in _catalog(LOCALE / "es" / "LC_MESSAGES" / "messages.po", "msgstr")]
    for path in ("l10n/bundle.l10n.es.json", "package.nls.es.json", "policies/policies.nls.es.json"):
        found += [(path, text) for text in _json(EXTENSION / path)]
    pages = [p for p in (ROOT / "docs").rglob("*.md") if not set(p.relative_to(ROOT).parts) & NOT_CHECKED]
    pages += [EXTENSION / "README.md", ROOT / "src" / "storageweb" / "web" / "api" / "openapi.yaml"]
    for page in pages:                           # la referencia generada trae lo que explica cada ajuste
        text = LITERAL.sub("", page.read_text(encoding="utf-8"))
        found += [(page.relative_to(ROOT).as_posix(), line) for line in text.splitlines()]
    return found


def _english() -> list[tuple[str, str]]:
    found = [("messages.pot", text) for text in _catalog(LOCALE / "messages.pot", "msgid")]
    for path in ("package.nls.json", "policies/policies.nls.json"):
        found += [(path, text) for text in _json(EXTENSION / path)]
    texts = json.loads((EXTENSION / "l10n" / "bundle.l10n.es.json").read_text(encoding="utf-8"))
    return found + [("l10n", text) for text in texts]


def wrong(texts, words) -> list[str]:
    found = set()
    for where, text in texts:
        plain = LITERAL.sub("", text)
        for pattern, right in words.items():
            for m in re.finditer(pattern, plain, re.I):
                found.add(f"{where}: «{plain[max(0, m.start() - 40):m.end() + 30].strip()}» → {right}")
    return sorted(found)


@pytest.mark.parametrize(("texts", "words", "bad"), [
    (_spanish, SPANISH, "Un fichero por defecto"), (_english, ENGLISH, "Refresh the page")], ids=["es", "en"])
def test_discarded_words_do_not_come_back(texts, words, bad):
    assert wrong([("x", bad)], words), "el test ya no encuentra nada"
    found = wrong(texts(), words)
    assert not found, "\n" + "\n".join(found)
