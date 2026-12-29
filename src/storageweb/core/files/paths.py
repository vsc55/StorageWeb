"""Lo que acompaña a una ruta que cambia (mover, renombrar) o desaparece (eliminar): los favoritos, los enlaces para
compartir y «Recientes» de todos, a la vez (``path_moved``, ``path_deleted``); y dejar un acceso directo en su sitio.
"""
from __future__ import annotations

from .. import audit, backends, favorites, links, quota, recent, storage
from ..audit.details import detail_of
from ..safe_paths import safe_filename
from . import locks


def path_moved(conn, user, src_root_key: str, rel: str, dst_root_key: str, new_rel: str) -> None:
    """Algo se movió o se renombró (web o WebDAV): los favoritos, los enlaces para compartir y «Recientes» que lo
    señalaban (también lo de dentro) lo siguen. ``src_root_key``/``dst_root_key``: las claves de las raíces (``root["key"]``:
    ``home`` o el uid de la compartida), lo que se guarda."""
    favorites.moved(conn, user, src_root_key, rel, dst_root_key, new_rel)
    links.moved(conn, user, src_root_key, rel, dst_root_key, new_rel)
    recent.moved(conn, user, src_root_key, rel, dst_root_key, new_rel)


def leave_shortcut(conn, cfg: dict, user, root: dict, rel: str, dst_root: dict, dst_rel: str) -> str | None:
    """En el sitio de ``rel`` (que se acaba de quitar), un acceso directo de Windows (``<nombre>.url``) que abre en
    StorageWeb la carpeta de ``dst_rel`` con él elegido: «Quedarme con una» de los duplicados. Necesita la dirección
    pública (``network.public_url``) y poder subir ahí (y su cuota); si no, no se deja nada (``None``)."""
    from urllib.parse import quote, urlencode  # noqa: PLC0415
    from ..permissions import effective_for_root, permissions_for  # noqa: PLC0415
    base = str(cfg.get("network", {}).get("public_url") or "").rstrip("/")
    if not base or "upload" not in effective_for_root(permissions_for(user, cfg), root):
        return None
    folder, name = backends.parent_rel(dst_rel), backends.name_of(dst_rel)
    url = f"{base}/f/{quote(dst_root['address'])}/{quote(folder)}?{urlencode({'focus': name})}"
    body = ("[InternetShortcut]" + chr(13) + chr(10) + f"URL={url}" + chr(13) + chr(10)).encode()
    backend, dir_rel = root["backend"], backends.parent_rel(rel)
    name = safe_filename(backends.name_of(rel) + ".url")
    if storage.is_hidden(cfg, backends.join_rel(dir_rel, name), False):
        return None
    staging = backend.staging_file(dir_rel)
    try:
        with quota.reserve(root, cfg, len(body)):
            staging.write_bytes(body)
            new_rel = backend.save_new(staging, dir_rel, name,
                                       check=lambda new: locks.require_free(conn, root, new, member=True))
    except (quota.QuotaExceeded, locks.LockedError):
        return None
    finally:
        staging.unlink(missing_ok=True)
    audit.log(conn, "upload", f"{root['address']}:/{new_rel}", username=user["username"], detail=detail_of(mode="shortcut"))
    return new_rel


def path_deleted(conn, user, root_key: str, rel: str) -> None:
    """Algo se eliminó para siempre: fuera sus favoritos, sus enlaces para compartir y de «Recientes» (también lo de
    dentro). ``root_key``: la clave de la raíz (``root["key"]``)."""
    favorites.deleted(conn, user, root_key, rel)
    links.deleted(conn, user, root_key, rel)
    recent.deleted(conn, user, root_key, rel)
