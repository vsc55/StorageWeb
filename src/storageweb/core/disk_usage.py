"""Qué ocupa el disco del servidor (*Resumen → Espacio*): las carpetas compartidas, las personales, las copias de seguridad, los
datos de StorageWeb y la papelera, y qué se podría liberar.

Medirlo es recorrer las carpetas: lo hace una vez al día la tarea ``storage_usage`` (:func:`measure`, con un tiempo acotado) y queda
en ``state:maintenance['storage_space']['server']``. La página solo lo lee (:func:`parts`, :func:`largest_folders`, :func:`to_free`),
con lo que se sabe al momento: el disco, la papelera y las copias. Lo de cada ubicación remota lo mide
``locations/space.measure_own``.
"""
from __future__ import annotations

import os
import time
from collections.abc import Iterable

from ..db.types import Connection
from ..clock import iso_ago, now_iso
from ..i18n import _l
from ..settings import server_paths
from . import people, storage
from .backups import backup_dir
from .finder import duplicates, index as finder_index
from .safe_paths import TRASH_DIR

SERVER_KEY = "server"               # en state:maintenance['storage_space']
MEASURE_SECONDS = 60.0              # lo que dedica la tarea a recorrer el disco del servidor
HOMES_KEPT = 50                     # de cuántas carpetas personales se guarda lo suyo: las que más ocupan
OLD_BACKUP_DAYS = 30                # una copia de más días que estos se podría eliminar
PARTS = ("shares", "homes", "backups", "data", "trash", "others")
PART_LABELS = {"shares": _l("Shared folders"), "homes": _l("Personal folders"), "backups": _l("Backups"),
               "data": _l("StorageWeb data"), "trash": _l("Trash"), "others": _l("Everything else")}
PART_SERIES = {"shares": "series-1", "homes": "series-2", "backups": "series-3", "data": "series-4", "trash": "series-5",
               "others": "others"}


# --------------------------------------------------------------------------- medir (la tarea)

