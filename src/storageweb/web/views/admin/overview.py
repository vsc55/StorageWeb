"""Resumen de la administración (el buscador Ctrl+K está en ``search.py``; plegar el menú de las zonas, en
``zone_nav.py``).

    GET  /admin/[?view=zones|pending|trends|space|security|features]   el Resumen, en la vista elegida
         &period=7d|30d&measure=…          Tendencias: los días que se ven y la cifra de la gráfica grande
         &layout=…                         Tendencias y Espacio: cómo se enseña (``trends.LAYOUTS``, ``SPACE_LAYOUTS``)
    POST /admin/alerts/<key>/snooze          posponer un aviso (``days``: 1, 7 o 30) para quien lo pide
    POST /admin/alerts/<key>/wake            dejar de posponerlo

Seis vistas (``core.overview.VIEWS``), la elegida se recuerda en la sesión (``forms.remembered``): *Por zonas* (la
de serie: el estado de cada zona), *Pendientes* (los avisos como tareas, con «Posponer»), *Tendencias* (la actividad
por días, de la auditoría), *Espacio* (discos, ubicaciones, cuotas, copias) y *Seguridad* (la lista de
comprobación de *Estado de la seguridad* y quién intenta entrar) y *Funciones* (encenderlas y apagarlas: ``features.py``).
Cada vista calcula solo lo suyo.
"""
from __future__ import annotations

from flask import abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from .... import changes, providers
from ....clock import iso_ago, utcnow
from ....core import (alerts as alert_core, backups, blocking, credentials, disk_usage, homes, jobs, links, maintenance, overview, people,
                      periods, quota, token_offers, trash, trends, vias)
from ....core.backups import offsite
from ....core.finder import index as finder_index
from ....core.files import page as files_page
from ....core.links import page as links_page
from ....core.notifications import delivery
from ....core import audit
from ....core.audit.sentences import joined, run_sentence
from ....core import groups as group_core
from ....core.sessions import page as sessions_page
from ....core.audit.details import detail_of
from ....i18n import _, _l
from ... import live, nav
from ...background import scheduler_status
from ...context import admin_alerts, admin_alerts_snoozed, boot_config, get_db, maintenance_state, request_memo, settings
from ...forms import remembered
from ...guards import admin_required, audit_event, wants_json
from . import bp, features

VIEW_LABELS = {"zones": _l("By zone"), "pending": _l("To do"), "trends": _l("Trends"), "space": _l("Space"),
               "security": _l("Security"), "features": _l("Features")}
VIEW_HINTS = {
    "zones": _l("State of %(app)s by zone and what needs your attention."),
    "pending": _l("What there is to do, from the most urgent."),
    "trends": _l("How %(app)s is being used."),
    "space": _l("Where the files are, how much they take and whether they are safe."),
    "security": _l("Whether it is well protected, and who tries to get in."),
    "features": _l("What is on and what is off. Each switch applies at once."),
}
# Cómo se enseñan Tendencias y Espacio (el cambio de vista de cada una, que se recuerda): clave → (nombre, icono)
TREND_LAYOUTS = {"one": (_l("One chart"), "trend"), "each": (_l("All of them"), "grid")}
SPACE_LAYOUT_LABELS = {"list": (_l("Where it is stored"), "server"), "forecast": (_l("How much is left"), "trend"),
                       "usage": (_l("What takes it"), "package")}
# Lo que se puede liberar (disk_usage.to_free): clave → (nombre, icono, a dónde lleva)
FREE_INFO = {"duplicates": (_l("Duplicates"), "copy", ("files.search_duplicates", {})), "trash": (_l("Trash"), "delete", ("trash.index", {})),
             "backups": (_l("Old backups"), "save", ("settings.page", {"page_key": "backups"}))}
# Las comprobaciones (core/posture) que dicen el estado de cada tarjeta de Seguridad
SECURITY_CHECKS = {"entries": ("https", "guessing"), "accounts": ("default_role", "admins_mfa", "users_mfa", "passwords"),
                   "programs": ("tokens", "webdav", "share_links"), "watch": ("audit", "integrity", "libraries", "backups", "secrets")}
