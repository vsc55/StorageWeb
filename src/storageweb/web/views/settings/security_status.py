"""*Seguridad → Estado de la seguridad* (el tablero: cifras de un vistazo, la lista de comprobación de
``core/posture.py`` y los últimos sucesos de seguridad) y *Seguridad → Vulnerabilidades* (``core/advisories.py``:
el último resultado; el botón, su barra de progreso y la comprobación en marcha están en ``system.py``)."""
from __future__ import annotations


from .... import __version__
from ....core import advisories, advisory_history, dependencies, maintenance, posture
from ....core import audit, overview, people
from ....core import sessions
from ....core import ipban
from ....core import tokens
from ... import forms, live, nav
from .... import changes
from ...context import boot_config, get_db, maintenance_state, network_diagnosis, runtime
from ....clock import iso_ago, now_iso

EVENTS_SHOWN = 12


def _active_bans(conn) -> tuple[int, int]:
    """IPs bloqueadas ahora mismo: ``(total, automáticas)`` (las caducadas no cuentan)."""
    now = now_iso()
    rows = [r for r in ipban.list_rules(conn, "ban") if not r["expires_at"] or r["expires_at"] > now]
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


def security_context(cfg: dict) -> dict:
    conn = get_db()
    state = maintenance_state()
    now, day_ago = now_iso(), iso_ago(hours=24)
    ctx = posture.Context(conn, cfg, boot_config(), state, network_diagnosis(cfg), runtime().secrets_key is not None)
    checks = posture.collect(ctx)
    for row in checks:
        row["url"] = nav.PAGES[row["page"]].url() + (f"#{row['anchor']}" if row["anchor"] else "")
    bans, automatic = _active_bans(conn)
    open_sessions = sessions.list_all(conn)
    valid_tokens = [t for t in tokens.list_all(conn)
                    if not t["expires_at"] or t["expires_at"] > now]
    accounts, enrolled = ctx.accounts(), ctx.enrolled()
    failed = audit.counts_since(conn, ("login_failed", "mfa_failed", "login_blocked"), day_ago)
    last = state.get(advisories.STATE_KEY) or {}
    tiles = {
        "vulns": {"value": last.get("vuln_total") if last.get("vulns_ok") else None, "worst": last.get("worst", ""),
                  "at": last.get("at", ""), "packages": last.get("vuln_packages", 0)},
        "bans": {"value": bans, "automatic": automatic},
        "failed": {"value": failed["login_failed"] + failed["mfa_failed"], "blocked": failed["login_blocked"]},
        "sessions": {"value": len(open_sessions), "admins": sum(1 for s in open_sessions if s["role"] == "admin")},
        "mfa": {"value": sum(1 for u in accounts if u["id"] in enrolled), "total": len(accounts)},
        "tokens": {"value": len(valid_tokens)},
        "integrity": _integrity_tile(ctx),
        "backup": _backup_tile(cfg, state, checks),
    }
    # Los sucesos, en una frase (como en el Resumen), con quién (su nombre de ahora) y desde dónde
    rows = audit.recent(conn, EVENTS_SHOWN, min_level="warning")
    found = people.of_rows(conn, rows, uid="user_uid")
    events = [{**overview.sentence(r, found.get(r["username"], uid=r["user_uid"])), "ip": r["ip"] or ""} for r in rows]
    return {"posture": checks, "posture_summary": posture.summary(checks), "tiles": tiles, "enrolled": enrolled,
            "events": events,
            # Se pone al día sola: sucesos de aviso o más, ajustes, tokens y 2 pasos (core/posture._live), bloqueos e
            # intentos (core/ipban._live) y un resultado nuevo de vulnerabilidades (static/js/live.js)
            "live": live.config([changes.SECURITY, changes.BLOCKING, changes.ADVISORIES])}


def _backup_tile(cfg: dict, state: dict, checks: list[dict]) -> dict:
    """La cifra de las copias de seguridad: la última automática, cada cuánto y su estado (el de su comprobación)."""
    check = next((c for c in checks if c["key"] == "backups"), None)
    return {"last": str(state.get("backup") or ""), "hours": maintenance.scheduled_hours(cfg, "backup"),
            "state": check["state"] if check and check["state"] in ("bad", "warn") else None}


def vulnerabilities_context() -> dict:
    """*Seguridad → Vulnerabilidades*: el último resultado y la comprobación en marcha (el botón y su barra)."""
    from datetime import datetime  # noqa: PLC0415

    from ....clock import utcnow  # noqa: PLC0415
    from ....i18n import format_duration  # noqa: PLC0415
    # Con lo de cada una: si su versión nueva ya se puede poner o espera al plazo (cambia con los días)
    last = advisories.with_ripeness(maintenance_state().get(advisories.STATE_KEY))
    ago = ""
    if last and last.get("at"):
        try:
            ago = format_duration(max(0, int((utcnow() - datetime.fromisoformat(last["at"])).total_seconds())))
        except (TypeError, ValueError):
            ago = ""
    # Cada cuánto se comprueba sola (la tarea de mantenimiento) y cuándo toca: el menú del botón
    from ...context import settings  # noqa: PLC0415
    from .maintenance import how_often, next_text  # noqa: PLC0415
    task, cfg = maintenance.find_task("dependency_check"), settings()
    scheduled = bool(task and task.hours(cfg))
    auto = how_often(task, cfg) if scheduled else ""
    nxt = next_text(task, cfg, maintenance_state().get(task.name)) if scheduled else ""
    # Las dependencias entre ellas (¿por qué está instalada?, el árbol y el diagrama) y la vista elegida, recordada
    graph = dependencies.Graph(last.get("rows") or []) if last else None
    return {"advisories": last, "advisories_ago": ago, "advisories_job": advisories.job_status(),
            "advisories_auto": auto[:1].lower() + auto[1:], "advisories_next": nxt[:1].lower() + nxt[1:],
            "advisories_view": forms.remembered("view", "advisories_view", ADVISORY_VIEWS, "table"),
            "advisories_graph": graph,
            "advisories_graph_data": {"version": __version__, "nodes": graph.data()} if graph else None,
            # La pestaña Estado: las cifras, los gráficos de los días elegidos (recordados) y lo que ha pasado
            # Se pone al día sola con un resultado nuevo, también de la tarea programada (static/js/live.js)
            "live": live.config([changes.ADVISORIES]),
            "advisories_status": advisory_history.status(
                get_db(), last, int(forms.remembered("range", "advisories_range",
                                                     tuple(str(r) for r in advisory_history.RANGES),
                                                     str(advisory_history.DEFAULT_RANGE))))}


ADVISORY_VIEWS = ("table", "tree", "diagram")    # Vulnerabilidades: la tabla por estados, el árbol o el diagrama
