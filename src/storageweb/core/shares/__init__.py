"""Carpetas compartidas vistas «por carpeta»: quién entra y con qué permiso.

En la configuración cada carpeta guarda cuatro listas (``users``, ``read_only_users``, ``groups``,
``read_only_groups``). Aquí se ven como una lista de *entradas* ``{"kind", "ref", "access_level"}``:

- ``kind``: ``all`` (todos los usuarios, ``*``), ``user`` o ``group``;
- ``ref``: la persona (su uid) o el grupo (su uid, o el identificador de uno que llega de un proveedor: grupo del
  sistema, Object ID de Entra ID);
- ``access_level``: ``write`` o ``read``.

Cada carpeta es su ``uid`` (ADR 0024): buscarla, cambiarla y quitarla va por él; su ``name`` es su dirección.

Las reglas de acceso efectivas están en :func:`core.storage.share_access`.
"""
from __future__ import annotations

import copy

from ... import uids
from ...i18n import _, _l
from .. import locations, named
from ..alerts import alert, source
from ...settings.errors import UserError
from ...text import slug

ENTRY_KINDS = ("all", "user", "group")
ENTRY_ACCESS_LEVELS = ("write", "read")
ACCESS_LEVEL_LABELS = {"write": _l("Read and write"), "read": _l("Read only")}
KIND_LABELS = {"all": _l("everyone"), "user": _l("user"), "group": _l("group")}


class ShareError(UserError):
    pass


def entries(share: dict) -> list[dict]:
    """Quién entra en una carpeta compartida, en una lista: ``{kind, ref, access_level}``. ``kind`` es ``all``
    (todos), ``user`` o ``group``; ``access_level``, ``read`` o ``write``."""
    ro_users = set(share.get("read_only_users", []))
    ro_groups = set(share.get("read_only_groups", []))
    result = []
    if "*" in share["users"]:
        result.append({"kind": "all", "ref": "*", "access_level": "read" if "*" in ro_users else "write"})
    result += [{"kind": "user", "ref": u, "access_level": "read" if u in ro_users else "write"}
               for u in share["users"] if u != "*"]
    result += [{"kind": "group", "ref": grp, "access_level": "read" if grp in ro_groups else "write"}
               for grp in share["groups"]]
    return result


def with_entries(share: dict, items: list[dict]) -> dict:
    """Copia de ``share`` con las listas de acceso rehechas a partir de ``items`` (sin duplicados)."""
    users, ro_users, groups, ro_groups = [], [], [], []
    for item in items:
        kind, ref, level = item["kind"], item["ref"].strip().lower(), item["access_level"]
        if kind not in ENTRY_KINDS or level not in ENTRY_ACCESS_LEVELS:
            raise ShareError(_("Invalid access entry."), "add_ref")
        if kind == "all":
            ref = "*"
        if not ref:
            continue
        if kind == "user" and ref == "*":
            kind = "all"
        target, ro = (groups, ro_groups) if kind == "group" else (users, ro_users)
        if ref in target:
            continue
        target.append(ref)
        if level == "read":
            ro.append(ref)
    return {**share, "users": users, "read_only_users": ro_users, "groups": groups, "read_only_groups": ro_groups}


def find(shares: list[dict], uid: str) -> dict | None:
    """La carpeta ``uid`` (``None`` si no está)."""
    return named.find(shares, uid, "uid")


MAX_ADDRESS_CHARS = 64          # lo que admite el cargador de ajustes (SHARE_ADDRESS_RE)


def address_for(label: str, shares: list[dict], own: str | None = None) -> str:
    """La dirección para una carpeta nueva, sacada de su nombre visible: «RR. HH.» → ``rr-hh`` (``carpeta`` si no
    queda nada), con ``-2``, ``-3``… si ya la tiene otra (``own``: su uid, que no cuenta), es ``home`` o parece un
    uid."""
    base = slug(label, MAX_ADDRESS_CHARS - 4) or "carpeta"
    taken = {str(s["address"]).lower() for s in shares if s.get("uid") != own} | {"home"}
    candidates = (base if n == 1 else f"{base}-{n}" for n in range(1, 10000))
    return next(c for c in candidates if c not in taken and not uids.is_uuid(c))


def put(shares: list[dict], original_uid: str | None, share: dict) -> list[dict]:
    """Copia de ``shares`` con la carpeta ``original_uid`` (su uid) sustituida por ``share``, o con ``share`` añadida si
    ``original_uid`` es None. :class:`ShareError` si su dirección (``address``) ya la tiene otra o es ``home``."""
    address = str(share["address"]).lower()
    if address == "home" or any(str(s["address"]).lower() == address for s in shares
                                if s["uid"] != (original_uid or share["uid"])):
        raise ShareError(_("Duplicate or reserved shared folder address: %(name)s", name=repr(share["address"])), "address")
    return named.put(
        shares, original_uid, share,
        duplicate=lambda: ShareError(_("Duplicate shared folder uid: %(uid)s", uid=repr(share["uid"]))),
        missing=lambda: ShareError(_("The shared folder does not exist.")), key="uid")


def remove(shares: list[dict], uid: str) -> list[dict]:
    return [copy.deepcopy(s) for s in shares if s["uid"] != uid]


@source("shares", order=20)
def _missing_folders(ctx):
    """Carpetas en el disco del servidor que no existen (las remotas se comprueban al abrirlas). Su punto va también en
    *Sistema → Archivos* (la pestaña *Carpetas compartidas*) y, si está en el disco del servidor, en *Almacenamiento*
    (el punto del disco)."""
    cfg = ctx.cfg
    if cfg["storage"]["create_shares"]:
        return []
    return [alert("warn", "share_missing", _("The shared folder «%(label)s» does not exist on the server",
                                             label=share["label"]),
                  share["path"], "shares", _("Review the folder"), f"share-{share['uid']}",
                  also=("files",) if share.get("location_uid") else ("files", "locations"))
            for share in cfg["storage"]["shares"]
            if locations.local_exists(share.get("location_uid", ""), share["path"]) is False]
