"""Las cuentas de las personas tienen una sola puerta: ``core/people.py``. Nada más de la aplicación (core, web, cli…)
importa ``db/repositories/users``; dentro de ``db/`` sí (los repositorios que guardan quién hizo algo buscan su cuenta
al escribir: ``users.id_of``/``account_of``)."""
import ast
import pathlib

import storageweb

ROOT = pathlib.Path(storageweb.__file__).parent
DOOR = "core/people.py"


def _imports_users_repo(tree) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):           # from ..db.repositories import users / from ...users import x
            module = node.module or ""
            if module.endswith("db.repositories.users") or (
                    module.endswith("db.repositories") and any(a.name == "users" for a in node.names)):
                lines.append(node.lineno)
        elif isinstance(node, ast.Import):             # import storageweb.db.repositories.users
            if any(a.name.endswith("db.repositories.users") for a in node.names):
                lines.append(node.lineno)
    return lines


def test_only_core_people_reads_or_writes_accounts():
    offenders = []
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("db/") or rel == DOOR:
            continue
        for line in _imports_users_repo(ast.parse(path.read_text(encoding="utf-8"))):
            offenders.append(f"{rel}:{line}")
    assert offenders == [], ("Las cuentas se leen y se escriben por core/people (people.get_by_id, people.list_all…), "
                             "nunca con db/repositories/users: " + ", ".join(offenders))


def test_the_door_offers_what_the_repository_has():
    """Lo que el repositorio sabe hacer con las cuentas está en core/people (con el mismo nombre)."""
    from storageweb.core import people
    from storageweb.db.repositories import users
    public = {name for name in vars(users) if not name.startswith("_") and callable(getattr(users, name))
              and getattr(getattr(users, name), "__module__", "") == users.__name__}
    internal = {"account_of", "who_by"}                   # para los repositorios y para people mismo
    assert sorted(public - internal - set(vars(people))) == []
