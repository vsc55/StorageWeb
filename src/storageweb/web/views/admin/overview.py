"""Resumen de la administración (el buscador Ctrl+K está en ``search.py``; plegar el menú de las zonas, en
``zone_nav.py``).

    GET  /admin/[?view=zones|pending|trends|space|security][&period=7d|30d]   el Resumen, en la vista elegida
    POST /admin/alerts/<key>/snooze          posponer un aviso (``days``: 1, 7 o 30) para quien lo pide
    POST /admin/alerts/<key>/wake            dejar de posponerlo

Cinco vistas (``core.overview.VIEWS``), la elegida se recuerda en la sesión (``forms.remembered``): *Por zonas* (la
de serie: el estado de cada zona), *Pendientes* (los avisos como tareas, con «Posponer»), *Tendencias* (la actividad
por días, de la auditoría), *Espacio* (discos, ubicaciones, cuotas, copias) y *Seguridad* (la lista de
comprobación de *Estado de la seguridad* y quién intenta entrar). Cada vista calcula solo lo suyo.
"""
from __future__ import annotations

from flask import abort, current_app, flash, g, redirect, render_template, request, url_for

from .... import providers
from ....clock import iso_ago, utcnow
from ....core import advisories, alerts as alert_core, backups, jobs, links, maintenance, overview, people, periods, trash
from ....core.backups import offsite
from ....core.finder import index as finder_index
from ....core.permissions import PERMISSION_LABELS, default_role, role_label
from ....core import audit
from ....core.audit.sentences import sentence
from ....core import tokens
from ....core import groups as group_core
from ....core import sessions as sessions_core
from ....core.audit.details import detail_of
from ....i18n import _, _l
from ....settings import PERMISSIONS
from ... import nav
from ...background import scheduler_status
from ...context import admin_alerts, admin_alerts_snoozed, boot_config, get_db, maintenance_state, settings
from ...forms import remembered
from ...guards import admin_required, audit_event
from . import bp

VIEW_LABELS = {"zones": _l("By zone"), "pending": _l("To do"), "trends": _l("Trends"), "space": _l("Space"),
               "security": _l("Security")}
VIEW_HINTS = {
    "zones": _l("State of %(app)s by zone and what needs your attention."),
    "pending": _l("What there is to do, from the most urgent."),
    "trends": _l("How %(app)s is being used."),
    "space": _l("Where the files are, how much they take and whether they are safe."),
    "security": _l("Whether it is well protected, and who tries to get in."),
}
RECENT_SHOWN = 5


def _zone_states(found: list[dict]) -> dict[str, str]:
    """El estado de cada zona por sus avisos: ``bad`` (alguno urgente), ``warn`` o ``ok``."""
    zone_of = {page.key: zone.key for zone in nav.ZONES for page in zone.pages}
    out = {zone.key: "ok" for zone in nav.ZONES}
    for a in found:
        zone = zone_of.get(a["page"])
        if zone is None or a["tone"] == "info":
            continue
        if a["tone"] == "bad":
            out[zone] = "bad"
        elif out[zone] == "ok":
            out[zone] = "warn"
    return out


def _posture(conn, cfg) -> dict:
    from ..settings.security_status import context as security_context  # noqa: PLC0415 (la misma que la página)
    return security_context(cfg)


def _scheduler() -> dict:
    status = scheduler_status(current_app._get_current_object())
    status["jobs"] = jobs.running()
    return status


def _backups(cfg, maint_state) -> dict:
    found = backups.list_backups(boot_config())
    task = maintenance.find_task("backup")
    upcoming = task.next_run(cfg, maint_state.get("backup"), utcnow()) if task and task.available(cfg) else None
    return {"newest_backup": found[0] if found else None, "count": len(found), "offsite": maint_state.get("backup_offsite"),
            "offsite_on": offsite.enabled(cfg), "next": upcoming.isoformat() if upcoming else None}


def _index(conn, cfg, maint_state) -> dict:
    return finder_index.summary(conn, cfg, maint_state)


def _recent(conn) -> list[dict]:
    rows = audit.recent(conn, RECENT_SHOWN, min_level="info")      # sin lo de depuración
    found = people.of_rows(conn, rows, uid_column="user_uid")        # quién, con su nombre de ahora, de una vez
    return [sentence(r, found.get(r["username"], uid=r["user_uid"])) for r in rows]


# --------------------------------------------------------------------------- cada vista

