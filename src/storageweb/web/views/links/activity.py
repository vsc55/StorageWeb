"""Lo que ha pasado con un enlace para compartir (con sesión: su dueño o un administrador): ``/links/<uid>/activity``
(la página) y ``/links/<uid>/activity.csv``. Cada acceso público deja su fila (``core/links.record``: abierto,
contraseña, descargas, subidas, rechazos); también los de un enlace ya purgado (``links.history_link``).
"""
from __future__ import annotations

from flask import abort, g, render_template, request, url_for

from ....core import link_story, links, storage
from ....core.permissions import is_admin
from ...context import get_db, settings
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
    """Todo lo que ha pasado con un enlace (core/link_story): cuatro cifras, los últimos 30 días y, por días, lo que ha
    pasado con lo repetido seguido en una línea; ``?what=`` = solo visitas, descargas o rechazos (cambia solo esa
    parte: #link-story)."""
    link = _own_link(uid)
    what = link_story.what_of(request.args.get("what"))
    data = link_story.page(get_db(), settings(), link, uid, what)
    return render_template("links/activity.html", link=link, story=data,
                           where=storage.target_of(settings(), link["root"], link["rel"]),   # su dirección de ahora
                           state=links.state(link), STATE_LABELS=links.STATE_LABELS, MODE_LABELS=links.MODE_LABELS,
                           WHATS=link_story.WHATS, ICONS=link_story.ICONS, BAD=link_story.BAD,
                           # La flecha: a la página de la que se vino (?next=: Acceso → Enlaces, Mi perfil…), también
                           # con un enlace que existe (una fila, no un dict: antes solo los borrados lo miraban); si
                           # no, a Mi perfil → Enlaces (los borrados, en su filtro)
                           back=next_url(url_for("profile.section", section="links",
                                                 show="deleted" if isinstance(link, dict) and link.get("deleted") else None)))


@bp.route("/links/<uid>/activity.csv")
@login_required
def activity_csv(uid: str):
    """El historial en CSV (para guardarlo o cruzarlo con otros registros)."""
    link = _own_link(uid)
    cfg = settings()

    def target(text):               # guardado con la clave de la carpeta (su uid): con su dirección de ahora
        key, sep, rel = (text or "").partition(":/")
        return storage.target_of(cfg, key, rel) if sep else (text or "")
    rows = [[e["at"], e["event"], e["path"] or "", e["ip"] or "", e["user_agent"] or "", e["detail"] or "",
             e["link_uid"], e["owner"] or "", target(e["target"])] for e in links.events(get_db(), uid)]
    audit_event("link_activity_exported", storage.target_of(settings(), link["root"], link['rel']), f"owner={link['owner']}")
    return csv_response(["at", "event", "path", "ip", "user_agent", "detail", "link", "owner", "target"], rows,
                        f"link-{uid[:8]}.csv")
