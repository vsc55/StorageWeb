"""Lo común de la API de administración (``/api/v1/admin``): el blueprint, quién entra y las piezas que usan varios
módulos. No tiene rutas; están en los módulos de cada zona (ver ``__init__.py``).

Entra solo un administrador: con la sesión de la web (y ``X-CSRF-Token``) o con un token de alcance **administración**
(``security.admin_tokens_enabled``, apagado de serie; desde ``security.admin_token_allowed_networks`` si hay redes, lo mira
``guards._load_token_user``). Un token de lectura o escritura nunca entra, aunque su dueño sea administrador
(``admin_token_required``); quien ya no es administrador, tampoco (``no_permission``). Lo comprueba
:func:`_only_admins` para todo el blueprint: una ruta nueva no puede olvidarlo.
"""
from __future__ import annotations

from flask import Blueprint, abort, g

from .....core.permissions import is_admin
from .....core import people
from .....i18n import _
from ....context import get_db, settings
from ....guards import deny
from ... import json_api
from ..common import _int_arg

admin_bp = Blueprint("api_v1_admin", __name__, url_prefix="/api/v1/admin")
json_api(admin_bp)
MASK = "********"   # lo que enseña un secreto (settings.loader.mask_secrets): mandarlo de vuelta no lo cambia


@admin_bp.before_request
def _only_admins():
    if g.get("user") is None:
        abort(401, description=_("Not signed in"))
    token = g.get("api_token")
    if token is not None and (token["scope"] != "admin" or not settings()["security"]["admin_tokens_enabled"]):
        deny(403, "admin_token_required",
             _("The administration API needs an administration token (and administration tokens turned on)."))
    if not is_admin(g.user):
        deny(403, "no_permission", _("This section is for administrators only."))


def _save(partial: dict):
    """Guarda un trozo de los ajustes como lo hace una página (``save_partial``), estricto: lo fijado en config.json
    o en el entorno da error en vez de ignorarse. ``None`` si se guardó; si no, la respuesta 400 con ``field``."""
    from ....views.settings.common import save_partial  # noqa: PLC0415 (las vistas importan la API, no al revés)
    _draft, error = save_partial(lambda: partial, strict=True)
    if error is not None:
        return {"error": str(error), "field": getattr(error, "field", None)}, 400
    return None


def _page(items: list) -> tuple[list, int, int]:
    """Una página de ``items`` según ``limit`` (de serie 100, como mucho 1000) y ``offset``: (página, total, offset)."""
    total = len(items)
    offset = _int_arg("offset", 0, total)
    limit = _int_arg("limit", 100, 1000)
    return items[offset:offset + limit], total, offset


def _flag(data: dict, key: str):
    """``data[key]`` si es ``true``/``false`` (o no está: ``None``); si es otra cosa, 400."""
    value = data.get(key)
    if value is not None and not isinstance(value, bool):
        abort(400, description=_("«%(field)s» must be true or false.", field=key))
    return value


def _user_or_404(uid: str):
    row = people.get_by_uid(get_db(), uid)
    if row is None:
        abort(404, description=_("User not found"))
    return row


def _user_ref(value):
    """Una persona por su ``uid`` o su nombre de usuario (404 si no existe)."""
    conn = get_db()
    row = people.get_by_uid(conn, str(value or "")) or people.get_by_username(conn, str(value or ""))
    if row is None:
        abort(404, description=_("User not found: %(name)s", name=value))
    return row


def _session(s) -> dict:
    """Una sesión abierta para la API (``is_current``: la de esta petición)."""
    keys = s.keys()
    return {"id": s["id"], "username": s["username"] if "username" in keys else None,
            "created_at": s["created_at"], "last_seen_at": s["last_seen_at"], "ip": s["ip"], "user_agent": s["user_agent"],
            "is_current": s["id"] == g.get("session_id")}


def _token(t, username: str | None = None) -> dict:
    """Un token de API para la API, sin su secreto (``username``: su dueño, si la fila no lo trae; ``is_current``: el de
    esta petición)."""
    return {"id": t["id"], "label": t["label"], "prefix": t["prefix"], "scope": t["scope"],
            "username": username or t["username"], "created_at": t["created_at"],
            "last_used_at": t["last_used_at"], "expires_at": t["expires_at"],
            "is_current": g.get("api_token") is not None and t["id"] == g.api_token["id"]}