def _zones(conn, cfg, maint_state, posture) -> dict:
    counts = people.counts(conn)
    sessions = sessions_core.list_all(conn)
    shares = cfg["storage"]["shares"]
    disks = overview.local_disks(cfg)
    return {
        "zone_state": _zone_states(admin_alerts()), "user_counts": counts,
        "group_count": len(group_core.list_all(conn)), "online_count": len({r["user_id"] for r in sessions}),
        "default_role": role_label(cfg, default_role(cfg)), "directory_at": maint_state.get("directory_sync"),
        "share_count": len(shares), "quotas": overview.quotas(conn, cfg, limit=3), "links_active": links.active_count(conn),
        "role_perms": [PERMISSION_LABELS[p] for p in PERMISSIONS if cfg["permissions"]["user"][p]],
        "methods": [str(m.label) for m in providers.methods() if m.enabled(cfg)],
        "failed_logins": audit.count_since(conn, "login_failed", iso_ago(days=1)),
        "posture": posture, "token_count": len(tokens.list_all(conn)),
        "disk": disks[0] if disks else None, "backups": _backups(cfg, maint_state), "scheduler": _scheduler(),
        "trash": trash.overview(conn, cfg), "location_count": len(cfg["storage"].get("locations") or []),
        "recent": _recent(conn), "explorer": cfg["security"]["api_explorer_enabled"], "finder_index": _index(conn, cfg, maint_state),
    }


def _pending(conn, cfg, maint_state, posture) -> dict:
    found = admin_alerts()
    return {"now": [a for a in found if a["tone"] == "bad"],
            "week": [a for a in found if a["tone"] == "warn"],
            "later": [a for a in found if a["tone"] == "info"],
            "snoozed": admin_alerts_snoozed(), "scheduler": _scheduler(), "backups": _backups(cfg, maint_state),
            "snooze_days": alert_core.SNOOZE_DAYS}


def _trends(conn, cfg, maint_state, posture) -> dict:
    period = remembered("period", "overview_period", overview.PERIODS, periods.DEFAULT_PERIOD)
    days = periods.PERIOD_DAYS[period]
    disks = overview.local_disks(cfg)
    sample = maint_state.get(overview.SPACE_KEY) or {}
    history = sample.get("history") or []
    return {"trends": overview.trends(conn, cfg, days), "period": period, "period_labels": periods.labels(overview.PERIODS),
            "used": sum(d["used"] for d in disks), "free": sum(d["free"] for d in disks),
            "grew": overview.grown_in(history, days), "used_points": overview.sparkline(
                [h["used"] for h in history[-days:]]) if len(history) > 1 else ""}


def _space(conn, cfg, maint_state, posture) -> dict:
    return {"space": overview.space(conn, cfg, maint_state), "backups": _backups(cfg, maint_state), "trash": trash.overview(conn, cfg),
            "links_active": links.active_count(conn)}


def _security(conn, cfg, maint_state, posture) -> dict:
    sec = cfg["security"]
    admins = people.list_all(conn, enabled=True, role="admin")
    enrolled = {u["id"] for u in admins} & posture["enrolled"]      # ya leído por security_context
    week = iso_ago(days=7)
    return {"posture": posture, "admin_count": len(admins), "admin_mfa_count": len(enrolled),
            "mfa_policy": sec["mfa_required"], "passkeys": sec.get("passkeys_enabled"),
            "failed_week": audit.count_since(conn, "login_failed", week),
            "warnings_week": audit.count_levels_since(conn, ("warning", "error", "critical"), week),
            "api": {"tokens": sec["api_tokens_enabled"], "admin_tokens": sec["admin_tokens_enabled"], "explorer": sec["api_explorer_enabled"],
                    "webdav": sec["webdav_enabled"], "webdav_passwords": sec["webdav_passwords_enabled"]},
            "retention": cfg["maintenance"]["audit_keep_days"], "syslog": cfg["audit"]["syslog"],
            "audit_file": bool(cfg["audit"]["file"]), "finder_index": _index(conn, cfg, maint_state)}


VIEW_DATA = {"zones": _zones, "pending": _pending, "trends": _trends, "space": _space, "security": _security}


@bp.route("/")
@admin_required
def index():
    view = remembered("view", "overview_view", overview.VIEWS, overview.DEFAULT_VIEW)
    conn, cfg, state = get_db(), settings(), maintenance_state()
    found = admin_alerts()
    posture = _posture(conn, cfg) if view in ("zones", "security") else None
    bad = posture["posture_summary"]["bad"] if posture else None
    tabs = [{"key": key, "label": VIEW_LABELS[key], "url": url_for("admin.index", view=key),
             "count": alert_core.count(found) if key == "pending" else (bad if key == "security" else 0),
             "tone": "bad" if key == "security" or any(a["tone"] == "bad" for a in found) else "warn"}
            for key in overview.VIEWS]
    return render_template(
        "admin/overview/index.html", view=view, tabs=tabs, alerts=found, hint=VIEW_HINTS[view] % {"app": cfg["app_name"]},
        checked=(state.get(advisories.RESULT_KEY) or {}).get("at"), zones_by_key={zone.key: zone for zone in nav.ZONES},
        **VIEW_DATA[view](conn, cfg, state, posture))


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
    flash(_("Postponed: «%(title)s».", title=found["title"]), "ok")
    return redirect(url_for("admin.index", view="pending"))


@bp.route("/alerts/<key>/wake", methods=["POST"])
@admin_required
def alert_wake(key: str):
    if alert_core.wake(get_db(), g.user["id"], key):
        audit_event("alert_woken", key)
    return redirect(url_for("admin.index", view="pending"))


