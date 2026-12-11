"""Qué se comprueba: cada distribución instalada (``diagnostics.installed_packages``) y cada biblioteca JavaScript
copiada (``static/vendor/vendor.json``), con su origen (``default_rows``).
"""
from __future__ import annotations

from pathlib import Path

from .. import diagnostics
from .common import VENDOR_DIR
from .versions import required_by


def default_rows(vendor_dir: Path = VENDOR_DIR) -> list[dict]:
    """Lo que se comprueba, decidido aquí y nunca por quien lo pide: todo lo instalado en el entorno de Python (con su
    origen: ``required`` lo pide StorageWeb, ``optional`` un extra — ``feature``, lo que activa —, ``tools`` las
    herramientas para desarrollarlo y documentarlo, ``other`` otro paquete o nadie; ``required_by``, quién más la
    pide: las ramas de core/advisories/dependencies.py) y las bibliotecas de JavaScript copiadas (con su nombre en OSV)."""
    comp = diagnostics.components()
    group = {diagnostics.canonical(n): "tools" for n in comp.get("tools", [])}
    group.update({diagnostics.canonical(r["name"]): "required" for r in comp["required"]})
    group.update({diagnostics.canonical(r["name"]): "optional" for r in comp["optional"]})
    feature = {diagnostics.canonical(r["name"]): str(r.get("feature") or r.get("extra") or "") for r in comp["optional"]}
    own = diagnostics.canonical(diagnostics.DISTRIBUTION)
    by = {name: [n for n in names if diagnostics.canonical(n) != own] for name, names in required_by().items()}
    rows = []
    for p in diagnostics.installed_packages():
        key = diagnostics.canonical(p["name"])
        if key == diagnostics.DISTRIBUTION:
            continue
        kind = group.get(key, "other")
        rows.append({"name": p["name"], "installed": p["version"], "ecosystem": "PyPI", "group": kind,
                     "feature": feature.get(key, "") if kind == "optional" else "",
                     "required_by": by.get(key, [])})
    rows += [{"name": lib["advisories"], "installed": lib["version"], "ecosystem": "npm", "group": "javascript"}
             for lib in diagnostics.vendored(vendor_dir)]
    return rows
