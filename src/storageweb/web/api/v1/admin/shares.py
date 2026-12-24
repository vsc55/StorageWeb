"""API de administración: las carpetas compartidas (*Acceso → Carpetas compartidas*).

    GET    /api/v1/admin/shares            todas, con quién entra (``access``) y de dónde vienen (``origin``)
    POST   /api/v1/admin/shares            crear una (su ``uid``, el que se mande o uno nuevo; su ``address``, la que se
                                           mande o la de su ``label``)
    GET    /api/v1/admin/shares/{uid}      una
    PATCH  /api/v1/admin/shares/{uid}      cambiar lo que se mande (``address``, su dirección, se puede cambiar; ``access``
                                           sustituye la lista)
    DELETE /api/v1/admin/shares/{uid}      dejar de compartirla (sus archivos se quedan)

Cada carpeta es su ``uid`` (ADR 0024); su ``address`` es su dirección (/f/<address>/, WebDAV, /api/v1/files/…). En
``access``, una persona y un grupo van por su uid. Las de config.json o del entorno no se cambian aquí (409
``locked``). Se guardan como la página (``web/views/access.py``: ``core/shares`` + ``save_partial``, que valida rutas,
ubicaciones y cuotas) y se auditan igual. El acceso de un grupo a varias carpetas, en
``PUT /api/v1/admin/groups/{uid}/access`` (``groups.py``).
"""
from __future__ import annotations

from flask import abort, url_for

from ..... import uids
from .....core import shares as share_core
from .....core.audit.details import detail_of
from .....i18n import _
from .....settings.layers import CONFIG_ORIGINS
from ....context import runtime, settings
from ....guards import audit_event, deny
from ..common import _json
from .common import _save, admin_bp

FIELDS = ("label", "location_uid", "path", "read_only", "trash_enabled", "quota_mb")


def _share(share: dict) -> dict:
    return {"uid": share["uid"], "address": share["address"], "label": share.get("label") or "",
            "location_uid": share.get("location_uid") or "", "path": share.get("path") or "",
            "read_only": bool(share.get("read_only")), "trash_enabled": bool(share.get("trash_enabled", True)),
            "quota_mb": share.get("quota_mb") or 0, "access": share_core.entries(share),
            "origin": share.get("origin", "web"), "locked": share.get("origin") in CONFIG_ORIGINS}


def _shares() -> list[dict]:
    return settings()["storage"]["shares"]


def _share_or_404(uid: str) -> dict:
    found = share_core.find(_shares(), str(uid).lower())
    if found is None:
        abort(404, description=_("Shared folder not found: %(name)s", name=uid))
    return found


def _refuse_locked(share: dict) -> None:
    if share.get("origin") in CONFIG_ORIGINS:
        deny(409, "locked", runtime()._entity_lock_message("shares", share))


def _store(original: dict | None, data: dict):
    """Guarda la carpeta (``original`` cambiada con ``data``, o una nueva): (respuesta de error o ``None``, su uid)."""
    if original is not None:
        _refuse_locked(original)
    base = {k: v for k, v in (original or {}).items() if k != "origin"}
    base.setdefault("trash_enabled", True)
    if original is None:                  # una nueva: el uid que se mande (un UUID) o uno aleatorio
        wanted = str(data.get("uid") or "").strip().lower()
        if wanted and not uids.is_uuid(wanted):
            abort(400, description=_("«uid» must be a UUID."))
        base["uid"] = wanted or uids.new()
    for key in FIELDS:
        if key in data:
            base[key] = data[key]
    base["address"] = str(data.get("address", base.get("address", "")) or "").strip()
    if not base["address"] and original is None:      # sin dirección, la de su nombre visible (como en la web)
        base["address"] = share_core.address_for(str(base.get("label") or ""), _shares())
    try:
        if "access" in data:
            if not isinstance(data["access"], list):
                abort(400, description=_("«access» must be a list of {kind, ref, access_level}."))
            base = share_core.with_entries(base, data["access"])
        elif original is None:
            base = share_core.with_entries(base, [])
        new_list = share_core.put(_shares(), original["uid"] if original else None, base)
    except share_core.ShareError as exc:
        abort(400, description=exc.message)
    return _save({"storage": {"shares": new_list}}), base["uid"]


@admin_bp.route("/shares")
def shares_list():
    return {"shares": [_share(s) for s in _shares()]}


@admin_bp.route("/shares", methods=["POST"])
def shares_create():
    data = _json()
    address = str(data.get("address") or "").strip().lower()
    if address and any(s["address"].lower() == address for s in _shares()):
        abort(409, description=_("There is already a shared folder with that address."))
    if data.get("uid") and share_core.find(_shares(), str(data["uid"]).lower()) is not None:
        abort(409, description=_("There is already a shared folder with that uid."))
    failed, uid = _store(None, data)
    if failed:
        return failed
    share = _share_or_404(uid)
    audit_event("share_created", share["address"], detail_of(where=share.get("path")))
    return _share(share), 201, {"Location": url_for("api_v1_admin.shares_get", uid=uid)}


@admin_bp.route("/shares/<uid>")
def shares_get(uid: str):
    return _share(_share_or_404(uid))


@admin_bp.route("/shares/<uid>", methods=["PATCH"])
def shares_update(uid: str):
    failed, uid = _store(_share_or_404(uid), _json())
    if failed:
        return failed
    share = _share_or_404(uid)
    detail = ", ".join(f"{e['ref']}:{e['access_level']}" for e in share_core.entries(share))
    audit_event("share_updated", share["address"], detail_of(access=detail[:500], read_only=share.get("read_only") or None))
    return _share(share)


@admin_bp.route("/shares/<uid>", methods=["DELETE"])
def shares_delete(uid: str):
    original = _share_or_404(uid)
    _refuse_locked(original)
    failed = _save({"storage": {"shares": share_core.remove(_shares(), original["uid"])}})
    if failed:
        return failed
    audit_event("share_deleted", original["address"], detail_of(where=original.get("path")))
    return "", 204
