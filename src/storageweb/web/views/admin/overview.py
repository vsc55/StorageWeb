"""Resumen de la administración y buscador (Ctrl+K).

    GET  /admin/[?view=zones|pending|trends|space|security][&days=7|30]   el Resumen, en la vista elegida
    POST /admin/alerts/<key>/snooze          posponer un aviso (``days``: 1, 7 o 30) para quien lo pide
    POST /admin/alerts/<key>/wake            dejar de posponerlo
    GET  /admin/search                       el buscador (JSON para el diálogo o una página sin JavaScript)

Cinco vistas (``core.overview.VIEWS``), la elegida se recuerda en la sesión (``forms.remembered``): *Por zonas* (la
de serie: el estado de cada zona), *Pendientes* (los avisos como tareas, con «Posponer»), *Tendencias* (la actividad
por días, de la auditoría), *Espacio* (discos, ubicaciones, cuotas, copias) y *Seguridad* (la lista de
comprobación de *Estado de la seguridad* y quién intenta entrar). Cada vista calcula solo lo suyo.
"""
from __future__ import annotations

from flask import abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from .... import providers
from ....clock import iso_ago, utcnow
from ....core import advisories, alerts as alert_core, backups, jobs, links, maintenance, overview, people, trash
from ....core.backups import offsite
from ....core.finder import index as finder_index
from ....core.permissions import PERMISSION_LABELS, default_role
from ....core.roles import label_of as role_label
from ....core import audit
from ....core.audit import page as audit_page
from ....core import tokens
from ....core import groups as group_core
from ....core import sessions as sessions_core
from ....i18n import _, _l
from ....settings import PERMISSIONS
from ... import nav
from ... import search as admin_search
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
RECENT = 5


def _zone_states(found: list[dict]) -> dict[str, str]:
    """El estado de cada zona por sus avisos: ``bad`` (alguno urgente), ``warn`` o ``ok``."""
    zone_of = {page.key: zone.key for zone in nav.ZONES for page in zone.pages}
    out = {zone.key: "ok" for zone in nav.ZONES}
    for a in found:
        zone = zone_of.get(a["page"])
        if zone is None or a["level"] == "info":
            continue
        if a["level"] == "danger":
            out[zone] = "bad"
        elif out[zone] == "ok":
            out[zone] = "warn"
    return out


def _posture(conn, cfg) -> dict:
    from ..settings.security_status import security_context  # noqa: PLC0415 (la misma que la página)
    return security_context(cfg)


def _scheduler() -> dict:
    status = scheduler_status(current_app._get_current_object())
    status["jobs"] = jobs.running()
    return status


def _backups(cfg, state) -> dict:
    found = backups.list_backups(boot_config())
    task = maintenance.find_task("backup")
    upcoming = task.next_run(cfg, state.get("backup"), utcnow()) if task and task.available(cfg) else None
    return {"newest": found[0] if found else None, "count": len(found), "offsite": state.get("offsite"),
            "offsite_on": offsite.enabled(cfg), "next": upcoming.isoformat() if upcoming else None}


def _index(conn, cfg, state) -> dict:
    return finder_index.summary(conn, cfg, state)


def _recent(conn) -> list[dict]:
    rows = audit.recent(conn, RECENT, min_level="info")      # sin lo de depuración
    found = people.of_rows(conn, rows, uid="user_uid")        # quién, con su nombre de ahora, de una vez
    return [audit_page.sentence(r, found.get(r["username"], uid=r["user_uid"])) for r in rows]


# --------------------------------------------------------------------------- cada vista

def _zones(conn, cfg, state, posture) -> dict:
    counts = people.counts(conn)
    sessions = sessions_core.list_all(conn)
    shares = cfg["storage"]["shares"]
    disks = overview.local_disks(cfg)
    return {
        "zone_state": _zone_states(admin_alerts()), "user_counts": counts,
        "groups": len(group_core.list_all(conn)), "online": len({r["user_id"] for r in sessions}),
        "default_role": role_label(cfg, default_role(cfg)), "directory_at": state.get("directory_sync"),
        "shares": len(shares), "quotas": overview.quotas(conn, cfg, limit=3), "links_active": links.active_count(conn),
        "role_perms": [PERMISSION_LABELS[p] for p in PERMISSIONS if cfg["permissions"]["user"][p]],
        "methods": [str(m.label) for m in providers.methods() if m.enabled(cfg)],
        "failed_logins": audit.count_since(conn, "login_failed", iso_ago(days=1)),
        "posture": posture, "tokens": len(tokens.list_all(conn)),
        "disk": disks[0] if disks else None, "backups": _backups(cfg, state), "scheduler": _scheduler(),
        "trash": trash.overview(conn, cfg), "locations": len(cfg["storage"].get("locations") or []),
        "recent": _recent(conn), "explorer": cfg["security"]["api_explorer"], "search_index": _index(conn, cfg, state),
    }


