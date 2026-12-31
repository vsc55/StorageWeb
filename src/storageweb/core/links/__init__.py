"""Enlaces para compartir un archivo o una carpeta con gente de fuera, sin cuenta (``/s/<token>``).

* **Quién**: quien tenga el permiso ``share_links`` (rol; los administradores siempre) en esa carpeta de StorageWeb, con
  ``links.enabled`` encendido. Un enlace de descarga pide además poder descargar; un **buzón** (``upload``: solo
  subir, sin ver lo que hay; solo carpetas, si ``links.drop_boxes_enabled``), poder subir.
* **Al abrirlo** cuentan los permisos de AHORA de quien lo creó (:func:`resolve`): si se desactiva su cuenta, pierde
  la carpeta o el permiso, el enlace deja de funcionar. Nunca da más de lo que esa persona puede.
* **El token**: 24 bytes aleatorios (192 bits). Se guarda su SHA-256 (para encontrarlo) y, cifrado con la clave de
  los secretos, el token (para que su dueño pueda volver a copiar el enlace); con la base de datos sola no se abre.
* **Límites**: caducidad (``links.default_days``, como mucho ``links.max_days``), contraseña opcional (obligatoria
  con ``links.require_password``) y número de descargas (cada archivo o ZIP cuenta una, de forma atómica).
* Sigue al archivo si se renombra o se mueve desde StorageWeb y se borra con él (:func:`moved`, :func:`deleted`,
  como los favoritos: los de la carpeta personal, solo los de quien hace la operación).

Sin Flask.
"""
from __future__ import annotations

import secrets
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from ...db.types import Connection
from ...db.repositories import share_links as repo
from .. import people
from ...i18n import N_, _, _l, ngettext
from ...settings import secretbox
from .. import backends, maintenance, storage
from ..audit.details import detail_of, detail_pairs, split_target
from ..permissions import effective_for_root, permissions_for
from ..safe_paths import PathError
from ...settings.errors import UserError
from ...clock import iso_ago, iso_in, now_iso, utcnow
from ...text import offered_days, sha256_hex

TOKEN_BYTES = 24
MODES = ("download", "upload")
MODE_LABELS = {"download": _l("View and download"), "upload": _l("Upload only (drop box)")}
MIN_PASSWORD_CHARS = 8
MAX_DOWNLOADS = 100000
KEEP_EXPIRED_DAYS = 30

# La puerta a los enlaces guardados (db/repositories/share_links): nada fuera de core/links lo importa
get_by_id = repo.get_by_id
count_active_on = repo.count_active_on             # cuántos enlaces activos tiene cada ruta (columna «Compartido»)
touch = repo.touch                        # la última vez que se abrió
add_download = repo.add_download      # una descarga más (atómico: el límite de descargas no se pasa)
add_upload = repo.add_upload
downloads_by_link = repo.downloads_by_link
owner_counts = repo.owner_counts
expiring = repo.expiring                  # los que caducan pronto (el aviso a su dueño)
all_events_since = repo.all_events_since   # todos, de un periodo (Ahora)
events_per_day = repo.events_per_day      # por día y suceso (Tendencias del Resumen)
last_visit = repo.last_visit              # la última visita a un enlace para compartir (Mantenimiento → Servicios)


class LinkError(UserError):
    pass


def options(cfg: dict) -> dict:
    return cfg.get("links") or {}


def enabled(cfg: dict) -> bool:
    return bool(options(cfg).get("enabled"))


def allowed_days(cfg: dict) -> list[int]:
    """Las caducidades que se ofrecen (días; 0 = nunca, solo sin máximo)."""
    return offered_days((1, 7, 30, 90, 365), int(options(cfg).get("max_days") or 0))


def can_create(cfg: dict, user, root: dict) -> bool:
    """Si ``user`` puede crear enlaces de algo de ``root``."""
    return enabled(cfg) and "share_links" in effective_for_root(permissions_for(user, cfg), root)


