"""*Sistema → Carpetas del servidor*: las carpetas del disco del servidor que se usan, agrupadas por la carpeta
permitida que las contiene (``storage.allowed_folders``), con lo que hay que mirar de cada una, y las que habría
que permitir para cerrar el resto del disco.

Solo mira el disco local: una ruta de red (``\\\\equipo\\recurso``) nunca se comprueba (hacerlo es conectarse a ese
equipo con la cuenta del servicio, ver ``settings/server_paths.is_network_path``)."""
from __future__ import annotations

import os
import shutil
import sqlite3

from ..clock import iso_from_ts
from ..i18n import _, ngettext
from ..settings import server_paths
from . import alerts, storage


def shown(path: str) -> str:
    """La ruta como se enseña: la real (``config\\..\\homes`` → ``homes``, enlaces resueltos), con sus mayúsculas.
    Las de red, solo normalizadas."""
    value = str(path or "")
    if not value:
        return ""
    if server_paths.is_network_path(value):
        return os.path.normpath(value)
    try:
        return os.path.realpath(os.path.expanduser(value))
    except (OSError, ValueError):
        return value


FULL_PERCENT = 90              # un disco (o una ubicación) usado a partir de aquí: queda poco espacio


def usage_of(path: str | os.PathLike):
    """Lo que tiene, lo usado y lo libre del disco de ``path`` (``OSError`` si no se puede saber)."""
    return shutil.disk_usage(path)


def mount_of(path: str) -> str:
    """El punto de montaje (la unidad en Windows) que contiene ``path``: «D:\\», «/», «/srv»…"""
    if os.name == "nt":
        # La unidad («D:\\») o el recurso de red («\\\\servidor\\recurso\\»): subir carpeta a carpeta con ismount costaba
        # ~18 ms por disco en cada Resumen
        drive = os.path.splitdrive(os.path.abspath(path))[0]
        if drive:
            return drive.rstrip("\\") + "\\"
    current = os.path.abspath(path)
    while not os.path.ismount(current):
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return current


def disk_name(mount: str) -> str:
    """El nombre de un disco, por su punto de montaje (:func:`mount_of`): «D:», «/srv»… («/» tal cual)."""
    return mount.rstrip("\\/") or mount


def check(path: str) -> dict:
    """Cómo está una carpeta: ``network`` (no se comprueba), ``exists``, ``writable`` y el espacio de su disco."""
    out = {"real_path": shown(path), "network": server_paths.is_network_path(path), "exists": None, "writable": None,
           "free": 0, "total": 0, "disk": ""}
    if not path or out["network"]:
        return out
    out["exists"] = os.path.isdir(out["real_path"])
    if out["exists"]:
        out["writable"] = os.access(out["real_path"], os.W_OK)
        try:
            usage = usage_of(out["real_path"])
            out["free"], out["total"] = int(usage.free), int(usage.total)
            out["disk"] = mount_of(out["real_path"])
        except OSError:
            pass
    # La ruta escrita, si se ve distinta de la real (``…\config\..\homes``): se enseña debajo
    out["written"] = path if os.path.normcase(os.path.normpath(path)) != os.path.normcase(out["real_path"]) else ""
    return out


def problem(row: dict) -> bool:
    """No existe o no se puede escribir (las de red no cuentan: no se miran; la de las personales que aún no existe,
    tampoco: se crea al hacer falta)."""
    return (row["exists"] is False and not row.get("later")) or row["writable"] is False


def suggest(rows: list[dict]) -> list[str]:
    """Las carpetas que permitir para que todas las que están en uso sigan abriéndose y nada más: cada una tal cual
    (la real), sin las que ya quedan dentro de otra de la lista."""
    found = []
    for path in sorted({r["real_path"] for r in rows if r["real_path"]}, key=lambda p: (len(p), p)):
        if not any(server_paths.base_of(path, [kept]) for kept in found):
            found.append(path)
    return sorted(found, key=str.lower)


