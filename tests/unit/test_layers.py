"""Las capas del código (CODING_STANDARDS.md, *Arquitectura*): cada una importa solo de las que tiene debajo, y Flask
no sale de ``web/``. Se mira el código sin ejecutarlo, también los imports de dentro de las funciones."""
from __future__ import annotations

import ast
import re
from functools import lru_cache
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "storageweb"
# De abajo arriba. Las de la misma altura (``db`` y ``providers``) tampoco se importan entre sí
LEVEL = {"settings": 0, "db": 1, "providers": 1, "core": 2, "web": 3, "cli": 3}
# Los que montan la aplicación y pueden usarlo todo; los demás módulos sueltos son herramientas y no usan ninguna capa
ASSEMBLY = {"__init__.py", "__main__.py", "app.py", "registry.py"}
FLASK_OUTSIDE_WEB = {"app.py"}
# Lo que va al revés a propósito: (archivo, capa que importa) y por qué. Añadir uno pide aprobarlo como cualquier norma
EXCEPTIONS = {
    ("settings/runtime.py", "db"): "los ajustes guardados desde la web viven en la base de datos",
    ("settings/store.py", "db"): "los ajustes guardados desde la web viven en la base de datos",
    ("settings/secretbox.py", "db"): "las credenciales cifradas viven en la base de datos",
    ("settings/fields/lookup.py", "core"): "las etiquetas de los permisos (al pedirlas)",
    ("cli/server.py", "web"): "serve arranca la web",
    ("cli/service.py", "web"): "el servicio de Windows arranca la web",
    ("cli/service_host.py", "web"): "el servicio de Windows arranca la web",
    ("changes.py", "core"): "la carpeta de una ruta (al pedirla)",
    ("siem.py", "settings"): "los valores de syslog que admite su ajuste",
}


@lru_cache(maxsize=None)
def _imports(path: Path) -> set[str]:
    """Los módulos que importa un archivo, enteros (``storageweb.core.people``, ``flask``)."""
    package = ("storageweb", *path.relative_to(SRC).parts[:-1])
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else ()
            base += tuple((node.module or "").split(".")) if node.module else ()
            found |= {".".join((*base, alias.name)) for alias in node.names}
    return found


def _crossings() -> set[tuple[str, str]]:
    """Cada import que no va hacia abajo: (archivo, capa que importa)."""
    out = set()
    for path in SRC.rglob("*.py"):
        name = path.relative_to(SRC).as_posix()
        own = name.split("/")[0]
        if name in ASSEMBLY:
            continue
        for module in _imports(path):
            parts = module.split(".")
            if parts[0] != "storageweb" or len(parts) < 2 or parts[1] not in LEVEL or parts[1] == own:
                continue
            if LEVEL[parts[1]] >= LEVEL.get(own, 0) or own not in LEVEL:
                out.add((name, parts[1]))
    return out


def test_every_layer_imports_only_from_the_ones_below():
    wrong = sorted(_crossings() - set(EXCEPTIONS))
    assert not wrong, "Importan de una capa que no tienen debajo (archivo, capa):\n" + "\n".join(map(str, wrong))


def test_exceptions_are_still_needed():
    stale = sorted(set(EXCEPTIONS) - _crossings())
    assert not stale, f"Ya no hacen falta: quítalas de EXCEPTIONS: {stale}"


def test_flask_stays_in_web():
    wrong = sorted(p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py")
                   if {m.split(".")[0] for m in _imports(p)} & {"flask", "jinja2"}
                   and not p.relative_to(SRC).as_posix().startswith("web/")
                   and p.relative_to(SRC).as_posix() not in FLASK_OUTSIDE_WEB)
    assert not wrong, f"Importan Flask fuera de web/: {wrong}"


# Los únicos que conocen el servidor web (ADR 0025): lo demás no se ata a él
WAITRESS_FILES = {"cli/server.py", "cli/service_host.py", "web/body_check.py", "web/transfers.py"}
# Los únicos que nombran sqlite3 (ADR 0026): los demás, también los repositorios, usan los nombres de db/types.py
SQLITE_FILES = {"db/connection.py", "db/copies.py", "db/mysql.py", "db/pool.py", "db/postgresql.py", "db/readonly.py",
                "db/schema.py", "db/server.py", "db/shared.py", "db/types.py"}


def test_the_web_server_is_named_in_its_own_files():
    found = {p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py")
             if "waitress" in {m.split(".")[0] for m in _imports(p)} or "waitress" in p.read_text(encoding="utf-8")}
    assert found <= WAITRESS_FILES, f"Nombran Waitress fuera de su sitio: {sorted(found - WAITRESS_FILES)}"


def test_sqlite_is_named_in_its_own_files():
    found = {p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py")
             if "sqlite3" in {m.split(".")[0] for m in _imports(p)}}
    assert found <= SQLITE_FILES, f"Usan sqlite3 en vez de db/types.py: {sorted(found - SQLITE_FILES)}"
    assert found == SQLITE_FILES, f"Ya no lo usan: quítalos de la lista: {sorted(SQLITE_FILES - found)}"


# Los repositorios cuyo archivo es de SQLite con cualquier motor: el índice de Buscar y lo que comparten los procesos de
# un equipo (db/shared.py)
ONLY_SQLITE = {"claims.py", "finder_index.py", "folder_usage.py", "processes.py", "seats.py", "written_paths.py"}
# Lo que solo entiende SQLite: en otro motor falla o, peor, contesta otra cosa. Para cada una hay una forma común o una
# pieza en db/sql.py
SQLITE_WORDS = re.compile(r"\bOR (IGNORE|REPLACE)\b|\bREPLACE INTO\b|\bINDEXED BY\b|\bNOCASE\b|\bGLOB\b|\bPRAGMA\b"
                          r"|\bsqlite_|\bjson_\w+\(|\b(strftime|date|datetime|julianday)\([a-z_.]+, \?"
                          r"|\browid\b|\blastrowid\b"
                          r"|\bLIMIT -1\b|\bIS (NOT )?\?|\bsubstr\([a-z_.]+, -|[ (]\+[a-z_]+ (=|IN)\b", re.IGNORECASE)


def test_the_repositories_write_sql_for_any_engine():
    files = [p for p in (SRC / "db" / "repositories").glob("*.py") if p.name not in ONLY_SQLITE]
    found = {f"{p.name}:{n}: {m[0].strip()}" for p in files
             for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
             if (m := SQLITE_WORDS.search(line))}
    assert not found, f"SQL que solo vale en SQLite: usa una forma común o una pieza de db/sql.py: {sorted(found)}"
