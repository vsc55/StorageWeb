"""Lo que une las plantillas, el JavaScript y el CSS son nombres sueltos (``data-*``, id y clases): si uno cambia solo
en un lado, nada falla, simplemente deja de funcionar. Aquí se mira que lo que uno lee, otro lo escriba, y al revés.

Lo que queda por limpiar está en ``hooks_pending.txt`` (qué, nombre), una lista que **solo encoge**
(``python -m tests.unit.test_hooks`` quita lo ya arreglado; nunca añade)."""
from __future__ import annotations

import functools
import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "storageweb"
WEB = PACKAGE / "web"
PENDING = Path(__file__).with_name("hooks_pending.txt")

# Los lee algo de fuera de StorageWeb: los gestores de contraseñas, para no ofrecerse en ese campo
FOR_OTHERS = {"data-bwignore", "data-lpignore", "data-form-type", "data-1p-ignore"}
# Las pone highlight.js (static/vendor/highlight/) al colorear el código
HIGHLIGHT = re.compile(r"hljs-.*|(class|escape|function|language)_")

ATTRIBUTE = re.compile(r"data-[a-z][a-z0-9-]*")
SELECTOR = re.compile(r"\[\s*(data-[a-z][a-z0-9-]*)")
RULE = re.compile(r"([^{}]+)\{")


def _files(where: Path, pattern: str, comments: str) -> list[str]:
    return [re.sub(comments, "", p.read_text(encoding="utf-8"), flags=re.S | re.M) for p in sorted(where.rglob(pattern))]


@functools.lru_cache(maxsize=1)
def _sources():
    return (_files(WEB / "templates", "*.html", r"\{#.*?#\}"),
            _files(WEB / "static" / "js", "*.js", r"^\s*(?://|\*|/\*).*?$"),
            _files(WEB / "static" / "css", "*.css", r"/\*.*?\*/"),
            _files(PACKAGE, "*.py", r"^\s*#.*?$"))


def _kebab(name: str) -> str:
    return "data-" + re.sub(r"[A-Z]", lambda m: "-" + m[0].lower(), name)


@functools.lru_cache(maxsize=1)
def attributes() -> tuple[set[str], set[str]]:
    """Los ``data-*`` que alguien escribe y los que alguien lee."""
    templates, scripts, sheets, python = _sources()
    written, read = set(), set()
    for text in [*templates, *python]:
        chosen = {m.start(1) for m in SELECTOR.finditer(text)}
        for m in ATTRIBUTE.finditer(text):
            (read if m.start() in chosen else written).add(m[0])
    for text in scripts:
        chosen = {m.start(1) for m in SELECTOR.finditer(text)}
        for m in ATTRIBUTE.finditer(text):
            before, after = text[max(0, m.start() - 40):m.start()], text[m.end():m.end() + 1]
            if m.start() in chosen or re.search(r"(?:get|has|remove)Attribute\(\s*[\"'`]$", before):
                read.add(m[0])
            elif after == "=" or re.search(r"setAttribute\(\s*[\"'`]$", before):
                written.add(m[0])
            else:                                # suelto en un texto: puede ser las dos cosas
                read.add(m[0])
                written.add(m[0])
        for m in re.finditer(r"dataset\.([a-zA-Z]+)\s*(=(?!=)|\+=)?", text):
            (written if m[2] else read).add(_kebab(m[1]))
        for m in re.finditer(r"\bdataset:\s*\{([^}]*)\}", text):
            written |= {_kebab(name) for name in re.findall(r"([a-zA-Z]+)\s*[:,}]", m[1] + "}")}
    for text in sheets:
        read |= set(SELECTOR.findall(text)) | set(re.findall(r"attr\((data-[\w-]+)", text))
    return written, read


def _known(name: str, names: set[str]) -> bool:
    """Está, o se compone con uno que acaba en guion (``"data-tz-" + key``)."""
    return name in names or any(n.endswith("-") and (name.startswith(n) or name == n[:-1]) for n in names)


def _ids_missing() -> set[str]:
    """Los id que buscan el JavaScript y el CSS, y los de las partes que se renuevan, que no tiene ninguna página."""
    templates, scripts, sheets, python = _sources()
    everything = [*templates, *scripts, *python]
    given = {v for text in everything for v in re.findall(r"\bid=\\?[\"']([^\"']+)", text)}
    given |= {v for text in everything for v in re.findall(r"[\"']([a-zA-Z][\w-]*)[\"']", text)}   # el de una macro
    starts = {re.split(r"\{\{|\{%|\$\{", v)[0] for v in given if re.search(r"\{\{|\{%|\$\{", v)} - {""}
    starts |= {v for v in given if v.endswith("-")}
    wanted = set()
    for text in scripts:
        wanted |= set(re.findall(r"getElementById\(\s*[\"']([\w-]+)[\"']\s*\)", text))
        wanted |= set(re.findall(r"[\"'`, (>+~]#([a-zA-Z][\w-]*)(?=[\"'`\s,.\[:>)])", text))
    for text in sheets:
        wanted |= {i for rule in RULE.findall(text) for i in re.findall(r"#([a-zA-Z][\w-]*)", rule)}
    for text in templates:
        for parts in re.findall(r"data-(?:quiet-swap|quiet-remove|soft-parts|jobs-swap)=\"([^\"]*)\"", text):
            wanted |= set(re.findall(r"#([a-zA-Z][\w-]*)(?=\s*(?:,|$))", parts))
    return {i for i in wanted if i not in given and not i.endswith("-") and not any(i.startswith(s) for s in starts)}


