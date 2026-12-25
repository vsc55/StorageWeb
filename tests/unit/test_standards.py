"""Las normas (AGENTS.md, CODING_STANDARDS.md, DESIGN_SYSTEM.md y agents/) solo citan lo que existe: un archivo, una
función, una macro o una clase que se renombra o se quita, y sigue escrita ahí, falla aquí."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUIDES = ["AGENTS.md", "CODING_STANDARDS.md", "DESIGN_SYSTEM.md",
          *sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "agents").glob("*.md"))]
# Donde se busca lo que citan (no en las propias normas: se darían la razón a sí mismas)
WHERE = ("src", "tests", "clients", "docs", "tools", "packaging", "requirements", ".github", ".vscode",
         "pyproject.toml", "mkdocs.yml", "Dockerfile", "compose.yaml", "CHANGELOG.md", "CONTRIBUTING.md", "README.md",
         "SECURITY.md", *GUIDES)
TEXT = {".py", ".js", ".mjs", ".css", ".html", ".md", ".yml", ".yaml", ".toml", ".sql", ".json", ".po", ".txt", ".sh"}
WORD = re.compile(r"[A-Za-z_][\w-]{2,}")
FILE = re.compile(r"[\w.-]+(/[\w.-]+)+\.(py|js|mjs|css|html|md|ya?ml|toml|sql|json|txt|sh)")
# Lo que se cita sin que exista: los ejemplos de lo que no se hace y los nombres de muestra
EXAMPLES = {
    "CODING_STANDARDS.md": {"SECCION", "camelCase", "seccion_campo", "f-seccion-campo"},
    "DESIGN_SYSTEM.md": {"css/admin/NN-tema.css", "css/files/NN-tema.css", "jm-"},
    "agents/administracion.md": {"path-with-dashes"},
    "agents/web.md": {"css/admin/NN-tema.css", "css/files/NN-tema.css", "data-spec"},     # data-spec: el que no se usa
    "agents/vscode.md": {".vscode/settings.json"},                                      # el de la carpeta de cada uno
}


@lru_cache(maxsize=1)
def _repo() -> tuple[set[str], set[str]]:
    """Los archivos y carpetas del proyecto y todas las palabras que hay en ellos."""
    paths, words = set(), set()
    for path in [p for where in WHERE for p in ((ROOT / where).rglob("*") if (ROOT / where).is_dir() else [ROOT / where])]:
        name = path.relative_to(ROOT).as_posix()
        if "__pycache__" in name or not path.is_file():
            continue
        parts = name.split("/")
        paths |= {"/".join(parts[i:j]) for i in range(len(parts)) for j in range(i + 1, len(parts) + 1)}
        words.add(path.stem)
        if path.suffix in TEXT and "/vendor/" not in name and name not in GUIDES and name != "tests/unit/test_standards.py":
            words |= set(WORD.findall(path.read_text(encoding="utf-8", errors="ignore")))
    return paths, words


def _cited(text: str) -> list[str]:
    """Lo escrito entre comillas de código, sin los bloques."""
    return sorted(set(re.findall(r"(?<!`)`([^`\n]+)`(?!`)", re.sub(r"```.*?```", "", text, flags=re.S))))


def _exists(word: str, words: set[str]) -> bool:
    """La palabra, o alguna que empiece (``mt-*``) o acabe (``<qué>_mono``) así. Un ``data-*`` vale también como lo
    escribe el JavaScript (``dataset.colActions``)."""
    first, *rest = word.removeprefix("data-").split("-")
    if word in words or (word.startswith("data-") and first + "".join(w.capitalize() for w in rest) in words):
        return True
    return ((word.endswith(("-", "_")) and any(w.startswith(word) for w in words))
            or (word.startswith("_") and any(w.endswith(word) for w in words)))


def _missing(text: str, guide: str) -> list[str]:
    paths, words = _repo()
    out = []
    for quote in _cited(text):
        if FILE.fullmatch(quote):       # con carpeta, tiene que ser un archivo; sin ella puede ser uno que se genera
            if quote not in paths and quote not in EXAMPLES.get(guide, ()):
                out.append(quote)
            continue
        out += [f"{word}  (en `{quote}`)" for word in WORD.findall(quote)
                if word not in EXAMPLES.get(guide, ()) and not _exists(word, words)]
    return out


@pytest.mark.parametrize("guide", GUIDES)
def test_what_a_guide_cites_exists(guide):
    missing = _missing((ROOT / guide).read_text(encoding="utf-8"), guide)
    assert not missing, f"{guide} cita algo que ya no existe:\n  " + "\n  ".join(missing)


def test_the_check_sees_a_stale_name_and_a_stale_file():
    text = "Usa `forms.remembered` y `sw_never_existed()`, de `core/not_a_module.py`."
    assert _missing(text, "") == ["core/not_a_module.py", "sw_never_existed  (en `sw_never_existed()`)"]
