"""Personas → Sesiones y tokens, y lo de las sesiones y los tokens en la ficha de un usuario. Tres pestañas:

- **Ahora** (solo datos, ``core/sessions/page.overview``, del periodo elegido): quién está conectado, las sesiones iniciadas
  y los tokens creados, con qué navegador y la última actividad.
- **Sesiones**: las abiertas, seguidas o por persona (``?sessions_view=``), buscadas (``?sessions_q=``) y por páginas
  (``common.people_list``); cada fila se abre con cómo entró y cuándo terminará. Cerrar una, las elegidas, las de una persona,
  las que nadie usa o todas menos la propia.
- **Tokens**: los de API de todos, igual (``?tokens_…=``), con el filtro de para qué son (``?tokens_kind=``) y su ficha, que
  se pide al abrir la fila (la misma que la de un equipo de *VS Code*). De serie, solo los que valen: con
  ``?tokens_ended=1`` («Mostrar revocados y caducados»), también el histórico. Revocar uno, con su motivo; cambiar cuándo
  caduca; dar uno nuevo a una persona, que lo recoge en su perfil, o a una cuenta de servicio (:func:`token_new`).

Las acciones no recargan la página (``common.action_done``); las que también están en la ficha de un usuario vuelven a ella
con ``next``."""
from __future__ import annotations


from datetime import date, timedelta

from flask import abort, flash, g, jsonify, render_template, request, url_for

from .... import changes
from ....core import accounts, apps, people, periods, token_offers, tokens
from ....core import sessions
from ....core.sessions import page as sessions_page
from ....core.permissions import default_role
from ....i18n import _, _l, format_date, ngettext
from ...context import get_db, settings
from ...guards import admin_required, audit_event, require_api_tokens, user_or_404, wants_json
from ... import live, search
from . import bp
from .common import action_done, back, people_list
from ...forms import remembered
from ....clock import iso_ago, iso_in, local_today, parse_iso, zone_of
from ....core.audit.details import detail_of

# Las columnas que ordena el servidor (``th[data-sort-server]``) de cada lista
SESSION_SORTS = {"last_seen_at": lambda s: s["last_seen_at"], "person": lambda s: people.shown_name(s).casefold(),
                 "browser": lambda s: s["browser"].casefold(), "ip": lambda s: s["ip"], "created_at": lambda s: s["created_at"]}
TOKEN_SORTS = {"last_used_at": lambda t: t["last_used_at"], "label": lambda t: t["label"].casefold(),
               "scope": lambda t: tokens.SCOPES.index(t["scope"]), "ip": lambda t: t["last_ip"],
               "created_at": lambda t: t["created_at"], "expires_at": lambda t: t["expires_at"]}
TOKEN_KINDS = ("all", *apps.KIND_LABELS)


