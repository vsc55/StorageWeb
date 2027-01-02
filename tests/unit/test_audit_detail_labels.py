"""El nombre de cada dato del detalle de la auditoría (core/audit/detail_labels): ninguna clave sale como un código en
la ventana de una entrada, y todas están en la documentación. Las claves se leen del código."""
from __future__ import annotations

import ast
import re
from pathlib import Path

from storageweb.core.audit.detail_labels import KEY_LABELS
from storageweb.core.notifications.channels import PERSONAL_CHANNELS

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "storageweb"


def _name(call: ast.Call) -> str:
    return getattr(call.func, "id", getattr(call.func, "attr", ""))


def _first(call: ast.Call) -> str | None:
    found = call.args[0] if call.args else None
    return found.value if isinstance(found, ast.Constant) and isinstance(found.value, str) else None


def _forwarders(trees: dict[Path, ast.Module]) -> dict[tuple[Path | None, str], set[str]]:
    """Las funciones que pasan sus ``**claves`` a ``detail_of`` (o a otra que lo hace), con sus parámetros, que no son
    claves. Las de nombre ``_privado`` solo valen en su archivo."""
    found: dict[tuple[Path | None, str], set[str]] = {(None, "detail_of"): set()}
    while True:
        before = len(found)
        for path, tree in trees.items():
            for node in ast.walk(tree):
                if not isinstance(node, ast.FunctionDef) or node.args.kwarg is None or node.name == "detail_of":
                    continue
                passes = any(isinstance(c, ast.Call) and ((None, _name(c)) in found or (path, _name(c)) in found)
                             and any(k.arg is None and getattr(k.value, "id", "") == node.args.kwarg.arg
                                     for k in c.keywords)
                             for c in ast.walk(node))
                if passes:
                    own = {a.arg for a in (*node.args.args, *node.args.kwonlyargs)}
                    found[path if node.name.startswith("_") else None, node.name] = own
        if len(found) == before:
            return found


def _keys() -> set[str]:
    """Las claves que puede llevar un detalle: las de ``detail_of`` y las funciones que le pasan las suyas, las de
    ``pair`` y las cifras de las tareas (``Run.figure``)."""
    trees = {p: ast.parse(p.read_text(encoding="utf-8")) for p in SRC.rglob("*.py")}
    forwarders = _forwarders(trees)
    keys = set(PERSONAL_CHANNELS)                        # preferences_updated: cada canal, con sus avisos
    for path, tree in trees.items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            own = forwarders.get((path, _name(node)), forwarders.get((None, _name(node))))
            if own is not None:
                keys |= {k.arg.rstrip("_") for k in node.keywords if k.arg and k.arg not in own}
            elif _name(node) in ("pair", "figure") and _first(node):
                keys.add(_first(node))
    return keys


def test_every_key_has_its_name():
    keys = _keys()
    assert {"size", "from", "replaces", "reason", "checked", "telegram"} <= keys, "no se leen las claves"
    assert len(keys) > 120, "no se leen las claves"
    assert keys - set(KEY_LABELS) == set(), "claves sin nombre (core/audit/detail_labels.py)"
    assert set(KEY_LABELS) - keys == set(), "nombres de claves que ya no se usan"


def test_every_key_is_documented():
    text = (ROOT / "docs" / "referencia" / "auditoria.md").read_text(encoding="utf-8")
    table = text.split("### Las claves del detalle")[1].split("\n### ")[0]
    rows = re.findall(r"^\| (`[^|]+) \|", table, re.M)
    documented = {key for row in rows for key in re.findall(r"`([a-z0-9_]+)`", row)}
    assert set(KEY_LABELS) - documented == set(), "claves sin su fila en docs/referencia/auditoria.md"
    assert documented - set(KEY_LABELS) == set(), "filas de claves que ya no se usan"
