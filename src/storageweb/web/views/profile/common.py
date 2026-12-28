"""Lo común de *Mi perfil*: el blueprint ``profile``, el tema (claro, oscuro, el del sistema), sus secciones (cuáles ve
cada persona, su dirección) y pintar la página con lo de cada una (:func:`_render`)."""
from __future__ import annotations

from flask import Blueprint, abort, g, render_template, session, url_for

from ....core import links, mfa, notifications, quota, storage, token_offers, tokens
from ....core.permissions import is_admin, permissions_for
from ....core.accounts import source_labels, stores_password
from ....core import audit
from ....core import sessions
from ....i18n import LOCALES, _l, locale_display_name
from ....i18n import normalize as normalize_locale
from ....settings.defaults import THEMES
from ....core.notifications.channels import personal_channels
from ....core.notifications.events import CHANNEL_LABELS, TOPICS
from ...context import external_url, get_db, runtime, settings
from ...guards import client_ip
from .. import mfa as mfa_views
from ..links import listing_context as link_listing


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


def _audit(action: str, detail: str | None = None, *, target: str | None = None) -> None:
    """Una acción de la persona en su perfil: el objetivo es ella, salvo que la acción diga otro (``target``: el
    nombre del token creado o rotado, como lo apunta /connect; docs/referencia/auditoria.md)."""
    audit.log(get_db(), action, target or g.user["username"], username=g.user["username"], ip=client_ip(),
              detail=detail)


# Secciones de «Mi perfil» (submenú lateral, como las zonas de la administración): clave, título y descripción
PAGES = (
    ("account", _l("Account"), _l("Your name, your email and how the application looks.")),
    ("security", _l("Security"), _l("How you sign in and where you have a session open.")),
    ("tokens", _l("API tokens"), _l("To use your files from scripts and programs without your password.")),
    ("drive", _l("WebDAV"),
     _l("Your folders as a drive in the file explorer (Windows, macOS, Linux) or with rclone, Cyberduck or WinSCP.")),
    ("space", _l("Space"), _l("What your personal folder takes up.")),
    ("links", _l("Share links"), _l("What you have shared with people outside: copy a link again or revoke it.")),
    ("activity", _l("My activity"), _l("What you have done in StorageWeb: files, links and your account. Only you see it.")),
    ("notifications", _l("Notifications"),
     _l("What you get by email or Telegram about your things: files received, links, sign-ins and the security of "
        "your account.")),
)


def _visible_pages(cfg, home_quota, home_space) -> list[str]:
    sec = cfg["security"]
    shown = {"account", "security"}
    if sec["api_tokens_enabled"]:
        shown.add("tokens")
    if sec["webdav_enabled"] and (sec["api_tokens_enabled"] or sec["webdav_passwords_enabled"]):
        shown.add("drive")
    if home_quota or home_space:
        shown.add("space")
    if links.enabled(cfg) and ("share_links" in permissions_for(g.user, cfg) or links.list_for_user(get_db(), g.user)):
        shown.add("links")
    if notifications.offered(cfg):
        shown.add("notifications")
    if cfg["audit"]["own_activity_enabled"]:
        shown.add("activity")
    return [key for key, _label, _desc in PAGES if key in shown]


def page_url(page_key: str) -> str:
    if page_key == "account":
        return url_for("profile.profile")
    if page_key == "activity":                 # su propia ruta: el paginador construye sus enlaces con ella
        return url_for("profile.activity_view")
    return url_for("profile.page", page_key=page_key)


