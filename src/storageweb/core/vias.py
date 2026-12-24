"""Por dónde se hace algo: la lista única de vías (``VIAS``), sus nombres y la marca que las dice en el detalle de un
suceso de la auditoría (``… via=webdav token="<nombre>"``).

La marca la pone ``web/guards/auditing.with_via`` al final del detalle, justo antes del token; lo hecho desde la web no
lleva ninguna. Sigue diciendo quién fue aunque el token se revoque. Lo de un enlace para compartir lo dice su acción
(``link_…``)."""
from __future__ import annotations

from ..i18n import _l
from .audit.details import pair, value_of

VIAS = ("web", "webdav", "vscode", "api", "links")
VIA_LABELS = {"web": _l("Web"), "webdav": _l("WebDAV"), "vscode": _l("VS Code"), "api": _l("API"),
              "links": _l("Share links")}
LINK_ACTIONS = ("link_downloaded", "link_uploaded", "link_password_failed")      # lo que hace quien tiene un enlace



def mark(via: str) -> str:
    """La marca de ``via`` para el final de un detalle (``via=api``); vacía desde la web y
    desde un enlace (lo dice su acción)."""
    return "" if via in ("web", "links") else pair("via", via)


def with_mark(detail: str | None, via: str) -> str | None:
    """``detail`` con la marca de ``via`` al final."""
    return " ".join(p for p in (detail, mark(via)) if p) or detail


def in_detail(detail: str | None) -> str:
    """La vía que dice un detalle (``""``: ninguna, la web)."""
    return value_of(detail, "via")


def via_of(row) -> str:
    """Por dónde se hizo un suceso de la auditoría: una de :data:`VIAS`."""
    if row["action"] in LINK_ACTIONS:
        return "links"
    return in_detail(row["detail"]) or "web"