def create(conn: Connection, cfg: dict, encryption_key: bytes | None, user, root: dict, rel: str, *, mode: str = "download",
           days: int | None = None, password: str = "", max_downloads: int | None = None,
           note: str = "") -> tuple[dict, str]:
    """Crea el enlace y devuelve ``(fila, token)``. :class:`LinkError` con el porqué si no se puede."""
    opts = options(cfg)
    if not enabled(cfg):
        raise LinkError(_("Share links are turned off."))
    perms = effective_for_root(permissions_for(user, cfg), root)
    if "share_links" not in perms:
        raise LinkError(_("You are not allowed to share with links in this folder."))
    try:
        rel, entry = storage.existing_entry(cfg, root, rel)
    except storage.EntryError as exc:
        raise LinkError(exc.message) from exc
    if entry is None:
        raise LinkError(_("That file or folder does not exist."))
    if mode not in MODES:
        raise LinkError(_("Unknown kind of link."))
    if mode == "upload":
        if not entry.is_dir:
            raise LinkError(_("A drop box is for folders."))
        if not opts.get("drop_boxes_enabled"):
            raise LinkError(_("Drop boxes are turned off."))
        if "upload" not in perms:
            raise LinkError(_("You are not allowed to upload to this folder."))
    elif "download" not in perms:
        raise LinkError(_("You are not allowed to download from this folder."))
    days = _check_days(opts, int(opts.get("default_days") or 7) if days is None else int(days))
    password = password or ""
    if opts.get("require_password") and not password:
        raise LinkError(_("A password is required for share links."))
    _check_password(password)
    _check_limit(max_downloads)
    if encryption_key is None:
        raise LinkError(_("The encryption key is not available."))
    token = secrets.token_urlsafe(TOKEN_BYTES)
    link_id = repo.create(
        conn, owner_id=user["id"], token_hash=sha256_hex(token), token_enc=secretbox.encrypt(encryption_key, token),
        root_key=root["key"], rel=rel, is_dir=entry.is_dir, mode=mode,
        password_hash=generate_password_hash(password) if password else None,
        expires_at=iso_in(days=days) if days else None,
        max_downloads=int(max_downloads) if max_downloads else None, note=(note or "").strip()[:200] or None)
    return dict(repo.get_by_id(conn, link_id)), token


def _check_days(opts: dict, days: int) -> int:
    """Cuántos días dura (0 = siempre), dentro de lo que permite ``links.max_days``."""
    top = int(opts.get("max_days") or 0)
    if days < 0 or (top and (days == 0 or days > top)):
        raise LinkError(ngettext("A link can last at most %(num)s day.", "A link can last at most %(num)s days.",
                                 top))
    return days


def _check_password(password: str) -> None:
    if password and len(password) < MIN_PASSWORD_CHARS:
        raise LinkError(_("The password of a link must be at least %(num)s characters long.", num=MIN_PASSWORD_CHARS))


def _check_limit(max_downloads: int | None) -> None:
    if max_downloads is not None and not 1 <= int(max_downloads) <= MAX_DOWNLOADS:
        raise LinkError(_("The download limit must be between 1 and %(num)s.", num=MAX_DOWNLOADS))


latest_events = repo.latest_events
events_since = repo.events_since


def at(conn: Connection, user, root: dict, rel: str, *, include_ended: bool = False, viewer=None) -> list[dict]:
    """Los enlaces activos de ``rel`` en ``root`` de ``user`` (la columna «Compartido» del explorador; con ``include_ended``,
    también los caducados y revocados): en la carpeta personal, los suyos; en una compartida, los de todos. Cada uno con
    ``mine`` (lo puede cambiar y ver su dirección: de ``viewer``, de serie ``user``; un administrador que mira la
    carpeta personal de otro) y su ``state``."""
    mine_only = storage.home_owner(user, root["key"]) is not None
    rows = repo.on_path(conn, root["key"], rel, now_iso(), user["id"] if mine_only else None, include_ended=include_ended)
    who = (viewer or user)["id"]
    return [{**dict(r), "mine": r["owner_id"] == who, "state": state(r)} for r in rows]


UNSET = object()          # update(): lo que no se manda se queda como estaba