def _render(page_key: str):
    """Pinta la sección ``page_key`` de *Mi perfil* con lo suyo; ``404`` si esa persona no la tiene. Lo que se enseña
    una sola vez (un token recién creado) se quita aquí de la sesión."""
    from .activity import activity_context  # noqa: PLC0415 (activity importa este módulo)
    from .notifications import telegram_pending  # noqa: PLC0415 (ídem)
    user, cfg = g.user, settings()
    home = storage.home_root(user, cfg) if storage.homes_enabled(cfg) else None
    home_quota, home_space = (quota.status(home), storage.space_of(home)) if home else (None, None)
    visible = _visible_pages(cfg, home_quota, home_space)
    if page_key not in visible:
        abort(404)
    labels = {key: (label, desc) for key, label, desc in PAGES}
    context = dict(
        user=user, page_key=page_key, page_label=labels[page_key][0], page_description=labels[page_key][1],
        pages=[(key, labels[key][0], page_url(key)) for key in visible],
        editable=stores_password(user["source"]), own_password=stores_password(user["source"]),
        token_offers=token_offers.waiting(get_db(), user) if "tokens" in visible else [],
        source_labels=source_labels(), tokens_enabled=cfg["security"]["api_tokens_enabled"],
        webdav="drive" in visible, webdav_passwords_enabled=cfg["security"]["webdav_passwords_enabled"])
    if page_key == "account":
        context.update(locales=[(code, locale_display_name(code)) for code in LOCALES],
                       themes=[(code, THEME_LABELS[code]) for code in THEMES],
                       user_locale=normalize_locale(user["locale"]) or "",
                       user_theme=normalize_theme(user["theme"]) or "system")
    elif page_key == "security":
        context.update(password_error=session.pop("password_error", None), my_sessions=sessions.list_all(get_db(), user["id"]), current_session_id=g.get("session_id"),
                       mfa_applies=mfa.applies(user), mfa=mfa.status(get_db(), user),
                       mfa_required=mfa.required(cfg, user), passkeys_on=mfa_views.passkeys_available(),
                       passwordless=mfa.passwordless_on(cfg) and mfa.passwordless_allowed(cfg, user),
                       mfa_unlocked=mfa_views.proof_ok(user), mfa_proof_minutes=mfa_views.PROOF_SECONDS // 60)
    elif page_key == "tokens":
        found = [(t, tokens.ending(t, cfg["security"]["api_token_max_days"])) for t in tokens.list_for_user(get_db(), user["id"], ended=True)]
        context.update(my_tokens=[t for t, end in found if end is None],
                       ended_tokens=sorted(((t, end) for t, end in found if end), key=lambda pair: pair[1]["at"], reverse=True),
                       new_token=session.pop("new_token", None),
                       scopes={k: v for k, v in tokens.SCOPE_LABELS.items()
                               if k in tokens.scopes_for(cfg["security"]["api_token_max_scope"])
                               or (k == "admin" and is_admin(user) and cfg["security"]["admin_tokens_enabled"])},
                       # Crear o rotar uno personal pide la verificación en dos pasos (security.api_token_mfa)
                       personal_token_proof=cfg["security"]["api_token_mfa"] and mfa.enrolled(get_db(), user)
                       and not mfa_views.proof_ok(user),
                       tokens_per_user=cfg["security"]["api_token_max_per_user"],
                       admin_token_days=tokens.admin_max_days(cfg["security"]["api_token_max_days"]),
                       admin_token_proof=is_admin(user) and cfg["security"]["admin_tokens_enabled"]
                       and mfa.enrolled(get_db(), user) and not mfa_views.proof_ok(user),
                       admin_token_code=mfa.has_totp(get_db(), user),
                       api_explorer=cfg["security"]["api_explorer_enabled"],
                       expiry_days=tokens.allowed_days(cfg["security"]["api_token_max_days"]),
                       token_max_days=cfg["security"]["api_token_max_days"])
    elif page_key == "drive":
        context.update(webdav_url=external_url("dav.root"), mfa_blocks_password=bool(mfa.needed(get_db(), cfg, user)))
    elif page_key == "space":
        context.update(home_quota=home_quota, home_space=home_space)
    elif page_key == "notifications":
        offered = notifications.offered(cfg)
        context.update(notify_topics=[(key, label, [e for e in offered if e.topic == key])
                                      for key, label in TOPICS.items() if any(e.topic == key for e in offered)],
                       notify_choice={e.key: notifications.channels_of(user, e.key) for e in offered},
                       notify_channels=personal_channels(cfg), notify_via=notifications.via(user),
                       notify_reach={c: notifications.reachable(user, c) for c in personal_channels(cfg)},
                       channel_labels=CHANNEL_LABELS, telegram_link=telegram_pending())
    elif page_key == "links":
        key = runtime().encryption_key
        labels = {r["key"]: str(r["label"]) for r in storage.available_roots(user, cfg)}
        rows = [{**dict(row), "state": links.state(row),
                 "root_label": labels.get(row["root_key"]) or storage.address_of(cfg, row["root_key"]),
                 "url": (lambda t: external_url("links.public", token=t) if t else "")(links.token_of(row, key))}
                for row in links.list_for_user(get_db(), user)]
        # Filtro: activos de entrada; «borrados» son los que ya no existen y solo conservan su historial
        shown, extra = link_listing(rows, "links_show", user["id"])
        context.update(my_links=shown, **extra)
    elif page_key == "activity":
        context.update(activity_context(user, cfg))
    return render_template("profile/profile.html", **context)
