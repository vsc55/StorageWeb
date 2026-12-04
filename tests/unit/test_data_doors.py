"""Los datos de las personas y de los grupos tienen cada uno una sola puerta en core: ``core/people.py`` para las
cuentas (``db/repositories/users``) y ``core/groups.py`` para los grupos (``db/repositories/groups``, también los
directorios de los proveedores). Nada más de la aplicación (core, web, cli…) importa esos repositorios; dentro de
``db/`` sí (los repositorios que guardan quién hizo algo buscan su cuenta al escribir: ``users.id_of``/``account_of``)."""
import ast
import pathlib

import storageweb

import pytest

ROOT = pathlib.Path(storageweb.__file__).parent
DOORS = {"users": "core/people.py", "groups": "core/groups.py"}      # repositorio -> la única puerta a él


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
        if rel.startswith("db/") or rel == door:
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