def context(cfg: dict) -> dict:
    """Lo que enseñan la franja y las tres pestañas. Las sesiones y los tokens se leen una vez."""
    conn, current_id = get_db(), g.get("session_id")
    open_sessions, every_token = sessions_page.rows(conn, cfg), apps.token_rows(conn, cfg)
    ended = request.args.get("tokens_ended") == "1"
    listed = apps.token_rows(conn, cfg, ended=True) if ended else every_token
    kind = remembered("tokens_kind", "tokens_kind", TOKEN_KINDS, TOKEN_KINDS[0])
    chosen = listed if kind == "all" else [t for t in listed if t["kind"] == kind]
    period = remembered("period", "sessions_period", list(periods.PERIODS), periods.DEFAULT_PERIOD)
    token_counts: dict[int, int] = {}
    for t in every_token:
        token_counts[t["user_id"]] = token_counts.get(t["user_id"], 0) + 1
    day_ago = iso_ago(hours=24)
    return {
        "current_session_id": current_id,
        "session_rows": open_sessions, "session_figures": sessions_page.figures(open_sessions, cfg, current_id),
        "session_list": people_list(open_sessions, "sessions", _session_words, sorts=SESSION_SORTS, sort="last_seen_at", tab="sessions"),
        "sessions_now": sessions_page.overview(conn, cfg, period, open_sessions),
        "session_online_minutes": sessions_page.ONLINE_MINUTES,
        "idle_hours": cfg["session"]["idle_hours"], "max_hours": cfg["session"].get("max_hours") or 0,
        "token_figures": {**apps.token_figures(every_token, cfg),
                          "used_count": sum((t["last_used_at"] or "") >= day_ago for t in every_token)},
        # Los de las cuentas de servicio, el usado hace menos primero (*Ahora*)
        "service_tokens": sorted((t for t in every_token if people.is_service(t)), key=lambda t: t["last_used_at"] or "", reverse=True),
        "token_list": people_list(chosen, "tokens", _token_words, sorts=TOKEN_SORTS, sort="last_used_at", tab="tokens",
                                  **({"tokens_ended": "1"} if ended else {})),
        "token_ended": ended, "token_ended_count": tokens.count_ended(conn),
        "token_kind": kind, "token_kinds": {"all": _("All"), **apps.KIND_LABELS}, "token_count": len(every_token),
        "token_offers": token_offers.waiting(conn), "tokens_enabled": cfg["security"]["api_tokens_enabled"],
        "token_counts": token_counts, "program_labels": apps.PROGRAM_LABELS,
        "source_labels": accounts.source_labels(), "period_labels": periods.PERIOD_LABELS,
        # Se pone al día sola: una sesión que se abre o se cierra, un token nuevo, renovado, revocado, caducado o que se usa
        "live": live.config([changes.SESSIONS, changes.APPS])}


def _session_words(row: dict) -> tuple:
    return row["username"], row["display_name"], row["browser"], row["ip"]


def _token_words(token: dict) -> tuple:
    return token["username"], token["display_name"], token["label"], token["last_ip"], apps.PROGRAM_LABELS[token["program"]]


# --------------------------------------------------------------------------- sesiones

def _close(rows) -> int:
    """Cierra las sesiones de ``rows`` salvo la de quien lo pide; cuántas cerró."""
    closed = 0
    for row in rows:
        if row["id"] != g.get("session_id"):
            sessions.delete(get_db(), row["id"])
            closed += 1
    return closed


def _closed(num: int) -> str:
    return ngettext("%(num)s session closed.", "%(num)s sessions closed.", num)


def _done(tab: str, message: str, ok: bool = True, default: str = ""):
    """La respuesta de una acción: JSON para la página, que renueva sus partes. Sin JavaScript, o desde la ficha de un
    usuario (``next``; ``default``: la suya), el aviso y vuelta a donde se estaba: de serie, la pestaña ``tab``."""
    if wants_json():
        return action_done("sessions", "", message, ok)
    flash(message, "ok" if ok else "error")
    return back(default or url_for("settings.page", page_key="sessions", tab=tab))


@bp.route("/sessions/close-all", methods=["POST"])
@admin_required
def sessions_close_all():
    """Cierra todas las sesiones salvo la del admin que lo pide."""
    closed = _close(sessions.list_all(get_db()))
    audit_event("sessions_closed", "*", detail_of(count=closed))
    return _done("sessions", _closed(closed))


@bp.route("/sessions/close-selected", methods=["POST"])
@admin_required
def sessions_close_selected():
    """Cierra las sesiones marcadas en la lista (nunca la del admin que lo pide)."""
    closed = _close(row for row in (sessions.get(get_db(), session_id) for session_id in set(request.form.getlist("session_ids")))
                    if row is not None)
    if not closed:
        return _done("sessions", _("Select at least one session."), ok=False)
    audit_event("sessions_closed", "*", detail_of(count=closed, kind="selected"))
    return _done("sessions", _closed(closed))


@bp.route("/sessions/close-idle", methods=["POST"])
@admin_required
def sessions_close_idle():
    """Cierra las sesiones sin actividad desde hace más de las horas elegidas."""
    hours = request.form.get("hours", type=int)
    if hours not in sessions_page.IDLE_CHOICES:
        abort(400)
    before = iso_ago(hours=hours)
    closed = _close(row for row in sessions.list_all(get_db()) if row["last_seen_at"] < before)
    audit_event("sessions_closed", "*", detail_of(count=closed, kind="idle", hours=hours))
    return _done("sessions", _closed(closed))


