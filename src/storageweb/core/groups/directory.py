"""Los directorios de grupos de los proveedores (Entra ID…): buscar en ellos, sus nombres y detalles, y los roles de
la aplicación que mandan junto a los grupos, así la web y la CLI no hablan con un proveedor por su cuenta.
"""
from __future__ import annotations

from ... import providers
from ...i18n import _


def directories(cfg: dict, only: str | None = None):
    """(método, directorio) de los métodos de inicio de sesión que tienen directorio de grupos (Entra ID…)."""
    for method in providers.methods():
        if only and method.key != only:
            continue
        found = method.directory(method.section(cfg))
        if found is not None:
            yield method, found


def directory_lookup(cfg: dict, ids, only: str | None = None) -> dict[str, tuple[str, str]]:
    """``{id: (método, nombre)}`` de los grupos externos que el directorio de su proveedor sabe nombrar."""
    ids = list(ids)
    found: dict[str, tuple[str, str]] = {}
    for method, directory in directories(cfg, only):
        for ref, name in directory.names_for([i for i in ids if i not in found]).items():
            found[ref] = (method.key, name)
    return found


def has_directories(cfg: dict) -> bool:
    """Si algún proveedor tiene directorio de grupos en el que buscar (Entra ID configurado…)."""
    return any(True for _ in directories(cfg))


def search_directories(cfg: dict, text: str) -> tuple[list[dict], bool]:
    """Los grupos de los directorios de los proveedores (Entra ID…) que coinciden con ``text``: ``(grupos, se pudo
    leer)``; cada uno con ``external_id``, ``label`` y ``method`` (la etiqueta del proveedor). Para «Quién entra»."""
    found, readable = [], True
    for method, directory in directories(cfg):
        got = directory.search(text)
        if got is None:
            readable = False
            continue
        found += [{**g, "method": str(method.label)} for g in got]
    return found, readable


def directory_details(cfg: dict, ids, only: str | None = None) -> dict[str, dict]:
    """``{id: {"label", "description"}}`` de los grupos externos que conoce el directorio de su proveedor."""
    ids = list(ids)
    found: dict[str, dict] = {}
    for _method, directory in directories(cfg, only):
        found.update({ref: info for ref, info in directory.details([i for i in ids if i not in found]).items()
                      if ref not in found})
    return found


def directory_names(cfg: dict, ids, only: str | None = None) -> dict[str, str]:
    """Nombres legibles de grupos externos (Object IDs de Entra ID…); vacío si no se pueden leer."""
    return {ref: name for ref, (_key, name) in directory_lookup(cfg, ids, only).items()}


def provider_roles(cfg: dict, refs, source: str) -> tuple[list[str], list[dict]]:
    """Separa, de lo que el proveedor ``source`` manda junto a los grupos (``refs``, sin dar de alta), los roles de la
    aplicación (Entra ID: App Roles): ``(grupos, roles)``, cada rol ``{"value", "label", "role"}`` (su nombre si se puede
    leer; ``role``: el rol de StorageWeb que da por el mapeo de roles del método, o "")."""
    refs = list(refs)
    for method, directory in directories(cfg, source):
        values = [r for r in refs if directory.is_role(r)]
        if not values:
            return refs, []
        known = {str(r["value"]).lower(): r["label"] for r in directory.roles() or []}
        mappings = {str(k).strip().lower(): v for k, v in (method.section(cfg).get("role_mappings") or {}).items()}
        return ([r for r in refs if r not in values],
                [{"value": v, "label": known.get(v.lower(), ""), "role": mappings.get(v.lower(), "")} for v in values])
    return refs, []


def split_detected(cfg: dict, detected: list[dict]) -> tuple[list[dict], list[dict]]:
    """Los grupos detectados (:func:`detected`) en dos: los grupos y los roles de la aplicación que su proveedor manda
    junto a ellos (:func:`provider_roles`: con ``label`` y ``role``), en el mismo orden."""
    roles: dict[str, dict] = {}
    for source in {d["source"] for d in detected if d["source"]}:
        _plain, found = provider_roles(cfg, [d["external_id"] for d in detected if d["source"] == source], source)
        roles.update({r["value"]: r for r in found})
    return ([d for d in detected if d["external_id"] not in roles],
            [{**d, "label": roles[d["external_id"]]["label"], "role": roles[d["external_id"]]["role"]}
             for d in detected if d["external_id"] in roles])
