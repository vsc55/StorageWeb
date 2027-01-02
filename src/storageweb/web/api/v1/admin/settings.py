"""API de administración: los ajustes (los de cada página de la administración, por su ruta: ``security.webdav_enabled``…).

    GET    /api/v1/admin/settings                           los ajustes (secretos tapados, ``locked``, ``origins``)
    PATCH  /api/v1/admin/settings                           cambiar solo los ajustes que se manden

Fuera de la API, a propósito: las carpetas compartidas (por ``/api/v1/admin/shares``) y las ubicaciones con sus
credenciales (en la web). Mismas funciones que ``web/views/settings/forms.py`` (``save_partial`` estricto), y misma
auditoría.
"""
from __future__ import annotations

from flask import abort, g

from .....i18n import _
from .....settings import is_secret, items
from .....settings.layers import get_path, runtime_view
from .....settings.loader import mask_secrets
from ....context import get_db, runtime, settings
from ....guards import audit_event, deny
from .... import nav
from ..common import _json
from .common import MASK, _save, admin_bp
from .....core.audit.details import detail_of

NOT_HERE = ("storage.shares", "storage.locations")   # las carpetas, por /admin/shares; las ubicaciones, en la web
# Lo que limita a los propios tokens de administración y el segundo paso: solo con la sesión de la web (un token no
# puede quitarse sus límites, encender los suyos ni rebajar la verificación en dos pasos)
SESSION_ONLY = ("security.admin_tokens_enabled", "security.admin_token_allowed_networks", "security.mfa_required")


@admin_bp.route("/settings")
def settings_get():
    """Los ajustes que se cambian desde la web, con los secretos tapados, de dónde viene cada uno y los fijados."""
    rt = runtime()
    return {"settings": mask_secrets(runtime_view(settings())), "locked_by": rt.locked(),
            "origins": rt.origins(get_db(), settings())}


def _flat(prefix: str, value, out: dict) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _flat(f"{prefix}.{k}" if prefix else k, v, out)
    else:
        out[prefix] = value


def _drop_masked(node: dict, prefix: str = "") -> dict:
    """``node`` sin los secretos que vienen tapados (``********``: lo que enseñó ``GET``, no un valor nuevo)."""
    out = {}
    for k, v in node.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out[k] = _drop_masked(v, path)
        elif not (is_secret(path) and v == MASK):
            out[k] = v
    return out


def _keep_masked_items(partial: dict, current: dict) -> None:
    """En las listas por uid de ``partial`` (los proveedores de inicio de sesión y las credenciales, que se guardan
    enteras) pone en cada secreto tapado el que tiene ahora ese elemento en ``current``; si no tiene ninguno (un
    elemento nuevo), 400: los asteriscos no son un secreto."""
    for path in items.lists():
        listed = get_path(partial, path)
        for item in listed if isinstance(listed, list) else ():
            for name in items.secrets(path) if isinstance(item, dict) else ():
                if item.get(name) != MASK:
                    continue
                field = f"{path}.{items.item_id(item)}.{name}"
                saved = items.get(current, field)
                if not saved:
                    abort(400, description=_("«%(field)s» is masked and there is no saved value to keep: write it.",
                                             field=field))
                item[name] = saved


@admin_bp.route("/settings", methods=["PATCH"])
def settings_update():
    """Cambia los ajustes que se manden (un trozo con la misma forma que ``GET``). Lo fijado en config.json o el
    entorno, o un valor que no vale: 400 con el ajuste en ``field``. Un secreto con ``********`` no cambia,
    tampoco el de un proveedor de inicio de sesión o una credencial (:func:`_keep_masked_items`)."""
    data = _json()
    flat: dict = {}
    _flat("", data, flat)
    if any(p == n or p.startswith(n + ".") for p in flat for n in NOT_HERE):
        abort(400, description=_("Shared folders go through /api/v1/admin/shares; storage locations, in the web."))
    if g.get("api_token") is not None:
        held = sorted(p for p in flat if p in SESSION_ONLY)
        if held:
            deny(403, "session_required", _("«%(field)s» can only be changed from the web, signed in, not with a "
                                            "token.", field=held[0]))
    partial = _drop_masked(data)
    _keep_masked_items(partial, runtime_view(settings()))
    failed = _save(partial)
    if failed:
        return failed
    audit_event("settings_updated", None, detail_of(section=sorted({nav.page_for_path(p) for p in flat})))
    return settings_get()