@bp.route("/sessions/<session_id>/close", methods=["POST"])
@admin_required
def session_close(session_id: str):
    row = sessions.get(get_db(), session_id)
    if row is not None:
        sessions.delete(get_db(), session_id)
        user = people.get_by_id(get_db(), row["user_id"])
        audit_event("session_closed", user["username"] if user else None, detail_of(session_ip=row["ip"]))
    return _done("sessions", _("Session closed.") if row is not None else _("That session was already closed."))


@bp.route("/sessions/user/<user_uid>/close", methods=["POST"])
@admin_required
def user_sessions_close(user_uid: str):
    user = user_or_404(user_uid)
    keep = g.get("session_id") if user["id"] == g.user["id"] else None
    closed = sessions.delete_for_user(get_db(), user["id"], keep_session_id=keep)
    audit_event("sessions_closed", user["username"], detail_of(count=closed))
    return _done("sessions", _closed(closed), default=url_for("admin.user_edit", user_uid=user_uid))


@bp.get("/sessions/tokens/<int:token_id>")
@admin_required
def token_detail(token_id: int):
    """La ficha de un token (al abrir su fila en *Tokens*, o la de su equipo en *VS Code → Conexión*: tables.js la pide y la
    pone debajo): desde qué direcciones, lo que hizo, las carpetas, su historia, lo último que hizo y, si
    terminó, cuándo, quién y por qué (``apps.token_detail``)."""
    found = apps.token_row(get_db(), settings(), token_id)
    if found is None:
        abort(404)
    return render_template("admin/settings/_token_detail.html", token=found, info=apps.token_detail(get_db(), found),
                           op_labels=apps.OP_LABELS)


@bp.route("/sessions/tokens/<int:token_id>/expiry", methods=["GET", "POST"])
@admin_required
def token_expiry(token_id: int):
    """Cambiar cuándo caduca un token que vale y si su dueño puede cambiarlo al renovarlo (``tokens.change_expiry``). En la
    ventana de admin/form-modal.js (``?fragment=form`` y JSON); sin JavaScript, en su página. ``extend``: uno de los plazos
    de un clic (el desplegable de cada fila: ``tokens.extensions``)."""
    cfg, conn = settings(), get_db()
    token, error = tokens.get_by_id(conn, token_id), None
    if token is None:
        abort(404)
    if request.method == "POST":
        choice, extend = request.form.get("expires_in", "keep"), request.form.get("extend", "")
        try:
            on = _day(request.form.get("expires_on")) if choice == "date" else None
            detail = tokens.change_expiry(conn, token, cfg, on=on, days=int(choice) if choice.isdigit() else None,
                                          more=int(extend) if extend.isdigit() else None,
                                          locked=None if extend else "expiry_locked" in request.form, note=request.form.get("note", ""))
        except tokens.TokenError as exc:
            if wants_json():
                return jsonify(error=exc.message), 400
            error = exc
        else:
            if detail:
                audit_event("api_token_expiry_changed", token["username"], detail, target_uid=token["user_uid"])
            if extend:
                until = tokens.get_by_id(conn, token_id)["expires_at"]
                return _done("tokens", _("The token «%(name)s» now lasts until %(day)s.", name=token["label"], day=format_date(until, "medium"))
                             if until else _("The token «%(name)s» no longer expires.", name=token["label"]))
            return _done("tokens", _("Expiry of the token «%(name)s» changed.", name=token["label"]) if detail
                         else _("Nothing changed in the token «%(name)s».", name=token["label"]))
    max_days = cfg["security"]["api_token_max_days"]
    if error is None and not tokens.valid(token, max_days):
        abort(404)
    latest = tokens.latest_expiry(token, max_days)
    context = {"token": apps.token_row(conn, cfg, token_id), "form": request.form, "note_length": tokens.NOTE_LENGTH,
               "choices": [(days, iso_in(days=days) if days else None) for days in tokens.expiry_days(token, max_days)],
               "today": local_today(cfg).isoformat(),
               "last_day": parse_iso(latest).astimezone(zone_of(cfg)).date().isoformat() if latest else ""}
    if request.args.get("fragment") == "form":
        return render_template("admin/settings/sessions/_expiry_form.html", modal=True, **context)
    return render_template("admin/settings/sessions/expiry.html", error=error, **context), 400 if error else 200


