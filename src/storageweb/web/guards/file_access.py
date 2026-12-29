"""Las peticiones de archivos (la web, la API, la unidad de red, las tareas): la carpeta, la ruta, el elemento y los
permisos (``root_or_404``, ``rel_or_404``, ``stat_or_fail``, ``require_perms``), la ubicación en mantenimiento, lo
bloqueado por Integridad y el corte de las descargas largas (``TransferGuard``).
"""
from __future__ import annotations

from flask import abort, g, request

from ...core import backends, people, sessions, storage, tokens
from ...core.audit.details import detail_of
from ...core.files import locks
from ...core.permissions import PERMISSION_LABELS, effective_for_root, permissions_for
from ...core.safe_paths import PathError
from ...i18n import _
from ..errors import storage_failed
from ..context import get_db, settings
from ..downloads import etag
from .auditing import audit_event, audit_path
from .common import client_ip, deny, request_via
from .current_user import DAV_BLUEPRINT


def require_available(root: dict) -> dict:
    """La carpeta, o 503 ``location_maintenance`` si su ubicación está en mantenimiento (core/locations/modes): el
    texto dice por qué y hasta cuándo; los programas (VS Code) lo toman por pasajero y reintentan."""
    if getattr(root["backend"], "paused", False):
        deny(503, "location_maintenance", root["backend"].message)
    return root


def root_or_404(address, description: str | None = None) -> dict:
    """La carpeta con la dirección ``address`` que ve el usuario de la petición (y disponible: :func:`require_available`), o 404 con el
    motivo de storage o, sin él, ``description``. La usan la web, la API, la unidad de red y los trabajos."""
    return _found(storage.root_at, address, description)


def root_by_key_or_404(key, description: str | None = None) -> dict:
    """Como :func:`root_or_404`, por su clave (``home`` o el uid de la carpeta: no cambia aunque cambie su dirección). La usa
    la unidad de red con quien guarda la clave: la extensión de VS Code."""
    return _found(storage.root_by_key, key, description)


def _found(lookup, ref, description: str | None) -> dict:
    try:
        return require_available(lookup(g.user, settings(), str(ref or "")))
    except storage.RootNotFound as exc:
        abort(404, description=exc.message or description)


def rel_or_404(path) -> str:
    """La ruta ``path`` (lo que llega en la petición) limpia (``backends.clean_rel``), o 404 si no es segura o está oculta para todos
    (``storage.hidden_patterns``: como si no existiera)."""
    try:
        rel = backends.clean_rel(path)
    except PathError:
        abort(404)
    if storage.is_hidden(settings(), rel):
        abort(404)
    return rel


def stat_or_fail(root: dict, rel: str):
    """``backend.stat`` (``None`` si no existe), o el fallo de su ubicación
    (:func:`~storageweb.web.errors.storage_failed`)."""
    try:
        return root["backend"].stat(rel)
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc


