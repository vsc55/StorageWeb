"""Favoritos del explorador (los recientes, en ``core/recent.py``).

- **Favoritos**: carpetas o archivos que el usuario marca con la estrella (tabla ``favorites``). Solo se muestran
  los de carpetas de StorageWeb a las que sigue teniendo acceso. Si se renombra, mueve o borra algo desde StorageWeb
  (web o unidad de red), :func:`moved` y :func:`deleted` los mantienen al día; lo que cambie por fuera queda como
  estaba (y lleva a «no encontrado»).
- **Desde la administración** (la ficha del usuario): verlos todos, también los que ya no le sirven (sin acceso u
  ocultos), quitarlos y añadirle uno (:func:`for_admin`, :func:`add_for`, :func:`clear`).
"""
from __future__ import annotations

from ..db.types import Connection
from ..db.repositories import favorites as repo
from ..i18n import _
from . import backends, storage
from ..settings.errors import UserError



def _roots(user, cfg: dict) -> dict[str, dict]:
    """Las carpetas de la persona por su clave (``home`` o el uid de la compartida: lo que guarda cada favorito)."""
    return {r["key"]: r for r in storage.available_roots(user, cfg)}


def list_for_user(conn: Connection, user) -> list:
    """Las filas de los favoritos del usuario, para pasarlas a :func:`listing` y :func:`keys` en la misma página
    (el explorador usa las dos: una sola lectura)."""
    return repo.list_for_user(conn, user["id"])


def listing(conn: Connection, user, cfg: dict, rows: list | None = None) -> list[dict]:
    """Los favoritos del usuario en las carpetas a las que tiene acceso, listos para mostrar (los ``ok`` de
    :func:`for_admin`). ``rows``: las de :func:`list_for_user`, si ya se leyeron."""
    return [item for item in for_admin(conn, user, cfg, rows) if item["state"] == "ok"]


def count_at(conn: Connection, user, root_key: str, rel: str) -> int:
    """Cuántas personas tienen ``rel`` de ``root_key`` en sus favoritos (en la carpeta personal, solo cuenta quien
    pregunta: es la suya)."""
    return repo.count_at(conn, root_key, rel, storage.home_owner(user, root_key))


def keys(conn: Connection, user, rows: list | None = None) -> set[tuple[str, str]]:
    """``{(clave, rel)}`` de los favoritos del usuario, para marcar las estrellas (``root["key"]``). ``rows``: como en
    :func:`listing`."""
    return {(r["root_key"], r["rel"]) for r in (rows if rows is not None else list_for_user(conn, user))}


def toggle(conn: Connection, user, root_key: str, rel: str, is_dir: bool) -> bool:
    """Añade o quita un favorito; devuelve si queda como favorito."""
    if repo.is_favorite(conn, user["id"], root_key, rel):
        repo.remove(conn, user["id"], root_key, rel)
        return False
    repo.add(conn, user["id"], root_key, rel, is_dir)
    return True


def remove(conn: Connection, user, root_key: str, rel: str) -> None:
    """Quita un favorito del usuario (la X de la lista), exista o no todavía lo que señala."""
    repo.remove(conn, user["id"], root_key, rel)


class FavoriteError(UserError):
    """No se puede añadir ese favorito. ``message`` es para quien lo intentó."""


def for_admin(conn: Connection, user, cfg: dict, rows: list | None = None) -> list[dict]:
    """TODOS los favoritos del usuario para la administración, también los que ya no ve: ``state`` es ``ok``,
    ``no_access`` (la carpeta de StorageWeb ya no es suya) u ``hidden`` (lo oculta ``storage.hidden_patterns``). ``address`` es la
    dirección de su carpeta (para las URL; la clave si ya no la tiene) y ``root_key`` la clave (lo que se guarda: quitarlo
    va por ella)."""
    roots = _roots(user, cfg)
    out = []
    for row in rows if rows is not None else list_for_user(conn, user):
        root = roots.get(row["root_key"])
        state = "no_access" if root is None else "hidden" if storage.is_hidden(cfg, row["rel"]) else "ok"
        out.append({"address": root["address"] if root else row["root_key"], "root_key": row["root_key"],
                    "root_label": root["label"] if root else _("A folder that is no longer theirs"), "rel": row["rel"],
                    "is_dir": bool(row["is_dir"]), "state": state, "created_at": row["created_at"],
                    "name": backends.name_of(row["rel"]) if row["rel"] else (root["label"] if root else row["root_key"])})
    return out


def add_for(conn: Connection, user, cfg: dict, root_key: str, path: str) -> dict:
    """Añade a ``user`` un favorito en una de SUS carpetas (``root_key``: su clave) que exista. Lanza
    :class:`FavoriteError`."""
    root = _roots(user, cfg).get(str(root_key or ""))
    if root is None:
        raise FavoriteError(_("That folder is not one of the user's."))
    try:
        rel, entry = storage.existing_entry(cfg, root, str(path or "").strip().strip("/"))
    except storage.EntryError as exc:
        raise FavoriteError(exc.message) from exc
    if entry is None:
        raise FavoriteError(_("«%(path)s» does not exist in %(folder)s.", path=rel or "/", folder=root["label"]))
    repo.add(conn, user["id"], root["key"], rel, entry.is_dir)
    return {"root_key": root["key"], "rel": rel, "is_dir": entry.is_dir}


def clear(conn: Connection, user) -> int:
    """Quita todos los favoritos del usuario; devuelve cuántos tenía."""
    return repo.clear(conn, user["id"])


def rels_under(conn: Connection, user, root_key: str, rel: str) -> set[str]:
    """Las rutas de ``rel`` y de lo que tiene dentro que alguien tiene en sus favoritos."""
    return repo.rels_under(conn, root_key, rel, storage.home_owner(user, root_key))


def moved(conn: Connection, user, root_key: str, rel: str, new_root_key: str, new_rel: str) -> None:
    repo.moved(conn, root_key, rel, new_root_key, new_rel, storage.home_owner(user, root_key, new_root_key))


def deleted(conn: Connection, user, root_key: str, rel: str) -> None:
    repo.deleted(conn, root_key, rel, storage.home_owner(user, root_key))