PEOPLE_FOUND = 50                 # las personas que salen en la lista de «Persona»; para las demás, se escribe


@bp.route("/sessions/tokens/new", methods=["GET", "POST"])
@admin_required
def token_new():
    """Dar un token de API (``token_offers.give``): a una persona, que lo recoge en su perfil y es la única que ve el secreto, o a
    una cuenta de servicio, nueva o que ya existe, y entonces el secreto se enseña aquí, una vez. ``?user_uid=``: a esa cuenta
    (desde su ficha). En la ventana de admin/form-modal.js o, sin JavaScript, en su página."""
    require_api_tokens()
    cfg, conn, form, error = settings(), get_db(), request.form, None
    fixed = user_or_404(request.values["user_uid"]) if request.values.get("user_uid") else None
    if request.method == "POST":
        try:
            owner, given = _give(conn, cfg, form, fixed)
        except (tokens.TokenError, accounts.AccountError) as exc:
            if wants_json():
                return jsonify(error=exc.message), 400
            error = exc
        else:
            if not given.secret:
                message = _("%(name)s has a token to pick up in My profile.", name=people.shown_name(owner))
                return _done("tokens", message)
            shown = {"error": None, "secret": given.secret, "owner": owner, "token": tokens.get_by_id(conn, given.id)}
            if wants_json():
                return jsonify(ok=True, html=render_template("admin/settings/sessions/_new_token_secret.html", modal=True, **shown))
            return render_template("admin/settings/sessions/new_token.html", **shown)
    max_days = cfg["security"]["api_token_max_days"]
    context = {"secret": "", "owner": fixed, "form": form, "note_length": tokens.NOTE_LENGTH, "label_length": tokens.LABEL_LENGTH,
               "is_service": fixed is not None and people.is_service(fixed),
               "services": people.list_all(conn, enabled=True, source=people.SERVICE), "role": form.get("role") or default_role(cfg),
               "scopes": tokens.scopes_for(cfg["security"]["api_token_max_scope"]), "offer_days": token_offers.OFFER_DAYS,
               "choices": [(days, iso_in(days=days) if days else None) for days in tokens.allowed_days(max_days)],
               "today": local_today(cfg).isoformat(),
               "last_day": (local_today(cfg) + timedelta(days=max_days)).isoformat() if max_days else ""}
    if request.args.get("fragment") == "form":
        return render_template("admin/settings/sessions/_new_token_form.html", modal=True, **context)
    return render_template("admin/settings/sessions/new_token.html", error=error, **context), 400 if error else 200


def _give(conn, cfg: dict, form, fixed):
    """La cuenta y lo que se le dio (``token_offers.Given``), con su auditoría. Una cuenta de servicio nueva solo se crea si el
    token vale."""
    choice = form.get("expires_in", "")
    on = _day(form.get("expires_on")) if choice == "date" else None
    wanted = {"label": form.get("label", ""), "scope": form.get("scope", "read"), "days": int(choice) if choice.isdigit() else None, "on": on}
    owner = fixed or _owner(conn, form)
    if owner is None:
        tokens.check_new(conn, None, cfg, label=wanted["label"], scope=wanted["scope"], limited=False)
        tokens.new_expiry(cfg, days=wanted["days"], on=on)
        role = form.get("role") or default_role(cfg)
        owner = people.get_by_id(conn, accounts.create_service_account(conn, label=form.get("account_label", ""), role=role, cfg=cfg))
        audit_event("user_created", owner["username"], detail_of(source=people.SERVICE, role=role))
    given = token_offers.give(conn, owner, cfg, locked="expiry_locked" in form, note=form.get("note", ""), **wanted)
    action, target, detail = given.audit
    audit_event(action, target, detail, target_uid=owner["uid"])
    return owner, given


