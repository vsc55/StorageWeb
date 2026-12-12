"""Seguridad → Bloqueos (la sección ``security``): lo que ha pasado (*Ahora*, solo datos), las direcciones bloqueadas y
las permitidas (bloquear, permitir y quitar: acciones al momento, sin recargar, ``action_done``) y las reglas (el
formulario de ``security_forms._security``)."""
from __future__ import annotations

from flask import abort, g, jsonify, render_template, request

from ....clock import now_iso
from ....core import ipban, notify
from ....core.notify.events import CHANNEL_ICONS
from ....core.ipban import page as ipban_page
from ....i18n import _, _l, format_duration, ngettext
from ...context import get_db, settings, throttle
from ...guards import admin_required, audit_event, client_ip
from .... import changes
from ... import downloads, live, search
from ...forms import page_of, per_page, remembered
from . import bp
from .common import action_done
from .notifications import history_labels

NOTIFY_EVENTS = ("ip_banned", "account_locked")   # los avisos de esta página (la pestaña Avisos)
NOTIFY_ROWS = 10                                  # cuántos sucesos de lo que salió enseña


def _paged(rows: list, key: str, arg: str, size_arg: str) -> dict:
    """Una de las dos listas, por páginas (el paginador común, con sus propios ``?…`` para no pisarse con la otra):
    las filas de la página que toca y lo que necesita ``_pager.html``."""
    size, sizes = per_page(key, arg=size_arg)
    page, pages = page_of(len(rows), size, arg)
    return {"rows": rows[(page - 1) * size:page * size], "page": page, "pages": pages, "total": len(rows),
            "size": size, "sizes": sizes, "arg": arg, "size_arg": size_arg}


def context(cfg: dict) -> dict:
    """Lo de la página: las reglas de IP (bloqueadas y permitidas, por páginas), lo de *Ahora*
    (``core/ipban/page.activity``) y las cuentas que ahora no pueden intentarlo (el limitador de intentos, en memoria)."""
    # El periodo de Ahora (24 h, 7 días, 30 días), recordado; también las listas: una consulta por tipo de regla
    period = remembered("period", "blocking_period", list(ipban_page.PERIODS), "24h")
    blocking = ipban_page.activity(get_db(), cfg, period)
    allows = _paged(blocking["allow_rules"], "ip_allows_per_page", "apage", "aper_page")
    # De cada permitida de la página, los bloqueos en vigor que la tocan (se aplicarían al quitarla: la ventana lo dice)
    allows["bans_over"] = {r["id"]: ipban_page.bans_over(get_db(), r["network"]) for r in allows["rows"]}
    return {"ip_bans": _paged(blocking["ban_rules"], "ip_bans_per_page", "bpage", "bper_page"),
            "ip_allows": allows,
            "my_ip": client_ip(), "now": now_iso(), "blocking": blocking, "waiting": throttle().waiting(),
            "blk_labels": ipban_page.LABELS, "channel_icons": CHANNEL_ICONS,
            # La banda: verde con el bloqueo automático encendido y sin un proxy sospechoso delante
            "blk_band": {"tone": "ok" if cfg["security"]["ipban_enabled"] and not blocking.get("suspect_proxy") else "warn"},
            # La pestaña Avisos: a quién llegan los de esta página (se eligen en Sistema → Notificaciones) y los
            # últimos que salieron
            "notify_routes": {key: notify.routes(cfg, key) for key in NOTIFY_EVENTS},
            "notify_sent": notify.sent_of(get_db(), NOTIFY_EVENTS, NOTIFY_ROWS),
            "notify_figures": notify.figures_of(get_db(), NOTIFY_EVENTS), "ban_detail": ipban_page.ban_detail,
            **history_labels(),
            "my_ip_allowed": ipban.is_allowed(get_db(), client_ip()),
            # Se pone al día sola con cada intento fallido o bloqueo (core/ipban._live, static/js/live.js)
            "live": live.config([changes.BLOCKING]),
            "export_options": export_options}


