"""Qué carpetas de StorageWeb tiene cada persona (la personal y las compartidas en las que entra), quién entra en
una compartida y por qué (``explain_access``), la ruta de la carpeta personal y cómo se construye cada raíz
(``make_root``: su backend, su modo, su cuota).
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from ... import uids
from ...i18n import _
from ...settings import server_paths
from ...settings.errors import UserError
from .. import backends, people
from ..locations import modes as location_modes
from ..permissions import ADMIN
from ..safe_paths import TRASH_DIR, PathError, safe_username_for_path

_log = logging.getLogger(__name__)

HOME = "home"       # la raíz de la carpeta personal (la de cada uno): su dirección y su clave
# Cada raíz tiene una ``address`` (su dirección: /f/<address>/, WebDAV, la API) y una ``key`` (su identidad: lo que se
# guarda — favoritos, recientes, enlaces, papelera, subidas…): ``home`` la carpeta personal, el uid de cada carpeta
# compartida (ADR 0024). Cambiar la dirección de una carpeta no cambia su clave


WARN_AGAIN_SECONDS = 600       # una carpeta que no se puede abrir se apunta en el registro, como mucho, cada tanto
_WARNED: dict[str, float] = {}   # la última vez de cada una (su quota_key: la ubicación y la ruta)


class RootNotFound(UserError):
    """No se puede entrar en esa carpeta. Con texto, si falta en el servidor o las personales están apagadas; sin
    él, si no existe o esa persona no la tiene (no se dice cuál de las dos)."""


def home_owner(user, *roots: str) -> int | None:
    """Para lo que se guarda por ruta (favoritos, enlaces) y hay que seguir al renombrar, mover o borrar: la carpeta
    personal es de cada usuario, así que en ella solo cambian las filas de quien hace la operación (su id);
    en una carpeta compartida, las de todos (``None``)."""
    return user["id"] if HOME in roots else None


def effective_groups(user) -> set[str]:
    """Los grupos de la persona (los suyos y los del proveedor) y, si es administradora, el de serie ``admins``."""
    names = people.groups_of(user)
    if user["role"] == ADMIN:
        names.add(uids.GROUP_ADMINS)  # grupo de serie: lo da el rol
    return names


def home_template_of(cfg: dict) -> str:
    """La plantilla de las carpetas personales en uso: con ``home_location``, la ruta dentro de la ubicación
    (``home_location_template``); si no, la del disco del servidor (``home_template``)."""
    st = cfg["storage"]
    return st["home_location_template"] if st.get("home_location") else st["home_template"]


def home_path_for(user, cfg: dict) -> str:
    """Carpeta personal: ruta en el disco o, con ``home_location``, ruta dentro de esa ubicación."""
    if user["home_path"]:
        return user["home_path"]
    return home_template_of(cfg).replace("{username}", safe_username_for_path(user["username"]))


def home_after_rename(user, new_username: str, cfg: dict) -> tuple[dict, str]:
    """Qué pasa con la carpeta personal cuando cambia el nombre de la cuenta (p. ej. el UPN en Entra ID).

    Devuelve (campos para la cuenta, «moved» | «kept» | ""). Con ruta propia no cambia nada. Con la plantilla, si
    la carpeta antigua existe: en el disco del servidor se renombra a la nueva si esta no existe; si no se puede
    (o está en una ubicación remota), la cuenta se queda con la antigua como ruta propia, para no perder nada."""
    if user["home_path"]:
        return {}, ""
    old = home_path_for(user, cfg)
    new = home_path_for({**dict(user), "username": new_username}, cfg)
    if old == new:
        return {}, ""
    location_uid = cfg["storage"].get("home_location", "")
    try:
        exists = make_root(cfg, HOME, "", location_uid, old, key=HOME)["backend"].root_exists()
    except Exception:  # noqa: BLE001 (en la duda, se conserva la carpeta antigua)
        exists = True
    if not exists:
        return {}, ""
    if not location_uid:
        src, dst = Path(old), Path(new)
        if not dst.exists():
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                src.rename(dst)
                return {}, "moved"
            except OSError:
                pass
    return {"home_path": old}, "kept"


def make_root(cfg: dict, address: str, label: str, location_uid: str, path: str, *, key: str, **extra) -> dict:
    """Raíz con su backend: ``address`` su dirección, ``key`` su identidad (``home`` o el uid de una carpeta compartida).
    ``path`` (Path) solo existe si está en el disco del servidor."""
    loc = backends.find_location(cfg, location_uid) if location_uid else None
    staging = backends.staging_dir(cfg)
    allowed = cfg["storage"].get("allowed_folders") or []
    if location_uid and loc is None:
        backend = backends.UnavailableBackend(_("The storage location %(name)s does not exist.", name=location_uid),
                                              staging)
    elif not location_uid and not server_paths.permitted(path, allowed):
        # Una carpeta del disco que ya existía antes de restringirlas (o una carpeta personal propia): no se abre
        backend = backends.UnavailableBackend(
            _("This folder is a network path outside the allowed server folders.") if server_paths.is_network_path(path)
            else _("This folder is outside the allowed server folders."), staging)
    elif (paused := location_modes.of(cfg, location_uid) if loc else None) and paused["mode"] == location_modes.MAINTENANCE:
        # En mantenimiento: ni se conecta (la web y WebDAV contestan 503 con este texto)
        backend = backends.PausedBackend(location_modes.text(paused, loc.get("label") or location_uid), staging)
    else:
        try:
            backend = backends.backend_for(backends.connectable(cfg, loc), path, staging)
        except PathError:
            backend = backends.UnavailableBackend(_("Invalid path: %(path)s", path=path), staging)
        if paused:                # solo lectura por ahora: se ve y se descarga, nada más (y se dice por qué)
            extra["read_only"] = True
            extra["location_mode"] = {**paused, "text": location_modes.text(paused, loc.get("label") or location_uid)}
    if loc is not None and loc.get("quota_exempt"):
        extra["quota_mb"] = 0     # «No cuenta para la cuota»: sus carpetas no tienen
    # Lo que no se suma al medir el uso: la papelera, salvo que cuente para la cuota (trash.counts_quota)
    extra.setdefault("quota_skip", () if (cfg.get("trash") or {}).get("counts_quota") else (TRASH_DIR,))
    return {**extra, "address": address, "key": key, "label": label, "location_uid": location_uid, "backend": backend,
            "path": None if location_uid else Path(path), "quota_key": f"{location_uid}:{path}"}


def address_of(cfg: dict, key: str) -> str:
    """La dirección (``address``) de la raíz con la clave ``key``: ``home`` o la de ahora de la carpeta compartida
    (``key`` tal cual si ya no existe). Para lo que leen las personas: el destino de la auditoría, un mensaje."""
    if key == HOME:
        return HOME
    return next((s["address"] for s in cfg["storage"].get("shares", []) if s.get("uid") == key), key)


def target_of(cfg: dict, key: str, rel: str) -> str:
    """El destino de la auditoría («nombre:/ruta») de algo guardado por su clave (una fila de la papelera, un enlace,
    una subida): con la dirección de ahora, como lo que se registra al momento (``root["address"]``)."""
    return f"{address_of(cfg, key)}:/{rel}"


def share_root(cfg: dict, share: dict, **extra) -> dict:
    """La raíz de una carpeta compartida de ``storage.shares`` (su dirección, su clave y dónde está)."""
    return make_root(cfg, share["address"], share.get("label") or share["address"], share.get("location_uid", ""),
                     share["path"], key=share["uid"], **extra)


def disk_folders(conn, cfg: dict, allowed: list[str] | None = None) -> list[dict]:
    """Las carpetas del disco del servidor que se usan (la de las carpetas personales, las compartidas sin ubicación
    y las carpetas personales propias) y si están dentro de ``allowed`` (por defecto, ``storage.allowed_folders``):
    ``{"kind": home|share|user, "name", "label", "path", "base"}`` (``base`` None = fuera)."""
    allowed = cfg["storage"].get("allowed_folders") or [] if allowed is None else allowed

    def row(kind, name, label, path):
        return {"kind": kind, "name": name, "label": label, "path": path, "base": ""}

    found = []
    if not cfg["storage"].get("home_location"):
        template = cfg["storage"]["home_template"]
        head = template.split("{username}")[0] or template
        found.append(row("home", "", _("Personal folders"), head))
        trimmed = head.rstrip("/\\")
        if len(trimmed) > 2:            # sin la barra final al mostrarla («C:\» y «/» se quedan como están)
            found[-1]["path"] = trimmed
        found += [row("user", u["uid"], u["username"], u["home_path"]) for u in people.with_own_home(conn)]
    found += [row("share", s["uid"], s.get("label") or s["address"], s["path"])
              for s in cfg["storage"].get("shares", []) if not s.get("location_uid")]
    if allowed:
        for r, base in zip(found, server_paths.bases_of([r["path"] for r in found], allowed), strict=True):
            r["base"] = base
    return found


def home_quota_source(user, cfg: dict) -> dict:
    """De dónde sale la cuota de la carpeta personal de ``user``: ``{mb, source, ref}`` con ``source`` own (la suya,
    puesta a mano), group (la de sus grupos —``quotas.group_quotas``: si alguno no tiene límite, ninguno; si no, la
    mayor—; ``ref``, el grupo que la da) o default (``quotas.home_quota_mb``). ``mb`` 0 = sin cuota."""
    try:
        value = user["home_quota_mb"]
    except (KeyError, IndexError):
        value = None
    if value is not None:
        return {"mb": int(value), "source": "own", "ref": ""}
    by_group = cfg["quotas"].get("group_quotas") or {}
    if by_group:
        found = {n: int(by_group[n]) for n in effective_groups(user) if n in by_group}
        if found:
            ref = next((n for n, mb in found.items() if mb == 0), None) or max(found, key=found.get)
            return {"mb": found[ref], "source": "group", "ref": ref}
    return {"mb": int(cfg["quotas"].get("home_quota_mb", 0) or 0), "source": "default", "ref": ""}


def home_quota_mb(user, cfg: dict) -> int:
    """Cuota de la carpeta personal (0 = sin cuota): :func:`home_quota_source`."""
    return home_quota_source(user, cfg)["mb"]


def homes_enabled(cfg: dict) -> bool:
    """Si hay carpetas personales (``storage.home_enabled``). Apagado, nadie tiene la suya: :func:`available_roots` no
    la da y con eso desaparece de la web, WebDAV, la API y los enlaces. Sus archivos siguen donde están."""
    return bool(cfg["storage"].get("home_enabled", True))


def home_root(user, cfg: dict) -> dict:
    """La raíz de la carpeta personal de ``user``, también con las personales apagadas (la ficha de la administración
    dice lo que ocupa): para lo que hace la persona, :func:`available_roots`."""
    return make_root(cfg, HOME, _("My folder"), cfg["storage"].get("home_location", ""), home_path_for(user, cfg),
                     key=HOME, read_only=False, quota_mb=home_quota_mb(user, cfg))


def available_roots(user, cfg: dict) -> list[dict]:
    """Raíces accesibles: su carpeta personal, la primera (si las hay: :func:`homes_enabled`), y las compartidas
    permitidas por usuario o grupo. Puede estar vacía."""
    roots = [home_root(user, cfg)] if homes_enabled(cfg) else []
    user_uid = user["uid"]
    groups = effective_groups(user)
    for share in cfg["storage"]["shares"]:
        level = share_access(share, user_uid, groups)
        if level != "none":
            roots.append(share_root(cfg, share, read_only=level == "read",
                                    **{k: v for k, v in share.items()
                                       if k not in ("uid", "address", "label", "location_uid", "path", "read_only")}))
    return roots


def share_access(share: dict, user_uid: str, groups: set[str]) -> str:
    """Nivel (``none``/``read``/``write``) que da la carpeta a la persona ``user_uid`` con esos grupos.

    Se entra en persona, por ``*`` (todos) o por grupo; se puede escribir si **alguna** de esas vías
    no es de solo lectura, salvo que la carpeta entera lo sea.
    """
    ro_users = set(share.get("read_only_users", []))
    paths = []  # una entrada por vía de acceso: True si permite escribir
    if user_uid in share["users"]:
        paths.append(user_uid not in ro_users)
    if "*" in share["users"]:
        paths.append("*" not in ro_users)
    ro_groups = set(share.get("read_only_groups", []))
    paths += [g not in ro_groups for g in groups.intersection(share["groups"])]
    if not paths:
        return "none"
    return "write" if any(paths) and not share["read_only"] else "read"


def share_reasons(share: dict, user_uid: str, groups: set[str], labels: dict[str, str] | None = None) -> list[str]:
    """Por qué vías entra en la carpeta la persona ``user_uid`` con esos grupos (cada una con «(solo lectura)»
    si lo es) y si la carpeta entera es de solo lectura; vacía si no entra. ``labels``: el nombre visible de cada
    grupo."""
    labels = labels or {}
    reasons = []
    ro_users = set(share.get("read_only_users", []))
    ro_groups = set(share.get("read_only_groups", []))
    if "*" in share["users"]:
        reasons.append(_("open to all users") + (_(" (read only)") if "*" in ro_users else ""))
    if user_uid in share["users"]:
        reasons.append(_("in person") + (_(" (read only)") if user_uid in ro_users else ""))
    for ref in sorted(groups.intersection(share["groups"])):
        reasons.append(_("group %(name)s", name=labels.get(ref, ref)) + (_(" (read only)") if ref in ro_groups else ""))
    if reasons and share["read_only"]:
        reasons.append(_("read-only folder"))
    return reasons


def explain_access(user, cfg: dict, group_labels: dict[str, str] | None = None) -> list[dict]:
    """Carpetas que ve el usuario, con su nivel (``read``/``write``) y por qué.

    Usa las mismas reglas que :func:`available_roots`; ``group_labels`` traduce identificadores de
    grupo (o Object IDs) a su nombre visible.
    """
    labels = group_labels or {}
    groups = effective_groups(user)
    result = []
    for root in available_roots(user, cfg):
        if root["key"] == HOME:
            result.append({"address": HOME, "key": HOME, "label": root["label"], "access_level": "write",
                           "reasons": [_("personal folder")]})
            continue
        share = next(s for s in cfg["storage"]["shares"] if s["uid"] == root["key"])
        result.append({"address": root["address"], "key": root["key"], "label": root["label"],
                       "access_level": "read" if root["read_only"] else "write",
                       "reasons": share_reasons(share, user["uid"], groups, labels)})
    return result


def root_at(user, cfg: dict, address: str, connect: bool = True) -> dict:
    """La raíz de ``user`` con la dirección ``address`` (lo que llega en una URL, WebDAV o la API), lista para usar
    (creada si falta y se puede); :class:`RootNotFound` si no la tiene. Sin ``connect``, a una de una ubicación remota
    no se le pregunta nada."""
    return _find(user, cfg, "address", address, connect)


def root_by_key(user, cfg: dict, key: str) -> dict:
    """La raíz de ``user`` con la clave ``key`` (``home`` o el uid de una carpeta compartida: lo que se guarda en
    favoritos, recientes, enlaces, papelera…), como :func:`root_at`. Sigue encontrándola aunque cambie su dirección."""
    return _find(user, cfg, "key", key)


def _find(user, cfg: dict, field: str, value: str, connect: bool = True) -> dict:
    """La raíz de ``user`` cuyo ``field`` (``address`` o ``key``) es ``value``. La personal, si están apagadas,
    lo dice (:class:`RootNotFound` con texto): quien tenía un marcador sabe por qué ya no está."""
    if value == HOME and not homes_enabled(cfg):
        raise RootNotFound(_("Personal folders are turned off."))
    root = next((r for r in available_roots(user, cfg) if r[field] == value), None)
    if root is not None and not connect and root["path"] is None:
        return root
    return _ready(cfg, root)


def _warn(root: dict, reason: str) -> None:
    """Apunta en el registro que ``root`` no se puede abrir: es un fallo del servidor o de su almacenamiento, no de
    quien la pide. Una vez cada :data:`WARN_AGAIN_SECONDS`: un programa conectado puede pedirla muchas veces por minuto."""
    now_mono = time.monotonic()
    where = root["quota_key"]
    if where in _WARNED and now_mono - _WARNED[where] < WARN_AGAIN_SECONDS:
        return
    _WARNED[where] = now_mono
    _log.warning("The folder %s (%s) cannot be opened: %s", root["address"], where.lstrip(":"), reason)


def _ready(cfg: dict, root: dict | None) -> dict:
    """``root`` lista para usar: existe en su almacenamiento (o se crea, si se puede); :class:`RootNotFound` si no, y se
    apunta en el registro (:func:`_warn`) salvo que esa persona no la tenga. Si su almacenamiento falla, su
    :class:`~.backends.BackendError`: decir que no existe haría creer a quien sincroniza que se ha borrado."""
    if root is not None:
        name = root["key"]
        backend = root["backend"]
        if getattr(backend, "paused", False):    # en mantenimiento: ni se mira (la web contesta 503 con su texto)
            return root
        try:
            exists = backend.root_exists()
        except backends.BusyError:                # hay demasiado en marcha: a la carpeta no le pasa nada
            raise
        except backends.BackendError as exc:
            _warn(root, getattr(exc, "detail", exc.message))
            raise
        if not exists:
            storage = cfg["storage"]
            create = storage["create_home"] if name == "home" else storage["create_shares"]
            if not create:
                _warn(root, "it does not exist on the server")
                raise RootNotFound(_("The configured folder does not exist on the server."))
            try:
                backend.ensure_root(is_home=name == "home")
            except backends.BackendError as exc:
                _warn(root, getattr(exc, "detail", exc.message))
                raise
        return root
    raise RootNotFound("")