def _same(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _walk(path: str, skip: set[str], deadline: float) -> tuple[int, bool]:
    """Lo que ocupa una carpeta del disco sin la papelera ni las que se miden aparte (``skip``), y si dio tiempo a todo.
    No sigue los enlaces simbólicos ni las uniones de Windows."""
    total, pending = 0, [path]
    while pending:
        if time.monotonic() > deadline:
            return total, False
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    try:
                        if getattr(entry, "is_junction", bool)():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name != TRASH_DIR and os.path.normcase(entry.path) not in skip:
                                pending.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total, True


def _folders(conn: Connection, cfg: dict) -> list[tuple[str, str, str]]:
    """Las carpetas del disco del servidor que se miden, en el orden en que se hace: (qué es, su uid, su ruta). Las de red,
    no: no son de este disco."""
    conf = cfg["storage"]
    found = [("shares", s["uid"], s["path"]) for s in conf.get("shares", []) if not s.get("location_uid")]
    if not conf.get("home_location"):
        found += [("homes", u["uid"], storage.home_path_for(u, cfg)) for u in people.list_all(conn, enabled=True)]
    found += [("backups", "", str(backup_dir(cfg))), ("data", "", str(cfg["data_dir"]))]
    return [(kind, uid, path) for kind, uid, path in found if path and not server_paths.is_network_path(str(path))]


def measure(conn: Connection, cfg: dict, seconds: float = MEASURE_SECONDS) -> dict:
    """Recorre el disco del servidor (solo la tarea): ``at``, ``parts`` (cuánto ocupa cada clase), ``size_complete`` (si dio tiempo a
    todo), ``shares`` y ``homes`` (cada una: ``uid``, ``used`` y ``size_complete``, de más a menos; de las personales, las
    :data:`HOMES_KEPT` mayores), ``homes_measured`` (cuántas) y ``duplicates``. Una carpeta dentro de otra cuenta en la suya, no dos veces."""
    deadline = time.monotonic() + seconds
    folders = [(kind, uid, _same(path)) for kind, uid, path in _folders(conn, cfg)]
    known = {path for _kind, _uid, path in folders}
    parts, rows, done, everything = dict.fromkeys(("shares", "homes", "backups", "data"), 0), {"shares": [], "homes": []}, set(), True
    for kind, uid, path in folders:
        if path in done:                                 # dos con la misma ruta: una vez
            continue
        if time.monotonic() > deadline:
            everything = False
            break
        done.add(path)
        used, size_complete = _walk(path, known - {path}, deadline)
        everything = everything and size_complete
        parts[kind] += used
        if kind in rows:
            rows[kind].append({"uid": uid, "used": used, "size_complete": size_complete})
    for found in rows.values():
        found.sort(key=lambda r: -r["used"])
    return {"at": now_iso(), "parts": parts, "size_complete": everything, "shares": rows["shares"], "homes": rows["homes"][:HOMES_KEPT],
            "homes_measured": len(rows["homes"]), "duplicates": _duplicates(conn, cfg)}


def _duplicates(conn: Connection, cfg: dict) -> dict | None:
    """Los archivos repetidos que conoce el índice (``None`` sin él): cuántos sobran y lo que ocupan."""
    if not duplicates.available(cfg):
        return None
    got = duplicates.summary(duplicates.groups(conn, cfg, list(finder_index.index_roots(conn, cfg).values())))
    return {"count": got["copy_count"] - got["group_count"], "size": got["extra"]}


# --------------------------------------------------------------------------- leer (la página)

def parts(disks: list[dict], noted: dict | None, trash_size: int) -> dict | None:
    """Cómo se reparten los discos del servidor: ``rows`` (cada clase de :data:`PARTS` con algo y lo libre: ``key``, ``label``,
    ``series``, ``size`` y ``percent``), ``total``, ``used``, ``at`` y ``size_complete``. ``None`` si la tarea aún no lo ha medido."""
    if not noted or not disks:
        return None
    total, used, free = (sum(d[key] for d in disks) for key in ("total", "used", "free"))
    sizes = {**noted["parts"], "trash": trash_size}
    sizes["others"] = max(used - sum(sizes.values()), 0)
    rows = [{"key": key, "label": PART_LABELS[key], "series": PART_SERIES[key], "size": sizes[key]} for key in PARTS if sizes[key]]
    rows.append({"key": "free", "label": _l("Free"), "series": "free", "size": free})
    whole = sum(r["size"] for r in rows) or 1
    for row in rows:
        row["percent"] = round(row["size"] * 100 / whole, 1)
    return {"rows": rows, "total": total, "used": used, "at": noted["at"], "size_complete": noted["size_complete"]}


def largest_folders(conn: Connection, cfg: dict, noted: dict | None, locations: Iterable[dict], limit: int = 8) -> list[dict]:
    """Las carpetas que más ocupan, estén donde estén: las compartidas (del disco y de cada ubicación, de lo que midió la tarea) y las
    personales del disco: ``kind`` (``share`` o ``home``), ``uid``, ``label``, ``used``, ``size_complete`` y ``percent`` (de la primera)."""
    shares = {s["uid"]: s.get("label") or s["address"] for s in cfg["storage"].get("shares", [])}
    noted = noted or {}
    rows = [{"kind": "share", **{k: r[k] for k in ("uid", "used", "size_complete")}}
            for r in [*noted.get("shares", []), *(f for loc in locations for f in (loc.get("ours") or {}).get("folders", []) if f["kind"] == "share")]
            if r["uid"] in shares]
    rows += [{"kind": "home", **r} for r in noted.get("homes", [])]
    rows = sorted((r for r in rows if r["used"]), key=lambda r: -r["used"])[:limit]
    found = people.resolve(conn, uids=[r["uid"] for r in rows if r["kind"] == "home"]).by_uid
    out = []
    for row in rows:
        person = found.get(row["uid"])
        if row["kind"] == "home" and person is None:           # la cuenta se eliminó después de medir
            continue
        out.append({**row, "person": person, "label": shares.get(row["uid"], ""), "percent": round(row["used"] * 100 / rows[0]["used"])})
    return out


def to_free(noted: dict | None, trash: dict, backups: list[dict]) -> list[dict]:
    """Lo que se podría eliminar, de más a menos: ``key`` (``duplicates``, ``trash`` o ``backups``: las de más de
    :data:`OLD_BACKUP_DAYS` días, menos la última), ``count`` y ``size``."""
    before = iso_ago(days=OLD_BACKUP_DAYS)
    old = [b for b in backups[1:] if b["created_at"] < before]
    rows = [{"key": "duplicates", **((noted or {}).get("duplicates") or {"count": 0, "size": 0})},
            {"key": "trash", "count": trash["count"], "size": trash["size"]},
            {"key": "backups", "count": len(old), "size": sum(b["size"] for b in old)}]
    return sorted((r for r in rows if r["size"]), key=lambda r: -r["size"])

