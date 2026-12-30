"""Los grupos que llegan de un proveedor (en las carpetas compartidas o en lo que trae al entrar) y no están dados
de alta: cuáles son, sus nombres del directorio y darlos de alta (``register_external``).
"""
from __future__ import annotations

from ...db.types import Connection
from ...db.repositories import groups as repo
from .. import people
from .common import external_sources, split
from .manage import create_group


def detected(conn: Connection, shares: list[dict]) -> list[dict]:
    """Grupos que llegan del proveedor o que usan las carpetas pero no están dados de alta."""
    registered = repo.list_all(conn)
    names = {g["uid"] for g in registered}
    externals = {(g["source"], g["external_id"]) for g in registered if g["external_id"]}
    known_ids = {g["external_id"] for g in registered if g["external_id"]}
    external = external_sources()
    found: dict[str, dict] = {}
    for user in people.list_all(conn):
        if user["source"] not in external:
            continue
        for ext in split(user["external_groups"]):
            if (user["source"], ext) in externals or ext in names:
                continue
            item = found.setdefault(ext, {"external_id": ext, "source": user["source"], "user_count": 0, "shares": []})
            item["user_count"] += 1
    for share in shares:
        for ref in share["groups"]:
            if ref in names or ref in known_ids:
                continue
            item = found.setdefault(ref, {"external_id": ref, "source": None, "user_count": 0, "shares": []})
            item["shares"].append(share["label"])
    return sorted(found.values(), key=lambda d: (-d["user_count"], d["external_id"]))


def refresh_details(conn: Connection, source: str, details: dict[str, dict]) -> list[str]:
    """Pone a los grupos ya dados de alta de ``source`` el nombre y la descripción de su directorio (``details``:
    ``{id externo: {"label", "description"}}``). Devuelve los identificadores de los que han cambiado."""
    changed = []
    for group in repo.list_all(conn, source=source):
        info = details.get(group["external_id"] or "")
        if not info or group["builtin"]:
            continue
        label = (info.get("label") or "").strip()[:200] or group["label"]
        description = (info.get("description") or "").strip()[:500]
        if (label, description) != (group["label"], group["description"] or ""):
            repo.update(conn, group["id"], label=label, description=description)
            changed.append(group["uid"])
    return changed


def register_external(conn: Connection, *, source: str, external_id: str, info: dict | None = None) -> int:
    """Da de alta un grupo que llega del proveedor con lo que diga su directorio (``info``: ``label`` y
    ``description``); sin directorio, con el identificador externo como nombre. Si ya estaba dado de alta, le
    actualiza esos datos y devuelve su id."""
    info = info or {}
    existing = repo.get_by_external(conn, source, external_id.lower())
    if existing is not None:
        refresh_details(conn, source, {existing["external_id"]: info} if info else {})
        return existing["id"]
    label = (info.get("label") or "").strip() or external_id
    return create_group(conn, label=label[:200], description=(info.get("description") or "")[:500], source=source,
                        external_id=external_id)
