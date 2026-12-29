"""Cada tabla tiene una sola puerta en core, y nada más de la aplicación (core, web, cli…) importa su repositorio:
``core/people.py`` para las cuentas (``db/repositories/users``), ``core/groups/`` para los grupos (también los
directorios de los proveedores), ``core/tokens.py`` para los tokens… (``DOORS``; una puerta que termina en ``/`` es un
paquete entero). Dentro de ``db/`` sí (los repositorios que guardan quién hizo algo buscan su cuenta al escribir:
``users.id_of``/``account_of``), y en la capa de ajustes (``settings/``): está por debajo de core y guarda lo suyo
(``secretbox`` vuelve a cifrar las semillas de la verificación en dos pasos)."""
import ast
import pathlib

import storageweb

import pytest

ROOT = pathlib.Path(storageweb.__file__).parent
DOORS = {                                     # repositorio -> la única puerta a él (un archivo o un paquete, «/»)
    "users": "core/people.py",
    "groups": "core/groups/",
    "api_tokens": "core/tokens.py",
    "api_token_offers": "core/token_offers.py",
    "mfa": "core/mfa/",
    "one_time_values": "core/one_time.py",
    "ip_rules": "core/blocking/",
    "login_failures": "core/throttle.py",
    "notifications": "core/notifications/",
    "share_links": "core/links/",
    "uploads": "core/uploads.py",
    "pending_operations": "core/files/",
    "file_locks": "core/files/",
    "file_properties": "core/files/",
    "trash": "core/trash/",
    "sessions": "core/sessions/",
    "audit": "core/audit/",
    "processes": "core/processes.py",
    "folder_usage": "core/quota_ledger.py",
    "claims": "core/claims.py",
    "written_paths": "core/finder/index.py",
    "seats": "core/seats.py",
    "state": "core/state.py",                     # el estado interno (clave → JSON), no los ajustes
    "settings_values": "settings/store.py",       # los ajustes guardados: solo la capa de ajustes
    "catalog": "core/groups/",                    # carpetas, ubicaciones y cuotas de grupo: la capa de ajustes y las
                                                  # cuotas de grupo
    "roles": "core/roles.py",
    "favorites": "core/favorites.py",
    "recent": "core/recent.py",
    "maintenance_runs": "core/maintenance.py",
    "metrics_reads": "core/monitoring/",
    "maintenance_hours": "core/maintenance.py",
    "alert_snoozes": "core/alerts.py",
    "integrity": "core/integrity.py",
    "finder_index": "core/finder/",               # el índice, sus huellas y los duplicados
    "advisory_checks": "core/advisories/",  # el historial de las comprobaciones de vulnerabilidades
}
BELOW_CORE = ("db/", "settings/")             # donde viven los repositorios y la capa de debajo de core


def _imports_repo(tree, repo: str) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):           # from ..db.repositories import users / from ...users import x
            module = node.module or ""
            if module.endswith("db.repositories." + repo) or (
                    module.endswith("db.repositories") and any(a.name == repo for a in node.names)):
                lines.append(node.lineno)
        elif isinstance(node, ast.Import):             # import storageweb.db.repositories.users
            if any(a.name.endswith("db.repositories." + repo) for a in node.names):
                lines.append(node.lineno)
    return lines


@pytest.mark.parametrize("repo", sorted(DOORS))
def test_only_the_door_reads_or_writes(repo):
    door, offenders = DOORS[repo], []
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(BELOW_CORE) or rel == door or (door.endswith("/") and rel.startswith(door)):
            continue
        for line in _imports_repo(ast.parse(path.read_text(encoding="utf-8")), repo):
            offenders.append(f"{rel}:{line}")
    assert offenders == [], (f"Los datos de db/repositories/{repo} se leen y se escriben por {door}, nunca "
                             "directamente: " + ", ".join(offenders))


def test_the_door_offers_what_the_repository_has():
    """Lo que el repositorio sabe hacer con las cuentas está en core/people (con el mismo nombre)."""
    from storageweb.core import people
    from storageweb.db.repositories import users
    public = {name for name in vars(users) if not name.startswith("_") and callable(getattr(users, name))
              and getattr(getattr(users, name), "__module__", "") == users.__name__}
    internal = {"account_of", "who_by"}                   # para los repositorios y para people mismo
    assert sorted(public - internal - set(vars(people))) == []


def test_every_repository_has_a_door():
    """Una tabla nueva trae su repositorio y su puerta: todo módulo de db/repositories está en ``DOORS``."""
    repos = {p.stem for p in (ROOT / "db" / "repositories").glob("*.py") if not p.stem.startswith("_")}
    assert sorted(repos - set(DOORS)) == []
    assert all((ROOT / door).exists() for door in DOORS.values())


SQL_ALLOWED = {"web/devtools/recorder.py",     # la conexión cronometrada de las herramientas de desarrollo…
               "web/devtools/sql_console.py"}  # … y su consola SQL


def test_no_sql_outside_db():
    """Nada fuera de db/ escribe SQL: cada consulta es una función con nombre de su repositorio (por su puerta) o de
    db/connection (lo de la base de datos entera: PRAGMA, VACUUM, la transacción de escritura, el «SELECT 1» de
    /healthz)."""
    offenders = []
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("db/") or rel in SQL_ALLOWED:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("execute", "executemany", "executescript")):
                offenders.append(f"{rel}:{node.lineno}")
    assert offenders == [], "SQL fuera de db/ (llévalo a su repositorio o a db/connection): " + ", ".join(offenders)