def _owner(conn, form):
    """Para quién es, según el formulario; ``None``: una cuenta de servicio nueva."""
    if form.get("owner_kind") == "service":
        uid = form.get("account_uid", "")
        if uid in ("", "new"):
            return None
        found = people.get_by_uid(conn, uid)
        if found is None or not people.is_service(found):
            raise tokens.TokenError(_("Choose the service account."), form_field="account_uid")
        return found
    name = form.get("username", "").strip()
    found = people.get_by_username(conn, name) if name else None
    if found is None:
        raise tokens.TokenError(_("The user %(name)s does not exist.", name=repr(name)) if name else _("Choose the person."), form_field="username")
    return found


@bp.route("/sessions/tokens/people", methods=["POST"])
@admin_required
def token_people():
    """El buscador de «Persona» de un token nuevo (``admin/suggest.js``; lo buscado en el cuerpo, nunca en la dirección): las cuentas
    activas que no son de servicio; sin nada escrito, todas."""
    text = str((request.get_json(silent=True) or {}).get("q") or "")[:100].strip()
    found = [people.choice(u) for u in people.search(get_db(), text) if u["enabled"] and not people.is_service(u)]
    return jsonify(items=[{"value": c["username"], **{k: c[k] for k in ("label", "detail", "initials")}} for c in found[:PEOPLE_FOUND]],
                   more_count=max(0, len(found) - PEOPLE_FOUND))


@bp.route("/sessions/tokens/offers/<int:offer_id>/withdraw", methods=["POST"])
@admin_required
def token_offer_withdraw(offer_id: int):
    """Retira un token que su dueño todavía no ha recogido."""
    row = token_offers.get_by_id(get_db(), offer_id)
    detail = token_offers.withdraw(get_db(), row, reason="admin") if row is not None else None
    if detail:
        audit_event("api_token_offer_withdrawn", row["username"], detail, target_uid=row["user_uid"])
    return _done("tokens", _("Token «%(name)s» withdrawn.", name=row["label"]) if detail else _("That token was already picked up or withdrawn."))


def _day(text: str | None) -> date:
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        raise tokens.TokenError(_("Choose the day."), form_field="expires_on") from None


def _set_token_enabled(token_id: int, enabled: bool):
    """Deja en pausa un token, o lo activa otra vez (``tokens.set_enabled``)."""
    conn, token = get_db(), tokens.get_by_id(get_db(), token_id)
    if token is None:
        abort(404)
    try:
        detail = tokens.set_enabled(conn, token, enabled, max_days=settings()["security"]["api_token_max_days"], note=request.form.get("note", ""))
    except tokens.TokenError as exc:
        return _done("tokens", exc.message, ok=False)
    if detail:
        audit_event("api_token_enabled" if enabled else "api_token_disabled", token["username"], detail, target_uid=token["user_uid"])
    return _done("tokens", _("Token «%(name)s» enabled: it works again.", name=token["label"]) if enabled
                 else _("Token «%(name)s» disabled: it does not work until it is enabled again.", name=token["label"]))


@bp.route("/sessions/tokens/<int:token_id>/disable", methods=["POST"])
@admin_required
def token_disable(token_id: int):
    return _set_token_enabled(token_id, False)


@bp.route("/sessions/tokens/<int:token_id>/enable", methods=["POST"])
@admin_required
def token_enable(token_id: int):
    return _set_token_enabled(token_id, True)


@bp.route("/sessions/user/<user_uid>/tokens/<int:token_id>/revoke", methods=["POST"])
@admin_required
def user_token_revoke(user_uid: str, token_id: int):
    user = user_or_404(user_uid)
    token = tokens.get_by_id(get_db(), token_id)
    if token is None or token["user_id"] != user["id"]:
        abort(404)
    if detail := tokens.revoke(get_db(), token, actor=g.user, note=request.form.get("note", "")):
        audit_event("api_token_revoked", user["username"], detail, target_uid=user["uid"])
    return _done("tokens", _("Token «%(name)s» revoked.", name=token["label"]), default=url_for("admin.user_edit", user_uid=user_uid))


search.action("logout", _l("Close all sessions"), "settings.page", {"page_key":"sessions"},
              words="sesiones cerrar todas logout", order=80)