@bp.route("/security/ip", methods=["POST"])
@admin_required
def ip_add():
    """Bloquear o permitir lo escrito en la caja de añadir: una dirección o red, o varias (separadas por comas,
    espacios o líneas: ``ipban.split_networks``); cada una con su auditoría. Sin recargar: el aviso dice qué pasó
    (con varias, cuántas y las que no valían)."""
    kind = request.form.get("kind")
    if kind not in ("ban", "allow"):
        abort(400)
    items, reason = ipban.split_networks(request.form.get("network", "")), request.form.get("reason", "")
    anchor = "ip-rules" if kind == "ban" else "ip-allow"
    minutes = request.form.get("minutes", 0, type=int) or 0
    done, failed = [], []
    for item in items or [""]:
        try:
            if kind == "ban":
                net = ipban.ban(get_db(), item, by=g.user["username"], reason=reason, minutes=minutes,
                                current_ip=client_ip())
                audit_event("ip_banned", net, f"manual:{reason}"[:200])
            else:
                net = ipban.allow(get_db(), item, by=g.user["username"], reason=reason)
                audit_event("ip_allowed", net, reason[:200] or None)
            done.append(net)
        except ipban.IPBanError as exc:
            failed.append(str(exc))
    if len(done) == 1 and not failed:
        net = done[0]
        if kind == "allow":
            message = _("%(network)s added to the allow list: it will never be blocked.", network=net)
        elif minutes:
            message = _("%(network)s blocked for %(time)s.", network=net, time=format_duration(minutes * 60))
        else:
            message = _("%(network)s blocked until an administrator unblocks it.", network=net)
        return action_done("security", anchor, message)
    if not done:
        return action_done("security", anchor, " ".join(failed), ok=False)
    message = (ngettext("%(num)s address blocked.", "%(num)s addresses blocked.", len(done)) if kind == "ban"
               else ngettext("%(num)s address added to the allow list.", "%(num)s addresses added to the allow list.",
                             len(done)))
    if failed:
        message += " " + ngettext("%(num)s was not valid:", "%(num)s were not valid:", len(failed)) + " " + " ".join(failed)
    return action_done("security", anchor, message, ok=not failed)


EXPORT_COLUMNS = ("network", "reason", "by", "since", "until")


def export_options(kind: str) -> list[dict]:
    """Las opciones del desplegable Exportar de una lista (``ban``/``allow``): CSV y JSON."""
    return downloads.export_options("settings.ip_export", _l("For programs: every rule with all its data"), kind=kind)


@bp.route("/security/ip/export")
@admin_required
def ip_export():
    """Una de las dos listas (``?kind=ban|allow``) en CSV o JSON (``?format=``): dirección o red, motivo o nota,
    quién, desde y hasta cuándo."""
    kind = "allow" if request.args.get("kind") == "allow" else "ban"
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    rows = [[r["network"], r["reason"] or "", r["created_by"] or ("auto" if r["automatic"] else ""),
             r["created_at"] or "", r["expires_at"] or ""] for r in ipban.list_rules(get_db(), kind)]
    name = f"ip-{'blocked' if kind == 'ban' else 'allowed'}"
    audit_event("download", None, f"{name}.{fmt}")
    return downloads.table_response(fmt, EXPORT_COLUMNS, rows, name)


@bp.route("/security/ip/<int:rule_id>/duration", methods=["POST"])
@admin_required
def ip_duration(rule_id: int):
    """Cambiar cuánto dura un bloqueo, desde ahora (``minutes``; 0 = para siempre). Sin recargar."""
    minutes = max(0, request.form.get("minutes", 0, type=int) or 0)
    rule = ipban.set_duration(get_db(), rule_id, minutes)
    if not rule:
        return action_done("security", "ip-rules")
    audit_event("ip_ban_changed", rule["network"], f"minutes={minutes}")
    return action_done("security", "ip-rules",
                       _("%(network)s now blocked for %(time)s.", network=rule["network"], time=format_duration(minutes * 60))
                       if minutes else _("%(network)s now blocked until an administrator unblocks it.", network=rule["network"]))


