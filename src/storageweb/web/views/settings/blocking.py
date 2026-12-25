"""Seguridad → Bloqueos (la sección ``blocking``): lo que ha pasado (*Ahora*, solo datos), las direcciones bloqueadas y
las permitidas (bloquear, permitir y quitar: acciones al momento, sin recargar, ``action_done``) y las reglas (el
formulario de ``security_forms._blocking``)."""
from __future__ import annotations

from flask import abort, g, jsonify, render_template, request

from ....clock import now_iso, zone_of
from ....core import accounts, blocking, notifications, people, periods
from ....core.audit import page as audit_page
from ....core.accounts import page as auth_page
from ....core.notifications.events import CHANNEL_ICONS
from ....core.blocking import page as blocking_page
from ....i18n import _, _l, format_duration, ngettext
from ...context import get_db, known_people, settings, throttle
from ...guards import admin_required, audit_event, client_ip, user_or_404
from .... import changes
from ....core.audit.details import detail_of, value_of
from ... import downloads, live, search
from ...forms import page_of, per_page, remembered
from . import bp
from .common import BLOCK_FOR, action_done
from .notifications import history_labels

NOTIFY_EVENTS = blocking_page.NOTIFY_EVENTS           # los avisos de esta página (la pestaña Avisos)
NOTIFICATIONS_SHOWN = 10                                  # cuántos sucesos de lo que salió enseña


def _paged(rows: list, key: str, arg: str, size_arg: str) -> dict:
    """Una de las dos listas, por páginas (el paginador común, con sus propios ``?…`` para no pisarse con la otra):
    las filas de la página que toca y lo que necesita ``_pager.html``."""
    size, sizes = per_page(key, arg=size_arg)
    page, pages = page_of(len(rows), size, arg)
    return {"rows": rows[(page - 1) * size:page * size], "page": page, "pages": pages, "total": len(rows),
            "size": size, "sizes": sizes, "arg": arg, "size_arg": size_arg}


