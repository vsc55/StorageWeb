"""*Sistema → Carpetas del servidor*: las carpetas del disco del servidor que se usan, agrupadas por la carpeta
permitida que las contiene (``storage.allowed_folders``), con lo que hay que mirar de cada una, y las que habría
que permitir para cerrar el resto del disco.

Solo mira el disco local: una ruta de red (``\\\\equipo\\recurso``) nunca se comprueba (hacerlo es conectarse a ese
equipo con la cuenta del servicio, ver ``settings/server_paths.network_path``)."""
from __future__ import annotations

import os
import shutil

from ..i18n import _, ngettext
from ..settings import server_paths
from . import storage


def shown(path: str) -> str:
    """La ruta como se enseña: la real (``config\\..\\homes`` → ``homes``, enlaces resueltos), con sus mayúsculas.
    Las de red, solo normalizadas."""
    value = str(path or "")
    if not value:
        return ""
    if server_paths.network_path(value):
        return os.path.normpath(value)
    try:
        return os.path.realpath(os.path.expanduser(value))
    except (OSError, ValueError):
        return value


def mount_of(path: str) -> str:
    """El punto de montaje (la unidad en Windows) que contiene ``path``: «D:\\», «/», «/srv»…"""
    current = os.path.abspath(path)
    while not os.path.ismount(current):
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return current


def check(path: str) -> dict:
    """Cómo está una carpeta: ``network`` (no se comprueba), ``exists``, ``writable`` y el espacio de su disco."""
    out = {"shown": shown(path), "network": server_paths.network_path(path), "exists": None, "writable": None,
           "free": 0, "total": 0, "disk": ""}
    if not path or out["network"]:
        return out
    out["exists"] = os.path.isdir(out["shown"])
    if out["exists"]:
        out["writable"] = os.access(out["shown"], os.W_OK)
        try:
            usage = shutil.disk_usage(out["shown"])
            out["free"], out["total"] = int(usage.free), int(usage.total)
            out["disk"] = mount_of(out["shown"])
        except OSError:
            pass
    # La ruta escrita, si se ve distinta de la real (``…\config\..\homes``): se enseña debajo
    out["written"] = path if os.path.normcase(os.path.normpath(path)) != os.path.normcase(out["shown"]) else ""
    return out


def problem(row: dict) -> bool:
    """No existe o no se puede escribir (las de red no cuentan: no se miran; la de las personales que aún no existe,
    tampoco: se crea al hacer falta)."""
    return (row["exists"] is False and not row.get("later")) or row["writable"] is False


def suggest(rows: list[dict]) -> list[str]:
    """Las carpetas que permitir para que todas las que están en uso sigan abriéndose y nada más: cada una tal cual
    (la real), sin las que ya quedan dentro de otra de la lista."""
    found = []
    for path in sorted({r["shown"] for r in rows if r["shown"]}, key=lambda p: (len(p), p)):
        if not any(server_paths.base_of(path, [kept]) for kept in found):
            found.append(path)
    return sorted(found, key=str.lower)


def by_common_folder(rows: list[dict]) -> list[dict]:
    """Sin lista de permitidas, las carpetas en uso agrupadas por disco (o por equipo, las de red), cada grupo bajo la
    carpeta común de las suyas (la propia carpeta si es una sola): lo que habría que permitir para que siguieran
    abriéndose. ``path`` vacío: no es una carpeta permitida."""
    found: dict[str, list[dict]] = {}
    for r in rows:
        where = r["shown"] or r["path"]
        if r["network"]:          # sin tocarla: por su equipo y recurso (\\nas\datos)
            key = os.path.splitdrive(where)[0] or "/".join(where.replace("\\", "/").split("/")[:4])
        else:
            key = r["disk"] or mount_of(where)          # también la que aún no existe: el disco donde estaría
        key = os.path.normcase(key or where)
        found.setdefault(key, []).append(r)
    groups = []
    for members in found.values():
        paths = [r["shown"] or r["path"] for r in members]
        try:
            common = os.path.commonpath(paths)
        except ValueError:            # mezcla de rutas que no se pueden comparar (no debería pasar en un mismo disco)
            common = paths[0]
        groups.append({"path": "", **check(common), "rows": members})
    return sorted(groups, key=lambda g: g["shown"].lower())


def overview(conn, cfg: dict, allowed: list[str] | None = None) -> dict:
    """Todo lo de la página: ``groups`` (una por carpeta permitida, en su orden, con las que tiene dentro; sin lista,
    :func:`by_common_folder`), ``outside`` (las que no caben en ninguna), ``counts`` y ``suggested`` (:func:`suggest`)."""
    allowed = list(cfg["storage"].get("allowed_folders") or [] if allowed is None else allowed)
    rows = [{**r, **check(r["path"])} for r in storage.disk_folders(conn, cfg, allowed)]
    for r in rows:              # la de las carpetas personales se crea con la primera (como en Sistema → Información)
        r["later"] = r["kind"] == "home" and r["exists"] is False
    if allowed:
        groups = [{"path": base, **check(base), "rows": [r for r in rows if r["base"] == base]} for base in allowed]
        outside = [r for r in rows if r["base"] is None]
    else:
        groups = by_common_folder(rows)
        outside = []
    # Los discos donde están (una vez cada uno): su espacio libre, en la placa
    disks = {}
    for r in rows:
        if r["disk"] and r["disk"] not in disks:
            disks[r["disk"]] = {"name": r["disk"].rstrip("\\/") or r["disk"], "free": r["free"], "total": r["total"]}
    problems = [r for r in rows if problem(r)]
    return {
        "unrestricted": not allowed,
        "disks": list(disks.values()),
        "missing": sum(1 for r in problems if r["exists"] is False),
        "read_only": sum(1 for r in problems if r["exists"] and r["writable"] is False),
        "groups": groups,
        "outside": outside,
        "rows": rows,
        "suggested": suggest(rows),
        "counts": {"used": len(rows), "inside": len(rows) - len(outside) if allowed else 0, "outside": len(outside),
                   "problems": sum(1 for r in rows if problem(r)),
                   "unused": sum(1 for g in groups if allowed and not g["rows"])},
    }


def tabs(view: dict) -> dict:
    """El estado y el resumen de una línea de cada pestaña (``allowed``, ``used``), para el punto de la pestaña."""
    c = view["counts"]
    if view["unrestricted"]:
        allowed = ("warn", _("No restriction"))
    else:
        total = len(view["groups"])
        note = ngettext("%(num)s folder", "%(num)s folders", total)
        if c["unused"]:
            note += " · " + ngettext("%(num)s unused", "%(num)s unused", c["unused"])
        allowed = ("ok", note)
    bad = [ngettext("%(num)s outside", "%(num)s outside", c["outside"])] if c["outside"] else []
    bad += [ngettext("%(num)s with problems", "%(num)s with problems", c["problems"])] if c["problems"] else []
    if bad:
        used = ("err", " · ".join(bad))
    elif not c["used"]:
        used = ("info", _("None"))
    else:
        used = ("ok", ngettext("%(num)s folder", "%(num)s folders", c["used"]))
    return {"allowed": allowed, "used": used}
