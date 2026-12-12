"""Lo que ha pasado con un enlace para compartir (con sesión: su dueño o un administrador): ``/links/<uid>/activity``
(la página) y ``/links/<uid>/activity.csv``. Cada acceso público deja su fila (``core/links.record``: abierto,
contraseña, descargas, subidas, rechazos); también los de un enlace ya purgado (``links.history_link``).
"""
from __future__ import annotations

from flask import abort, g, render_template, url_for

from ....core import links
from ....core.permissions import is_admin
from ...context import get_db
from ...downloads import csv_response
from ...forms import next_url
from ...guards import audit_event, login_required
from . import bp


def _own_link(uid: str):
    """El enlace ``uid`` si es de quien pregunta o si es administrador; si no, 404. Uno que la limpieza ya borró
    se reconstruye desde su historial (:func:`links.history_link`) y es de la cuenta que figura como dueña en él, por
    su id (no por el nombre: otra cuenta creada después con el mismo nombre no es su dueña)."""
    link = links.get(get_db(), uid)
    if link is None:
        link = links.history_link(get_db(), uid)
        if link is None or ((link["user_id"] is None or link["user_id"] != g.user["id"]) and not is_admin(g.user)):
            abort(404)
        return link
    if link["user_id"] != g.user["id"] and not is_admin(g.user):
        abort(404)
    return link


@bp.route("/links/<uid>/activity")
@login_required
def activity(uid: str):
    """Todo lo que ha pasado con un enlace: cuándo, qué, desde qué IP y con qué navegador."""
    link = _own_link(uid)
    events = links.events(get_db(), uid)
    summary = links.activity(get_db(), [uid]).get(uid, {"opened": 0, "downloads": 0, "uploads": 0, "refused": 0,
                                                       "last": ""})
    return render_template("links/activity.html", link=link, events=events, summary=summary,
                           state=links.state(link), STATE_LABELS=links.STATE_LABELS, MODE_LABELS=links.MODE_LABELS,
                           EVENT_LABELS=links.EVENT_LABELS, REFUSED_LABELS=links.REFUSED_LABELS,
                           back=next_url(url_for("profile.section", section="links",
                                                 show="deleted" if link.get("deleted") else None))
                           if isinstance(link, dict) else url_for("profile.section", section="links"))


@bp.route("/links/<uid>/activity.csv")
@login_required
def activity_csv(uid: str):
    """El historial en CSV (para guardarlo o cruzarlo con otros registros)."""
    link = _own_link(uid)
    rows = [[e["at"], e["event"], e["path"] or "", e["ip"] or "", e["user_agent"] or "", e["detail"] or "",
             e["link_uid"], e["owner"] or "", e["target"] or ""] for e in links.events(get_db(), uid)]
    audit_event("link_activity_exported", f"{link['root']}:/{link['rel']}", f"owner={link['owner']}")
    return csv_response(["at", "event", "path", "ip", "user_agent", "detail", "link", "owner", "target"], rows,
                        f"link-{uid[:8]}.csv")