def context(cfg: dict) -> dict:
    """Lo de la página: las reglas de IP (bloqueadas y permitidas, por páginas), lo de *Ahora*
    (``core/blocking/page.activity``) y las cuentas que ahora no pueden intentarlo (el limitador de intentos, en memoria)."""
    # El periodo de Ahora (24 h, 7 días, 30 días), recordado; también las listas: una consulta por tipo de regla
    period = remembered("period", "blocking_period", list(periods.PERIODS), "24h")
    now = blocking_page.activity(get_db(), cfg, period)
    allows = _paged(now["allow_rules"], "ip_allows_per_page", "allowed_page", "allowed_per_page")
    # De cada permitida de la página, los bloqueos en vigor que la tocan (se aplicarían al quitarla: la ventana lo dice)
    allows["bans_over"] = {r["id"]: blocking_page.bans_over(get_db(), r["network"]) for r in allows["rows"]}
    closures = blocking.closures(cfg)
    blocked_accounts = people.blocked(get_db())
    throttled_addresses, throttled_accounts = throttle().throttled()
    failed = blocking_page.failed_rows(get_db(), period)            # una lectura: la cronología y por qué se bloquea
    notify_history = notifications.history_of(get_db(), NOTIFY_EVENTS)   # una lectura: lo que salió y sus cifras (Avisos)
    active, active_total = _active_now(throttled_addresses, throttled_accounts, blocked_accounts, closures, now["ban_rules"])
    return {"ip_bans": _paged(now["ban_rules"], "ip_bans_per_page", "blocked_page", "blocked_per_page"),
            "ip_allows": allows,
            "my_ip": client_ip(), "now": now_iso(), "blocking": now, "throttled_accounts": throttled_accounts,
            "throttled_addresses": throttled_addresses, "service_labels": blocking.SERVICE_LABELS,
            "services_text": blocking.services_text, "block_for": BLOCK_FOR,
            # Los servicios cerrados ahora (core/blocking/services) y los que se pueden cerrar
            "closures": closures, "closable": blocking.CLOSABLE,
            # Ahora: lo que impide entrar en este momento, lo que ha pasado (fallos seguidos y bloqueos), por qué se
            # bloquea y lo de cada servicio
            "active_now": active, "active_total": active_total, "story": _story(cfg, period, failed),
            "why_blocked": blocking_page.why_blocked(get_db(), period, failed),
            "by_service": blocking_page.by_service(now["kinds"], throttled_addresses, now["ban_rules"], closures),
            # Las cuentas bloqueadas un tiempo (core/accounts/blocks) y lo que dicen los puntos de las pestañas
            # Cuentas y Servicios
            "blocked_accounts": blocked_accounts,
            # La tabla de la pestaña Cuentas, por páginas (las frenadas primero, luego las bloqueadas)
            "account_rows": _paged([{"kind": "throttled", **w} for w in throttled_accounts] + [{"kind": "blocked", "row": u} for u in blocked_accounts],
                                   "account_blocks_per_page", "accounts_page", "accounts_per_page"),
            "accounts_state": _accounts_state(blocked_accounts, throttled_accounts),
            "blk_labels": blocking_page.PAGE_LABELS, "channel_icons": CHANNEL_ICONS,
            # La banda: verde con el bloqueo automático encendido, sin un proxy sospechoso delante ni servicios cerrados
            "blk_band": {"tone": "ok" if cfg["security"]["ip_ban_enabled"] and not now.get("suspect_proxy")
                         and not closures else "warn"},
            # La pestaña Avisos: a quién llegan los de esta página (se eligen en Sistema → Notificaciones) y los
            # últimos que salieron
            "notify_routes": {key: notifications.routes(cfg, key) for key in NOTIFY_EVENTS},
            "notify_sent": notifications.sent_of(get_db(), NOTIFY_EVENTS, NOTIFICATIONS_SHOWN, rows=notify_history),
            "notify_figures": notifications.figures_of(get_db(), NOTIFY_EVENTS, rows=notify_history), "ban_detail": blocking_page.ban_detail,
            **history_labels(),
            "my_ip_allowed": blocking.is_allowed(get_db(), client_ip()),
            # Se pone al día sola con cada intento fallido o bloqueo (core/blocking._live, static/js/live.js)
            "live": live.config([changes.BLOCKING]),
            "export_options": export_options, "account_export_options": account_export_options}


ACTIVE_SHOWN = 8       # Ahora → Activo ahora: cuántas cosas enseña (el resto, en su pestaña)


def _active_now(throttled_addresses: list, throttled_accounts: list, blocked: list, closures: dict, rules: list) -> tuple[list[dict], int]:
    """*Ahora → Activo ahora*: lo que impide entrar en este momento, lo más grave primero (servicios cerrados, cuentas
    bloqueadas, cuentas y direcciones frenadas, direcciones bloqueadas), cada cosa con lo que le queda (``seconds`` o
    ``until``) y lo que hace falta para su acción; como mucho :data:`ACTIVE_SHOWN`, y cuántas son en total."""
    now = now_iso()
    items = [{"kind": "service", "key": s, "name": str(blocking.SERVICE_LABELS[s]), "note": e.get("note") or "",
              "until": e.get("until")} for s, e in closures.items()]
    items += [{"kind": "account", "user_uid": u["uid"], "name": u["username"], "note": u["blocked_note"] or "",
               "until": u["blocked_until"]} for u in blocked]
    items += [{"kind": "throttled_account", "name": w["username"], "wait_seconds": w["wait_seconds"], "blocked": w["blocked"],
               "failures": w["failures"]} for w in throttled_accounts]
    items += [{"kind": "throttled_ip", "name": f["ip"], "wait_seconds": f["wait_seconds"], "failures": f["failures"],
               "where": str(blocking_page.PAGE_LABELS["throttle_scopes"].get(f["scope"],
                                                                             f["scope"]))} for f in throttled_addresses]
    items += [{"kind": "ip", "name": r["network"], "note": r["note"] or "", "until": r["expires_at"],
               "only": blocking.services_text(r), "automatic": bool(r["automatic"])}
              for r in rules if r["kind"] == "ban" and not (r["expires_at"] and r["expires_at"] <= now)]
    return items[:ACTIVE_SHOWN], len(items)


