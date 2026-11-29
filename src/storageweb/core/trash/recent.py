"""«Recientes»: lo borrado después de abrirlo, en gris con Restaurar; lo eliminado para siempre, fuera."""
from __future__ import annotations

from sqlite3 import Connection

from ...db.repositories import trash as repo
from .. import backends, storage
from . import listing
from .common import HOME


def recent_states(conn: Connection, cfg: dict, user, items: list[dict]) -> list[dict]:
    """Los de «Recientes» con lo que pasó después: borrado y en la papelera, ``trash`` = su uid (``can_restore`` si
    la persona la ve); eliminado para siempre, fuera de la lista. Lo que se volvió a crear después, tal cual."""
    out = []
    roots: dict[str, dict] | None = None
    for item in items:
        owner_id = user["id"] if item["root"] == HOME else None
        row = repo.covering(conn, item["root"], owner_id, item["rel"])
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
        # trash_name: lo que se restaura (la carpeta entera si se borró la carpeta que lo tenía)
        out.append({**item, "trash": row["uid"], "trash_name": row["name"],
                    "can_restore": listing.find(conn, cfg, user, row["uid"]) is not None})
    return out
