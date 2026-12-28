"""*Seguridad → Estado de la seguridad*: el tablero (cifras de un vistazo), la lista de comprobación de
``core/posture.py`` y los últimos sucesos de seguridad. *Vulnerabilidades* es ``vulnerabilities.py``."""
from __future__ import annotations


from ....clock import zone_of
from ....core import advisories, maintenance, periods, posture
from ....core.advisories.common import SEVERITY_LABELS
from ....core import audit, people
from ....core.audit.sentences import sentence
from ....core import sessions
from ....core import blocking
from ....core import tokens
from ... import live, nav
from .... import changes
from ...context import boot_config, get_db, maintenance_state, network_diagnosis, runtime
from ....clock import iso_ago, now_iso

EVENTS_SHOWN = 12


def _active_bans(conn) -> tuple[int, int]:
    """IPs bloqueadas ahora mismo: ``(total, automáticas)`` (las caducadas no cuentan)."""
    now = now_iso()
    rows = [r for r in blocking.list_all(conn, "ban") if not r["expires_at"] or r["expires_at"] > now]
    return len(rows), sum(1 for r in rows if r["automatic"])


def _integrity_tile(ctx: posture.Context) -> dict:
    """La cifra de Integridad: lo que hay por revisar (``None``: apagada, sin el índice), si es grave (un cambio
    masivo o lo que no coincide) y cuánto lleva comprobado de la vuelta."""
    from ....core import integrity  # noqa: PLC0415
    conn, cfg = ctx.conn, ctx.cfg
    if not integrity.active(cfg):
        return {"value": None, "state": None, "percent": None}
    from ....core.finder import integrity as finder_integrity  # noqa: PLC0415
    found = ctx.integrity_counts()
    state = "bad" if found.get("mass") or found.get("mismatch") else ("warn" if found else None)
    return {"value": sum(found.values()), "state": state, "percent": finder_integrity.stats(conn, cfg)["percent"]}


def worst(checks: list[dict], keys) -> str | None:
    """El estado de una tarjeta que resume unas comprobaciones: ``bad`` si alguna está mal, ``warn`` si alguna hay que
    revisarla; si no, ninguno (sin color)."""
    states = {r["state"] for r in checks if r["key"] in keys}
    return "bad" if "bad" in states else ("warn" if "warn" in states else None)


def _posture_context(cfg: dict) -> posture.Context:
    return posture.Context(get_db(), cfg, boot_config(), maintenance_state(), network_diagnosis(cfg),
                           runtime().encryption_key is not None)


def bad_count(cfg: dict) -> int:
    """Cuántas comprobaciones están mal, sin calcular las cifras ni los sucesos: el número de la pestaña *Seguridad*
    del Resumen, que se enseña en todas sus vistas."""
    return posture.summary(posture.collect(_posture_context(cfg)))["bad"]


def context(cfg: dict) -> dict:
    """Lo que enseña *Seguridad → Estado de la seguridad*: las cifras, la lista de comprobación y los últimos
    sucesos."""
    ctx = _posture_context(cfg)
    conn, state = ctx.conn, ctx.maint_state
    now, day_ago = now_iso(), iso_ago(hours=24)
    checks = posture.collect(ctx)
    for row in checks:
        row["url"] = nav.PAGES[row["page"]].url() + (f"#{row['anchor']}" if row["anchor"] else "")
    bans, automatic = _active_bans(conn)
    open_sessions = sessions.list_all(conn)
    valid_tokens = [t for t in tokens.list_all(conn) if tokens.working(t, cfg["security"]["api_token_max_days"], now)]
    accounts, enrolled = ctx.accounts(), ctx.enrolled()
    failed = audit.counts_since(conn, ("login_failed", "mfa_failed", "login_blocked"), day_ago)
    last = state.get(advisories.RESULT_KEY) or {}
    tiles = {
        # Si la última no pudo preguntar, las que se conocían (con su fecha); sin ninguna, no se sabe
        "vulns": {"value": last.get("vuln_total") if last.get("vulns_ok") or last.get("vuln_total") else None,
                  "worst": last.get("worst", ""), "at": advisories.asked_at(last) or last.get("at", ""),
                  "vulnerable_count": last.get("vulnerable_count", 0)},
        "bans": {"value": bans, "automatic": automatic},
        "failed": {"value": failed["login_failed"] + failed["mfa_failed"], "blocked": failed["login_blocked"]},
        "sessions": {"value": len(open_sessions), "admin_count": sum(1 for s in open_sessions if s["role"] == "admin")},
        "mfa": {"value": sum(1 for u in accounts if u["id"] in enrolled), "total": len(accounts),
                "state": worst(checks, ("admins_mfa", "users_mfa"))},
        "tokens": {"value": len(valid_tokens),
                   "service_count": sum(1 for t in valid_tokens if t["source"] == people.SERVICE)},
        "integrity": _integrity_tile(ctx),
        "backup": _backup_tile(cfg, state, checks),
    }
    # Los sucesos, en una frase (como en el Resumen), con quién (su nombre de ahora) y desde dónde
    rows = audit.recent(conn, EVENTS_SHOWN, min_level="warning")
    found = people.of_rows(conn, rows, uid_column="user_uid")
    events = [{**sentence(r, found.get(r["username"], uid=r["user_uid"])), "ip": r["ip"] or "",
               "kind": r["level"] or "warning", "first_at": r["at"], "last_at": r["at"]} for r in rows]
    return {"posture": checks, "posture_summary": posture.summary(checks), "tiles": tiles, "enrolled": enrolled,
            "posture_groups": {st: [r for r in checks if r["state"] == st] for st in ("bad", "warn", "info", "ok")},
            "events": periods.by_day(events, zone_of(cfg)), "severity_names": SEVERITY_LABELS, "state_names": posture.STATE_LABELS,
            # Se pone al día sola: sucesos de aviso o más, ajustes, tokens y 2 pasos (core/posture._live), bloqueos e
            # intentos (core/blocking._live) y un resultado nuevo de vulnerabilidades (static/js/live.js)
            "live": live.config([changes.SECURITY, changes.BLOCKING, changes.ADVISORIES])}


def _backup_tile(cfg: dict, maint_state: dict, checks: list[dict]) -> dict:
    """La cifra de las copias de seguridad: la última automática, cada cuánto y su estado (el de su comprobación)."""
    check = next((c for c in checks if c["key"] == "backups"), None)
    return {"last": str(maint_state.get("backup") or ""), "hours": maintenance.scheduled_hours(cfg, "backup"),
            "state": check["state"] if check and check["state"] in ("bad", "warn") else None}