def _story(cfg: dict, period: str, failed: list | None = None) -> list[dict]:
    """*Ahora → Lo que ha pasado* (core/blocking/page.story) por días (admin/settings/_timeline.html): los fallos seguidos,
    con por dónde y por qué en palabras (``how``), y cada bloqueo que se puso o quitó en una frase (como en el Resumen;
    un servicio, con su nombre) con su nota."""
    items = blocking_page.story(get_db(), period, failed)
    rows = [it["row"] for it in items]
    found = people.of_rows(get_db(), rows, uid_column="user_uid", into=known_people())
    out = []
    for it in items:
        r = it["row"]
        if it["kind"] == "failed":
            out.append({**it, "how": _failure_how(r)})
            continue
        row = dict(r)
        if row["action"].startswith("service_") and row["target"] in blocking.SERVICE_LABELS:
            row["target"] = str(blocking.SERVICE_LABELS[row["target"]])
        out.append({**it, **audit_page.sentence(row, found.get(r["username"], uid=r["user_uid"])),
                    "kind": it["kind"], "note": _block_note(r)})
    return periods.by_day(out, zone_of(cfg))


def _failure_how(row) -> str:
    """Por dónde y por qué falló (la línea de unos fallos seguidos): «WebDAV · token de API no válido», «código
    incorrecto», «contraseña de un enlace»…"""
    action = row["action"]
    if action == "mfa_failed":
        return str(_("wrong code"))
    if action == "link_password_failed":
        return str(blocking_page.PAGE_LABELS["failure"]["link"])
    if action == "csrf_rejected":
        return str(blocking_page.PAGE_LABELS["failure"]["csrf"])
    via, reason = auth_page.failure_reason(row["detail"])
    parts = [str(auth_page.FAILURE_VIAS[via])] if via in auth_page.FAILURE_VIAS else []
    parts.append(str(auth_page.FAILURE_REASONS.get(reason, reason)))
    return " · ".join(p for p in parts if p)


def _block_note(row) -> str:
    """Lo que añade una línea de *Últimos bloqueos*: si un bloqueo de IP fue automático o su motivo, y si una cuenta
    volvió sola."""
    if row["action"] == "ip_banned":
        found = blocking_page.ban_detail(row["detail"])
        return str(_("automatic")) if found["auto"] else found["note"]
    if row["action"] == "account_unblocked" and value_of(row["detail"], "reason") == "expired":
        return str(_("its time was up"))
    return ""


def _accounts_state(blocked: list, throttled_accounts: list) -> str:
    """El texto del punto de la pestaña Cuentas: cuántas bloqueadas y cuántas frenadas ahora (vacío = nada)."""
    parts = []
    if blocked:
        parts.append(ngettext("%(num)s account blocked", "%(num)s accounts blocked", len(blocked)))
    if throttled_accounts:
        parts.append(ngettext("%(num)s account slowed down now", "%(num)s accounts slowed down now", len(throttled_accounts)))
    return " · ".join(parts)


