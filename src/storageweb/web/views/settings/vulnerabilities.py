"""*Seguridad → Vulnerabilidades* (``core/advisories/``): el último resultado con sus vistas (tabla, árbol y diagrama
de las dependencias) y la pestaña Ahora (:func:`context`), y la comprobación: empezarla en segundo
plano (:func:`vulnerabilities_check`) y su barra de progreso (:func:`vulnerabilities_check_status`)."""
from __future__ import annotations

from pathlib import Path

from flask import current_app, flash, g, jsonify

from .... import __version__, changes
from ....clock import zone_of
from ....core import advisories, maintenance, periods
from ....core.advisories import history as advisory_history
from ....core.advisories import dependencies
from ....core.advisories.common import SEVERITY_LABELS, error_text
from ....core.advisories.vulns import by_state
from ....i18n import _
from ... import background, forms, live
from ...context import boot_config, get_db, maintenance_state, settings
from ...guards import admin_required, client_ip, wants_json
from . import bp
from .common import to_page

ADVISORY_VIEWS = ("table", "tree", "diagram")    # Vulnerabilidades: la tabla por estados, el árbol o el diagrama
# «Qué ha pasado»: el icono de cada hecho (core/advisories/history.EVENT_GROUPS) y el tono de los que no son «bien»
STORY_ICONS = {"first": "list", "vuln_new": "alert", "vuln_fixed": "check-circle", "updated": "sync", "added": "plus",
               "removed": "delete", "published": "clock", "ready": "check"}
STORY_TONES = {"first": "info", "vuln_new": "bad", "added": "info", "removed": "info", "published": "warn"}


def context() -> dict:
    """*Seguridad → Vulnerabilidades*: el último resultado y la comprobación en marcha (el botón y su barra)."""
    from ....i18n import duration_since  # noqa: PLC0415
    # Con lo de cada una: si su versión nueva ya se puede poner o espera al plazo (cambia con los días)
    last = advisories.with_ripeness(maintenance_state().get(advisories.RESULT_KEY))
    ago = duration_since(last.get("at")) if last else ""
    # Cada cuánto se comprueba sola (la tarea de mantenimiento) y cuándo toca: el menú del botón
    from ...context import settings  # noqa: PLC0415
    from .maintenance import how_often, next_text  # noqa: PLC0415
    task, cfg = maintenance.find_task("vulnerability_check"), settings()
    scheduled = bool(task and task.hours(cfg))
    auto = how_often(task, cfg) if scheduled else ""
    nxt = next_text(task, cfg, maintenance_state().get(task.name)) if scheduled else ""
    # Las dependencias entre ellas (¿por qué está instalada?, el árbol y el diagrama) y la vista elegida, recordada
    status = advisory_history.status(get_db(), last, forms.remembered(
        "period", "advisories_period", advisory_history.PERIODS, advisory_history.DEFAULT_PERIOD))
    graph = dependencies.Graph(last.get("rows") or []) if last else None
    return {"advisories": last, "advisories_ago": ago, "advisories_job": advisories.job_status(),
            "advisories_error": error_text(last["vulns_error"]) if last and last.get("vulns_error") else "",
            "severity_names": SEVERITY_LABELS,
            # Las filas por estado (los grupos de la tabla) y las cifras de la banda (core/advisories/vulns.by_state)
            "advisories_state": by_state(last.get("rows") or []) if last else None,
            "advisories_auto": auto[:1].lower() + auto[1:], "advisories_next": nxt[:1].lower() + nxt[1:],
            "advisories_view": forms.remembered("view", "advisories_view", ADVISORY_VIEWS, "table"),
            "advisories_graph": graph,
            "advisories_graph_data": {"version": __version__, "nodes": graph.data()} if graph else None,
            # La pestaña Ahora: las cifras, los gráficos de los días elegidos (recordados) y lo que ha pasado
            # Se pone al día sola con un resultado nuevo, también de la tarea programada (static/js/live.js)
            "live": live.config([changes.ADVISORIES]),
            "advisories_status": status, "advisories_story_icons": STORY_ICONS, "advisories_story_tones": STORY_TONES,
            "advisories_story": periods.by_day(
                [{**e, "first_at": e["at"], "last_at": e["at"]} for e in status["events"]], zone_of(cfg))}


@bp.route("/vulnerabilities/check", methods=["POST"])
@admin_required
def vulnerabilities_check():
    """Empieza a preguntar a PyPI, npm y OSV.dev por lo instalado (versiones nuevas y vulnerabilidades), en segundo
    plano (``core.advisories.run_job``). Si ya hay una en marcha (otra pestaña, otro administrador o la automática),
    no empieza otra. El navegador sigue el avance con :func:`vulnerabilities_check_status`; sin JavaScript, se vuelve a la
    página."""
    as_json = wants_json()
    rows = advisories.default_rows(Path(current_app.static_folder) / "vendor")
    if not advisories.try_start(g.user["username"], len(rows)):
        if as_json:
            return jsonify(advisories.job_status()), 409
        flash(_("A check is already running."), "info")
        return to_page("vulnerabilities", "advisories")
    args = (rows, boot_config()["database"], g.user["username"], client_ip(), None,
            int(settings()["vulnerabilities"]["min_days"]),
            int(settings()["vulnerabilities"]["history_keep_days"]))
    background.launch("advisories", advisories.run_job, *args)
    if as_json:
        return jsonify(advisories.job_status()), 202
    flash(_("Checking the libraries in the background: the result will be here when it finishes."), "info")
    return to_page("vulnerabilities", "advisories")


@bp.route("/vulnerabilities/check/status")
@admin_required
def vulnerabilities_check_status():
    """Cómo va la comprobación en marcha (la barra de progreso), o cómo acabó la última."""
    return jsonify(advisories.job_status())