def by_common_folder(rows: list[dict]) -> list[dict]:
    """Sin lista de permitidas, las carpetas en uso agrupadas por disco (o por equipo, las de red), cada grupo bajo la
    carpeta común de las suyas (la propia carpeta si es una sola): lo que habría que permitir para que siguieran
    abriéndose. ``path`` vacío: no es una carpeta permitida."""
    found: dict[str, list[dict]] = {}
    for r in rows:
        where = r["real_path"] or r["path"]
        if r["network"]:          # sin tocarla: por su equipo y recurso (\\nas\datos)
            key = os.path.splitdrive(where)[0] or "/".join(where.replace("\\", "/").split("/")[:4])
        else:
            key = r["disk"] or mount_of(where)          # también la que aún no existe: el disco donde estaría
        key = os.path.normcase(key or where)
        found.setdefault(key, []).append(r)
    groups = []
    for members in found.values():
        paths = [r["real_path"] or r["path"] for r in members]
        try:
            common = os.path.commonpath(paths)
        except ValueError:            # mezcla de rutas que no se pueden comparar (no debería pasar en un mismo disco)
            common = paths[0]
        groups.append({"path": "", **check(common), "rows": members})
    return sorted(groups, key=lambda g: g["real_path"].lower())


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
            disks[r["disk"]] = {"name": disk_name(r["disk"]), "free": r["free"], "total": r["total"]}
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


def overview_once(memo: dict | None, conn, cfg: dict, allowed: list[str] | None = None) -> dict:
    """:func:`overview`, una vez por petición (``memo``: lo de la petición; la página, su lista de la izquierda y el
    aviso del disco lo piden los tres). La lista ``allowed`` es parte de la clave (tras un error, la escrita)."""
    if memo is None:
        return overview(conn, cfg, allowed)
    key = ("server_folders", tuple(cfg["storage"].get("allowed_folders") or [] if allowed is None else allowed))
    if key not in memo:
        memo[key] = overview(conn, cfg, allowed)
    return memo[key]


def tabs(overview: dict) -> dict:
    """El estado y el resumen de una línea de cada pestaña (``allowed``, ``used``), para el punto de la pestaña."""
    c = overview["counts"]
    if overview["unrestricted"]:
        allowed = ("warn", _("No restriction"))
    else:
        total = len(overview["groups"])
        note = ngettext("%(num)s folder", "%(num)s folders", total)
        if c["unused"]:
            note += " · " + ngettext("%(num)s unused", "%(num)s unused", c["unused"])
        allowed = ("ok", note)
    bad = [ngettext("%(num)s outside", "%(num)s outside", c["outside"])] if c["outside"] else []
    bad += [ngettext("%(num)s with problems", "%(num)s with problems", c["problems"])] if c["problems"] else []
    if bad:
        used = ("bad", " · ".join(bad))
    elif not c["used"]:
        used = ("info", _("None"))
    else:
        used = ("ok", ngettext("%(num)s folder", "%(num)s folders", c["used"]))
    return {"allowed": allowed, "used": used}


def disk(overview: dict) -> dict:
    """El disco del servidor como una ubicación más (Sistema → Almacenamiento): su espacio (el del disco con más
    carpetas en uso; ``percent`` usado), si queda poco (``nearly_full``: en ese o en otro de los suyos), cuántas permitidas y
    en uso, si alguna falla (``folders_fail``: fuera de las permitidas o con problemas) y su tono (``bad`` si falla alguna o
    queda poco espacio, ``warn`` sin restricción, ``ok``)."""
    by_disk: dict[str, int] = {}
    for r in overview["rows"]:
        if r["disk"]:
            by_disk[r["disk"]] = by_disk.get(r["disk"], 0) + 1
    main = max(overview["disks"], key=lambda d: by_disk.get(d["name"], 0) if d["name"] else 0, default=None)
    c = overview["counts"]
    nearly_full = any(d["total"] and round((d["total"] - d["free"]) * 100 / d["total"]) >= FULL_PERCENT
                      for d in overview["disks"])
    folders_fail = bool(c["outside"] or c["problems"])
    tone = "bad" if folders_fail or nearly_full else "warn" if overview["unrestricted"] else "ok"
    percent = round((main["total"] - main["free"]) * 100 / main["total"]) if main and main["total"] else None
    return {"main": main, "percent": percent, "nearly_full": nearly_full, "folders_fail": folders_fail, "allowed_count": len(overview["groups"]) if not overview["unrestricted"] else 0,
            "used": c["used"], "tone": tone, "shares": sum(1 for r in overview["rows"] if r["kind"] == "share"),
            "homes": any(r["kind"] == "home" for r in overview["rows"]),
            "own": sum(1 for r in overview["rows"] if r["kind"] == "user")}