@bp.route("/blocking/ip", methods=["POST"])
@admin_required
def ip_add():
    """Bloquear o permitir lo escrito en la caja de añadir: una dirección o red, o varias (separadas por comas,
    espacios o líneas: ``ipban.split_networks``); cada una con su auditoría. Sin recargar: el aviso dice qué pasó
    (con varias, cuántas y las que no valían)."""
    kind = request.form.get("kind")
    if kind not in ("ban", "allow"):
        abort(400)
    items, note = blocking.split_networks(request.form.get("network", "")), request.form.get("note", "")
    anchor = "blk-ip-rules" if kind == "ban" else "blk-ip-allow"
    minutes = request.form.get("minutes", 0, type=int) or 0
    # En qué servicios (todos marcados = en todos; sin el campo has_services, como antes: en todos). Sin ninguno
    # marcado no hay nada que bloquear
    services = request.form.getlist("services") if request.form.get("has_services") else list(blocking.SERVICES)
    if kind == "ban" and not any(s in blocking.SERVICES for s in services):
        return action_done("blocking", anchor, _("Choose at least one service to block it in."), ok=False)
    done, failed = [], []
    for item in items or [""]:
        try:
            if kind == "ban":
                net = blocking.ban(get_db(), item, by=g.user["username"], note=note, minutes=minutes,
                                current_ip=client_ip(), services=services)
                audit_event("ip_banned", net, blocking.manual_detail(note, services))
            else:
                net = blocking.allow(get_db(), item, by=g.user["username"], note=note)
                audit_event("ip_allowed", net, detail_of(note=note[:200]))
            done.append(net)
        except blocking.IPBanError as exc:
            failed.append(exc.message)
    if len(done) == 1 and not failed:
        net = done[0]
        if kind == "allow":
            message = _("%(network)s added to the allow list: it will never be blocked.", network=net)
        elif minutes:
            message = _("%(network)s blocked for %(time)s.", network=net, time=format_duration(minutes * 60))
        else:
            message = _("%(network)s blocked until an administrator unblocks it.", network=net)
        return action_done("blocking", anchor, message)
    if not done:
        return action_done("blocking", anchor, " ".join(failed), ok=False)
    message = (ngettext("%(num)s address blocked.", "%(num)s addresses blocked.", len(done)) if kind == "ban"
               else ngettext("%(num)s address added to the allow list.", "%(num)s addresses added to the allow list.",
                             len(done)))
    if failed:
        message += " " + ngettext("%(num)s was not valid:", "%(num)s were not valid:", len(failed)) + " " + " ".join(failed)
    return action_done("blocking", anchor, message, ok=not failed)


EXPORT_COLUMNS = ("network", "note", "created_by", "created_at", "expires_at")


def export_options(kind: str) -> list[dict]:
    """Las opciones del desplegable Exportar de una lista (``ban``/``allow``): CSV y JSON."""
    return downloads.export_options("settings.ip_export", _l("For programs: every rule with all its data"), kind=kind)


@bp.route("/blocking/throttle/remove", methods=["POST"])
@admin_required
def throttle_remove():
    """Quitar el freno de una dirección (``ip``) o de una cuenta (``username``) en todas sus entradas: el contador de
    intentos fallidos, en memoria (no es un bloqueo guardado). Sin recargar."""
    ip, username = request.form.get("ip", "").strip(), request.form.get("username", "").strip()
    if not ip and not username:
        abort(400)
    removed = throttle().remove(ip=ip or None, username=username or None)
    if removed:
        audit_event("login_throttle_removed", ip or username, detail_of(kind="ip" if ip else "account"))
    message = (_("%(name)s can try again.", name=ip or username) if removed
               else _("%(name)s was no longer slowed down.", name=ip or username))
    return action_done("blocking", "blk-ip-rules" if ip else "blk-account-blocks", message)


@bp.route("/blocking/account/block", methods=["POST"])
@admin_required
def account_block():
    """Bloquear una cuenta (``username``) ``minutes`` (0 = hasta desbloquearla), con un motivo que lee al intentar
    entrar: sus sesiones se cierran y sus tokens dejan de valer. Ya bloqueada, cambia su hora y su motivo. Sin
    recargar."""
    name = request.form.get("username", "").strip()
    minutes = max(0, request.form.get("minutes", 0, type=int) or 0)
    note = request.form.get("note", "")
    user = people.get_by_username(get_db(), name) if name else None
    if user is None:
        return action_done("blocking", "blk-account-blocks", _("There is no account called %(name)s.", name=name or "—"),
                           ok=False)
    try:
        accounts.block(get_db(), user, g.user, minutes=minutes, note=note)
    except accounts.AccountError as exc:
        return action_done("blocking", "blk-account-blocks", exc.message, ok=False)
    audit_event("account_blocked", user["username"], accounts.block_detail(minutes, note))
    return action_done("blocking", "blk-account-blocks",
                       _("%(name)s blocked for %(time)s.", name=user["username"], time=format_duration(minutes * 60))
                       if minutes else _("%(name)s blocked until an administrator unblocks it.", name=user["username"]))


