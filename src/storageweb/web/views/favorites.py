"""Los favoritos de cada persona: ``POST /favorites`` (``files.favorite_toggle``) marca o quita la estrella de una
carpeta o un archivo, desde el panel de detalle del explorador (JSON) o un formulario; ``action=remove`` (la X de la
lista de favoritos) solo lo quita, aunque lo que señalaba ya no exista. Lo guardado, en ``core/favorites.py``.

Es una ruta del blueprint ``files``: ``files.py`` importa este módulo al final.
"""
from __future__ import annotations

from flask import abort, g, jsonify, redirect, request, url_for

from ...core import backends, favorites, storage
from ...core.audit.details import detail_of
from ...core.safe_paths import PathError
from ..context import get_db, settings
from ..forms import next_url
from ..guards import audit_event, login_required, require_unblocked, wants_json
from .files import _audit, _rel, _root, _stat, bp


@bp.route("/favorites", methods=["POST"])
@login_required
def favorite_toggle():
    """Marca o quita la estrella de una carpeta o un archivo (formulario o JSON desde el panel de detalle).
    ``action=remove`` (la X de la lista de favoritos) solo lo quita, aunque lo que señalaba ya no exista."""
    if request.form.get("action") == "remove":
        try:
            rel = backends.clean_rel(request.form.get("path", ""))
        except PathError:
            abort(404)
        root_key = request.form.get("root_key", "")          # la clave del favorito (home o el uid de la compartida)
        favorites.remove(get_db(), g.user, root_key, rel)
        audit_event("favorite_removed", storage.target_of(settings(), root_key, rel), detail_of(mode="list"))
        if wants_json():
            return jsonify(favorite=False)
        return redirect(next_url(url_for("files.index")))
    r = _root(request.form.get("address", ""))
    rel = _rel(request.form.get("path", ""))
    entry = _stat(r, rel) if rel else None
    if rel and entry is None:
        abort(404)
    if entry is not None and not entry.is_dir:
        require_unblocked(r, rel)              # en cuarentena (Integridad): ni a favoritos (quitarlo, por la X, sí)
    on = favorites.toggle(get_db(), g.user, r["key"], rel, True if not rel else entry.is_dir)
    _audit("favorite_added" if on else "favorite_removed", r, rel)
    if wants_json():
        return jsonify(favorite=on)
    return redirect(next_url(url_for("files.browse", address=r["address"], path=rel if not entry or entry.is_dir
                                 else backends.parent_rel(rel))))