# Lo que vigila para ponerse al día sola (static/js/live.js): casi todo deja un suceso en la auditoría; lo demás, lo que
# anotan las tareas, las sesiones y los casos de Integridad
LIVE_KEYS = (changes.AUDIT, changes.MAINTENANCE, changes.SESSIONS, changes.INTEGRITY)
TRENDS_LIVE_SECONDS = 60          # Tendencias suma hasta 30 días de auditoría y va por días: no más a menudo
POSTURE_VIEWS = ("zones", "security")          # las que enseñan las cifras de Estado de la seguridad
HOMES_SHOWN = 5                   # Espacio: las carpetas personales que más ocupan
RECENT_SHOWN = 5
RECENT_SCAN = 200                 # los sucesos que se miran para juntar lo repetido (una subida de muchos archivos)


def _zone_states(found: list[dict]) -> dict[str, str]:
    """El estado de cada zona por los avisos que ponen un punto en alguna de sus páginas (como en su menú): ``bad``
    (alguno urgente), ``warn`` (uno que necesita atención o uno informativo con ``mark``) u ``ok``."""
    zone_of = {page.key: zone.key for zone in nav.ZONES for page in zone.pages}
    out = {zone.key: "ok" for zone in nav.ZONES}
    for a in found:
        if a["tone"] == "info" and not a["mark"]:
            continue
        for zone in {zone_of[page] for page in (a["page"], *a["also"]) if page in zone_of}:
            if a["tone"] == "bad":
                out[zone] = "bad"
            elif out[zone] == "ok":
                out[zone] = "warn"
    return out


def _posture(view: str, cfg) -> tuple[dict | None, int]:
    """Lo de *Estado de la seguridad*, solo en las vistas que lo enseñan (``POSTURE_VIEWS``), y cuántas comprobaciones
    están mal, que va en su pestaña se mire la vista que se mire."""
    from ..settings import security_status  # noqa: PLC0415 (la misma que la página)
    if view not in POSTURE_VIEWS:
        return None, security_status.bad_count(cfg)
    posture = security_status.context(cfg)
    return posture, posture["posture_summary"]["bad"]


def _scheduler() -> dict:
    status = scheduler_status(current_app._get_current_object())
    status["jobs"] = jobs.running()
    return status


def _backups(cfg, maint_state) -> dict:
    found = backups.list_backups(boot_config())
    task = maintenance.find_task("backup")
    upcoming = task.next_run(cfg, maint_state.get("backup"), utcnow()) if task and task.available(cfg) else None
    return {"newest_backup": found[0] if found else None, "count": len(found), "size": sum(b["size"] for b in found), "all": found, "offsite": maint_state.get("backup_offsite"),
            "offsite_on": offsite.enabled(cfg), "next": upcoming.isoformat() if upcoming else None}


def _index(conn, cfg, maint_state) -> dict:
    return finder_index.summary(conn, cfg, maint_state)


def _recent(conn) -> list[dict]:
    runs = joined(audit.recent(conn, RECENT_SCAN, min_level="info"), RECENT_SHOWN)      # sin lo de depuración
    rows = [run["row"] for run in runs]
    found = people.of_rows(conn, rows, uid_column="user_uid")        # quién, con su nombre de ahora, de una vez
    return [run_sentence(run, found.get(run["row"]["username"], uid=run["row"]["user_uid"])) for run in runs]


def _credentials(cfg) -> dict:
    """Las credenciales guardadas (``count``) y, si alguna hay que cambiarla ya o pronto, cuándo toca la primera
    (``due``: de ``credentials.due_list``)."""
    first = next((row for row in credentials.due_list(cfg) if row["due_state"] in ("late", "soon")), None)
    return {"count": len(cfg["security"].get("credentials") or []), "due": first}


# --------------------------------------------------------------------------- cada vista