@alerts.source("server_disk", order=44)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """El estado del disco del servidor, como su punto en la lista de Almacenamiento: alguna carpeta en uso fuera de
    las permitidas o una personal con problemas (aviso: punto rojo en el menú; una carpeta compartida que no existe
    ya tiene el suyo, ``share_missing``) o ninguna permitida (informativo con punto ámbar: algo que hacer, sin
    urgencia). Solo mira el disco local (rutas, existencia, espacio): nunca conecta."""
    if not ctx.cfg.get("database") or "storage" not in ctx.cfg:
        return []
    try:
        with ctx.database() as conn:
            view = overview_once(ctx.memo, conn, ctx.cfg)
    except sqlite3.Error:
        return []
    outside = len(view["outside"])
    problems = sum(1 for r in view["rows"] if r["kind"] != "share" and problem(r))
    if outside or problems:
        bad = [ngettext("%(num)s outside the allowed folders", "%(num)s outside the allowed folders", outside)] \
            if outside else []
        bad += [ngettext("%(num)s with problems", "%(num)s with problems", problems)] if problems else []
        return [alerts.alert("warn", "server_disk_folders", _("Some folder on the server disk does not open"),
                             " · ".join(bad), "locations", _("See it"), "loc-server")]
    if view["unrestricted"]:
        return [alerts.alert("info", "server_disk_open", _("The server disk has no allowed folders"),
                             _("Any folder of the server is valid: allow only the ones in use."), "locations",
                             _("Restrict it"), "loc-server", mark=True)]
    return []


# --------------------------------------------------------------------------- Explorar (solo lectura)

MAX_EXPLORE_ENTRIES = 500          # entradas de una carpeta, como mucho (el resto se dice: «y N más»)


def roots(overview: dict) -> list[dict]:
    """Desde dónde se explora el disco: las carpetas permitidas o, sin lista, la carpeta común de las que están en uso
    de cada disco (las de :func:`by_common_folder`). Nunca una ruta de red (sería conectarse a otro equipo)."""
    out = []
    for g in overview["groups"]:
        if g["network"] or not g["real_path"]:
            continue
        out.append({"path": g["real_path"], "used": len(g["rows"]), "exists": g["exists"], "free": g["free"],
                    "total": g["total"], "allowed": bool(g["path"])})
    return out


def _purpose(overview: dict, path: str) -> dict | None:
    """Para qué es una carpeta del disco: la de algo de StorageWeb (``is``: su fila de :func:`overview`) o una que
    contiene alguna (``contains``: cuántas)."""
    key = os.path.normcase(path)
    inside = 0
    for r in overview["rows"]:
        shown = os.path.normcase(r["real_path"] or "")
        if not shown:
            continue
        if shown == key:
            return {"is": r}
        if shown.startswith(key.rstrip("\\/") + os.sep):
            inside += 1
    return {"contains": inside} if inside else None


def explore(overview: dict, path: str = "") -> dict:
    """Lo que hay en ``path`` (una carpeta dentro de una de :func:`roots`; vacía = las raíces): ``{roots, root, path,
    crumbs, rows, more_count, error}``. Cada fila: ``name``, ``path``, ``is_dir``, ``size`` (archivos), ``mtime`` y
    ``purpose`` (:func:`_purpose`). Fuera de las raíces, una ruta de red o una que no se puede leer: ``error``."""
    tops = roots(overview)
    out = {"roots": tops, "root": None, "path": "", "crumbs": [], "rows": [], "more_count": 0, "error": ""}
    if not path:
        return out
    if server_paths.is_network_path(path):
        return {**out, "error": _("A network path is never opened: it would connect to that computer.")}
    target = shown(path)
    root = next((r for r in tops if server_paths.base_of(target, [r["path"]])), None)
    if root is None:
        return {**out, "error": _("That folder is outside the ones that can be explored.")}
    crumbs, current = [], target
    while True:
        crumbs.insert(0, {"name": os.path.basename(current.rstrip("\\/")) or current, "path": current})
        if os.path.normcase(current) == os.path.normcase(root["path"]):
            break
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    rows = []
    try:
        with os.scandir(target) as found:
            for entry in found:
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                rows.append({"name": entry.name, "path": entry.path, "is_dir": is_dir,
                             "size": None if is_dir else info.st_size, "mtime": iso_from_ts(info.st_mtime),
                             "link": entry.is_symlink()})
    except OSError as exc:
        return {**out, "root": root, "path": target, "crumbs": crumbs,
                "error": _("It cannot be read: %(error)s", error=exc.strerror or exc)}
    rows.sort(key=lambda r: (not r["is_dir"], r["name"].lower()))
    more = max(0, len(rows) - MAX_EXPLORE_ENTRIES)
    rows = rows[:MAX_EXPLORE_ENTRIES]
    for r in rows:
        r["purpose"] = _purpose(overview, r["path"]) if r["is_dir"] else None
    return {**out, "root": root, "path": target, "crumbs": crumbs, "rows": rows, "more_count": more}
