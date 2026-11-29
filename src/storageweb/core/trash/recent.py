"""«Recientes»: lo borrado después de abrirlo, en gris con Restaurar; lo eliminado para siempre, fuera."""
from __future__ import annotations

from sqlite3 import Connection

from ...db.repositories import trash as repo
from .. import backends, storage
from . import listing
from .common import HOME


def recent_states(conn: Connection, cfg: dict, user, items: list[dict], limit: int | None = None) -> list[dict]:
    """Los de «Recientes» con lo que pasó después: borrado y en la papelera, ``trash`` = su uid (``can_restore`` si
    la persona la ve); eliminado para siempre, fuera de la lista. Lo que se volvió a crear después, tal cual.

    Una consulta por carpeta de StorageWeb para todos sus elementos (``repo.covering_many``), no una por elemento.
    ``limit``: como mucho tantos (los primeros que quedan): quien llama pasa más candidatos de los que enseña, porque
    lo eliminado para siempre se cae de la lista (sin eso, unos cuantos borrados dejaban «Recientes» casi vacío)."""
    groups: dict[tuple, list[str]] = {}
    for item in items:
        groups.setdefault((item["root"], user["id"] if item["root"] == HOME else None), []).append(item["rel"])
    covered = {key: repo.covering_many(conn, key[0], key[1], rels) for key, rels in groups.items()}
    out = []
    roots: dict[str, dict] | None = None
    trash_roots: dict[str, dict] | None = None
    for item in items:
        if limit is not None and len(out) >= limit:
            break
        row = covered[(item["root"], user["id"] if item["root"] == HOME else None)].get(item["rel"])
        if row is None or row["deleted_at"] < item["ts"]:
            out.append(item)
            continue
        # Las fechas van al segundo: si ahora hay algo en su sitio, es uno nuevo (se creó después)
        if roots is None:
            roots = {r["name"]: r for r in storage.available_roots(user, cfg)}
        try:
            again = item["root"] in roots and roots[item["root"]]["backend"].stat(item["rel"]) is not None
        except (backends.BackendError, OSError):
            again = False
        if again:
            out.append(item)
            continue
        if row["state"] == repo.PURGED:
            continue
        if trash_roots is None:
            trash_roots = listing._user_roots(cfg, user)
        # trash_name: lo que se restaura (la carpeta entera si se borró la carpeta que lo tenía)
        out.append({**item, "trash": row["uid"], "trash_name": row["name"],
                    "can_restore": listing.sees(cfg, user, row, trash_roots)})
    return out