def _pending(conn, cfg, state, posture) -> dict:
    found = admin_alerts()
    return {"now": [a for a in found if a["level"] == "danger"],
            "week": [a for a in found if a["level"] == "warn"],
            "later": [a for a in found if a["level"] == "info"],
            "snoozed": admin_alerts_snoozed(), "scheduler": _scheduler(), "backups": _backups(cfg, state),
            "snooze_days": alert_core.SNOOZE_DAYS}


def _trends(conn, cfg, state, posture) -> dict:
    days = int(remembered("days", "overview_days", tuple(str(d) for d in overview.PERIODS), "7"))
    disks = overview.local_disks(cfg)
    sample = state.get(overview.STATE_KEY) or {}
    history = sample.get("history") or []
    return {"t": overview.trends(conn, cfg, days), "periods": overview.PERIODS,
            "used": sum(d["used"] for d in disks), "free": sum(d["free"] for d in disks),
            "grew": overview.growth(history, days), "used_points": overview.sparkline(
                [h["used"] for h in history[-days:]]) if len(history) > 1 else ""}


def _space(conn, cfg, state, posture) -> dict:
    return {"s": overview.space(conn, cfg, state), "backups": _backups(cfg, state), "trash": trash.overview(conn, cfg),
            "links_active": links.active_count(conn)}


def _security(conn, cfg, state, posture) -> dict:
    sec = cfg["security"]
    admins = people.list_all(conn, status="active", role="admin")
    enrolled = {u["id"] for u in admins} & posture["enrolled"]      # ya leído por security_context
    week = iso_ago(days=7)
    return {"posture": posture, "admins": len(admins), "admins_mfa": len(enrolled),
            "mfa_policy": sec["mfa_required"], "passkeys": sec.get("passkeys"),
            "failed_week": audit.count_since(conn, "login_failed", week),
            "warnings_week": audit.count_levels_since(conn, ("warning", "error", "critical"), week),
            "api": {"tokens": sec["api_tokens"], "admin_tokens": sec["admin_tokens"], "explorer": sec["api_explorer"],
                    "webdav": sec["webdav"], "webdav_passwords": sec["webdav_passwords"]},
            "retention": cfg["maintenance"]["audit_retention_days"], "syslog": cfg["audit"]["syslog"],
            "audit_file": bool(cfg["audit"]["file"]), "search_index": _index(conn, cfg, state)}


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
             "tone": "danger" if key == "security" or any(a["level"] == "danger" for a in found) else "warn"}
            for key in overview.VIEWS]
    return render_template(
        "admin/overview.html", view=view, tabs=tabs, alerts=found, hint=VIEW_HINTS[view] % {"app": cfg["app_name"]},
        checked=(state.get(advisories.STATE_KEY) or {}).get("at"), z={zone.key: zone for zone in nav.ZONES},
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
    audit_event("alert_snoozed", key, f"{days}d")
    flash(_("Postponed: «%(title)s».", title=found["title"]), "info")
    return redirect(url_for("admin.index", view="pending"))


@bp.route("/alerts/<key>/wake", methods=["POST"])
@admin_required
def alert_wake(key: str):
    if alert_core.wake(get_db(), g.user["id"], key):
        audit_event("alert_unsnoozed", key)
    return redirect(url_for("admin.index", view="pending"))


@bp.route("/search")
@admin_required
def search():
    """Buscador de la administración: JSON para el diálogo (Ctrl+K) o una página de resultados sin JavaScript."""
    query = request.args.get("q", "").strip()
    results = admin_search.find(query, get_db(), settings())
    if request.args.get("format") == "json":
        return jsonify(query=query, results=results)
    return render_template("admin/search.html", query=query, results=results)


@bp.post("/zone-nav")
@admin_required
def zone_nav():
    """Plegar o desplegar el menú de la zona (``{"folded": true}``: icono y nombre corto; admin/zone-nav.js). Se guarda
    en la cuenta (users.ui «zone_nav»), para todas las zonas y la próxima vez."""
    folded = bool((request.get_json(silent=True) or {}).get("folded"))
    people.set_ui(get_db(), g.user, "zone_nav", "short" if folded else None)
    return jsonify(ok=True, folded=folded)

