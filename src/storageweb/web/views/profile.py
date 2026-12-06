"""Perfil del usuario: datos personales, idioma, tema, contraseña, sesiones y tokens de API."""
from __future__ import annotations

import secrets
import time

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, session, url_for

from ... import changes
from ...clock import file_stamp
from ...core import activity, links, mfa, notify, quota, storage, tokens
from ...core.permissions import is_admin, permissions_for
from ...core.accounts import source_labels, stores_password
from ...core import audit
from ...core import people
from ...core import sessions
from ...i18n import LOCALES, _, _l, format_size, locale_display_name, ngettext
from ...i18n import normalize as normalize_locale
from ...settings.defaults import THEMES
from ...core.notify import delivery
from ...core.notify.channels import PERSONAL_CHANNELS, personal_channels
from ...core.notify.events import CHANNEL_LABELS, TOPICS
from ...providers import local, telegram
from .. import live
from ..context import external_url, get_db, runtime, settings
from ..downloads import attachment
from ..forms import choice, page_of, per_page, query_arg, remembered
from ..guards import (audit_event, client_ip, login_required, require_api_tokens, safe_next, user_or_404,
                      wants_json)
from . import mfa as mfa_views
from .mfa.profile import _proved as mfa_proved
from .links import listing_context as link_listing

bp = Blueprint("profile", __name__)

THEME_LABELS = {"system": _l("System"), "light": _l("Light"), "dark": _l("Dark")}
THEME_ICONS = {"system": "monitor", "light": "sun", "dark": "moon"}


def normalize_theme(value: str | None) -> str | None:
    return value if value in THEMES else None


def current_theme() -> str:
    """Tema de la petición: el del usuario, el elegido en la sesión o el de serie (``default_theme``, Sistema →
    General)."""
    user = g.get("user")
    return (normalize_theme(user["theme"]) if user is not None else None) \
        or normalize_theme(session.get("theme")) or normalize_theme(settings().get("default_theme")) or "system"


def _audit(action: str, detail: str | None = None) -> None:
    audit.log(get_db(), action, g.user["username"], username=g.user["username"], ip=client_ip(), detail=detail)


@bp.route("/theme", methods=["POST"])
def change_theme():
    """Cambio rápido de tema desde el menú (también antes de iniciar sesión)."""
    theme = normalize_theme(request.form.get("theme"))
    if theme:
        session["theme"] = theme
        if g.get("user") is not None:
            people.update(get_db(), g.user["id"], theme=theme)
        audit_event("preference_changed", None, f"theme={theme}")
    return redirect(safe_next(request.form.get("next")))


# Secciones de «Mi perfil» (submenú lateral, como las zonas de la administración): clave, título y descripción
SECTIONS = (
    ("account", _l("Account"), _l("Your name, your email and how the application looks.")),
    ("security", _l("Security"), _l("How you sign in and where you have a session open.")),
    ("tokens", _l("API tokens"), _l("To use your files from scripts and programs without your password.")),
    ("drive", _l("Network drive"),
     _l("Your folders as a drive in the file explorer (Windows, macOS, Linux) or with rclone, Cyberduck or WinSCP.")),
    ("space", _l("Space"), _l("What your personal folder takes up.")),
    ("links", _l("Share links"), _l("What you have shared with people outside: copy a link again or stop sharing.")),
    ("activity", _l("My activity"), _l("What you have done in StorageWeb: files, links and your account. Only you see it.")),
    ("notifications", _l("Notifications"),
     _l("What you get by email or Telegram about your things: files received, links, sign-ins and the security of "
        "your account.")),
)


def _visible_sections(cfg, home_quota, home_space) -> list[str]:
    sec = cfg["security"]
    shown = {"account", "security"}
    if sec["api_tokens"]:
        shown.add("tokens")
    if sec["webdav"] and (sec["api_tokens"] or sec["webdav_passwords"]):
        shown.add("drive")
    if home_quota or home_space:
        shown.add("space")
    if links.enabled(cfg) and ("share" in permissions_for(g.user, cfg) or links.for_user(get_db(), g.user)):
        shown.add("links")
    if notify.offered(cfg):
        shown.add("notifications")
    if cfg["audit"]["own_activity"]:
        shown.add("activity")
    return [key for key, _label, _desc in SECTIONS if key in shown]