@bp.route("/blocking/account/<user_uid>/unblock", methods=["POST"])
@admin_required
def account_unblock(user_uid: str):
    """Desbloquear una cuenta bloqueada (una desactivada por otra cosa, no). Sin recargar."""
    user = user_or_404(user_uid)
    if accounts.unblock(get_db(), user):
        audit_event("account_unblocked", user["username"])
    return action_done("blocking", "blk-account-blocks", _("%(name)s can sign in again.", name=user["username"]))


@bp.route("/blocking/ip/export")
@admin_required
def ip_export():
    """Una de las dos listas (``?kind=ban|allow``) en CSV o JSON (``?format=``): dirección o red, motivo o nota,
    quién, desde y hasta cuándo."""
    kind = "allow" if request.args.get("kind") == "allow" else "ban"
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    rows = [[r["network"], r["note"] or "", r["created_by"] or ("auto" if r["automatic"] else ""),
             r["created_at"] or "", r["expires_at"] or ""] for r in blocking.list_all(get_db(), kind)]
    name = f"ip-{'blocked' if kind == 'ban' else 'allowed'}"
    audit_event("ip_rules_exported", None, detail_of(kind=kind, format=fmt, count=len(rows)))
    return downloads.table_response(fmt, EXPORT_COLUMNS, rows, name)


ACCOUNT_EXPORT_COLUMNS = ("username", "state", "note", "blocked_by", "blocked_at", "blocked_until")


def account_export_options() -> list[dict]:
    """Las opciones del desplegable Exportar de la pestaña Cuentas: CSV y JSON."""
    return downloads.export_options("settings.account_export", _l("For programs: every account with all its data"))


@bp.route("/blocking/account/export")
@admin_required
def account_export():
    """La tabla de la pestaña Cuentas en CSV o JSON (``?format=``): las frenadas por intentos fallidos (``throttled``) y
    las bloqueadas (``blocked``), con el motivo, quién, desde y hasta cuándo."""
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    _addresses, throttled_accounts = throttle().throttled()
    rows = [[w["username"], "throttled", f"failures={w['failures']}", "", w["throttled_since"], w["throttled_until"]] for w in throttled_accounts]
    for u in people.blocked(get_db()):
        by = people.get_by_id(get_db(), u["blocked_by_id"]) if u["blocked_by_id"] else None
        rows.append([u["username"], "blocked", u["blocked_note"] or "", by["username"] if by else u["blocked_by"] or "",
                     u["blocked_at"] or "", u["blocked_until"] or ""])
    audit_event("accounts_exported", None, detail_of(format=fmt, count=len(rows)))
    return downloads.table_response(fmt, ACCOUNT_EXPORT_COLUMNS, rows, "accounts-blocked")


@bp.route("/blocking/ip/<int:rule_id>/duration", methods=["POST"])
@admin_required
def ip_duration(rule_id: int):
    """Cambiar cuánto dura un bloqueo, desde ahora (``minutes``; 0 = para siempre). Sin recargar."""
    minutes = max(0, request.form.get("minutes", 0, type=int) or 0)
    rule = blocking.set_duration(get_db(), rule_id, minutes)
    if not rule:
        return action_done("blocking", "blk-ip-rules")
    audit_event("ip_ban_updated", rule["network"], detail_of(minutes=minutes))
    return action_done("blocking", "blk-ip-rules",
                       _("%(network)s now blocked for %(time)s.", network=rule["network"], time=format_duration(minutes * 60))
                       if minutes else _("%(network)s now blocked until an administrator unblocks it.", network=rule["network"]))


@bp.route("/blocking/ip/check", methods=["POST"])
@admin_required
def ip_check():
    """Lo que pasaría al bloquear o permitir lo que se está escribiendo (el aviso de la caja de añadir, mientras se
    escribe): ``{"lines": [{"tone", "text"}]}`` (``core/blocking/page.check``). POST con el token CSRF en la cabecera: no
    cambia nada. Más vale avisar: si la dirección de quien lo hace está dentro, si choca con otra regla…"""
    kind = "allow" if request.form.get("kind") == "allow" else "ban"
    network = request.form.get("network", "")[:4000]
    if not network.strip():
        return jsonify(lines=[])
    return jsonify(lines=[{"tone": tone, "text": text}
                          for tone, text in blocking_page.check_many(get_db(), network, kind, client_ip())])


