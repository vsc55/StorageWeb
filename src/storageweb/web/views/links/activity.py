"""Lo que ha pasado con un enlace para compartir (con sesión: su dueño o un administrador): ``/links/<uid>/activity``
(la página) y ``/links/<uid>/activity/export``. Cada acceso público deja su fila (``core/links.record``: abierto,
contraseña, descargas, subidas, rechazos); también los de un enlace ya borrado (``links.history_link``).
"""
from __future__ import annotations

from flask import abort, g, render_template, request, url_for

from ....core import links, storage
from ....core.audit.details import detail_of
from ....core.links import story as link_story
from ....core.permissions import is_admin
from ...context import get_db, settings
from ...downloads import EXPORT_FORMATS, table_response
from ...forms import next_url
from ...guards import audit_event, login_required
from . import bp


def _link_or_404(uid: str):
    """El enlace ``uid`` si es de quien pregunta o si es administrador; si no, 404. Uno que la limpieza ya borró
    se reconstruye desde su historial (:func:`links.history_link`) y es de la cuenta que figura como dueña en él, por
    su id (no por el nombre: otra cuenta creada después con el mismo nombre no es su dueña)."""
    link = links.get(get_db(), uid)
    if link is None:
        link = links.history_link(get_db(), uid)
        if link is None or ((link["owner_id"] is None or link["owner_id"] != g.user["id"]) and not is_admin(g.user)):
            abort(404)
        return link
    if link["owner_id"] != g.user["id"] and not is_admin(g.user):
        abort(404)
    return link


@bp.route("/links/<uid>/activity")
@login_required
def activity(uid: str):
    """Todo lo que ha pasado con un enlace (core/links/story): cuatro cifras, los últimos 30 días y, por días, lo que ha
    pasado con lo repetido seguido en una línea; ``?topic=`` = solo visitas, descargas o rechazos (cambia solo esa
    parte: #links-story)."""
    link = _link_or_404(uid)
    topic = link_story.topic_of(request.args.get("topic"))
    data = link_story.page(get_db(), settings(), link, uid, topic)
    return render_template("links/activity.html", link=link, page_data=data, story=data["story"],
                           where=storage.target_of(settings(), link["root_key"], link["rel"]),   # su dirección de ahora
                           address=storage.address_of(settings(), link["root_key"]),
                           state=links.state(link), state_labels=links.STATE_LABELS, mode_labels=links.MODE_LABELS,
                           topic_labels=link_story.TOPIC_LABELS, story_icons=link_story.ICONS, story_tones=link_story.TONES,
                           # La flecha: a la página de la que se vino (?next=: Acceso → Enlaces, Mi perfil…), también
                           # con un enlace que existe (una fila, no un dict: antes solo los borrados lo miraban); si
                           # no, a Mi perfil → Enlaces (los borrados, en su filtro)
                           back=next_url(url_for("profile.page", page_key="links",
                                                 state="deleted" if isinstance(link, dict) and link.get("deleted") else None)))


@bp.route("/links/<uid>/activity/export")
@login_required
def activity_export(uid: str):
    """El historial en CSV o JSON (``?format=``), para guardarlo o cruzarlo con otros registros."""
    fmt = request.args.get("format", "csv")
    if fmt not in EXPORT_FORMATS:
        abort(404)
    link = _link_or_404(uid)
    cfg = settings()
    rows = [[e["at"], e["event"], e["rel"] or "", e["ip"] or "", e["user_agent"] or "", e["detail"] or "",
             e["link_uid"], e["owner"] or "", links.shown_target(cfg, e["target_key"])] for e in links.events(get_db(), uid)]
    audit_event("link_activity_exported", storage.target_of(settings(), link["root_key"], link['rel']), detail_of(format=fmt, owner=link["owner"]))
    return table_response(fmt, ["at", "event", "path", "ip", "user_agent", "detail", "link_uid", "owner", "target"], rows,
                          f"link-{uid[:8]}")
