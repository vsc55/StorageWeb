"""Ningún .py usa un nombre que no existe: algo renombrado a medias, o un ``import`` que falta, no se ve hasta que se
ejecuta esa línea (y puede ser una rama que ningún test pisa). Lo mira la tabla de símbolos del propio Python, sin
ejecutar nada."""
from __future__ import annotations

import builtins
import symtable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = [p for where in ("src/storageweb", "tests", "tools") for p in sorted((ROOT / where).rglob("*.py"))]
# Los que pone Python en cada módulo o clase
IMPLICIT = {"__file__", "__name__", "__path__", "__doc__", "__class__", "__package__", "__spec__",
            "__conditional_annotations__"}


def _undefined(source: str, name: str) -> list[str]:
    top = symtable.symtable(source, name, "exec")
    known = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    found = []

    def walk(table):
        for symbol in table.get_symbols():
            if not symbol.is_referenced() or symbol.is_assigned() or symbol.is_imported():
                continue
            if not (symbol.is_global() or table is top):
                continue
            wanted = symbol.get_name()
            if wanted not in known and wanted not in IMPLICIT and not hasattr(builtins, wanted):
                found.append(f"{name}: {wanted} (en {table.get_name()})")
        for child in table.get_children():
            walk(child)

    walk(top)
    return found


def test_it_finds_a_missing_name():
    assert _undefined("import os\ndef f():\n    return audit_event(os)\n", "x.py") == ["x.py: audit_event (en f)"]


@pytest.mark.parametrize("where", ["src/storageweb", "tests", "tools"])
def test_every_name_exists(where):
    missing = []
    for path in FILES:
        name = path.relative_to(ROOT).as_posix()
        if name.startswith(where + "/"):
            missing += _undefined(path.read_text(encoding="utf-8"), name)
    assert not missing, "\n".join(missing)
