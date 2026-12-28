"""Lo que la documentación escribe como código existe: cada orden con sus opciones, cada ajuste, ruta de la API, variable
de entorno, archivo del repositorio y métrica. Y al revés, lo que tiene que estar: las capturas, las variables que lee el
programa y las tareas. (Las páginas y pestañas que cita un texto, en ``test_cited_pages.py``.)"""
from __future__ import annotations

import argparse
import functools
import re
from pathlib import Path

from tests.helpers import load_tool

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
SRC = ROOT / "src" / "storageweb"
gen_docs = load_tool("tools/gen_docs.py")

HISTORY = {"proyecto", "decisiones"}              # cuentan cómo era entonces, o lo que aún no hay
MADE_UP = {"docs/desarrollo/funcion-nueva.md"}    # una función inventada de principio a fin, con sus archivos
FENCE = re.compile(r"^( *)```([^\n]*)\n(.*?)^\1``` *$", re.M | re.S)


@functools.cache
def _pages() -> dict[str, str]:
    paths = [p for p in DOCS.rglob("*.md") if not set(p.relative_to(DOCS).parts) & HISTORY]
    paths += [*(ROOT / "agents").glob("*.md"), *(p for p in ROOT.glob("*.md") if p.name != "CHANGELOG.md")]
    return {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8") for p in paths}


def _code(text: str):
    """Cada línea de los bloques de código y cada trozo entre comillas de código."""
    for block in FENCE.finditer(text):
        yield from block[3].splitlines()
    yield from re.findall(r"(?<!`)`([^`\n]+)`(?!`)", FENCE.sub("", text))


def _cited(pattern: re.Pattern, wrong, pages=None) -> tuple[int, list[str]]:
    """Cuántas veces sale ``pattern`` en el código de las páginas, y las que ``wrong(m)`` dice que están mal."""
    count, found = 0, set()
    for page, text in (pages or _pages()).items():
        for line in _code(text):
            for m in pattern.finditer(line):
                count += 1
                if bad := wrong(m):
                    found.add(f"{page}: {bad} · {line.strip()[:110]}")
    return count, sorted(found)


# --------------------------------------------------------------------------- las órdenes

# «storageweb-admin backup-create», «python -m storageweb --config x serve», «docker exec storageweb storageweb user-list»
COMMAND = re.compile(r"(?:storageweb-admin|(?:^|-m |[/\\]bin[/\\]|Scripts\\|exec (?:-\w+ )*storageweb )storageweb(?:\.exe)?)"
                     r"(?P<before>(?: --[a-z-]+[ =]\S+)*) (?P<name>[a-z][a-z-]+)(?P<rest>[^|;&#>]*)")


def _options(parser: argparse.ArgumentParser) -> set[str]:
    return {option for action in parser._actions for option in action.option_strings}


def _wrong_command(m: re.Match) -> str | None:
    from storageweb.cli import build_parser
    parser = build_parser()
    commands = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices
    if m["name"] not in commands:
        return f"no hay ninguna orden {m['name']}"
    known = _options(parser) | _options(commands[m["name"]])
    unknown = set(re.findall(r"(?<=\s)--[a-z][\w-]*", m["before"] + m["rest"])) - known
    return f"{m['name']} no tiene {', '.join(sorted(unknown))}" if unknown else None


def test_every_cited_command_exists():
    assert _wrong_command(COMMAND.search("storageweb-admin restore copia.zip"))
    assert _wrong_command(COMMAND.search("python -m storageweb --config c.json serve --rapido"))
    count, wrong = _cited(COMMAND, _wrong_command)
    assert count > 100, "el test ya no encuentra las órdenes"
    assert not wrong, "\n".join(wrong)


# --------------------------------------------------------------------------- los ajustes

def _wrong_setting(m: re.Match) -> str | None:
    from storageweb.core import maintenance
    from storageweb.settings.defaults import DEFAULTS
    from storageweb.settings.fields import FIELDS
    path, some, _rest = m[0].partition("*") if "*" in m[0] else m[0].partition("<")
    if path in FIELDS or (some and any(key.startswith(path) for key in FIELDS)):         # «maintenance.backup_keep_*»
        return None
    if path.startswith("maintenance.schedule."):                                         # cada tarea, la suya
        return None if path.rpartition(".")[2] in {task.name for task in maintenance.tasks()} else f"no hay tarea {path}"
    node = DEFAULTS
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return f"no hay ningún ajuste {m[0]}"
        node = node[part]
    return None


def test_every_cited_setting_exists():
    """Menos en las páginas que explican el código, donde ``audit.log`` es una función y ``users.role``, una columna."""
    from storageweb.settings.defaults import DEFAULTS
    pattern = re.compile(rf"(?<![\w./\\<-])(?:{'|'.join(DEFAULTS)})(?:\.[a-z_0-9]+)*\.(?:[a-z_0-9]+\*?|\*|<\w+>)(?![\w(/.])")
    assert _wrong_setting(pattern.search("security.no_existe")) and _wrong_setting(pattern.search("finder.nada_*"))
    pages = {page: text for page, text in _pages().items() if page.startswith("docs/")
             and not re.search(r"/desarrollo/|/arquitectura/(index|flujos|datos)|/base-de-datos", page)}
    count, wrong = _cited(pattern, _wrong_setting, pages)
    assert count > 700, "el test ya no encuentra los ajustes"
    assert not wrong, "\n".join(wrong)


# --------------------------------------------------------------------------- las rutas de la API

def test_every_cited_api_route_exists():
    spec = gen_docs.load_openapi()["paths"]
    routes = {"/api/v1/docs", "/api/v1/openapi.yaml", *spec}       # las dos que no describe: son la descripción
    # Una dirección de archivo («{path}», «{address}») lleva barras: lo que va detrás de una fija vale
    known = [re.compile(re.sub(r"\\\{\w+\\\}", ".+", re.escape(route))) for route in routes]

    plain = {re.sub(r"\{\w+\}", "x", route) for route in routes}

    def wrong(m: re.Match) -> str | None:
        path = re.sub(r"<\w+>|\{\w+\}", "x", m[0]).rstrip("/.\\")
        inside = any(route.startswith(path + "/") for route in plain)                    # «/api/v1/admin»
        return None if inside or any(k.fullmatch(path) for k in known) else f"no hay ninguna ruta {path}"
    pattern = re.compile(r"(?<!web)/api/v1/[^\s\"'?`)|,;…*]+")
    assert wrong(pattern.search("/api/v1/nada")) and not wrong(pattern.search("/api/v1/admin"))
    count, found = _cited(pattern, wrong)
    assert count > 150, "el test ya no encuentra las rutas"
    assert not found, "\n".join(found)


# --------------------------------------------------------------------------- las variables de entorno

VARIABLE = re.compile(r"STORAGEWEB_[A-Z0-9_]*[A-Z0-9]")


def test_every_environment_variable_exists():
    from storageweb.settings.defaults import DEFAULTS
    from storageweb.settings.env import env_name
    known = {env_name(key) for key, _value in gen_docs.config_leaves(DEFAULTS)}
    for path in [*(p for folder in ("src", "packaging", "tools", "tests") for p in (ROOT / folder).rglob("*")),
                 *ROOT.glob("*ompose*.yaml"), ROOT / "Dockerfile"]:
        if path.is_file() and path != Path(__file__) and path.suffix not in (".pyc", ".webp", ".woff2", ".md"):
            known |= set(VARIABLE.findall(path.read_text(encoding="utf-8", errors="ignore")))
    by_uid = re.compile(r"STORAGEWEB_AUTH__(?:OIDC|SAML|LDAP)__PROVIDERS__")          # la de un proveedor lleva su uid
    wrong = sorted(f"{page}: {name}" for page, text in _pages().items() for name in set(VARIABLE.findall(text))
                   if name not in known and not by_uid.match(name) and not any(k.startswith(name + "_") for k in known))
    assert not wrong, "\n".join(wrong)


def test_the_other_variables_are_documented():
    """Las que no son un ajuste (esas las lleva la referencia generada) se explican en Archivos y rutas."""
    from storageweb.settings.env import ENV_ALIASES, ENV_OTHERS
    page = (DOCS / "referencia" / "rutas.md").read_text(encoding="utf-8")
    inner = {"STORAGEWEB_BIN"}                    # una variable de dentro de packaging/bin/storageweb-admin
    explained = set(VARIABLE.findall(page))
    assert not (ENV_OTHERS | set(ENV_ALIASES)) - inner - explained, "sin explicar en docs/referencia/rutas.md"


# --------------------------------------------------------------------------- archivos, enlaces e imágenes

@functools.cache
def _files() -> set[str]:
    """Los archivos del repositorio, sin los de cada equipo (entornos, cachés, la configuración de desarrollo)."""
    folders = [p for p in ROOT.iterdir() if p.is_dir() and p.name in ("src", "tests", "tools", "docs", "agents", "clients",
                                                                      "packaging", "requirements", ".github", ".vscode", "config")]
    found = [p for folder in folders for p in folder.rglob("*") if "node_modules" not in p.parts]
    return {p.relative_to(ROOT).as_posix() for p in (*found, *ROOT.iterdir()) if p.is_file()}


def test_every_cited_file_exists():
    """``src/…``, ``tools/…`` o lo que baste para dar con él (``web/nav.py``). Los de ejemplo llevan «NN» o «mi»."""
    ends = {"/".join(parts[i:]) for parts in (f.split("/") for f in _files()) for i in range(len(parts))}
    example = re.compile(r"(^|/)(NNN?[_-]|mi[_-]|minube|locale/pt/)")
    pattern = re.compile(r"(?<![\w./\\<~$}-])(?:[\w.-]+/)+[\w.-]+\.(?:py|js|mjs|css|html|yaml|yml|sh|sql|toml|po|service|timer)"
                         r"(?![\w/*.<])")

    def wrong(m: re.Match) -> str | None:
        path = m[0].removeprefix("./")
        return None if path in ends or path.removeprefix("storageweb/") in ends or example.search(path) \
            else f"no existe {path}"
    assert wrong(pattern.search("core/no_existe.py")) and not wrong(pattern.search("web/nav.py"))
    count, found = _cited(pattern, wrong, {p: text for p, text in _pages().items() if p not in MADE_UP})
    assert count > 500, "el test ya no encuentra los archivos"
    assert not found, "\n".join(found)


def test_links_outside_the_site_work():
    """Los del README, las normas y las guías de ``agents/``: MkDocs solo mira los de ``docs/``."""
    wrong = [f"{page}: {target}" for page, text in _pages().items() if not page.startswith("docs/")
             for target in re.findall(r"\]\(([^)\s#]+)", re.sub(r"`[^`\n]*`", "", FENCE.sub("", text)))
             if not re.match(r"[a-z]+:", target) and not (ROOT / page).parent.joinpath(target).exists()]
    assert not wrong, "\n".join(wrong)


def test_every_screenshot_is_taken_and_used():
    """Cada captura de ``docs/img/`` la hace la demo (``plan.py``) y sale en una página, con su texto."""
    plan = (ROOT / "tools" / "screenshots" / "demo" / "plan.py").read_text(encoding="utf-8")
    taken = set(re.findall(r"\"file\": \"([\w/-]+\.webp)\"", plan))
    there = {p.relative_to(DOCS / "img").as_posix() for p in (DOCS / "img").rglob("*.webp")}
    image = re.compile(r"!\[([^\]]*)\]\([^)\s]*img/([\w/-]+\.webp)")
    small = re.compile(r"<img src=\"[^\"]*img/([\w/-]+\.webp)\" alt=\"([^\"]*)\"")           # con su ancho
    shown = [m for text in _pages().values() for m in (*image.findall(text), *(m[::-1] for m in small.findall(text)))]
    assert taken == there, "falta hacerla (tools/screenshots/demo) o ya no se hace"
    assert {name for _alt, name in shown} == there, "una captura que no enseña ninguna página, o que no hay"
    assert not [name for alt, name in shown if len(alt) < 15], "sin el texto que dice qué se ve"


def test_every_code_block_says_its_language():
    """El de la salida de una orden o un árbol de carpetas es ``text``: sin él, cada visor lo colorea a su manera."""
    wrong = [f"{page}:{text[:m.start()].count(chr(10)) + 1}" for page, text in _pages().items()
             for m in FENCE.finditer(text) if not m[2].strip()]
    assert not wrong, "\n".join(wrong)


# --------------------------------------------------------------------------- las tareas y las métricas

def test_every_task_is_documented():
    """La tabla de Mantenimiento tiene una fila por tarea, con el nombre que se ve."""
    from storageweb.core import maintenance
    from storageweb.i18n import set_locale
    page = (DOCS / "administracion" / "sistema" / "mantenimiento.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| ([^|]+) \|", page.split("| Tarea | Qué hace |")[1].split("\n\n")[0], re.M)
    set_locale("es")
    assert sorted(row for row in rows if not row.startswith("-")) == sorted(str(task.label) for task in maintenance.tasks())


def test_the_metrics_are_the_real_ones():
    text = (DOCS / "administracion" / "sistema" / "monitorizacion.md").read_text(encoding="utf-8")
    code = "\n".join(p.read_text(encoding="utf-8") for p in SRC.rglob("*.py"))
    given = set(re.findall(r"[\"'](storageweb_[a-z_]+)[\"']", code))
    cited = {re.sub(r"_(?:bucket|sum|count)$", "", name) if name not in given else name
             for name in re.findall(r"\bstorageweb_[a-z_]+[a-z]\b", text)}
    assert len(given) > 10 and not cited - given, sorted(cited - given)
