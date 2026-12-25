"""Comprobar el mantenimiento (y las copias fuera), las notificaciones, el visor, las métricas, la marca y lo general
(el perfil de ajustes, el nombre, las tablas, el idioma, el tema, la zona horaria).
"""
from __future__ import annotations

import re

from ...i18n import LOCALES, _
from .. import checks
from ..defaults import (DEFAULTS, GRAPH_AUTHS, LOGIN_ART_CHOICES, MAIL_METHODS, NOTIFY_CHANNELS, MAX_SECRET_MONTHS,
                        LINK_ARTS, LINK_LAYOUTS, LINK_PANELS, SMTP_SECURITY, TELEGRAM_TOPIC_GROUPS, THEMES, UNSAVED_MARKS)
from ..errors import ConfigError
from .secret_keys import is_encrypted
from .values import (_HOST_RE, _inside_location, _int_range, _networks, _non_negative_int, _positive_int, _schedule,
    _schedule_at, _str_list, _tables, _timezone, _url)


PROFILE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


MAX_PREVIEW_MB = 20         # preview.max_mb: el visor lee el archivo entero en memoria y lo pinta en la página


EMAIL_RE = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")


EVENT_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


GUID_OR_DOMAIN_RE = re.compile(r"^(?:[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}|[A-Za-z0-9.-]+\.[A-Za-z]{2,})$")


TELEGRAM_TOKEN_RE = re.compile(r"^\d{3,}:[A-Za-z0-9_-]{30,}$")


TELEGRAM_CHAT_RE = re.compile(r"^(?:-?\d{1,20}|@[A-Za-z][A-Za-z0-9_]{3,31})$")