def section_url(section: str) -> str:
    if section == "account":
        return url_for("profile.profile")
    if section == "activity":                 # su propia ruta: el paginador construye sus enlaces con ella
        return url_for("profile.activity_view")
    return url_for("profile.section", section=section)


def _render(section: str):
    user, cfg = g.user, settings()
    home = storage.available_roots(user, cfg)[0]
    home_quota, home_space = quota.status(home), storage.space_of(home)
    visible = _visible_sections(cfg, home_quota, home_space)
    if section not in visible:
        abort(404)
    labels = {key: (label, desc) for key, label, desc in SECTIONS}
    context = dict(
        user=user, section=section, section_label=labels[section][0], section_description=labels[section][1],
        sections=[(key, labels[key][0], section_url(key)) for key in visible],
        editable=stores_password(user["source"]), own_password=stores_password(user["source"]),
        SOURCE_LABELS=source_labels(), tokens_enabled=cfg["security"]["api_tokens"],
        webdav="drive" in visible, webdav_passwords=cfg["security"]["webdav_passwords"])
    if section == "account":
        context.update(locales=[(code, locale_display_name(code)) for code in LOCALES],
                       themes=[(code, THEME_LABELS[code]) for code in THEMES],
                       user_locale=normalize_locale(user["locale"]) or "",
                       user_theme=normalize_theme(user["theme"]) or "system")
    elif section == "security":
        context.update(my_sessions=sessions.list_all(get_db(), user["id"]), current_sid=g.get("session_id"),
                       mfa_applies=mfa.applies(user), mfa=mfa.status(get_db(), user),
                       mfa_required=mfa.required(cfg, user), passkeys_on=mfa_views.passkeys_available(),
                       passwordless=mfa.passwordless_on(cfg) and mfa.passwordless_allowed(cfg, user),
                       mfa_unlocked=mfa_views.proof_ok(user), mfa_proof_minutes=mfa_views.PROOF_SECONDS // 60)
    elif section == "tokens":
        context.update(my_tokens=tokens.list_for_user(get_db(), user["id"]),
                       new_token=session.pop("new_token", None),
                       SCOPE_LABELS=tokens.SCOPE_LABELS,
                       scopes={k: v for k, v in tokens.SCOPE_LABELS.items()
                               if k in tokens.scopes_for(cfg["security"]["api_token_max_scope"])
                               or (k == "admin" and is_admin(user) and cfg["security"]["admin_tokens"])},
                       # Crear o rotar uno personal pide la verificación en dos pasos (security.api_token_mfa)
                       personal_token_proof=cfg["security"]["api_token_mfa"] and mfa.enrolled(get_db(), user)
                       and not mfa_views.proof_ok(user),
                       tokens_per_user=cfg["security"]["api_tokens_per_user"],
                       admin_token_days=tokens.admin_max_days(cfg["security"]["api_token_max_days"]),
                       admin_token_proof=is_admin(user) and cfg["security"]["admin_tokens"]
                       and mfa.enrolled(get_db(), user) and not mfa_views.proof_ok(user),
                       admin_token_code=mfa.has_totp(get_db(), user),
                       api_explorer=cfg["security"]["api_explorer"],
                       EXPIRY_DAYS=tokens.allowed_days(cfg["security"]["api_token_max_days"]),
                       token_max_days=cfg["security"]["api_token_max_days"])
    elif section == "drive":
        context.update(webdav_url=external_url("dav.root"), mfa_blocks_password=bool(mfa.needed(get_db(), cfg, user)))
    elif section == "space":
        context.update(home_quota=home_quota, home_space=home_space)
    elif section == "notifications":
        offered = notify.offered(cfg)
        context.update(notify_topics=[(key, label, [e for e in offered if e.topic == key])
                                      for key, label in TOPICS.items() if any(e.topic == key for e in offered)],
                       notify_choice={e.key: notify.channels_of(user, e.key) for e in offered},
                       notify_channels=personal_channels(cfg), notify_via=notify.via(user),
                       notify_reach={c: notify.reachable(user, c) for c in personal_channels(cfg)},
                       channel_labels=CHANNEL_LABELS, telegram_link=_telegram_pending())
    elif section == "links":
        key = runtime().secrets_key
        labels = {r["name"]: str(r["label"]) for r in storage.available_roots(user, cfg)}
        rows = [{**dict(row), "state": links.state(row), "folder": labels.get(row["root"], row["root"]),
                 "url": (lambda t: external_url("links.public", token=t) if t else "")(links.token_of(row, key))}
                for row in links.for_user(get_db(), user)]
        # Filtro: activos de entrada; «borrados» son los que ya no existen y solo conservan su historial
        shown, extra = link_listing(rows, "links_show", user["id"])
        context.update(my_links=shown, **extra)
    elif section == "activity":
        context.update(_activity_context(user, cfg))
    return render_template("profile.html", **context)


def _activity_filters() -> tuple[str, str, str]:
    """Los filtros de «Mi actividad»: tipo, periodo y lo buscado (los mismos para la página y para exportar)."""
    return (choice("kind", activity.KINDS, "all"), choice("period", activity.PERIODS, "30"), query_arg())


def _activity_detail(items: list[dict]) -> dict:
    """Lo que enseña el diálogo de cada entrada (static/js/activity.js), por su id."""
    detail = {}
    for e in items:
        # Lo borrado ya no está en esa carpeta: abrirla no lleva a nada (si está en la papelera, el botón de la papelera)
        folder_url = (url_for("files.browse", root=e["root"], sub=e["folder"])
                      if e["root"] and e["kind"] != "account" and not e["gone"] else "")
        detail[e["id"]] = {"text": activity.plain(e), "note": activity.note(e), "icon": e["icon"], "tone": e["tone"],
                           "ts": e["ts"], "where": e["where"], "folder_url": folder_url,
                           "via": str(activity.VIA_LABELS.get(e["via"], e["via"])),
                           "ip": "" if e["by"] == "admin" else e["ip"],
                           "size": format_size(e["size"]) if e["size"] is not None else "",
                           "trash_url": url_for("trash.index", q=e["name"]) if e["to_trash"] else "",
                           "hint": e["hint"]}
    return detail


def _timeline_part(conn, cfg, user, kind: str, period: str, query: str, offset: int) -> dict:
    """Un trozo de la línea de tiempo: los días, los datos del detalle de lo que trae y la dirección del siguiente."""
    groups, following = activity.timeline(conn, cfg, user, kind, period, query, offset)
    items = [i for g in groups for i in g["run"]]
    more = (url_for("profile.activity_view", view="timeline", kind=kind, period=period, q=query or None,
                    offset=following, part=1) if following is not None else "")
    return {"activity_days": activity.days(groups, cfg), "activity_detail": _activity_detail(items),
            "activity_more": more}


def _activity_context(user, cfg) -> dict:
    """«Mi actividad»: la cabecera (la semana y la cuenta), los filtros con cuántas hay de cada tipo y lo de la vista:
    una página de la tabla o el primer trozo de la línea de tiempo (por días, lo seguido junto; «Mostrar más»)."""
    conn = get_db()
    view = remembered("view", "activity_view", activity.VIEWS, "table")
    kind, period, query = _activity_filters()
    counts = {k: activity.count(conn, cfg, user, k, period, query) for k in activity.KINDS}
    context = {"activity_view": view, "activity_kind": kind, "activity_period": period, "activity_query": query,
               "activity_counts": counts, "activity_summary": activity.summary(conn, cfg, user),
               "activity_exporters": activity.EXPORTERS, "KIND_LABELS": activity.KIND_LABELS,
               "PERIOD_LABELS": activity.PERIOD_LABELS, "VIA_LABELS": activity.VIA_LABELS,
               "retention_days": cfg["maintenance"]["audit_retention_days"],
               "live": live.config([changes.activity_of(user["uid"])])}
    if view == "timeline":
        context.update(_timeline_part(conn, cfg, user, kind, period, query, 0), activity_items=counts[kind] > 0)
        return context
    size, sizes = per_page("activity_per_page")
    page, pages = page_of(counts[kind], size)
    # Va por páginas: ordena el servidor (?sort=&order=, las cabeceras de la tabla: tables.js)
    sort = choice("sort", activity.SORTS, "ts")
    order = choice("order", ("asc", "desc"), "desc" if sort == "ts" else "asc")
    items = activity.entries(conn, cfg, user, kind, period, query, limit=size, offset=(page - 1) * size, sort=sort,
                             descending=order == "desc")
    context.update(activity_items=items, activity_detail=_activity_detail(items), activity_page=page,
                   activity_pages=pages, activity_size=size, activity_sizes=sizes, activity_sort=sort,
                   activity_order=order)
    return context


@bp.route("/profile/activity")
@login_required
def activity_view():
    """«Mi actividad»: lo de la persona, sacado de la auditoría (core/activity). Con ``?part=1&offset=N``, solo el
    trozo siguiente de la línea de tiempo («Mostrar más», static/js/activity.js)."""
    if request.args.get("part"):
        cfg = settings()
        if not cfg["audit"]["own_activity"]:
            abort(404)
        kind, period, query = _activity_filters()
        offset = max(0, min(request.args.get("offset", 0, type=int), 10_000_000))
        return render_template("_activity_timeline.html", **_timeline_part(get_db(), cfg, g.user, kind, period, query,
                                                                             offset), VIA_LABELS=activity.VIA_LABELS)
    return _render("activity")


@bp.route("/profile/activity/export")
@login_required
def activity_export():
    """Exportar «Mi actividad» con los filtros que tenga puestos, en uno de los formatos (``activity.EXPORTERS``)."""
    cfg = settings()
    if not cfg["audit"]["own_activity"]:
        abort(404)
    fmt = request.args.get("format", "csv")
    if fmt not in activity.EXPORTERS:
        abort(404)
    kind, period, query = _activity_filters()
    body, exporter, count = activity.export(get_db(), cfg, g.user, fmt, kind, period, query)
    audit_event("activity_exported", None, f"{fmt} {count}")
    return attachment(body, exporter.mimetype, f"mi-actividad-{file_stamp()}.{exporter.extension}")


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    """Sección «Cuenta»: nombre, email, idioma y tema."""
    user = g.user
    if request.method == "POST":
        fields = {}
        raw_locale = request.form.get("locale")
        locale = normalize_locale(raw_locale)
        theme = normalize_theme(request.form.get("theme"))
        if locale:
            fields["locale"] = locale
            session["locale"] = locale
        elif raw_locale == "":  # «Idioma del navegador»: se olvida la preferencia
            fields["locale"] = None
            session.pop("locale", None)
        if theme:
            fields["theme"] = theme
            session["theme"] = theme
        if stores_password(user["source"]):  # en Entra/PAM los datos personales vienen del origen
            fields["display_name"] = request.form.get("display_name", "").strip()[:200] or None
            fields["email"] = request.form.get("email", "").strip()[:200] or None
        people.update(get_db(), user["id"], **fields)
        _audit("profile_updated", ", ".join(sorted(fields)))
        flash(_("Profile saved."), "info")
        return redirect(url_for("profile.profile"))
    return _render("account")


@bp.route("/profile/<any(security, tokens, drive, space, links, notifications):section>")
@login_required
def section(section: str):
    return _render(section)


@bp.route("/profile/notifications", methods=["POST"])
@login_required
def notifications_save():
    """Los avisos personales que la persona quiere (de los que se ofrecen; lo demás no cambia) y por dónde."""
    cfg = settings()
    offered = notify.offered(cfg)
    if not offered:
        abort(404)
    # Solo cambian los canales que la página enseña marcables (ofrecidos y con dirección / vinculado); los demás
    # quedan como estaban (sin dirección todavía, o con Telegram apagado por el administrador, no llegan)
    shown = [c for c in personal_channels(cfg) if notify.reachable(g.user, c)]

    def picked(key: str) -> list[str]:
        kept = [c for c in notify.channels_of(g.user, key) if c not in shown]
        found = kept + [c for c in shown if request.form.get(f"n_{key}_{c}") == "on"]
        return [c for c in PERSONAL_CHANNELS if c in found]
    chosen = {**notify.choices(g.user), **{e.key: picked(e.key) for e in offered}}
    channels = [c for c in notify.via(g.user) if c not in shown]
    channels += [c for c in shown if request.form.get(f"via_{c}") == "on"]
    notify.save_choices(get_db(), g.user, chosen, channels)
    # Por canal, los avisos que llegan por él (y los canales encendidos): pares con espacios, que se leen en la
    # tabla de la auditoría y su modal los enseña uno por línea
    by_channel = {c: [k for k, v in sorted(chosen.items()) if c in v] for c in PERSONAL_CHANNELS}
    audit_event("preference_changed", None, " ".join(
        [f"{c}={','.join(keys) or '-'}" for c, keys in by_channel.items()] + ["via=" + (",".join(channels) or "-")]))
    flash(_("Notifications saved."), "info")
    return redirect(url_for("profile.section", section="notifications"))


TEST_EVERY = 15             # segundos entre dos pruebas de la misma persona (no es para llenar su buzón)


@bp.route("/profile/notifications/test", methods=["POST"])
@login_required
def notifications_test():
    """*Enviar una prueba*: un aviso de prueba a la persona por donde le llegan los suyos (lo guardado), sin la
    cola, y dice cómo fue sin recargar la página (JSON para ``form[data-quiet]``)."""
    from ..background import notify_links  # noqa: PLC0415 (background importa las vistas)
    cfg = settings()
    if not notify.offered(cfg):
        abort(404)
    if time.time() - session.get("notify_test_at", 0) < TEST_EVERY:
        return _answer(_("Wait a few seconds before sending another one."), False)
    session["notify_test_at"] = time.time()
    only = request.form.get("channel") or None          # la prueba de una ficha: solo ese canal
    if only is not None and only not in personal_channels(cfg):
        abort(404)
    try:
        done = delivery.test_personal(get_db(), cfg, g.user, notify_links(current_app, cfg),
                                      key=runtime().secrets_key, only=only)
    except notify.NotifyError as exc:
        return _answer(str(exc), False)
    labels = {"email": _("By email"), "telegram": _("By Telegram")}
    audit_event("notification_test", "profile", " ".join(
        f"{channel}=" + ("ok" if ok else f"error: {text}") for channel, text, ok in done)[:300])
    # Una línea por canal: adónde fue (por Telegram, «tu Telegram»: el número de su chat no le dice nada) o el motivo
    points = [{"label": labels[c] + ":", "ok": ok,
               "text": (_("your Telegram") if c == "telegram" else text) if ok else text} for c, text, ok in done]
    headline = (_("Test notification sent.") if all(ok for _c, _t, ok in done) else
                _("The test notification could not be sent everywhere."))
    return _answer(headline, any(ok for _c, _t, ok in done), points)


def _answer(message: str, ok: bool, points: list[dict] | None = None):
    """La respuesta de una acción de la página (no se recarga): JSON para ``form[data-quiet]`` (``points``, una línea
    por canal bajo el titular); sin JavaScript, el aviso y vuelta a la sección."""
    if wants_json():
        return jsonify(ok=ok, message=message, points=points or [])
    flash(" ".join([message] + [f"{p['label']} {p['text']}." for p in points or []]), "info" if ok else "error")
    return redirect(url_for("profile.section", section="notifications"))


# --------------------------------------------------------------------------- Telegram de cada persona

LINK_SECONDS = 600          # el código de «Vincular Telegram» vale diez minutos
LINK_KEY = "telegram_link"


def _bot_token() -> str | None:
    """El token del bot si los avisos personales pueden ir por Telegram; si no, ``None``."""
    cfg = settings()
    return cfg["notifications"]["telegram"]["token"] if "telegram" in personal_channels(cfg) else None


def _telegram_pending() -> dict | None:
    """El vínculo que se está haciendo (en la sesión): ``{code, url, until}``; ``None`` si no hay o caducó."""
    found = session.get(LINK_KEY)
    if not found or found.get("user") != g.user["id"] or time.time() > found.get("until", 0):
        return None
    return found


@bp.route("/profile/telegram/link", methods=["POST"])
@login_required
def telegram_link():
    """Empieza a vincular el Telegram de la persona: un código de un solo uso (diez minutos) y el enlace al bot,
    ``t.me/<bot>?start=<código>``; al pulsar *Iniciar* allí, :func:`telegram_poll` lo encuentra."""
    token = _bot_token()
    if not token:
        abort(404)
    back = url_for("profile.section", section="notifications")
    try:
        bot = telegram.me(token)
    except telegram.TelegramError as exc:
        flash(_("Telegram did not answer: %(error)s", error=exc), "error")
        return redirect(back)
    code = secrets.token_urlsafe(16)
    session[LINK_KEY] = {"user": g.user["id"], "code": code, "until": time.time() + LINK_SECONDS,
                         "url": telegram.start_link(bot["username"], code), "bot": bot["username"]}
    return redirect(back)


@bp.route("/profile/telegram/poll", methods=["POST"])
@login_required
def telegram_poll():
    """¿Ya pulsó *Iniciar* en el bot? Busca su ``/start <código>`` y, si está, guarda su chat (y el bot se lo
    confirma). JSON para la página (que pregunta sola); sin JavaScript, el botón «Ya lo he pulsado»."""
    token, pending = _bot_token(), _telegram_pending()
    back = url_for("profile.section", section="notifications")

    def answer(status: str, message: str = "", ok: bool = True):
        if wants_json():
            return jsonify(status=status, message=message)
        if message:
            flash(message, "info" if ok else "error")
        return redirect(back)
    if not token or not pending:
        session.pop(LINK_KEY, None)
        return answer("expired", _("The link expired: start again with «Link Telegram»."), False)
    try:
        found = telegram.start_code(token, pending["code"])
    except telegram.TelegramError as exc:
        return answer("error", _("Telegram did not answer: %(error)s", error=exc), False)
    if not found:
        return answer("pending", "" if wants_json() else _("Telegram has not told yet that you pressed Start: "
                                                           "press it in the bot and try again."))
    session.pop(LINK_KEY, None)
    people.update(get_db(), g.user["id"], telegram_chat=found["id"])
    audit_event("telegram_linked", None, found["name"][:100])
    try:
        telegram.send(token, [found["id"]], [_("This Telegram is linked to %(app)s (%(user)s): your personal notices "
                                               "will arrive here.", app=settings()["app_name"],
                                               user=g.user["username"])])
    except telegram.TelegramError:
        pass                                    # vinculado igual: la confirmación es un detalle
    return answer("linked", _("Telegram linked: %(name)s.", name=found["name"] or found["id"]))


@bp.route("/profile/telegram/cancel", methods=["POST"])
@login_required
def telegram_cancel():
    session.pop(LINK_KEY, None)
    return redirect(url_for("profile.section", section="notifications"))


@bp.route("/profile/telegram/unlink", methods=["POST"])
@login_required
def telegram_unlink():
    """Desvincula el Telegram de la persona: sus avisos personales dejan de ir allí."""
    if g.user["telegram_chat"]:
        people.update(get_db(), g.user["id"], telegram_chat=None)
        audit_event("telegram_unlinked")
        flash(_("Telegram unlinked: your personal notices no longer go there."), "info")
    return redirect(url_for("profile.section", section="notifications"))


def _password_owner() -> str:
    """El nombre de usuario de quien tendrá la contraseña que se comprueba o se genera: el propio o, para un
    administrador, el de ``user`` (el modal de *Cambiar contraseña* de otra cuenta) o ``username`` (el alta de una
    cuenta que aún no existe): la regla del nombre de usuario es la de esa persona."""
    uid = request.form.get("user", "")
    name = request.form.get("username")
    if (uid and uid != g.user["uid"]) or name is not None:
        if not is_admin(g.user):
            abort(403)
        return user_or_404(uid)["username"] if uid else name.strip()[:200]
    return g.user["username"]


@bp.route("/profile/password/check", methods=["POST"])
@login_required
def password_check():
    """El medidor de las páginas de contraseña nueva (static/js/password-meter.js): la fortaleza (0–4) y cada regla de
    las que se aplicarán al guardar, para lo escrito. La de las filtraciones no (iría a internet en cada tecla): se
    dice que se comprueba al guardar. No guarda nada ni la apunta en ningún sitio."""
    password = request.form.get("password", "")[:local.MAX_PASSWORD_LENGTH * 8]
    owner = _password_owner()
    rules = local.rules(settings())
    results = list(local.checks(password, username=owner, **{**rules, "breach_check": False}))
    if rules["breach_check"]:
        results.append({"key": "breach", "label": _("Does not appear in known data breaches"), "ok": None,
                        "message": _("It is checked when saving.")})
    return jsonify(**local.verdict(password, results), checks=results)


@bp.route("/profile/password/generate", methods=["POST"])
@login_required
def password_generate():
    """Una contraseña aleatoria que cumple las reglas del sistema (el botón «Generar» de las páginas de contraseña)."""
    owner = _password_owner()
    try:
        password = local.generate(username=owner, **local.rules(settings()))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(password=password)


@bp.route("/profile/password", methods=["POST"])
@login_required
def change_password():
    user = g.user
    if not stores_password(user["source"]):
        abort(403, description=_("Only local users have a password that can be changed."))
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    if not local.verify(user["password_hash"], current):
        _audit("password_change_failed")
        flash(_("The current password is not correct."), "error")
    elif new != request.form.get("repeat_password", ""):
        flash(_("The new passwords do not match."), "error")
    elif new == current:
        flash(_("The new password must be different from the current one."), "error")
    else:
        try:
            people.update(get_db(), user["id"], password_hash=local.hash_password(
                new, username=user["username"], **local.rules(settings())))
        except ValueError as exc:
            flash(str(exc), "error")
        else:
            closed = sessions.delete_for_user(get_db(), user["id"], keep=g.get("session_id"))
            _audit("password_changed", f"sessions_closed={closed}")
            flash(_("Password changed. Your other sessions have been closed."), "info")
    return redirect(section_url("security") + "#password")


# --------------------------------------------------------------------------- sesiones

@bp.route("/profile/sessions/<sid>/close", methods=["POST"])
@login_required
def session_close(sid: str):
    row = sessions.get(get_db(), sid)
    if row is not None and row["user_id"] == g.user["id"] and sid != g.get("session_id"):
        sessions.delete(get_db(), sid)
        _audit("session_closed", row["ip"])
        flash(_("Session closed."), "info")
    return redirect(section_url("security") + "#sessions")


@bp.route("/profile/sessions/close-others", methods=["POST"])
@login_required
def sessions_close_others():
    closed = sessions.delete_for_user(get_db(), g.user["id"], keep=g.get("session_id"))
    _audit("sessions_closed", str(closed))
    flash(ngettext("%(num)s session closed.", "%(num)s sessions closed.", closed), "info")
    return redirect(section_url("security") + "#sessions")


# --------------------------------------------------------------------------- tokens de API

@bp.route("/profile/tokens", methods=["POST"])
@login_required
def token_create():
    require_api_tokens()
    # Desde el Inicio (la pieza «Para desarrolladores»): se vuelve allí y el token se enseña en ella
    back = url_for("home.index") + "#w-dev" if request.form.get("back") == "home" else section_url("tokens")
    days = request.form.get("days", 90, type=int)
    if request.form.get("scope") == "admin":
        if not _admin_token_allowed():
            return redirect(back)
        # el plazo que se elige en el formulario es el de los demás: este dura como mucho ADMIN_MAX_DAYS
        days = tokens.clamp_days(days, tokens.admin_max_days(settings()["security"]["api_token_max_days"]))
    elif settings()["security"]["api_token_mfa"] and not _token_proof_ok(code_in_form="code" in request.form):
        return redirect(back)
    try:
        plain, _token_id = tokens.create(get_db(), g.user, name=request.form.get("name", ""),
                                         scope=request.form.get("scope", "read"), days=days,
                                         **tokens.policy(settings()))
    except tokens.TokenError as exc:
        flash(str(exc), "error")
    else:
        session["new_token"] = plain  # se muestra una sola vez
        _audit("api_token_created", request.form.get("name", "").strip())
    return redirect(back)


def _admin_token_allowed(code_in_form: bool = True) -> bool:
    """Crear o rotar un token de administración (con él, un programa administra todo): solo si están permitidos, y
    quien lo hace confirma antes su segundo paso, si lo tiene (una sesión abierta en un equipo ajeno no basta): con un
    código en el formulario (al crearlo) o confirmado hace poco en *Seguridad*."""
    if not settings()["security"]["admin_tokens"]:
        flash(_("Administration tokens are turned off (Security → Applications and API)."), "error")
        return False
    return _token_proof_ok(code_in_form)


def _token_proof_ok(code_in_form: bool = True) -> bool:
    """Quien crea o rota un token y tiene la verificación en dos pasos la confirma antes: con un código en el
    formulario o confirmada hace poco en *Seguridad* (los de administración siempre; los personales, con
    ``security.api_token_mfa``)."""
    if not mfa.enrolled(get_db(), g.user):
        return True
    if code_in_form:
        return mfa_proved(g.user)
    if not mfa_views.proof_ok(g.user):
        flash(_("Confirm your two-step verification first (Security), then try again."), "error")
        return False
    return True


@bp.route("/profile/tokens/<int:token_id>/rotate", methods=["POST"])
@login_required
def token_rotate(token_id: int):
    """Rotar: un secreto nuevo para el mismo token (nombre, alcance y caducidad); el anterior deja de valer."""
    require_api_tokens()
    token = tokens.get(get_db(), token_id)
    mine = token is not None and token["user_id"] == g.user["id"]
    if mine and token["scope"] == "admin" and not _admin_token_allowed(code_in_form=False):
        return redirect(section_url("tokens"))
    if (mine and token["scope"] != "admin" and settings()["security"]["api_token_mfa"]
            and not _token_proof_ok(code_in_form=False)):
        return redirect(section_url("tokens"))
    try:
        plain, _token_id = tokens.rotate(get_db(), g.user, tokens.get(get_db(), token_id),
                                         settings()["security"]["api_token_max_days"])
    except tokens.TokenError:
        abort(404)
    session["new_token"] = plain  # se muestra una sola vez
    token = tokens.get(get_db(), _token_id)
    _audit("api_token_rotated", token["name"])
    flash(_("Token «%(name)s» rotated: copy the new one; the previous one no longer works.", name=token["name"]), "info")
    return redirect(section_url("tokens"))


@bp.route("/profile/tokens/<int:token_id>/delete", methods=["POST"])
@login_required
def token_delete(token_id: int):
    token = tokens.get(get_db(), token_id)
    if token is None or token["user_id"] != g.user["id"]:
        abort(404)
    tokens.delete(get_db(), token_id)
    _audit("api_token_revoked", token["name"])
    flash(_("Token «%(name)s» revoked.", name=token["name"]), "info")
    return redirect(section_url("tokens"))
