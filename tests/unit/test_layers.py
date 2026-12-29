"""Las capas del código (CODING_STANDARDS.md, *Arquitectura*): cada una importa solo de las que tiene debajo, y Flask
no sale de ``web/``. Se mira el código sin ejecutarlo, también los imports de dentro de las funciones."""
from __future__ import annotations

import ast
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
# Los de fuera de db/ que usan SQLite más allá de anotar «Connection» o «Row» (ADR 0026): la lista solo puede bajar
SQLITE_OUTSIDE_DB = {
    "core/accounts/auth_methods.py", "core/backups/archive.py", "core/blocking/page.py", "core/diagnostics.py",
    "core/mfa/passkeys.py", "core/monitoring/reads.py", "core/overview.py", "core/quota.py", "core/server_folders.py",
    "core/tokens.py", "core/trash/checking.py", "core/trash/limits.py", "core/trash/page.py", "web/api/health.py",
    "web/devtools/masking.py", "web/devtools/recorder.py", "web/devtools/sql_console.py",
}


def test_the_web_server_is_named_in_its_own_files():
    found = {p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py")
             if "waitress" in {m.split(".")[0] for m in _imports(p)} or "waitress" in p.read_text(encoding="utf-8")}
    assert found <= WAITRESS_FILES, f"Nombran Waitress fuera de su sitio: {sorted(found - WAITRESS_FILES)}"


def test_nothing_new_outside_db_depends_on_sqlite():
    found = {p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py")
             if {m for m in _imports(p) if m.split(".")[0] == "sqlite3"} - {"sqlite3.Connection", "sqlite3.Row"}}
    found = {name for name in found if not name.startswith("db/")}
    assert found <= SQLITE_OUTSIDE_DB, f"Usan sqlite3 fuera de db/: {sorted(found - SQLITE_OUTSIDE_DB)}"
    assert found == SQLITE_OUTSIDE_DB, f"Ya no lo usan: quítalos de la lista: {sorted(SQLITE_OUTSIDE_DB - found)}"