def _notifications(section: dict) -> dict:
    """``notifications.*``: los canales encendidos tienen que estar completos; la matriz y los personales, claves."""
    out = {**DEFAULTS["notifications"], **(section or {})}
    out["language"] = str(out.get("language") or "").strip()
    if out["language"] and out["language"] not in LOCALES:
        raise ConfigError(_("notifications.language must be empty or one of: %(values)s", values=", ".join(LOCALES)),
                          "notifications.language")
    out["remind_hours"] = _int_range(out.get("remind_hours", 24), 0, 24 * 30, "notifications.remind_hours")
    mail = {**DEFAULTS["notifications"]["email"], **(out.get("email") or {})}
    mail["enabled"], mail["to_admins"] = bool(mail.get("enabled")), bool(mail.get("to_admins"))
    mail["tls_verify"] = bool(mail.get("tls_verify", True))
    mail["security"] = str(mail.get("security") or "starttls").strip().lower()
    if mail["security"] not in SMTP_SECURITY:
        raise ConfigError(_("notifications.email.security must be one of: %(values)s",
                            values=", ".join(SMTP_SECURITY)), "notifications.email.security")
    mail["port"] = _int_range(mail.get("port") or SMTP_SECURITY[mail["security"]], 1, 65535,
                              "notifications.email.port")
    for key, values in (("method", MAIL_METHODS), ("graph_auth", GRAPH_AUTHS)):
        mail[key] = str(mail.get(key) or values[0]).strip().lower()
        if mail[key] not in values:
            raise ConfigError(_("notifications.email.%(key)s must be one of: %(values)s", key=key,
                                values=", ".join(values)), f"notifications.email.{key}")
    mail["credential"] = str(mail.get("credential") or "").strip().lower()   # que exista: _credential_refs
    mail["graph_credential"] = str(mail.get("graph_credential") or "").strip().lower()
    for key in ("host", "username", "password", "sender", "graph_tenant_id", "graph_client_id", "graph_client_secret",
                "graph_user_tenant_id", "graph_user_client_id", "graph_user_app_name"):
        mail[key] = str(mail.get(key) or "").strip()
    mail["graph_secret_expires_at"] = checks.iso_datetime(mail.get("graph_secret_expires_at"),
                                                       "notifications.email.graph_secret_expires_at")
    mail["graph_secret_months"] = _int_range(mail.get("graph_secret_months") or 24, 1, MAX_SECRET_MONTHS,
                                             "notifications.email.graph_secret_months")
    mail["graph_secret_warn_days"] = _int_range(mail.get("graph_secret_warn_days") or 30, 1, 365,
                                                "notifications.email.graph_secret_warn_days")
    for key in ("graph_tenant_id", "graph_client_id", "graph_user_tenant_id", "graph_user_client_id"):
        if mail[key] and not GUID_OR_DOMAIN_RE.match(mail[key]):
            raise ConfigError(_("notifications.email.%(key)s must be a GUID (or, the tenant, its domain)", key=key),
                              f"notifications.email.{key}")
    if mail["host"] and not _HOST_RE.match(mail["host"]):
        raise ConfigError(_("notifications.email.host must be a server name or address, without a port"),
                          "notifications.email.host")
    if mail["sender"] and not EMAIL_RE.match(mail["sender"]):
        raise ConfigError(_("notifications.email.sender must be an email address"), "notifications.email.sender")
    to = _str_list(mail.get("to") or [], "notifications.email.to")
    bad = [a for a in to if not EMAIL_RE.match(a)]
    if bad:
        raise ConfigError(_("notifications.email.to: %(value)s is not an email address", value=bad[0]),
                          "notifications.email.to")
    mail["to"] = list(dict.fromkeys(to))
    if mail["enabled"]:
        if mail["method"] == "smtp":
            needed = ("host", "sender")
        elif mail["graph_auth"] == "app":
            needed = ("graph_tenant_id", "graph_client_id", "graph_client_secret", "sender")
        else:
            needed = ()             # la cuenta conectada: se mira al enviar
        for key in needed:
            if not mail[key]:
                raise ConfigError(_("notifications.email.%(key)s is needed to send email", key=key),
                                  f"notifications.email.{key}")
    out["email"] = mail
    teams = {**DEFAULTS["notifications"]["teams"], **(out.get("teams") or {})}
    teams["enabled"] = bool(teams.get("enabled"))
    teams["url"] = _url(teams.get("url"), "notifications.teams.url", https=True)
    if teams["enabled"] and not teams["url"]:
        raise ConfigError(_("notifications.teams.url is needed to send to Microsoft Teams"), "notifications.teams.url")
    out["teams"] = teams
    bot = {**DEFAULTS["notifications"]["telegram"], **(out.get("telegram") or {})}
    bot["enabled"] = bool(bot.get("enabled"))
    bot["token"] = str(bot.get("token") or "").strip()
    if bot["token"] and not is_encrypted(bot["token"]) and not TELEGRAM_TOKEN_RE.match(bot["token"]):
        raise ConfigError(_("notifications.telegram.token must be the token @BotFather gives (123456:ABC…)"),
                          "notifications.telegram.token")
    chats = _str_list(bot.get("chats") or [], "notifications.telegram.chats")
    bad = [c for c in chats if not TELEGRAM_CHAT_RE.match(c)]
    if bad:
        raise ConfigError(_("notifications.telegram.chats: %(value)s is not a chat (a number like -1001234567890 or "
                            "@channel)", value=bad[0]), "notifications.telegram.chats")
    bot["chats"] = list(dict.fromkeys(chats))
    bot["quiet"] = bool(bot.get("quiet"))
    bot["personal_enabled"] = bool(bot.get("personal_enabled"))
    topics = bot.get("topics") or {}
    if not isinstance(topics, dict):
        raise ConfigError(_("notifications.telegram.topics must be a dictionary"), "notifications.telegram.topics")
    clean = {}
    for group, topic in topics.items():
        if group not in TELEGRAM_TOPIC_GROUPS:
            raise ConfigError(_("notifications.telegram.topics: %(value)s is not a kind of notification (%(values)s)",
                                value=group, values=", ".join(TELEGRAM_TOPIC_GROUPS)), "notifications.telegram.topics")
        if topic in (None, "", 0):
            continue
        clean[group] = _int_range(topic, 1, 2**31 - 1, "notifications.telegram.topics")
    bot["topics"] = clean
    # Encendido basta con el token: sin chats, los avisos de la administración no van a ninguno, pero los personales sí
    if bot["enabled"] and not bot["token"]:
        raise ConfigError(_("notifications.telegram.token is needed to send to Telegram"),
                          "notifications.telegram.token")
    out["telegram"] = bot
    hook = {**DEFAULTS["notifications"]["webhook"], **(out.get("webhook") or {})}
    hook["enabled"], hook["tls_verify"] = bool(hook.get("enabled")), bool(hook.get("tls_verify", True))
    hook["url"] = _url(hook.get("url"), "notifications.webhook.url", https=False)
    hook["secret"] = str(hook.get("secret") or "").strip()
    if hook["enabled"] and not hook["url"]:
        raise ConfigError(_("notifications.webhook.url is needed to send to a webhook"), "notifications.webhook.url")
    out["webhook"] = hook
    events = out.get("events") or {}
    if not isinstance(events, dict):
        raise ConfigError(_("notifications.events must be an object like {\"ip_banned\": [\"email\"]}"),
                          "notifications.events")
    clean = {}
    for key, value in events.items():
        chosen = _str_list(value if isinstance(value, list) else [value], "notifications.events")
        if not EVENT_KEY_RE.match(str(key)) or any(c not in NOTIFY_CHANNELS for c in chosen):
            raise ConfigError(_("notifications.events: %(key)s → only %(values)s", key=key,
                                values=", ".join(NOTIFY_CHANNELS)), "notifications.events")
        clean[str(key)] = [c for c in NOTIFY_CHANNELS if c in chosen]
    out["events"] = clean
    out["personal_enabled"] = bool(out.get("personal_enabled"))
    off = _str_list(out.get("personal_not_offered") or [], "notifications.personal_not_offered")
    if any(not EVENT_KEY_RE.match(k) for k in off):
        raise ConfigError(_("notifications.personal_not_offered must be a list of notification names"),
                          "notifications.personal_not_offered")
    out["personal_not_offered"] = sorted(set(off))
    out["history_keep_days"] = _int_range(out.get("history_keep_days", 30), 0, 36500, "notifications.history_keep_days")
    return out


