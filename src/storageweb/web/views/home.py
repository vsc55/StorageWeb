"""El Inicio de cada persona (core/home.py): piezas con lo suyo, que quita, añade y ordena a su gusto.

    GET  /home                     el Inicio
    POST /home/widgets             guardar las piezas y su orden (JSON ``{widgets: [...]}`` o ``{reset: true}``)
    GET  /home/vscode-extension    el .vsix de la extensión de VS Code (el del paquete, o construido desde el código)
"""
from __future__ import annotations

from pathlib import Path

from flask import Blueprint, abort, g, jsonify, render_template, request, send_file, session, url_for

from ... import vsix
from ...core import activity, finder, home, storage, token_offers, tokens
from ...core.audit.details import detail_of
from ...core.permissions import is_admin
from ...i18n import _
from ..context import external_url, get_db, settings, vscode_link
from ..guards import audit_event, login_required
from .files import _viewable as viewable
from .finder.search import _place_token, history_view

bp = Blueprint("home", __name__)


def extension() -> dict:
    """El .vsix que se ofrece: su nombre y versión (sin construirlo: eso, al pedirlo) o, si no hay, la página de
    versiones de GitHub."""
    bundled = sorted(vsix.BUNDLED.glob(f"{vsix.NAME}-*.vsix")) if vsix.BUNDLED.is_dir() else []
    version = bundled[-1].stem[len(vsix.NAME) + 1:] if bundled else vsix.source_version()
    if not version:
        return {"url": vsix.RELEASES, "file": "", "version": "", "external": True}
    return {"url": url_for("home.vscode_extension"), "file": f"{vsix.NAME}-{version}.vsix", "version": version,
            "external": False}


@bp.route("/home")
@login_required
def index():
    """El *Inicio*: calcula solo las piezas que esa persona puede tener, estén a la vista o quitadas, para que se
    puedan añadir sin recargar."""
    conn, cfg, user = get_db(), settings(), g.user
    available = home.offered(conn, cfg, user)
    chosen = home.chosen(conn, cfg, user, available)
    data = {}
    # Los tokens, una sola vez para los widgets que los usan
    mine = home.tokens_of(conn, user) if any(k in available for k in ("account", "devices", "dev", "connect")) else None
    if "account" in available:
        data["account"] = home.account(conn, cfg, user, tokens=mine)
    # Lo de su carpeta personal en la papelera, una vez para Espacio y Papelera (la de un administrador es solo eso)
    in_home = (home.home_trash(conn, cfg, user)
               if "space" in available or "tidy" in available or ("trash" in available and is_admin(user)) else None)
    if "space" in available:
        data["space"] = home.space(conn, cfg, user, in_trash=in_home)
    if "shares" in available:
        data["shares"] = home.shares(cfg, user)
    if "links" in available:
        data["links"] = home.my_links(conn, cfg, user)
    if "news" in available:
        data["news"] = home.news(conn, cfg, user)
    if "recent" in available:
        data["recent"] = home.recent_files(conn, cfg, user)
    if "fav" in available:
        data["fav"] = home.favorite_list(conn, cfg, user)
    if "activity" in available:
        data["activity"] = activity.glance(conn, cfg, user)
    if "trash" in available:
        data["trash"] = home.my_trash(conn, cfg, user, in_home=in_home)
    if "devices" in available:
        data["devices"] = home.devices(conn, cfg, user, tokens=mine)
    if "dev" in available or "connect" in available:
        security = cfg["security"]
        data["dev"] = dict(
            home.vscode(conn, cfg, user, tokens=mine), extension=extension(), vscode_link=vscode_link(),
            new_token=session.pop("new_token", None), api_url=external_url("api_v1.roots"),
            scopes={k: tokens.SCOPE_LABELS[k] for k in tokens.APP_SCOPES},
            days=tokens.allowed_days(security["api_token_max_days"]), api_explorer=security["api_explorer_enabled"],
            webdav=security["webdav_enabled"] and (security["api_tokens_enabled"] or security["webdav_passwords_enabled"]),
            tokens_enabled=security["api_tokens_enabled"])
    # Lo nuevo: el historial de búsquedas (el desplegable de la caja y su pieza), las subidas a medias, ordenar el
    # espacio, las compartidas nuevas (su pieza y «Nueva» en «Carpetas compartidas») y lo que está por revisar
    data["searches"] = history_view(finder.history.entries(user))
    data["uploads"] = home.pending_uploads(conn, cfg, user)
    if "tidy" in available:
        data["tidy"] = home.space_hints(conn, cfg, user, in_trash=in_home)
        if data["tidy"] and data["tidy"]["ready"]:
            roots = storage.available_roots(user, cfg)
            data["tidy"]["old_url"] = url_for("files.search", q=finder.join(
                f"modificado:>{data['tidy']['old_days']}d", _place_token(roots[0], "", roots)))
    if "new_shares" in available:
        data["new_shares"] = home.new_shares(conn, cfg, user)
    if "review" in available:
        data["review"] = home.in_review(conn, cfg, user)
    if "shares" in data:
        # Las nuevas (te dieron acceso hace poco y aún no la has abierto), arriba y marcadas
        fresh = {r["address"] for r in data.get("new_shares") or []}
        data["shares"] = sorted(({**r, "new": r["address"] in fresh} for r in data["shares"]), key=lambda r: not r["new"])
    # Mis búsquedas: las fijadas y las últimas, hasta 6 entre todas
    pins = [h for h in data["searches"] if h.get("pinned")]
    data["searches_pins"] = pins
    data["searches_shown"] = pins + [h for h in data["searches"] if not h.get("pinned")][:max(6 - len(pins), 0)]
    widgets = home.instances(chosen, available)
    # La bandeja de «Añadir»: una entrada por pieza (las que tienen alguna copia oculta)
    tray = [{"base": k, "title": home.WIDGETS[k].title, "hint": home.WIDGETS[k].hint,
             "hidden": not any(w["base"] == k and not w["shown"] for w in widgets)} for k in available]
    return render_template(
        "home.html", widgets=widgets, tray=tray, tray_full=all(t["hidden"] for t in tray), chosen=chosen, data=data,
        user=user, token_offers=token_offers.waiting(conn, user) if cfg["security"]["api_tokens_enabled"] else [],
        defaults=home.defaults(available),
        current_session_id=g.get("session_id"), viewable=viewable)


@bp.route("/home/widgets", methods=["POST"])
@login_required
def save_widgets():
    body = request.get_json(silent=True) or {}
    keys = None if body.get("reset") else body.get("widgets")
    if keys is not None and not isinstance(keys, list):
        return jsonify(error=_("The list of pieces is not valid.")), 400
    saved = home.save(get_db(), settings(), g.user, keys)
    shown = "default" if keys is None else list(saved) or "none"
    audit_event("preferences_updated", None, detail_of(widgets=shown))
    return jsonify(widgets=saved)


@bp.route("/home/vscode-extension")
@login_required
def vscode_extension():
    """El paquete de la extensión de VS Code para instalarlo a mano (*Extensiones → ⋯ → Instalar desde VSIX…*)."""
    if not settings()["security"]["api_tokens_enabled"]:
        abort(404)
    path = vsix.available(Path(settings()["data_dir"]) / "vsix")
    if path is None:
        abort(404)
    audit_event("vscode_extension_downloaded", path.name)
    return send_file(path, mimetype="application/vsix", as_attachment=True, download_name=path.name, max_age=0)
