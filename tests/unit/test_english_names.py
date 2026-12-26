"""El código se nombra en inglés: archivos, carpetas, funciones, clases, variables, argumentos, claves, clases de CSS,
columnas y pruebas. Los comentarios, los docstrings y la documentación (``docs/`` y ``agents/``) van en español.

Un nombre se parte en palabras (``test_sin_permiso``, ``inMuchos``, ``03-tablas``) y ninguna puede estar en
``spanish_words.txt``. No se miran los textos: los que se ven, los datos de muestra (la carpeta «plantillas», la persona
«ana») ni, en las pruebas, las claves de un diccionario, que también son datos."""
from __future__ import annotations

import ast
import functools
import re
import unicodedata
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORDS = {word for line in Path(__file__).with_name("spanish_words.txt").read_text(encoding="utf-8").splitlines()
         if not line.startswith("#") for word in line.split()}
CODE = ("src", "tests", "tools", "clients", "packaging", ".github", ".vscode")
NOT_OURS = {"vendor", "locale", "node_modules", "__pycache__"}
# Donde las claves de un diccionario no son nombres del código, y por qué
KEYS_ARE_DATA = {
    "src/storageweb/core/finder/query.py": "las palabras que escribe la gente en el buscador («tipo:», «carpeta:»)",
    "src/storageweb/web/static/js/debug.js": "los títulos de las columnas del panel DEV, que es solo en español",
    "src/storageweb/web/static/js/debug/": "los títulos de las columnas del panel DEV, que es solo en español",
    "tools/screenshots/": "los datos de muestra de las capturas",
    "tests/": "datos de las pruebas",
    "clients/vscode/test/": "datos de las pruebas",
}


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


@functools.lru_cache(maxsize=None)
def spanish(name: str) -> set[str]:
    """Las palabras españolas de un nombre."""
    return set(re.findall(r"[a-z]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", _plain(name)).lower())) & WORDS


def _files() -> list[str]:
    """Los archivos del código, sin lo de fuera, las traducciones ni la documentación."""
    paths = [p.relative_to(ROOT) for where in CODE for p in (ROOT / where).rglob("*")
             if p.is_file() and p.suffix != ".md"]
    return [p.as_posix() for p in paths if not NOT_OURS & set(p.parts)]


def _python(text: str) -> Iterator[tuple[str, bool]]:
    """Los nombres que define un archivo de Python, y si es la clave de un diccionario."""
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node.name, False
        elif isinstance(node, ast.arg):
            yield node.arg, False
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            yield node.id, False
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            yield node.attr, False
        elif isinstance(node, ast.Dict):
            yield from ((k.value, True) for k in node.keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str) and k.value.isidentifier())


def _javascript(text: str) -> Iterator[tuple[str, bool]]:
    text = re.sub(r"/\*.*?\*/|(?<![:\"'`/\\])//[^\n]*", "", text, flags=re.S)
    yield from ((name, False) for name in re.findall(r"\b(?:var|let|const|function|class)\s+([\w$]+)", text))
    yield from ((name, True) for name in re.findall(r"[{,]\s*([^\W\d]\w*)\s*:(?!:)", text))


def _css(text: str) -> Iterator[tuple[str, bool]]:
    text = re.sub(r"/\*.*?\*/|url\([^)]*\)", "", text, flags=re.S)
    yield from ((name, False) for name in re.findall(r"[.#]([a-zA-Z][\w-]+)|(--[a-z][\w-]*)", text) for name in name if name)


def _html(text: str) -> Iterator[tuple[str, bool]]:
    text = re.sub(r"\{#.*?#\}", "", text, flags=re.S)
    for value in re.findall(r'\b(?:id|name|class)="([^"]*)"', text):
        yield from ((name, False) for name in re.sub(r"\{\{.*?\}\}|\{%.*?%\}", " ", value, flags=re.S).split())
    yield from ((name, False) for name in re.findall(r"\{%-?\s*(?:set|macro|block)\s+(\w+)", text))
    yield from ((name, False) for name in re.findall(r"(?<![\w\"'\[-])(data-[a-z][a-z-]*)(?=[\s=>\"])", text))


def _sql(text: str) -> Iterator[tuple[str, bool]]:
    yield from ((name, False) for name in re.findall(r"\b[a-z_]\w*", re.sub(r"--[^\n]*|'[^']*'", "", text)))


READERS = {".py": _python, ".js": _javascript, ".mjs": _javascript, ".css": _css, ".html": _html, ".sql": _sql}


def test_files_and_folders_are_named_in_english():
    wrong = sorted(f for f in _files() if spanish(f))
    assert not wrong, "archivos con el nombre en español (en el código, en inglés):\n" + "\n".join(wrong)


def test_the_code_is_named_in_english():
    wrong = set()
    for file in _files():
        reader = READERS.get(Path(file).suffix)
        if reader is None:
            continue
        data = file.startswith(tuple(KEYS_ARE_DATA))
        for name, is_key in reader((ROOT / file).read_text(encoding="utf-8")):
            if spanish(name) and not (is_key and data):
                wrong.add(f"{file}: {name} ({', '.join(sorted(spanish(name)))})")
    assert not wrong, "nombres en español (en el código, en inglés):\n" + "\n".join(sorted(wrong))


def test_the_check_sees_a_spanish_name():
    assert spanish("css/admin/03-tablas.css") == {"tablas"} and spanish("inMuchos") == {"muchos"}
    assert spanish("test_sin_autenticacion") == {"sin", "autenticacion"} and spanish("contraseña") == {"contrasena"}
    assert not spanish("test_without_authentication") and not spanish("css/admin/03-tables.css")
    assert [n for n, _ in _python("def abrir(ruta):\n    self.fila = {'clave': 1}")] == ["abrir", "ruta", "fila", "clave"]
    assert dict(_javascript("var fila = { clave: 1 }; // var nada")) == {"fila": False, "clave": True}
    assert [n for n, _ in _css(".ficha { --hueco: 1px } /* .nada */")] == ["ficha", "--hueco"]
    assert [n for n, _ in _html('<p id="fila-{{ n }}" data-ruta="x">{# nada #}')] == ["fila-", "data-ruta"]