def _maintenance(cfg) -> None:
    """El mantenimiento: la programación, las copias y su envío fuera."""
    maint = cfg["maintenance"]
    maint["audit_keep_days"] = _non_negative_int(maint["audit_keep_days"], "maintenance.audit_keep_days")
    maint["backup_keep_count"] = _positive_int(maint["backup_keep_count"], "maintenance.backup_keep_count")
    maint["offsite_location"] = str(maint.get("offsite_location") or "").strip().lower()
    if maint["offsite_location"] and not any(loc["uid"] == maint["offsite_location"]
                                             for loc in cfg["storage"]["locations"]):
        raise ConfigError(_("maintenance.offsite_location: there is no storage location %(uid)s",
                            uid=repr(maint["offsite_location"])), "maintenance.offsite_location")
    maint["offsite_path"] = _inside_location(maint.get("offsite_path") or "", "maintenance.offsite_path")
    if maint["offsite_location"] and not maint["offsite_path"]:
        raise ConfigError(_("maintenance.offsite_path: choose a folder inside the location for the backups"),
                          "maintenance.offsite_path")
    maint["offsite_keep_count"] = _positive_int(maint.get("offsite_keep_count", 14), "maintenance.offsite_keep_count")
    maint["schedule"] = _schedule(maint.get("schedule"))
    maint["scheduler_seconds"] = _int_range(maint.get("scheduler_seconds", 60), 10, 300, "maintenance.scheduler_seconds")
    maint["max_history_runs"] = _non_negative_int(maint.get("max_history_runs", 200), "maintenance.max_history_runs")
    maint["summary_keep_days"] = _non_negative_int(maint.get("summary_keep_days", 90), "maintenance.summary_keep_days")
    maint["db_size_keep_days"] = _int_range(maint.get("db_size_keep_days", 90), 0, 36500, "maintenance.db_size_keep_days")
    maint["space_history_keep_days"] = _int_range(maint.get("space_history_keep_days", 120), 0, 36500,
                                             "maintenance.space_history_keep_days")
    maint["location_max_sizes"] = _int_range(maint.get("location_max_sizes", 500), 10, 100000, "maintenance.location_max_sizes")
    maint["schedule_at"] = _schedule_at(maint.get("schedule_at"))


def _preview(cfg) -> None:
    """El visor y las miniaturas."""
    view = cfg["preview"]
    view["enabled"] = bool(view.get("enabled"))
    view["diagrams"] = bool(view.get("diagrams"))
    view["highlight"] = bool(view.get("highlight", True))
    for key in ("images", "pdf", "video", "audio", "thumbnails"):
        view[key] = bool(view.get(key, True))
    view["thumbnail_max_mb"] = _int_range(view.get("thumbnail_max_mb", 30), 1, 500, "preview.thumbnail_max_mb")
    view["thumbnail_cache_mb"] = _int_range(view.get("thumbnail_cache_mb", 500), 10, 100000,
                                            "preview.thumbnail_cache_mb")
    view["thumbnail_keep_unused_days"] = _int_range(view.get("thumbnail_keep_unused_days", 60), 0, 36500,
                                               "preview.thumbnail_keep_unused_days")
    view["max_mb"] = _positive_int(view.get("max_mb"), "preview.max_mb")
    if view["max_mb"] > MAX_PREVIEW_MB:
        raise ConfigError(_("preview.max_mb cannot be more than %(num)s", num=MAX_PREVIEW_MB), "preview.max_mb")
    for key in ("extensions", "blocked_extensions"):
        exts = [x.lower().lstrip(".") for x in _str_list(view.get(key) or [], f"preview.{key}")]
        bad = [x for x in exts if not re.fullmatch(r"[a-z0-9_+-]{1,16}", x)]
        if bad:
            raise ConfigError(_("preview.%(field)s: %(value)s is not a file extension", field=key, value=bad[0]),
                              f"preview.{key}")
        view[key] = sorted(set(exts))