@bp.route("/blocking/ip/stats")
@admin_required
def ip_stats():
    """Las estadísticas de una dirección o red (``?network=``) en un periodo (``?period=``: 30 días, 6 meses, 1 año,
    todo), para la ventana que abren los botones de las listas y de Ahora (``admin/blocking.js``; el periodo se cambia
    dentro, renovando solo su contenido): un trozo de página. Solo lee."""
    try:
        data = blocking_page.stats(get_db(), settings(), request.args.get("network", "")[:100],
                           request.args.get("period", "30d"))
    except blocking.IPBanError as exc:
        return exc.message, 400
    return render_template("admin/settings/blocking/_ip_stats.html", stats=data, blk_labels=blocking_page.PAGE_LABELS)


@bp.route("/blocking/account/stats")
@admin_required
def account_stats():
    """Las estadísticas de una cuenta (``?username=``: puede no existir) en un periodo (``?period=``), para la ventana
    que abren los botones de las cuentas de Ahora y de las estadísticas de una dirección: un trozo de página (el mismo
    marco que el de una dirección). Solo lee."""
    username = request.args.get("username", "")
    throttled = next((w for w in throttle().throttled_accounts() if w["username"] == username.strip().lower()), None)
    try:
        data = blocking_page.account_stats(get_db(), settings(), username, request.args.get("period", "30d"), throttled)
    except ValueError:
        return _("Which account?"), 400
    return render_template("admin/settings/blocking/_account_stats.html", stats=data, blk_labels=blocking_page.PAGE_LABELS)


@bp.route("/blocking/ip/<int:rule_id>/delete", methods=["POST"])
@admin_required
def ip_delete(rule_id: int):
    rule = blocking.remove(get_db(), rule_id)
    if not rule:
        return action_done("blocking", "blk-ip-rules")
    # El motivo de desbloquear (lo pide la página), en el detalle: el historial de la dirección lo enseña
    note = request.form.get("note", "").strip()[:200] or None
    audit_event("ip_unbanned" if rule["kind"] == "ban" else "ip_allow_removed", rule["network"],
                detail_of(note=note) if rule["kind"] == "ban" else None)
    if rule["kind"] == "ban" and request.form.get("allow") == "1":    # y a las permitidas: no se vuelve a bloquear
        allow_note = request.form.get("allow_note", "").strip()[:200] or note or ""      # su nota; si no, el motivo
        blocking.allow(get_db(), rule["network"], by=g.user["username"], note=allow_note)
        audit_event("ip_allowed", rule["network"], detail_of(note=allow_note))
        return action_done("blocking", "blk-ip-rules", _("%(network)s unblocked and added to the allow list: it will never "
                                                     "be blocked again.", network=rule["network"]))
    if rule["kind"] == "ban":
        return action_done("blocking", "blk-ip-rules",
                           _("%(network)s unblocked: it can try to sign in again.", network=rule["network"]))
    return action_done("blocking", "blk-ip-allow",
                       _("%(network)s removed from the allow list: it can be blocked again.", network=rule["network"]))


@bp.route("/blocking/ip/<int:rule_id>/review", methods=["POST"])
@admin_required
def ip_review(rule_id: int):
    """«Revisado»: un bloqueo automático deja de estar por revisar (el punto de Direcciones, la cifra de Ahora); sigue
    bloqueado."""
    rule = blocking.review(get_db(), rule_id, by=g.user["username"])
    if not rule:
        return action_done("blocking", "blk-ip-rules")
    audit_event("ip_ban_reviewed", rule["network"])
    return action_done("blocking", "blk-ip-rules", _("%(network)s marked as reviewed: it stays blocked.", network=rule["network"]))


search.action("lock", _l("Block an IP address"), "settings.page", {"page_key":"blocking"}, "blk-ip-rules",
              "ip bloquear ban", order=50)
