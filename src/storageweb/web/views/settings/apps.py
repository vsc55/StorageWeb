"""Seguridad → Aplicaciones y API (la sección ``clients``): lo que pasa ahora (*Ahora*, solo datos), los ajustes de
la API y de la unidad de red (el formulario de ``security_forms._clients``) y las aplicaciones conectadas (VS Code). Las
acciones (probar la unidad de red, desconectar un equipo) contestan sin recargar (``action_done``)."""
from __future__ import annotations

from flask import abort

from ....core import apps, people, tokens
from ....i18n import _, _l
from ...context import external_url, get_db, maintenance_state, settings
from ...guards import admin_required, audit_event
from .... import changes
from ... import live, nav, search
from ..home import extension
from . import bp
from .common import action_done

# El alcance de un token en una tabla estrecha (el largo, al pasar por encima: tokens.SCOPE_LABELS)
SCOPE_SHORT = {"read": _l("read"), "write": _l("read and write"), "admin": _l("administration")}

# Lo que renuevan las acciones (data-quiet-swap): la banda, las cifras y la tabla de equipos
SWAP = "#apps-band, #apps-devices, #apps-drive-check"


def context(cfg: dict) -> dict:
    """Lo de la página: *Ahora* (``core/apps.overview``), los equipos con VS Code, lo que necesitan las aplicaciones,
    la dirección de la unidad de red y su última prueba, los métodos que entran con la cuenta del sistema y la
    extensión que se ofrece."""
    conn = get_db()
    needs, drive_check, sec = apps.needs(cfg, external_url("home.index")), maintenance_state().get(apps.CHECK_KEY), cfg["security"]
    # La banda: naranja si falta algo a las aplicaciones o falló la última prueba de la unidad de red; gris, todo apagado
    missing = [n for n in needs if not n["ok"]]
    drive_bad = bool(sec["webdav"] and drive_check and not drive_check.get("ok"))
    band = {"tone": "warn" if (missing or drive_bad) else ("ok" if sec["api_tokens"] or sec["webdav"] else "off"),
            "missing": missing, "drive_bad": drive_bad}
    return {"apps": apps.overview(conn, cfg), "app_devices": apps.devices(conn, cfg), "apps_band": band,
            "app_needs": needs, "drive_url": external_url("dav.root"),
            "drive_check": drive_check, "desktop_methods": apps.desktop_methods(cfg),
            "desktop_capable": apps.desktop_capable(cfg),
            "vscode_ext": extension(), "PROGRAM_LABELS": apps.PROGRAM_LABELS, "VIA_LABELS": apps.VIA_LABELS,
            "SCOPE_LABELS": tokens.SCOPE_LABELS, "SCOPE_SHORT": SCOPE_SHORT, "swap": SWAP,
            # Las guías publicadas para la gente (la de la unidad de red y la de VS Code)
            "guides": {"drive": nav.DOCS_URL + "uso/unidad-de-red/", "vscode": nav.DOCS_URL + "uso/vscode/"},
            "api_roots_url": external_url("api_v1.roots"),
            "page_labels": {key: nav.PAGES[key].label for key in ("network", "auth")},
            # Se pone al día sola con lo que hacen los programas (core/apps._live, static/js/live.js)
            "live": live.config([changes.APPS])}


@bp.route("/clients/drive-check", methods=["POST"])
@admin_required
def drive_check():
    """«Probar la conexión» de la unidad de red: una petición a su dirección, como un cliente (``apps.check_drive``).
    Sin recargar: el aviso y la línea del resultado."""
    if not settings()["security"]["webdav"]:
        return action_done("clients", "apps-drive", _("The network drive is off: turn it on and save first."), False)
    found = apps.check_drive(get_db(), external_url("dav.root"))
    audit_event("webdav_checked", found["url"], "ok" if found["ok"] else f"error={found['error'][:120]}")
    if found["ok"]:
        return action_done("clients", "apps-drive", _("The network drive answers (%(ms)s ms).", ms=found["ms"]))
    return action_done("clients", "apps-drive", _("The network drive does not answer: %(error)s", error=found["error"]),
                       False)


@bp.route("/clients/devices/<int:token_id>/disconnect", methods=["POST"])
@admin_required
def device_disconnect(token_id: int):
    """Desconectar un equipo con VS Code: su token deja de valer (la extensión pedirá entrar otra vez)."""
    token = tokens.get(get_db(), token_id)
    if token is None or not apps.is_vscode(token["name"]):
        abort(404)
    owner = people.get_by_id(get_db(), token["user_id"])
    tokens.delete(get_db(), token_id)
    audit_event("api_token_revoked", owner["username"] if owner else None, token["name"])
    return action_done("clients", "apps-devices",
                       _("«%(name)s» disconnected: it asks to sign in again.", name=token["name"]))


search.action("monitor", _l("Test the network drive"), "settings.section", {"name": "clients"}, "apps-drive",
              words="probar unidad red webdav conexión test")