def _metrics(cfg) -> None:
    """Las métricas."""
    metrics = cfg["metrics"]
    metrics["enabled"] = bool(metrics.get("enabled"))
    metrics["token"] = str(metrics.get("token") or "").strip()
    if metrics["token"] and len(metrics["token"]) < 16:
        raise ConfigError(_("metrics.token must be at least 16 characters long"), "metrics.token")
    metrics["allowed_networks"] = _networks(metrics.get("allowed_networks") or [], "metrics.allowed_networks")
    metrics["reads_keep_days"] = _int_range(metrics.get("reads_keep_days", 30), 0, 3650, "metrics.reads_keep_days")


def _branding(cfg) -> None:
    """La marca: colores, imagen de entrada, enlaces para compartir, logotipos."""
    brand = cfg["branding"]
    brand["primary_color"] = str(brand.get("primary_color") or "").strip().lower()
    if brand["primary_color"] and not re.match(r"^#[0-9a-f]{6}$", brand["primary_color"]):
        raise ConfigError(_("branding.primary_color must be a color like #2563eb"), "branding.primary_color")
    brand["login_art"] = str(brand.get("login_art") or "").strip() or DEFAULTS["branding"]["login_art"]
    if brand["login_art"] not in LOGIN_ART_CHOICES:
        raise ConfigError(_("branding.login_art must be one of: %(values)s", values=", ".join(LOGIN_ART_CHOICES)),
                          "branding.login_art")
    arts = _str_list(brand.get("link_art") or [], "branding.link_art")
    wrong = [a for a in arts if a not in LINK_ARTS] if arts != ["random"] else []
    if wrong:
        raise ConfigError(_("branding.link_art can only have: %(values)s", values=", ".join((*LINK_ARTS, "random"))),
                          "branding.link_art")
    brand["link_art"] = list(dict.fromkeys(arts))
    brand["link_layout"] = str(brand.get("link_layout") or "").strip() or DEFAULTS["branding"]["link_layout"]
    if brand["link_layout"] not in LINK_LAYOUTS:
        raise ConfigError(_("branding.link_layout must be one of: %(values)s", values=", ".join(LINK_LAYOUTS)),
                          "branding.link_layout")
    brand["link_panel"] = str(brand.get("link_panel") or "").strip() or DEFAULTS["branding"]["link_panel"]
    if brand["link_panel"] not in LINK_PANELS:
        raise ConfigError(_("branding.link_panel must be one of: %(values)s", values=", ".join(LINK_PANELS)),
                          "branding.link_panel")
    brand["unsaved_mark"] = str(brand.get("unsaved_mark") or "").strip() or DEFAULTS["branding"]["unsaved_mark"]
    if brand["unsaved_mark"] not in UNSAVED_MARKS:
        raise ConfigError(_("branding.unsaved_mark must be one of: %(values)s", values=", ".join(UNSAVED_MARKS)),
                          "branding.unsaved_mark")
    # (lo que va delante de la extensión en el directorio de datos: core/branding.IMAGES)
    for key, stem in (("logo", "logo"), ("login_image", "login"), ("link_image", "share")):
        brand[key] = str(brand.get(key) or "").strip()
        if brand[key] and not re.match(rf"^{stem}\.(png|jpg|jpeg|webp|svg)$", brand[key]):
            raise ConfigError(_("branding.%(key)s is not valid", key=key), f"branding.{key}")


def _general(cfg) -> None:
    """Lo general: el perfil de ajustes, el nombre, las tablas, el idioma, el tema y la zona horaria."""
    cfg["settings_profile"] = str(cfg["settings_profile"] or "default").strip()
    if not PROFILE_RE.match(cfg["settings_profile"]):
        raise ConfigError(_("settings_profile can only contain letters, digits, _ and -"), "settings_profile")
    cfg["app_name"] = str(cfg["app_name"]).strip() or DEFAULTS["app_name"]
    cfg["tables"] = _tables(cfg.get("tables"))
    if cfg["default_locale"] not in LOCALES:
        raise ConfigError(_("default_locale must be one of: %(values)s", values=", ".join(LOCALES)), "default_locale")
    cfg["default_theme"] = str(cfg.get("default_theme") or "system").strip().lower()
    if cfg["default_theme"] not in THEMES:
        raise ConfigError(_("default_theme must be one of: %(values)s", values=", ".join(THEMES)), "default_theme")
    cfg["timezone"] = _timezone(cfg.get("timezone"))