def _zones(conn, cfg, maint_state, posture) -> dict:
    counts = people.counts(conn)
    shares = cfg["storage"]["shares"]
    disks = overview.local_disks(cfg, request_memo())
    return {
        "zone_state": _zone_states(admin_alerts()), "user_counts": counts,
        "group_count": len(group_core.list_all(conn)), "online_count": sessions_page.online_people(conn), "online_minutes": sessions_page.ONLINE_MINUTES,
        "offer_count": len(token_offers.waiting(conn)), "directory_at": maint_state.get("directory_sync"),
        "methods": [str(m.label) for m in providers.methods() if m.enabled(cfg)],
        "share_count": len(shares), "quotas": quota.levels(conn, cfg, request_memo())[:3],
        "links": links_page.figures(links.list_all(conn)), "files_today": files_page.today(conn, cfg),
        "posture": posture, "credentials": _credentials(cfg),
        "review": maintenance.to_review(cfg, maint_state), "notifications": delivery.arriving(cfg, maint_state),
        "closed_services": [str(blocking.SERVICE_LABELS[s]) for s in blocking.closures(cfg)],
        "disk": disks[0] if disks else None, "backups": _backups(cfg, maint_state), "scheduler": _scheduler(),
        "trash": trash.overview(conn, cfg), "finder_index": _index(conn, cfg, maint_state),
        "recent": _recent(conn), "tokens_enabled": cfg["security"]["api_tokens_enabled"],
    }


def _pending(conn, cfg, maint_state, posture) -> dict:
    found = admin_alerts()
    return {"now": [a for a in found if a["tone"] == "bad"],
            "week": [a for a in found if a["tone"] == "warn"],
            "later": [a for a in found if a["tone"] == "info"],
            "snoozed": admin_alerts_snoozed(), "scheduler": _scheduler(), "backups": _backups(cfg, maint_state),
            "snooze_days": alert_core.SNOOZE_DAYS, "review": maintenance.to_review(cfg, maint_state),
            "zone_labels": {page.key: zone.label for zone in nav.ZONES for page in zone.pages}}


def _trends(conn, cfg, maint_state, posture) -> dict:
    period = remembered("period", "overview_period", trends.PERIODS, periods.DEFAULT_PERIOD)
    measure = remembered("measure", "overview_measure", trends.MEASURES, trends.DEFAULT_MEASURE)
    layout = remembered("layout", "overview_trends_layout", trends.LAYOUTS, trends.LAYOUTS[0])
    disks = overview.local_disks(cfg, request_memo())
    history = (maint_state.get(overview.SPACE_KEY) or {}).get("history") or []
    found = trends.trends(conn, cfg, period)
    days = found["days"]
    return {"trends": found, "measure": measure, "period": period, "period_labels": periods.labels(trends.PERIODS),
            "layout": layout, "layouts": TREND_LAYOUTS, "live_args": {"period": period, "layout": layout, "measure": measure},
            "via_labels": vias.VIA_LABELS, "via_series": files_page.SERIES,
            "used": sum(d["used"] for d in disks), "free": sum(d["free"] for d in disks),
            "grew": overview.grown_in(history, days), "growth": overview.growth(history[-days - 1:])}


def _space(conn, cfg, maint_state, posture) -> dict:
    layout = remembered("layout", "overview_space_layout", overview.SPACE_LAYOUTS, overview.SPACE_LAYOUTS[0])
    space, copies, trashed = overview.space(conn, cfg, maint_state, request_memo()), _backups(cfg, maint_state), trash.overview(conn, cfg)
    noted = space["noted"]
    data = {"space": space, "layout": layout, "layouts": SPACE_LAYOUT_LABELS, "live_args": {"layout": layout}, "backups": copies,
            "trash": trashed, "trash_days": int(cfg["trash"].get("keep_days") or 0),
            "homes": homes.largest(conn, cfg, HOMES_SHOWN, noted), "long_days": overview.LONG_DAYS}
    if layout == "list":
        data["links"] = links_page.figures(links.list_all(conn))
    elif layout == "forecast":
        data["to_free"] = disk_usage.to_free(noted, trashed, copies["all"])
        data["free_info"] = FREE_INFO
    else:
        located = ((maint_state.get(overview.SPACE_KEY) or {}).get("locations") or {}).values()
        data["parts"] = disk_usage.parts(space["disks"], noted, trashed["local_size"])
        data["folders"] = disk_usage.largest_folders(conn, cfg, noted, located)
    return data