def require_perms(root: dict, *perms: str, explain: bool = True) -> None:
    """403 si el usuario de la petición no tiene todos los ``perms`` en ``root``, con el motivo en
    :data:`REASON_HEADER` (:func:`missing_reason`) y, con ``explain``, el texto para la persona (solo lectura, o lo
    que no puede hacer). La unidad de red no lo pone: el cliente lo dice con el motivo."""
    missing = [p for p in perms if p not in root_perms(root)]
    if not missing:
        return
    reason = missing_reason(root, missing)    # read_only, token_read_only, no_permission
    if not explain:
        deny(403, reason)
    if root["read_only"] and any(p != "download" for p in missing):
        deny(403, reason, _("This folder is read-only."))
    deny(403, reason, _("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS[missing[0]]).lower()))


def require_dir(root: dict, rel: str) -> None:
    """404 si ``rel`` no es una carpeta que exista (el destino de una subida, un mover o un copiar)."""
    entry = stat_or_fail(root, rel)
    if entry is None or not entry.is_dir:
        abort(404, description=_("The destination folder does not exist."))


def require_transfer_perms(src_root: dict, dst_root: dict, move: bool) -> None:
    """Los permisos de mover y copiar, los mismos en la web, la API y la unidad de red: mover en la misma carpeta de
    StorageWeb es renombrar; a otra, descargar + eliminar en el origen y subir en el destino; copiar, descargar y
    subir."""
    if move and src_root["address"] == dst_root["address"]:
        require_perms(src_root, "rename")
        return
    require_perms(src_root, "download", *(("delete",) if move else ()))
    require_perms(dst_root, "upload")


def _etags(header: str) -> set[str]:
    return {t.strip().removeprefix("W/").strip('"') for t in header.split(",") if t.strip()}


def require_preconditions(entry) -> None:
    """Escritura condicional (RFC 7232), igual en la unidad de red y en la API: ``If-Match`` (la versión que conoce el
    cliente) e ``If-None-Match`` (``*`` = solo si no existe). 412 si no se cumplen: así un cliente (la extensión de
    VS Code, rclone…) no pisa un cambio hecho por otro."""
    current = etag(entry) if entry is not None and not entry.is_dir else None
    wanted = _etags(request.headers.get("If-Match") or "")
    if wanted and (entry is None or ("*" not in wanted and current not in wanted)):
        abort(412, description=_("The file changed (or does not exist): read it again."))
    unwanted = _etags(request.headers.get("If-None-Match") or "")
    if entry is not None and ("*" in unwanted or current in unwanted):
        abort(412, description=_("It already exists."))


def require_unblocked(root: dict, rel: str, is_dir: bool = False, analysis: bool = False) -> None:
    """423 ``integrity_blocked`` si ``rel`` (con ``is_dir``, o algo de dentro) está bloqueado por Integridad (cambiado
    o aparecido fuera de StorageWeb, o dañado): en cuarentena para todos, también los administradores, hasta que uno
    lo libere (core/integrity). ``analysis``: descargar un archivo (solo eso: ni verlo, ni la miniatura, ni un ZIP)
    deja pasar a un administrador con el permiso de analizarlo (``integrity.can_analyze``), solo desde la web con su
    sesión, y lo apunta en la auditoría (``integrity_downloaded``)."""
    from ...core import integrity  # noqa: PLC0415
    from ..context import get_db, settings  # noqa: PLC0415
    try:
        integrity.refuse(get_db(), settings(), g.get("user"), root, rel, is_dir)
    except integrity.QuarantinedError as exc:
        if (analysis and not is_dir and g.get("api_token") is None and request.blueprint == "files"
                and integrity.can_analyze(settings(), g.get("user"))):
            target = f"{root['address']}:/{rel}"
            if g.get("integrity_downloaded") != target:       # una vez por petición (la vista y send_entry)
                g.integrity_downloaded = target
                audit_event("integrity_downloaded", target)
            return
        user = g.get("user")
        integrity.note_refused(get_db(), f"{root['address']}:/{rel}", user["username"] if user is not None else None,
                               _attempt(), request_via(), client_ip())
        if request.blueprint == "links":       # un enlace para compartir: nada que dé pistas (lo comprueba antes links._blocked)
            abort(404)
        deny(423, "integrity_blocked", exc.message)


def release_locks(root: dict, rel: str) -> list:
    """Suelta lo que hay en uso en ``rel`` (los bloqueos de la unidad de red) y puede soltar quien pide: lo suyo; un
    administrador, todo. Lo que ha soltado, que queda en la auditoría; 403 si lo tiene otra persona."""
    released, left = locks.release_all(get_db(), g.user, root, rel)
    if left and not released:
        deny(403, "no_permission", _("Only %(user)s or an administrator can release it.", user=left[0]["username"]))
    for lock in released:
        audit_path("lock_released", root, rel, detail_of(owner=lock["username"]))
    return released


def _attempt() -> str:
    """Qué se intentó, para la auditoría de un intento denegado: la acción de la dirección pedida (``download``,
    ``inline``…) o, en la unidad de red, el método (``GET``)."""
    bp = request.blueprint or ""
    return request.method if bp == DAV_BLUEPRINT else (request.endpoint or "").rsplit(".", 1)[-1]


def missing_reason(root: dict, needed) -> str:
    """Por qué el usuario de la petición no tiene ``needed`` en ``root``: ``token_read_only`` (su rol y la carpeta
    sí, pero el token es de lectura), ``read_only`` (su rol sí, pero la carpeta es de solo lectura para él) o
    ``no_permission`` (su rol no)."""
    needed = set(needed)
    own = permissions_for(g.user, settings())
    in_root = effective_for_root(own, root)
    if needed <= in_root:
        return "token_read_only"
    if needed <= own:
        return "read_only"
    return "no_permission"


def root_perms(root: dict) -> frozenset[str]:
    """Lo que el usuario de la petición puede hacer en ``root``: lo de sus roles, recortado por la carpeta (solo
    lectura) y, si entró con un token, por su alcance."""
    return tokens.restrict(effective_for_root(permissions_for(g.user, settings()), root), g.get("api_token"))


class TransferGuard:
    """Lo que se vuelve a comprobar mientras se envía una descarga larga (``downloads.guarded`` y ``transfers.py``,
    cada ``CHECK_SECONDS``): ``check()`` → ``""`` si puede seguir o el motivo para cortarla; ``cut(motivo)`` lo apunta
    en la auditoría."""

    def __init__(self, check, cut):
        self.check, self.cut = check, cut

    def __call__(self) -> str:
        return self.check()


def transfer_guard(items, perm: str = "download") -> TransferGuard:
    """Para las descargas del usuario de la petición (``items`` = ``[(raíz, ruta)]``): se corta si su cuenta se
    desactiva o se borra, si se cierra su sesión, si se revoca o caduca su token, o si pierde el acceso o el
    permiso en la carpeta (también al desactivar el grupo que se lo daba) o la ruta pasa a estar oculta."""
    user_id, session_id, token = g.user["id"], g.get("session_id"), g.get("api_token")
    keys = {root["key"] for root, _rel in items}           # por su clave: renombrarla no corta la descarga
    first_root, first_rel = items[0]

    def check() -> str:
        conn, cfg = get_db(), settings()
        user = people.get_by_id(conn, user_id)
        if user is None or not user["enabled"]:
            return "account_disabled"
        if session_id is not None and sessions.get(conn, session_id) is None:
            return "signed_out"
        if token is not None and not tokens.still_valid(conn, token["id"], cfg["security"]["api_token_max_days"]):
            return "token_invalid"
        roots = {r["key"]: r for r in storage.available_roots(user, cfg)}  # sin conectar a ningún almacenamiento
        for key in keys:
            if key not in roots:
                return "no_access"
            if perm not in tokens.restrict(effective_for_root(permissions_for(user, cfg), roots[key]), token):
                return "no_permission"
        if any(storage.is_hidden(cfg, rel) for _root, rel in items):
            return "hidden"
        return ""

    def cut(reason: str) -> None:
        audit_path("download_cut", first_root, first_rel, detail_of(reason=reason))

    return TransferGuard(check, cut)
