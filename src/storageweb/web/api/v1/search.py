"""API v1: buscar, con la misma consulta que la página Buscar (sin la papelera).

    GET    /api/v1/search?q=…[&match=any&search_content=1&address=…&path=…]   buscar (la consulta de la página Buscar)
"""
from __future__ import annotations

from flask import abort, g, request

from ....clock import zone_of
from ....core import backends, finder, storage
from ....core.audit.details import detail_of
from ....i18n import _
from ...context import get_db, settings
from ...guards import audit_event
from .common import _entry, _rel, _root, bp


@bp.route("/search")
def search():
    """Busca y contesta con todo de una vez, como mucho durante ``finder.max_seconds``: ``truncated`` dice si se
    quedó algo sin mirar. No sirve para ``duplicados:``."""
    cfg = settings()
    query = request.args.get("q", "").strip()
    if not query:
        abort(400, description=_("«q» is required."))
    # La consulta como en la página Buscar (palabras del nombre, ext:, tamaño:, modificado:, contenido:…, con
    # match=any e search_content=1); address (y path) acota, como siempre. Sin la papelera
    parsed = finder.parse(query, match=request.args.get("match", "all"),
                         search_content=request.args.get("search_content", "") in ("1", "true"), zone=zone_of(cfg))
    if parsed.duplicates:
        abort(400, description=_("«duplicates:» is only on the Search page of the web."))
    places, _missing = finder.resolve_places(cfg, parsed, storage.available_roots(g.user, cfg))
    if request.args.get("address"):
        r = _root(request.args["address"])
        places = [(r, _rel(request.args.get("path", "")))]
    st = cfg["finder"]
    result = finder.search(cfg, g.user, places, parsed, limit=st["max_results"], seconds=st["max_seconds"],
                           max_folders=st["max_folders"], conn=get_db())
    audit_event("search", f"{places[0][0]['address']}:/{places[0][1]}" if len(places) == 1 else "*:/",
                detail_of(query=str(query), count=len(result.items)))
    return {"query": query, "truncated": result.truncated, "items": [
        _entry(i["root"], i["rel"], i["name"], i["is_dir"], i["size"], i["mtime"],
               backends.Entry(i["name"], i["is_dir"], i["size"], i["mtime"])) for i in result.items]}
