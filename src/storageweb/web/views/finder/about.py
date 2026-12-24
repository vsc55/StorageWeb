"""Lo que el panel de detalles del explorador cuenta de un archivo (static/js/files/about.js, al elegirlo): sus copias,
su historia y su huella. ``GET /search/about`` la calcula al momento si no la tiene y es pequeña; ``POST``, aunque
tarde («Calcular la huella»). Del índice (core/finder): sin él, nada.
"""
from __future__ import annotations

from flask import abort, g, render_template, request, url_for

from ....core import backends, finder, integrity, storage
from ....core.finder import duplicates as finder_dups
from ....i18n import format_size
from ...context import get_db, settings
from ...guards import login_required
from ..files import _perms, _root, bp
from .search import _blocked_of


@bp.route("/search/about", methods=["GET", "POST"])
@login_required
def search_about():
    """Lo que el panel de detalles del explorador cuenta de un archivo (H3): sus copias idénticas, su historia
    (movido, renombrado, copiado, subido, editado: con quién) y su huella, que se guarda en el índice. Si no la
    tiene, se calcula ya cuando es pequeña y del disco del servidor; con ``POST`` («Calcular la huella»), aunque sea
    grande o de una ubicación externa (descargarlo). Un trozo de HTML; vacío si no hay nada."""
    cfg = settings()
    r = _root(request.values.get("root", ""))
    rel = backends.clean_rel(request.values.get("path", "") or "")
    if not rel or storage.is_hidden(cfg, rel):
        abort(404)
    if _blocked_of([(r, rel)]) and not integrity.can_analyse(cfg, g.user):
        return ""          # en cuarentena: nada (sus copias e historia, solo para quien puede analizarlo)
    roots = storage.available_roots(g.user, cfg)
    finder_dups.freshen(get_db(), cfg, roots)
    can_read = "download" in _perms(r)
    if can_read:
        finder.index.fingerprint_now(get_db(), cfg, r, rel, force=request.method == "POST")
    group = finder_dups.copies_of(get_db(), cfg, roots, r, rel)
    others = []
    if group is not None:
        others = [{"where": c.where, "remote": bool(c.root.get("location_uid")),
                   "url": url_for("files.browse", root=c.root["address"], sub=c.folder, focus=c.name)}
                  for c in group.copies if not (c.root["address"] == r["address"] and c.rel == rel)]
    events = finder_dups.history(get_db(), r, rel)
    fingerprint = finder_dups.fingerprint(get_db(), r, rel)
    return render_template("files/_file_about.html", others=others, place=r.get("label") or r["address"],
                           extra=format_size(group.extra) if group is not None else "",
                           dups_url=url_for("files.search_duplicates", q=backends.name_of(rel)) if others else "",
                           events=events, fingerprint=fingerprint,
                           # Sin huella aún (grande o externa): el botón que la calcula (con el índice y si se puede leer)
                           compute_url=url_for("files.search_about") if (fingerprint is None and can_read
                                                                         and finder_dups.available(cfg)) else "",
                           root_name=r["address"], rel=rel, remote=bool(r.get("location_uid")),
                           follows_id=bool(r["backend"].kind in ("local", "smb")))