def update(conn: Connection, cfg: dict, uid: str, actor, *, is_admin: bool = False, days: int | None = None,
           password: str = "", clear_password: bool = False, max_downloads=UNSET, note=UNSET) -> dict:
    """Cambia un enlace sin revocar de ``actor`` (o, con ``is_admin``, cualquiera; uno caducado vuelve a funcionar si se
    amplía): ``days`` (None: como estaba; 0: nunca caduca; N: N días desde ahora), una contraseña nueva o quitarla, el
    límite de descargas (None: sin límite) y el mensaje; :data:`UNSET`, como estaba. Con las mismas reglas que al
    crearlo. Devuelve la fila nueva; :class:`LinkError` si no se puede."""
    link = repo.get_by_uid(conn, uid)
    if link is None or link["revoked_at"] or (not is_admin and link["owner_id"] != actor["id"]):
        raise LinkError(_("That link does not exist or is not yours."))
    opts = options(cfg)
    fields = {} if note is UNSET else {"note": (note or "").strip()[:200] or None}
    if days is not None:
        fields["expires_at"] = iso_in(days=_check_days(opts, int(days))) if int(days) else None
    if password:
        _check_password(password)
        fields["password_hash"] = generate_password_hash(password)
    elif clear_password:
        if opts.get("require_password"):
            raise LinkError(_("A password is required for share links."))
        fields["password_hash"] = None
    if max_downloads is not UNSET:
        _check_limit(max_downloads)
        fields["max_downloads"] = int(max_downloads) if max_downloads else None
    if fields:
        repo.update(conn, link["id"], **fields)
    return dict(repo.get_by_uid(conn, uid))


def get_by_token(conn: Connection, token: str):
    """El enlace de ``token`` (o None). Por su hash: el token no se guarda en claro."""
    if not token or len(token) > 100:
        return None
    return repo.get_by_hash(conn, sha256_hex(token))


def token_of(link, encryption_key: bytes | None) -> str:
    """El token de un enlace, para enseñárselo de nuevo a su dueño (o ``""`` si no se puede descifrar)."""
    try:
        return secretbox.decrypt(encryption_key, link["token_enc"])
    except Exception:  # noqa: BLE001 (otra clave tras restaurar una copia de otro servidor…)
        return ""


def state(link, now: datetime | None = None) -> str:
    """``ok``, ``revoked`` (revocado), ``expired`` (caducado), ``used_up`` (sin descargas) o ``deleted`` (ya no
    existe: :func:`history_link`)."""
    if isinstance(link, dict) and link.get("deleted"):
        return "deleted"
    if "revoked_at" in link.keys() and link["revoked_at"]:
        return "revoked"
    now = now or utcnow()
    if link["expires_at"] and datetime.fromisoformat(link["expires_at"]) <= now:
        return "expired"
    if link["max_downloads"] is not None and link["downloads"] >= link["max_downloads"]:
        return "used_up"
    return "ok"


STATE_LABELS = {"ok": _l("Active"), "revoked": _l("Revoked"), "expired": _l("Expired"),
                "used_up": _l("No downloads left"), "deleted": _l("Deleted")}
# Lo que se apunta de cada enlace (share_link_events, la página de actividad): un nombre para cada suceso
EVENT_LABELS = {"created": _l("Created"), "opened": _l("Opened"), "password_failed": _l("Wrong password"),
                "unlocked": _l("Right password"), "download": _l("Download"), "zip": _l("Download as ZIP"),
                "upload": _l("Upload"), "refused": _l("Refused"), "revoked": _l("Revoked"), "updated": _l("Changed")}
REFUSED_LABELS = {"revoked": _l("it was revoked"), "expired": _l("it had expired"),
                  "used_up": _l("no downloads left"), "unavailable": _l("its owner can no longer share it"),
                  "disabled": _l("share links are turned off"), "throttled": _l("too many wrong passwords"),
                  "too_large": _l("the file was too large"), "quota_exceeded": _l("no space left in the quota"),
                  "integrity_blocked": _l("the file is blocked by Integrity")}


def link_detail(link, days=None, by: str | None = None) -> str | None:
    """Cómo se creó un enlace, para la auditoría y su actividad: ``mode=`` y lo que se le puso (``days=``, ``password=yes``,
    ``max_downloads=``); en la actividad, también quién (``by=``)."""
    return detail_of(mode=link["mode"], days=days, password=True if link["password_hash"] else None,
                     max_downloads=link["max_downloads"] or None, by=by)


def record(conn: Connection, link, event: str, *, rel: str | None = None, ip: str | None = None,
           user_agent: str | None = None, detail: str | None = None) -> None:
    """Apunta un suceso del enlace (con la IP y el navegador de quien lo abre). Se conserva aunque el enlace se
    quite o se borre: es su trazabilidad."""
    repo.log_event(conn, link, event, rel=rel, ip=ip, user_agent=user_agent, detail=detail)


def events(conn: Connection, uid: str) -> list:
    return repo.events(conn, uid)


