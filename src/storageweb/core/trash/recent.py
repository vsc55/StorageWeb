"""«Recientes»: lo borrado después de abrirlo, en gris con Restaurar; lo eliminado para siempre, fuera."""
from __future__ import annotations

from ...db.types import Connection
from ...db.repositories import trash as repo
from .. import backends, storage
from .. import recent as recent_core
from . import listing
from .common import HOME


def recent_states(conn: Connection, cfg: dict, user, items: list[dict]) -> list[dict]:
    """Los de «Recientes» (una página de ``core/recent.page``) con lo que pasó después: borrado y en la papelera,
    ``trash`` = su uid (``can_restore`` si la persona la ve); eliminado para siempre, fuera de la lista (y de la
    tabla: lo que se apuntó antes de que eliminar lo quitara, o por fuera de StorageWeb). Lo que se volvió a crear
    después, tal cual.

    Una consulta por carpeta de StorageWeb para todos sus elementos (``repo.covering_many``), no una por elemento."""
    groups: dict[tuple, list[str]] = {}
    for item in items:
        groups.setdefault((item["root_key"], user["id"] if item["root_key"] == HOME else None), []).append(item["rel"])
    covered = {key: repo.covering_many(conn, key[0], key[1], rels) for key, rels in groups.items()}
    out = []
    gone = []                                    # eliminado para siempre: fuera de la tabla, de una vez al final
    roots: dict[str, dict] | None = None
    trash_roots: dict[str, dict] | None = None
    for item in items:
        row = covered[(item["root_key"], user["id"] if item["root_key"] == HOME else None)].get(item["rel"])
        if row is None or row["deleted_at"] < item["last_used_at"]:
            out.append(item)
            continue
        # Las fechas van al segundo: si ahora hay algo en su sitio, es uno nuevo (se creó después)
        if roots is None:
            roots = {r["key"]: r for r in storage.available_roots(user, cfg)}
        try:
            again = item["root_key"] in roots and roots[item["root_key"]]["backend"].stat(item["rel"]) is not None
        except (backends.BackendError, OSError):
            again = False
        if again:
            out.append(item)
            continue
        if row["state"] == repo.PURGED:
            gone.append((item["root_key"], item["rel"]))
            continue
        if trash_roots is None:
            trash_roots = listing._user_roots(cfg, user)
        # trash_name: lo que se restaura (la carpeta entera si se borró la carpeta que lo tenía)
        out.append({**item, "trash": row["uid"], "trash_name": row["name"],
                    "can_restore": listing.sees(cfg, user, row, trash_roots)})
    recent_core.remove_many(conn, user, gone)
    return out