@bp.route("/security/ip/check", methods=["POST"])
@admin_required
def ip_check():
    """Lo que pasaría al bloquear o permitir lo que se está escribiendo (el aviso de la caja de añadir, mientras se
    escribe): ``{"lines": [{"level", "text"}]}`` (``core/ipban/page.check``). POST con el token CSRF en la cabecera: no
    cambia nada. Más vale avisar: si la dirección de quien lo hace está dentro, si choca con otra regla…"""
    kind = "allow" if request.form.get("kind") == "allow" else "ban"
    network = request.form.get("network", "")[:4000]
    if not network.strip():
        return jsonify(lines=[])
    return jsonify(lines=[{"level": level, "text": text}
                          for level, text in ipban_page.check_many(get_db(), network, kind, client_ip())])


@bp.route("/security/ip/stats")
@admin_required
def ip_stats():
    """Las estadísticas de una dirección o red (``?network=``) en un periodo (``?period=``: 30 días, 6 meses, 1 año,
    todo), para la ventana que abren los botones de las listas y de Ahora (``admin/blocking.js``; el periodo se cambia
    dentro, renovando solo su contenido): un trozo de página. Solo lee."""
    try:
        data = ipban_page.stats(get_db(), settings(), request.args.get("network", "")[:100],
                           request.args.get("period", "30d"))
    except ipban.IPBanError as exc:
        return str(exc), 400
    return render_template("admin/settings/blocking/_ip_stats.html", s=data, blk_labels=ipban_page.LABELS)


@bp.route("/security/account/stats")
@admin_required
def account_stats():
    """Las estadísticas de una cuenta (``?username=``: puede no existir) en un periodo (``?period=``), para la ventana
    que abren los botones de las cuentas de Ahora y de las estadísticas de una dirección: un trozo de página (el mismo
    marco que el de una dirección). Solo lee."""
    username = request.args.get("username", "")
    waiting = next((w for w in throttle().waiting() if w["username"] == username.strip().lower()), None)
    try:
        data = ipban_page.account_stats(get_db(), settings(), username, request.args.get("period", "30d"), waiting)
    except ValueError:
        return _("Which account?"), 400
    return render_template("admin/settings/blocking/_account_stats.html", s=data, blk_labels=ipban_page.LABELS)


@bp.route("/security/ip/<int:rule_id>/delete", methods=["POST"])
@admin_required
def ip_remove(rule_id: int):
    rule = ipban.remove(get_db(), rule_id)
    if not rule:
        return action_done("security", "ip-rules")
    # El motivo de desbloquear (lo pide la página), en el detalle: el historial de la dirección lo enseña
    reason = request.form.get("reason", "").strip()[:200] or None
    audit_event("ip_unbanned" if rule["kind"] == "ban" else "ip_allow_removed", rule["network"],
                reason if rule["kind"] == "ban" else None)
    if rule["kind"] == "ban" and request.form.get("allow") == "1":    # y a las permitidas: no se vuelve a bloquear
        note = request.form.get("allow_note", "").strip()[:200] or reason or ""      # su nota; si no, el motivo
        ipban.allow(get_db(), rule["network"], by=g.user["username"], reason=note)
        audit_event("ip_allowed", rule["network"], note or None)
        return action_done("security", "ip-rules", _("%(network)s unblocked and added to the allow list: it will never "
                                                     "be blocked again.", network=rule["network"]))
    if rule["kind"] == "ban":
        return action_done("security", "ip-rules",
                           _("%(network)s unblocked: it can try to sign in again.", network=rule["network"]))
    return action_done("security", "ip-allow",
                       _("%(network)s removed from the allow list: it can be blocked again.", network=rule["network"]))


@bp.route("/security/ip/<int:rule_id>/review", methods=["POST"])
@admin_required
def ip_review(rule_id: int):
    """«Revisado»: un bloqueo automático deja de estar por revisar (el punto de Bloqueadas, la cifra de Ahora); sigue
    bloqueado."""
    rule = ipban.review(get_db(), rule_id, by=g.user["username"])
    if not rule:
        return action_done("security", "ip-rules")
    audit_event("ip_ban_reviewed", rule["network"])
    return action_done("security", "ip-rules", _("%(network)s marked as reviewed: it stays blocked.", network=rule["network"]))


search.action("lock", _l("Block an IP address"), "settings.section", {"name": "security"}, "ip-rules",
              "ip bloquear ban", order=50)
