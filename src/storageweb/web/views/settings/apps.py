"""Seguridad → API y WebDAV (la sección ``clients``): lo que pasa ahora (*Ahora*, solo datos), los ajustes de
la API y de la unidad de red (el formulario de ``security_forms._clients``) y lo que necesitan las aplicaciones (VS Code
tiene su propia página: *Seguridad → VS Code*). Las acciones (probar la unidad de red) contestan sin
recargar (``action_done``)."""
from __future__ import annotations

from ....core import apps, periods, tokens, vias
from ....i18n import _, _l
from ...context import external_url, get_db, maintenance_state, settings
from ...forms import remembered
from ...guards import admin_required, audit_event
from .... import changes
from ....core.audit.details import detail_of
from ... import live, nav, search
from . import bp
from .common import action_done

# El alcance de un token en una tabla estrecha (el largo, al pasar por encima: tokens.SCOPE_LABELS)
SCOPE_SHORT = {"read": _l("read"), "write": _l("read and write"), "admin": _l("administration")}

# Lo que renuevan las acciones (data-quiet-swap): la banda y la prueba de la unidad de red
SWAP = "#apps-band, #apps-drive-check"


def context(cfg: dict) -> dict:
    """Lo de la página: *Ahora* (``core/apps.overview``), lo que necesitan las aplicaciones y la dirección de la unidad
    de red y su última prueba."""
    conn = get_db()
    needs, drive_check, sec = apps.needs(cfg, external_url("home.index")), maintenance_state().get(apps.CHECK_KEY), cfg["security"]
    # La banda: naranja si falta algo a las aplicaciones o falló la última prueba de la unidad de red; gris, todo apagado
    missing = [n for n in needs if not n["ok"]]
    drive_bad = bool(sec["webdav_enabled"] and drive_check and not drive_check.get("ok"))
    band = {"tone": "warn" if (missing or drive_bad) else ("ok" if sec["api_tokens_enabled"] or sec["webdav_enabled"] else "off"),
            "missing": missing, "drive_bad": drive_bad}
    # El periodo de Ahora (24 h, 7 días, 30 días o todo: core/periods), recordado como el de Bloqueos
    period = remembered("period", "apps_period", list(periods.PERIODS), periods.DEFAULT)
    return {"apps": apps.overview(conn, cfg, period), "apps_band": band, "period_labels": periods.LABELS,
            "op_labels": apps.OP_LABELS,
            "app_needs": needs, "drive_url": external_url("dav.root"),
            "drive_check": drive_check, "PROGRAM_LABELS": apps.PROGRAM_LABELS, "VIA_LABELS": vias.VIA_LABELS,
            "SCOPE_LABELS": tokens.SCOPE_LABELS, "SCOPE_SHORT": SCOPE_SHORT, "swap": SWAP,
            # Las guías publicadas para la gente (la de la unidad de red y la de VS Code)
            "guides": {"drive": nav.DOCS_URL + "uso/unidad-de-red/", "vscode": nav.DOCS_URL + "uso/vscode/"},
            "api_roots_url": external_url("api_v1.roots"),
            "page_labels": {key: nav.PAGES[key].label for key in ("network", "auth")},
            # Se pone al día sola con lo que hacen los programas (core/apps._live, static/js/live.js)
            "live": live.config([changes.APPS])}


@bp.route("/apps/test-drive", methods=["POST"])
@admin_required
def drive_test():
    """«Probar la conexión» de la unidad de red: una petición a su dirección, como un cliente (``apps.check_drive``).
    Sin recargar: el aviso y la línea del resultado."""
    if not settings()["security"]["webdav_enabled"]:
        return action_done("apps", "apps-drive", _("WebDAV is off: turn it on and save first."), False)
    found = apps.check_drive(get_db(), external_url("dav.root"))
    audit_event("webdav_tested", found["url"], detail_of(result="ok" if found["ok"] else "failed", error=None if found["ok"] else found["error"][:120]))
    if found["ok"]:
        return action_done("apps", "apps-drive", _("WebDAV answers (%(ms)s ms).", ms=found["ms"]))
    return action_done("apps", "apps-drive", _("WebDAV does not answer: %(error)s", error=found["error"]),
                       False)


search.action("monitor", _l("Test WebDAV"), "settings.page", {"page_key":"apps"}, "apps-drive",
              words="probar unidad red webdav conexión test")
