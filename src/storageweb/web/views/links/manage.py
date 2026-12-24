"""Los enlaces para compartir de su dueño (con sesión): ``POST /links`` (crear, JSON, desde el explorador),
``GET /links/at`` (los activos de un archivo o carpeta: la ventana de la columna «Compartido»), ``GET
/links/<uid>/qr.png``, ``POST /links/<uid>/edit`` (cambiarlo) y ``POST /links/<uid>/revoke`` (revocarlo; su dueño o
un administrador). Y :func:`listing_context`, las listas de enlaces de *Mi perfil* y de la administración.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import math

from flask import abort, flash, g, jsonify, make_response, redirect, render_template, request, url_for

from .... import qr
from ....clock import iso_ago, iso_in, local_today, utcnow, zone_of
from ....core import backends, links, people, storage
from ....core.permissions import is_admin
from ....core.safe_paths import PathError
from ....i18n import _, duration_since, duration_until, format_datetime, ngettext
from ...context import external_url, get_db, runtime, settings
from ...downloads import attachment
from ...forms import remembered
from ...guards import audit_event, client_ip, login_required, safe_next, wants_json
from . import _record, bp


@bp.route("/links", methods=["POST"])
@login_required
def create():
    """Crea un enlace de ``address``/``path`` (el explorador). Contesta en JSON con su dirección."""
    cfg = settings()
    try:
        root = storage.root_at(g.user, cfg, request.form.get("address", ""))
    except storage.RootNotFound:
        abort(404)
    from ....core import integrity  # noqa: PLC0415
    try:                                   # en cuarentena (Integridad): ni compartirlo (el enlace no serviría)
        integrity.refuse(get_db(), cfg, g.user, root, request.form.get("path", ""), is_dir=True, attempt="share via=web",
                         ip=client_ip())
    except integrity.QuarantinedError as exc:
        return jsonify(error=exc.message), 423
    days = request.form.get("days", "")
    limit = request.form.get("max_downloads", "").strip()
    try:
        link, token = links.create(
            get_db(), cfg, runtime().secrets_key, g.user, root, request.form.get("path", ""),
            mode=request.form.get("mode", "download"), days=int(days) if days.strip() else None,
            password=request.form.get("password", ""), max_downloads=int(limit) if limit else None,
            note=request.form.get("note", ""))
    except ValueError:
        return jsonify(error=_("Write whole numbers for the days and the downloads.")), 400
    except links.LinkError as exc:
        return jsonify(error=exc.message), 400
    detail = ", ".join(filter(None, [link["mode"], f"{days}d" if days else None,
                                     "password" if link["password_hash"] else None,
                                     f"max={link['max_downloads']}" if link["max_downloads"] else None]))
    audit_event("link_created", storage.target_of(settings(), link["root_key"], link['rel']), detail)
    _record(link, "created", detail=f"{g.user['username']}: {detail}")
    return jsonify(url=external_url("links.public", token=token), uid=link["uid"], mode=link["mode"],
                   expires_text=format_datetime(link["expires_at"]) if link["expires_at"] else "",
                   mine=url_for("profile.page", page_key="links"))


@bp.route("/links/<uid>/revoke", methods=["POST"])
@login_required
def revoke(uid: str):
    """Deja de compartir: el dueño, o un administrador (cualquiera). El enlace y su historial se quedan."""
    link = links.revoke(get_db(), uid, g.user, is_admin=is_admin(g.user), ip=client_ip(),
                        user_agent=request.user_agent.string)
    if link is None:
        abort(404)
    audit_event("link_revoked", storage.target_of(settings(), link["root_key"], link['rel']), f"owner={link['owner']}")
    if wants_json():
        return jsonify(ok=True, message=_("Link revoked: it no longer works."))
    flash(_("Link revoked: it no longer works."), "info")
    return redirect(safe_next(request.form.get("next")))


@bp.route("/links/at")
@login_required
def at():
    """Los enlaces activos de un archivo o carpeta (``?root_key=<clave de su raíz>&path=``): la ventana que abre la columna «Compartido» del
    explorador (static/js/files/links-list.js), con su dirección para quien lo creó y cambiar o revocar los suyos (o
    cualquiera, un administrador)."""
    cfg = settings()
    key, admin, db = runtime().secrets_key, is_admin(g.user), get_db()
    # ?owner_uid=<uid> (solo un administrador, desde Acceso → Enlaces para compartir): las carpetas de quien creó el enlace
    # (su carpeta personal, no la del administrador; una compartida en la que el administrador no entra)
    owner = g.user
    if admin and request.args.get("owner_uid"):
        owner = people.get_by_uid(db, request.args["owner_uid"]) or abort(404)
    try:
        root = storage.root_by_key(owner, cfg, request.args.get("root_key", ""))
        rel = backends.clean_rel(request.args.get("path", ""))
    except (storage.RootNotFound, PathError):
        abort(404)
    # Los activos y también los caducados y los revocados (sus pestañas)
    every = links.at(db, owner, root, rel, include_ended=True, viewer=g.user)
    acts = links.summary(db, [i["uid"] for i in every])
    soon = iso_in(days=2)
    for item in every:
        token = links.token_of(item, key) if item["mine"] and item["state"] != "revoked" else ""
        item["url"] = external_url("links.public", token=token) if token else ""
        item["qr"] = url_for("links.qr_image", uid=item["uid"]) if item["url"] else ""     # su imagen (links.qr_image)
        item["can_change"] = (item["mine"] or admin) and item["state"] != "revoked"
        item["act"] = acts.get(item["uid"]) or {"opened": 0, "downloads": 0, "uploads": 0, "refused": 0, "last_at": ""}
        # Lo que enseñan los diseños: cuánto falta («en 7 días»), cuánto hace del último uso y el tono de su pastilla
        left = duration_until(item["expires_at"])
        item["left"] = _("in %(time)s", time=left) if left else ("" if not item["expires_at"] else _("expired"))
        item["soon"] = item["state"] == "ok" and bool(item["expires_at"]) and item["expires_at"] <= soon
        # Cuánto apremia (la raya y el color de su barra): 1 con 7 días o menos, 2 con 5 o menos, 3 con 2 o menos
        item["urgency"] = (0 if item["state"] != "ok" or not item["expires_at"] else
                           3 if item["soon"] else next((u for u, days in URGENCY if item["expires_at"] <= iso_in(days=days)), 0))
        item["last_ago"] = _("%(time)s ago", time=duration_since(item["act"]["last_at"])) if item["act"]["last_at"] else ""
        item["tone"] = "bad" if item["state"] != "ok" else ("warn" if item["soon"] else "ok")
        item["badge"] = _("Expires %(left)s", left=item["left"]) if item["soon"] else links.STATE_LABELS[item["state"]]
        if item["expires_at"] and item["state"] in ("ok", "used_up"):
            item.update(_life(cfg, item))          # su barra de días
    items = [i for i in every if i["state"] in ("ok", "used_up")]
    top = max((i["downloads"] for i in items), default=0) or 1
    for item in items:                     # la barra de descargas de cada fila: frente al más descargado
        item["spark"] = round(100 * item["downloads"] / top)
    opts = links.options(cfg)
    ctx = {"items": items, "days": links.allowed_days(cfg),
           "require_password": bool(opts.get("require_password")), "password_min": links.PASSWORD_MIN,
           "extend_days": int(opts.get("default_days") or 7), "MODE_LABELS": links.MODE_LABELS,
           "EVENT_LABELS": links.EVENT_LABELS, "expired": [i for i in every if i["state"] == "expired"],
           "revoked": [i for i in every if i["state"] == "revoked"]}
    if every:
        events = {}
        for e in links.latest_events(db, [i["uid"] for i in every], 12):
            events.setdefault(e["link_uid"], []).append(e)
        ctx["events"] = events
    ctx["summary"] = _links_summary(cfg, db, items, every)
    return render_template("links/_at.html", **ctx)


@bp.route("/links/<uid>/qr.png")
@login_required
def qr_image(uid: str):
    """El código QR de la dirección de un enlace como imagen PNG (para verlo, copiarlo o, con ``?download=1``,
    descargarlo). Solo su dueño, como la dirección, y mientras no esté revocado."""
    link = links.get(get_db(), uid)
    token = links.token_of(link, runtime().secrets_key) if link is not None and link["owner_id"] == g.user["id"]         and not link["revoked_at"] else ""
    image = qr.png(external_url("links.public", token=token)) if token else b""
    if not image:
        abort(404)
    if request.args.get("download"):
        return attachment(image, "image/png", f"QR {link['note'] or link['rel'].rsplit('/', 1)[-1]}.png")
    resp = make_response(image)
    resp.headers["Content-Type"] = "image/png"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


LIFE_BLOCKS = 14                 # bloques de la barra de vida, como mucho
URGENCY = ((2, 5), (1, 7))       # (nivel, días que le quedan como mucho); el 3, 2 días o menos («caduca pronto»)


def _life(cfg: dict, link: dict) -> dict:
    """La barra de días de un enlace con caducidad: un bloque por día de lo que dura (``life_blocks``, encendidos los
    que quedan), cuánto le queda («quedan 5 días de 7») y, para cuando caduca pronto, cuándo dicho con palabras
    («caduca mañana, 15:34»)."""
    created, expires = datetime.fromisoformat(link["created_at"]), datetime.fromisoformat(link["expires_at"])
    now = utcnow()
    total, left = (expires - created).total_seconds(), max((expires - now).total_seconds(), 0)
    days = max(1, round(total / 86400))
    hour = format_datetime(link["expires_at"], "HH:mm")
    day = expires.astimezone(zone_of(cfg)).date()
    today = local_today(cfg)
    when = (_("expires today, %(time)s", time=hour) if day == today else
            _("expires tomorrow, %(time)s", time=hour) if day == today + timedelta(days=1) else
            _("Expires %(when)s", when=format_datetime(link["expires_at"])))
    hours = max(1, round(left / 3600))
    if hours >= 24:                          # 23 h 59 min es «1 día», no «24 horas»
        rest = ngettext("%(num)s day left of %(total)s", "%(num)s days left of %(total)s", round(left / 86400), total=days)
    else:
        rest = ngettext("%(num)s hour left of %(total)s", "%(num)s hours left of %(total)s", hours,
                        total=ngettext("%(num)s day", "%(num)s days", days))
    # Un bloque por día de lo que dura (con más de LIFE_BLOCKS días, LIFE_BLOCKS bloques, cada uno su parte): los que
    # quedan, encendidos
    blocks = min(days, LIFE_BLOCKS)
    lit = min(blocks, max(1, math.ceil(blocks * left / total))) if total > 0 else 1
    return {"soon_text": when, "life_blocks": [i >= blocks - lit for i in range(blocks)], "life_text": rest}


def _links_summary(cfg: dict, db, items: list[dict], every: list[dict]) -> dict:
    """La cabecera de «Resumen y actividad»: cuántos activos (``items``) y cuántos de ellos caducan esta semana; los
    visitas, las descargas, la última visita y, de cada uno de los últimos 14 días (en la zona horaria de StorageWeb),
    las visitas y las descargas, de todos sus enlaces (``every``: también los caducados y los revocados, que tuvieron su
    actividad; si no, un archivo con solo un enlace caducado diría 0 visitas)."""
    today, zone = local_today(cfg), zone_of(cfg)
    days = {today - timedelta(days=n): {"opened": 0, "downloads": 0} for n in range(14)}
    for at, event in links.events_since(db, [i["uid"] for i in every], iso_ago(days=15), ("opened", "download", "zip")):
        day = datetime.fromisoformat(at).astimezone(zone).date()
        if day in days:
            days[day]["opened" if event == "opened" else "downloads"] += 1
    top = max((max(v.values()) for v in days.values()), default=0) or 1
    week = iso_in(days=7)
    return {"count": len(items), "downloads": sum(i["downloads"] for i in every),
            "visits": sum(i["act"].get("opened", 0) for i in every),
            "last_at": max((i["act"].get("last_at") or "" for i in every), default=""),
            "expiring": sum(1 for i in items if i["expires_at"] and i["expires_at"] <= week),
            "soon": sum(1 for i in items if i["soon"]),
            "bars": [{"day": d, "opened": v["opened"], "downloads": v["downloads"], "opened_percent": round(100 * v["opened"] / top),
                      "downloads_percent": round(100 * v["downloads"] / top)} for d, v in sorted(days.items())]}


@bp.route("/links/<uid>/edit", methods=["POST"])
@login_required
def edit(uid: str):
    """Cambia un enlace (desde la ventana de la columna «Compartido»): cuánto dura desde ahora (``days``; ``keep``:
    como estaba), una contraseña nueva o quitarla, el límite de descargas y el mensaje. JSON."""
    form = request.form
    days, limit = form.get("days", "keep"), form.get("max_downloads")        # lo que no se manda, como estaba
    # La contraseña: Mantener / Cambiar / Quitar (``pw``; sin él, mandan sus campos)
    pw = form.get("pw") or ("set" if form.get("password") else "clear" if form.get("clear_password") == "1" else "keep")
    password = form.get("password", "") if pw == "set" else ""
    try:
        link = links.update(get_db(), settings(), uid, g.user, is_admin=is_admin(g.user),
                            days=None if days in ("", "keep") else int(days),
                            password=password, clear_password=pw == "clear",
                            max_downloads=links.KEEP if limit is None else (int(limit) if limit.strip() else None),
                            note=form.get("note", links.KEEP))
    except ValueError:
        return jsonify(error=_("Write whole numbers for the days and the downloads.")), 400
    except links.LinkError as exc:
        return jsonify(error=exc.message), 400
    detail = ", ".join(filter(None, [f"{days}d" if days not in ("", "keep") else None,
                                     "password" if password else ("no-password" if pw == "clear" else None),
                                     f"max={link['max_downloads']}" if link["max_downloads"] else None])) or None
    audit_event("link_changed", storage.target_of(settings(), link["root_key"], link['rel']), detail)
    _record(link, "changed", detail=f"{g.user['username']}: {detail or ''}".strip())
    return jsonify(ok=True, message=_("Link changed."))


def listing_context(rows: list, session_key: str, owner_id: int | None = None) -> tuple[list, dict]:
    """La lista de enlaces de *Mi perfil* (``owner_id``: los de esa cuenta) o de *Acceso → Enlaces para compartir*
    (todos): el
    filtro recordado en ``session_key``, los enlaces de la pestaña elegida y lo que usan las plantillas
    (``links/_filter.html``)."""
    state = remembered("state", session_key, links.BUCKETS, "active")
    deleted = links.deleted_history(get_db(), owner_id)
    shown, counts = links.split(rows, state, len(deleted))
    return shown, {"state_filter": state, "link_counts": counts,
                   "deleted_links": [{**dict(d), "target": links.shown_target(settings(), d["target_key"])}
                                     for d in deleted] if state == "deleted" else [],
                   "BUCKETS": links.BUCKETS, "bucket_label": links.bucket_label, "MODE_LABELS": links.MODE_LABELS,
                   "STATE_LABELS": links.STATE_LABELS,
                   "link_activity": links.summary(get_db(), [r["uid"] for r in shown])}