# Los filtros de las listas: activos (de entrada), caducados (o sin descargas), revocados, eliminados (ya no existen:
# solo su historial) y todos (los que existen)
BUCKETS = ("active", "expired", "revoked", "deleted", "all")


def bucket_label(bucket: str, num: int) -> str:
    """El texto de un filtro con su número («3 activos»): en plural, que en castellano concuerda."""
    if bucket == "expired":
        return ngettext("%(num)s expired", "%(num)s expired", num)
    if bucket == "revoked":
        return ngettext("%(num)s revoked", "%(num)s revoked", num)
    if bucket == "deleted":
        return ngettext("%(num)s deleted", "%(num)s deleted", num)
    if bucket == "all":
        return ngettext("%(num)s in all", "%(num)s in all", num)
    return ngettext("%(num)s active", "%(num)s active", num)


def active_count(conn: Connection) -> int:
    """Cuántos enlaces funcionan ahora (ni revocados, ni caducados, ni gastados): el Resumen de la administración."""
    return sum(1 for row in repo.list_all(conn) if state(row) == "ok")


def bucket_of(link_state: str) -> str:
    return {"ok": "active", "expired": "expired", "used_up": "expired", "revoked": "revoked"}[link_state]


def split(rows, show: str, deleted_count: int = 0) -> tuple[list, dict]:
    """Las filas del filtro ``show`` y cuántas hay en cada uno (``deleted``: las que solo tienen historial)."""
    show = show if show in BUCKETS else "active"
    counts = {b: 0 for b in BUCKETS}
    picked = []
    for row in rows:
        bucket = bucket_of(state(row))
        counts[bucket] += 1
        counts["all"] += 1
        if show in (bucket, "all"):
            picked.append(row)
    counts["deleted"] = deleted_count
    return picked, counts


def deleted_history(conn: Connection, owner_id: int | None = None) -> list:
    return repo.deleted_history(conn, owner_id)


def shown_target(cfg: dict, target_key: str | None) -> str:
    """Lo que compartía un suceso (``target_key``: ``<clave de la carpeta>:/<ruta>``), con la dirección que tiene ahora."""
    root_key, rel = split_target(target_key)
    return storage.target_of(cfg, root_key, rel) if root_key else (target_key or "")


def history_link(conn: Connection, uid: str) -> dict | None:
    """Un enlace que ya no existe, reconstruido desde su historial (dueño, lo que compartía, cuándo se creó y se
    quitó), para su página de actividad. None si no hay historial."""
    found = repo.events(conn, uid)
    if not found:
        return None
    first = found[-1]
    root_key, rel = split_target(first["target_key"])
    created = next((e for e in found if e["event"] == "created"), None)
    revoked = next((e for e in found if e["event"] == "revoked"), None)
    made = detail_pairs(created["detail"] if created else None)          # :func:`link_detail`
    mode = made.get("mode") if made.get("mode") in MODE_LABELS else "download"
    ended = detail_pairs(revoked["detail"] if revoked else None)
    return {"uid": uid, "owner": first["owner"], "owner_id": first["owner_id"], "root_key": root_key, "rel": rel, "mode": mode,
            "password_hash": made.get("password") == "yes", "created_at": created["at"] if created else first["at"],
            "expires_at": None, "max_downloads": None, "revoked_at": revoked["at"] if revoked else None,
            "revoked_by": ended.get("by"), "revoked_by_id": None, "revoke_reason": ended.get("reason"), "deleted": True}


def summary(conn: Connection, uids: list[str]) -> dict[str, dict]:
    """Visitas, descargas, subidas, rechazos y última visita de cada enlace."""
    return repo.summary(conn, uids)


def check_password(link, password: str) -> bool:
    return bool(link["password_hash"]) and check_password_hash(link["password_hash"], password or "")


def resolve(conn: Connection, cfg: dict, link) -> tuple[object, dict, frozenset]:
    """Quién lo creó, su carpeta de StorageWeb y sus permisos en ella, AHORA. :class:`LinkError` si el enlace ya no
    puede funcionar (cuenta desactivada, carpeta que ya no tiene, permiso que perdió, enlaces apagados)."""
    if not enabled(cfg):
        raise LinkError(_("Share links are turned off."))
    owner = people.get_by_id(conn, link["owner_id"])
    if owner is None or not owner["enabled"]:
        raise LinkError(_("This link is no longer available."))
    try:
        root = storage.root_by_key(owner, cfg, link["root_key"])
    except storage.RootNotFound as exc:
        raise LinkError(_("This link is no longer available.")) from exc
    perms = effective_for_root(permissions_for(owner, cfg), root)
    needed = "upload" if link["mode"] == "upload" else "download"
    if "share_links" not in perms or needed not in perms:
        raise LinkError(_("This link is no longer available."))
    return owner, root, perms