def _classes_unused() -> set[str]:
    """Las clases del CSS que no escribe nadie."""
    templates, scripts, sheets, python = _sources()
    text = "\n".join([*templates, *scripts, *python])
    words = set(re.findall(r"[a-zA-Z_][\w-]*", text))
    starts = {w for w in re.findall(r"([a-zA-Z]\w*-[\w-]*)(?=\{|\$\{|[\"'`]\s*(?:\+|~))", text)}
    classes = {c for sheet in sheets for rule in RULE.findall(sheet) if not rule.strip().startswith("@")
               for c in re.findall(r"\.(-?[a-zA-Z_][\w-]*)", rule)}
    return {c for c in classes if c not in words and not HIGHLIGHT.fullmatch(c)
            and not any(c.startswith(s) for s in starts)}


@functools.lru_cache(maxsize=1)
def found() -> set[tuple[str, str]]:
    written, read = attributes()
    return ({("nadie-lo-escribe", n) for n in read if not n.endswith("-") and not _known(n, written)}
            | {("nadie-lo-lee", n) for n in written - FOR_OTHERS if not n.endswith("-") and not _known(n, read)}
            | {("id-que-no-existe", n) for n in _ids_missing()}
            | {("clase-sin-uso", n) for n in _classes_unused()})


def pending() -> set[tuple[str, str]]:
    return {tuple(line.split("\t")) for line in PENDING.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")}


@pytest.mark.parametrize("what", ["nadie-lo-escribe", "nadie-lo-lee", "id-que-no-existe", "clase-sin-uso"])
def test_both_sides_use_the_same_name(what):
    new = sorted(name for kind, name in found() - pending() if kind == what)
    assert not new, f"{what}: {', '.join(new)}"


FIELD = re.compile(r"""\[name=\\?["']?([a-z_]+)\\?["']?\]|\.elements\.([a-z_]+)\b|\.elements\["([a-z_]+)"\]""")


def test_every_field_the_scripts_and_styles_look_for_exists():
    """``[name=x]`` y ``form.elements.x`` buscan un campo de un formulario: si cambia de nombre y ellos no, no encuentran
    nada y no lo dicen. Los que se montan por partes (``{{ key }}_enabled``) valen si su final existe."""
    templates, scripts, sheets, _python = _sources()
    pages = "\n".join(templates)
    known = set(re.findall(r"""\bname=["']([a-z_]+)["']|'([a-z_]+)'""", pages))
    known = {name for pair in known for name in pair if name} | {"_csrf", "length"}
    ends = set(re.findall(r"""\bname="[^"]*\}([a-z_]+)\"""", pages))
    missing = set()
    for text in [*scripts, *sheets, *re.findall(r'data-[a-z-]+="([^"]*\[name=[^"]*)"', pages)]:
        made = set(re.findall(r"""\.name = "([a-z_]+)"|<[a-z]+[^>]*\bname="([a-z_]+)\"""", text))
        made = {name for pair in made for name in pair if name}
        for m in FIELD.finditer(text):
            name = m[1] or m[2] or m[3]
            if name not in known | made and not any(name.endswith(end) for end in ends):
                missing.add(name)
    assert not missing, f"campos que se buscan y no existen: {sorted(missing)}"


TONED = re.compile(r"""([a-z][a-z0-9-]*-)\{\{ *[a-z_.]*tone *\}\}""")


def test_a_class_made_with_a_tone_has_its_rule():
    """``ov-count-{{ t.tone }}`` acaba en ok, info, warn o bad: si la hoja la llama de otra forma (``-danger``), la pieza
    se queda sin color y nada lo dice. ``is-`` lo comparten muchas piezas y no se puede saber cuál le toca."""
    templates, _scripts, sheets, _python = _sources()
    rules = set(re.findall(r"\.([a-z][a-z0-9-]*)", "\n".join(sheets)))
    prefixes = {m[1] for text in templates for m in TONED.finditer(text)} - {"is-"}
    assert prefixes, "ya no se compone ninguna: este test sobra"
    missing = sorted(prefix + "bad" for prefix in prefixes if prefix + "bad" not in rules)
    assert not missing, f"sin regla en css/: {missing}"


def test_the_pending_list_only_shrinks():
    gone = sorted(pending() - found())
    assert not gone, "ya arreglados: quítalos de hooks_pending.txt (python -m tests.unit.test_hooks): " + str(gone)


if __name__ == "__main__":                       # quita de la lista lo que ya no está; nunca añade
    kept = [line for line in PENDING.read_text(encoding="utf-8").splitlines()
            if not line or line.startswith("#") or tuple(line.split("\t")) in found()]
    PENDING.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")
