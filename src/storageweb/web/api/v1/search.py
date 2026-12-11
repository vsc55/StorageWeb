"""API v1: buscar, con la misma consulta que la página Buscar (sin la papelera).

    GET    /api/v1/search?q=…[&match=any&inside=1&root=…&path=…]   buscar (la consulta de la página Buscar)
"""
from flask import abort, g, request

from ....clock import zone_of
from ....core import backends, finder, storage
from ....i18n import _
from ...context import get_db, settings
from ...guards import audit_path
from .common import _entry, _rel, _root, bp


@bp.route("/search")
def search():
    cfg = settings()
    query = request.args.get("q", "").strip()
    if not query:
        abort(400, description=_("«q» is required."))
    # La consulta como en la página Buscar (palabras del nombre, ext:, tamaño:, modificado:, contenido:…, con
    # match=any e inside=1); root (y path) acota, como siempre. Sin la papelera
    found = finder.parse(query, match=request.args.get("match", "all"),
                         inside=request.args.get("inside", "") in ("1", "true"), zone=zone_of(cfg))
    if found.duplicates:
        abort(400, description=_("«duplicados:» is only on the Search page of the web."))
    places, _missing = finder.resolve_places(cfg, found, storage.available_roots(g.user, cfg))
    if request.args.get("root"):
        r = _root(request.args["root"])
        places = [(r, _rel(request.args.get("path", "")))]
    st = cfg["storage"]
    result = finder.search(cfg, places, found, limit=st["search_max_results"], seconds=st["search_seconds"],
                           max_folders=st["search_max_folders"], conn=get_db())
    audit_path("search", places[0][0] if len(places) == 1 else {"name": "*"},
               places[0][1] if len(places) == 1 else "", f"{query} ({len(result.items)}) api")
    return {"query": query, "truncated": result.truncated, "items": [
        _entry(i["root"], i["rel"], i["name"], i["is_dir"], i["bytes"], i["ts"],
               backends.Entry(i["name"], i["is_dir"], i["bytes"], i["ts"])) for i in result.items]}
