"""API de administración: las carpetas compartidas (*Acceso → Carpetas compartidas*).

    GET    /api/v1/admin/shares            todas, con quién entra (``access``) y de dónde vienen (``origin``)
    POST   /api/v1/admin/shares            crear una
    GET    /api/v1/admin/shares/{name}     una
    PATCH  /api/v1/admin/shares/{name}     cambiar lo que se mande (``name`` la renombra; ``access`` sustituye la lista)
    DELETE /api/v1/admin/shares/{name}     dejar de compartirla (sus archivos se quedan)

Las de config.json o del entorno no se cambian aquí (409 ``locked``). Se guardan como la página
(``web/views/access.py``: ``core/shares`` + ``save_partial``, que valida rutas, ubicaciones y cuotas) y se auditan
igual. El acceso de un grupo a varias carpetas, en ``PUT /api/v1/admin/groups/{uid}/access`` (``groups.py``).
"""
from __future__ import annotations

from flask import abort, url_for

from .....core import shares as share_core
from .....i18n import _
from .....settings.layers import CONFIG_ORIGINS
from ....context import runtime, settings
from ....guards import audit_event, deny
from ..common import _json
from .common import _save, admin_bp

FIELDS = ("label", "location", "path", "read_only", "trash", "quota_mb")


def _share(share: dict) -> dict:
    return {"name": share["name"], "label": share.get("label") or "", "location": share.get("location") or "",
            "path": share.get("path") or "", "read_only": bool(share.get("read_only")),
            "trash": bool(share.get("trash", True)), "quota_mb": share.get("quota_mb") or 0,
            "access": share_core.entries(share), "origin": share.get("origin", "web"),
            "locked": share.get("origin") in CONFIG_ORIGINS}


def _shares() -> list[dict]:
    return settings()["storage"]["shares"]


def _share_or_404(name: str) -> dict:
    found = share_core.find(_shares(), name)
    if found is None:
        abort(404, description=_("Shared folder not found: %(name)s", name=name))
    return found


def _refuse_locked(share: dict) -> None:
    if share.get("origin") in CONFIG_ORIGINS:
        deny(409, "locked", runtime()._entity_lock_message("shares", share["name"], share["origin"]))


def _store(original: dict | None, data: dict):
    """Guarda la carpeta (``original`` cambiada con ``data``, o una nueva): (respuesta de error o ``None``, nombre)."""
    if original is not None:
        _refuse_locked(original)
    base = {k: v for k, v in (original or {}).items() if k != "origin"}
    base.setdefault("trash", True)
    base["name"] = str(data.get("name", base.get("name", "")) or "").strip()
    for key in FIELDS:
        if key in data:
            base[key] = data[key]
    try:
        if "access" in data:
            if not isinstance(data["access"], list):
                abort(400, description=_("«access» must be a list of {kind, ref, level}."))
            base = share_core.with_entries(base, data["access"])
        elif original is None:
            base = share_core.with_entries(base, [])
        new_list = share_core.replace(_shares(), original["name"] if original else None, base)
    except share_core.ShareError as exc:
        abort(400, description=exc.message)
    return _save({"storage": {"shares": new_list}}), base["name"]


@admin_bp.route("/shares")
def shares_list():
    return {"shares": [_share(s) for s in _shares()]}


@admin_bp.route("/shares", methods=["POST"])
def shares_create():
    data = _json()
    if share_core.find(_shares(), str(data.get("name") or "")) is not None:
        abort(409, description=_("There is already a shared folder with that name."))
    failed, name = _store(None, data)
    if failed:
        return failed
    share = _share_or_404(name)
    audit_event("share_created", name, share.get("path") or "")
    return _share(share), 201, {"Location": url_for("api_v1_admin.shares_get", name=name)}


@admin_bp.route("/shares/<name>")
def shares_get(name: str):
    return _share(_share_or_404(name))


@admin_bp.route("/shares/<name>", methods=["PATCH"])
def shares_update(name: str):
    failed, new_name = _store(_share_or_404(name), _json())
    if failed:
        return failed
    share = _share_or_404(new_name)
    detail = ", ".join(f"{e['ref']}={e['level']}" for e in share_core.entries(share))
    audit_event("share_updated", new_name, (detail + (" (read_only)" if share.get("read_only") else ""))[:500])
    return _share(share)


@admin_bp.route("/shares/<name>", methods=["DELETE"])
def shares_delete(name: str):
    original = _share_or_404(name)
    _refuse_locked(original)
    failed = _save({"storage": {"shares": share_core.remove(_shares(), name)}})
    if failed:
        return failed
    audit_event("share_deleted", name, original.get("path") or "")
    return "", 204