def inside(link, rel: str) -> str:
    """La ruta (en la carpeta de StorageWeb) de ``rel`` dentro de lo compartido. Nunca sale de ello: ``..`` y las
    rutas absolutas las rechaza ``clean_rel``; un enlace a un archivo solo da ese archivo."""
    try:
        rel = backends.clean_rel(rel or "")
    except PathError as exc:
        raise LinkError(_("That path is not valid.")) from exc
    if rel and not link["is_dir"]:
        raise LinkError(_("That path is not valid."))
    return backends.join_rel(link["rel"], rel) if rel else link["rel"]


def list_for_user(conn: Connection, user) -> list:
    return repo.list_for_user(conn, user["id"])


def list_all(conn: Connection) -> list:
    return repo.list_all(conn)


def get(conn: Connection, uid: str):
    return repo.get_by_uid(conn, uid)


def revoke(conn: Connection, uid: str, actor, *, is_admin: bool = False, ip: str | None = None,
           user_agent: str | None = None) -> dict | None:
    """Deja de compartir el enlace ``uid``: el de ``actor`` o, con ``is_admin``, cualquiera. No se borra: queda
    «revocado», con quién y cuándo, y su historial. Lo devuelve, o None si no existe, no es suyo o ya estaba revocado."""
    link = repo.get_by_uid(conn, uid)
    if link is None or link["revoked_at"] or (not is_admin and link["owner_id"] != actor["id"]):
        return None
    reason = "owner" if link["owner_id"] == actor["id"] else "admin"
    repo.revoke(conn, link["id"], actor["username"], reason)
    record(conn, link, "revoked", ip=ip, user_agent=user_agent, detail=detail_of(reason=reason, by=actor["username"]))
    return dict(link)


def rels_under(conn: Connection, user, root_key: str, rel: str) -> set[str]:
    """Las rutas de ``rel`` y de lo que tiene dentro que tienen un enlace sin revocar."""
    return {link["rel"] for link in repo.matching(conn, root_key, rel, storage.home_owner(user, root_key))}


def moved(conn: Connection, user, root_key: str, rel: str, new_root_key: str, new_rel: str) -> None:
    repo.moved(conn, root_key, rel, new_root_key, new_rel, storage.home_owner(user, root_key, new_root_key))


def deleted(conn: Connection, user, root_key: str, rel: str) -> None:
    """Se borró lo compartido (o lo que lo contenía): sus enlaces quedan revocados, con su historial."""
    for link in repo.matching(conn, root_key, rel, storage.home_owner(user, root_key)):
        repo.revoke(conn, link["id"], user["username"], "deleted")
        record(conn, link, "revoked", detail=detail_of(reason="deleted", by=user["username"]))


@maintenance.task("link_cleanup", minutes=1440, order=75, icon="link-off", topic="files", details_page="links",
                  audit_links={"links": "link_cleaned", "events": "link_cleaned"},
                  label=_l("Share links"),
                  hint=_l("Deletes the revoked and expired share links, and their old history."))
def _cleanup(conn: Connection, cfg: dict, run=None) -> None:
    """Borra las filas de los enlaces revocados o caducados hace más de ``links.keep_days`` días (0 = nunca; su
    historial se queda) y el historial más viejo que ``links.history_keep_days`` (0 = siempre). Lo que borra queda en
    la auditoría."""
    opts = cfg.get("links") or {}
    keep = int(opts.get("keep_days", KEEP_EXPIRED_DAYS) or 0)
    links_removed = repo.delete_before(conn, iso_ago(days=keep)) if keep else 0
    days = int(opts.get("history_keep_days") or 0)
    events_removed = repo.delete_events_before(conn, iso_ago(days=days)) if days else 0
    if links_removed or events_removed:
        from .. import audit  # noqa: PLC0415
        audit.log(conn, "link_cleaned", detail=detail_of(link_count=links_removed, event_count=events_removed))
    if run is not None:
        run.figure("links", links_removed, N_("Revoked or expired links deleted"), "fixed")
        run.figure("events", events_removed, N_("Old history entries deleted"), "fixed")