def _security(conn, cfg, maint_state, posture) -> dict:
    sec = cfg["security"]
    admins = people.list_all(conn, enabled=True, role="admin")
    enrolled = {u["id"] for u in admins} & posture["enrolled"]      # ya leído por security_context
    week = iso_ago(days=7)
    from ..settings.security_status import worst  # noqa: PLC0415 (la misma que la página)
    states = {key: worst(posture["posture"], keys) or "ok" for key, keys in SECURITY_CHECKS.items()}
    return {"posture": posture, "states": states, "auto_ban": cfg["security"]["ip_ban_enabled"],
            "password_min": cfg["security"]["password_min_length"], "admin_count": len(admins), "admin_mfa_count": len(enrolled),
            "mfa_policy": sec["mfa_required"],
            "failed_week": sum(audit.counts_since(conn, ("login_failed", "mfa_failed"), week).values()),
            "warnings_week": audit.count_levels_since(conn, ("warning", "error", "critical"), week),
            "api": {"tokens": sec["api_tokens_enabled"], "admin_tokens": sec["admin_tokens_enabled"], "explorer": sec["api_explorer_enabled"],
                    "webdav": sec["webdav_enabled"], "webdav_passwords": sec["webdav_passwords_enabled"]},
            "retention": cfg["maintenance"]["audit_keep_days"], "syslog": cfg["audit"]["syslog"],
            "audit_file": bool(cfg["audit"]["file"]), "finder_index": _index(conn, cfg, maint_state)}


def _features(conn, cfg, maint_state, posture) -> dict:
    return {"features": features.view_data(conn, cfg)}


VIEW_DATA = {"zones": _zones, "pending": _pending, "trends": _trends, "space": _space, "security": _security,
             "features": _features}


@bp.route("/")
@admin_required
def index():
    view = remembered("view", "overview_view", overview.VIEWS, overview.DEFAULT_VIEW)
    conn, cfg, state = get_db(), settings(), maintenance_state()
    found = admin_alerts()
    posture, bad = _posture(view, cfg)
    tabs = [{"key": key, "label": VIEW_LABELS[key], "url": url_for("admin.index", view=key),
             "count": alert_core.count(found) if key == "pending" else (bad if key == "security" else 0),
             "tone": "bad" if key == "security" or any(a["tone"] == "bad" for a in found) else "warn"}
            for key in overview.VIEWS]
    return render_template(
        "admin/overview/index.html", view=view, tabs=tabs, alerts=found, hint=VIEW_HINTS[view] % {"app": cfg["app_name"]},
        zones_by_key={zone.key: zone for zone in nav.ZONES},
        live=live.config(LIVE_KEYS, at_least=TRENDS_LIVE_SECONDS if view == "trends" else 0),
        **{"live_args": {}, **VIEW_DATA[view](conn, cfg, state, posture)})


def _to_pending(message: str = ""):
    """Hecho: con JavaScript, el aviso y se renuevan sus partes (``data-quiet``); sin él, vuelta a *Pendientes*."""
    if wants_json():
        return jsonify(ok=True, message=message)
    if message:
        flash(message, "ok")
    return redirect(url_for("admin.index", view="pending"))


@bp.route("/alerts/<key>/snooze", methods=["POST"])
@admin_required
def alert_snooze(key: str):
    """Pospone un aviso para quien lo pide (los urgentes no se posponen). Vuelve a *Pendientes*."""
    found = next((a for a in admin_alerts() + admin_alerts_snoozed() if a["key"] == key), None)   # o cambiar el plazo
    if found is None or not alert_core.snoozable(found):
        abort(404)
    days = request.form.get("days", 7, type=int)
    if days not in alert_core.SNOOZE_DAYS:
        abort(400)
    alert_core.snooze(get_db(), g.user["id"], key, days)
    audit_event("alert_snoozed", key, detail_of(days=days))
    return _to_pending(_("Postponed: «%(title)s».", title=found["title"]))


@bp.route("/alerts/<key>/wake", methods=["POST"])
@admin_required
def alert_wake(key: str):
    title = next((a["title"] for a in admin_alerts_snoozed() if a["key"] == key), "")
    if not alert_core.wake(get_db(), g.user["id"], key):
        return _to_pending()
    audit_event("alert_woken", key)
    return _to_pending(_("Shown again: «%(title)s».", title=title) if title else "")


