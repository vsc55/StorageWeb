"""Sistema → Mantenimiento: las tareas programadas (qué hacen, cada cuánto, la última vez y lo que encontraron, su
historial y «Ejecutar ahora», una o varias), cada cuánto se ejecuta cada una (pestaña *Programación*, el ajuste
``maintenance.schedule``; las que dependen de un ajuste de otra página enlazan a ella) y la base de datos (compactar,
limpiar la auditoría).

Las ejecuta solas el programador del servicio (``web/background.start_scheduler``: cada minuto mira cuáles tocan).
«Ejecutar ahora» es una tarea en segundo plano como las de archivos (``core/jobs.py``, ``web/views/jobs.py``): con
JavaScript, ``jobs.js`` la empieza con ``POST /jobs`` y abre la ventana con la barra, «Seguir en segundo plano» y
«Cancelar»; sin él, el formulario llega aquí y la página dice que está en marcha."""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta

from babel.dates import get_day_names
from babel.lists import format_list

from flask import abort, flash, g, jsonify, render_template, request, session, url_for

from .... import metrics
from ....clock import local_today, parse_iso, utcnow, zone_of
from ....core.audit import page as audit_page
from ....core import audit, database, blocking, jobs, links, maintenance, maintenance_now, people, periods
from ....settings import ConfigError, fields
from ....settings.checks import calendar_spec
from ....i18n import (_, _l, format_age, format_datetime, format_day, format_duration, format_number, format_size,
                      format_time, format_until, get_locale, ngettext)
from ... import forms, nav, occupancy, search, transfers
from ...context import boot_config, get_db, runtime, settings
from ...guards import admin_required, audit_event, wants_json
from ..jobs import link_figures, start_maintenance, task_links
from . import retention
from . import bp
from .common import BLOCK_FOR, action_done, form_int, to_page


def _page_of(key: str):
    """La página de ajustes ``key`` (su nombre y su dirección), o ``None``."""
    return next((page for zone in nav.ZONES for page in zone.pages if page.key == key), None)


# Las pestañas de la página. Solo se pinta entera la abierta (:func:`open_tab`); las demás, un hueco que trae su
# contenido al abrirla (admin/forms.js, data-tab-load: la página con ``?tab=<pestaña>``). Cada hueco dice lo que su
# pestaña necesita sin pintarla: los ajustes cambiados que tiene (el número de la pestaña) y las anclas de dentro
# (#f-…, #mt-task-…: un enlace de otra página la abre)
TABS = (("now", _l("Now")), ("tasks", _l("Scheduled tasks")), ("schedule", _l("Schedule")),
        ("background", _l("In the background")), ("services", _l("Services")), ("database", _l("Database")),
        ("keep", _l("How long it is kept")))
TAB_KEYS = tuple(key for key, _label in TABS)
# Los parámetros de la dirección que son de una pestaña (sus vistas, su periodo): la que se pinta entera
TAB_ARGS = {"now_view": "now", "period": "now", "view": "tasks", "task": "tasks", "schedule_view": "schedule",
            "schedule_task": "schedule", "keep_view": "keep"}
TAB_KEY = "maintenance_tab"        # la sesión: la última abierta (sin ?tab=, al volver a la página)


def _tab_of_field(field: str) -> str | None:
    """La pestaña donde está un ajuste de esta página (un error al guardar abre la suya)."""
    if field in retention.PATHS:
        return "keep"
    return "schedule" if field.startswith("maintenance.") else None


def open_tab(error_field: str | None = None) -> str:
    """La pestaña que se pinta entera: la pedida (``?tab=``), la de los parámetros de su vista, la del campo con un
    error o la última abierta (se recuerda en la sesión)."""
    asked = request.args.get("tab")
    if asked not in TAB_KEYS:
        asked = next((tab for arg, tab in TAB_ARGS.items() if arg in request.args), None)
    if asked is None and error_field:
        asked = _tab_of_field(error_field)
    if asked in TAB_KEYS:
        session[TAB_KEY] = asked
        return asked
    kept = session.get(TAB_KEY)
    return kept if kept in TAB_KEYS else TAB_KEYS[0]


def _tabs(cfg: dict, tab: str, rows: list[dict], services_state: str) -> dict[str, dict]:
    """Lo de cada pestaña para la plantilla: su nombre, si se pinta entera, la dirección que trae su contenido, los
    ajustes cambiados que tiene (los guardados desde la web: los que tienen «Restablecer») y sus anclas."""
    modified = runtime().modified_paths(get_db(), cfg)
    origins = runtime().origins(get_db(), cfg)
    own = {f for f in fields.FIELDS if fields.page_of(f) == "maintenance"}
    changed: dict[str, set[str]] = {}
    for field in modified:
        own_field = next((f for f in own if field == f or field.startswith(f + ".")), None)
        if own_field and origins.get(field, "web") == "web":
            changed.setdefault(_tab_of_field(own_field) or "", set()).add(own_field)
    anchors = {"tasks": ["mt-task-history", *("mt-task-" + r["name"] for r in rows)], "services": ["mt-service-closures"],
               "schedule": ["f-" + f.replace(".", "-") for f in own if _tab_of_field(f) == "schedule"] +
               ["f-schedule-" + r["name"] for r in rows],
               "keep": ["f-" + f.replace(".", "-") for f in retention.PATHS]}
    # El punto naranja de las pestañas: lo mismo que la banda y el aviso del Resumen (core/maintenance._alerts), cada
    # cosa en la pestaña donde se ve — las tareas que revisar, el programador parado y los servicios cerrados
    from flask import current_app  # noqa: PLC0415

    from ...background import scheduler_status  # noqa: PLC0415
    review = sum(1 for r in rows if r["tone"] in ("warn", "bad"))
    state_labels = {"services": services_state,
              "tasks": ngettext("%(num)s task to review", "%(num)s tasks to review", review) if review else "",
              "background": "" if current_app.testing or scheduler_status(current_app)["running"]
              else _("The scheduled tasks are not running")}
    return {key: {"key": key, "label": label, "eager": key == tab,
             "url": url_for("settings.page", page_key="maintenance", tab=key),
             "changed": " ".join(sorted(changed.get(key, ()))), "anchors": " ".join(anchors.get(key, ())),
             "state_label": state_labels.get(key, "")} for key, label in TABS}


def context(cfg: dict, maint_state: dict, error_field: str | None = None) -> dict:
    """Lo que enseña la página: la banda (en todas) y lo de la pestaña abierta (:func:`open_tab`); las demás se traen
    al abrirlas. Cada tarea con cada cuánto (horas; 0 = desactivada), la última vez, lo último que encontró y si está
    en marcha (la banda, *Tareas programadas* y *Programación*); con ``?task=<tarea>``, su historial (sin
    JavaScript); la base de datos, lo que corre, los servicios y cuánto se guarda, solo en su pestaña."""
    tab = open_tab(error_field)
    results = maint_state.get(maintenance.RESULTS_KEY) or {}
    tones = maintenance.recent_tones(get_db())
    rows = []
    for t in maintenance.tasks():
        try:
            hours, minutes = t.hours(cfg), t.interval(cfg)
        except Exception:  # noqa: BLE001 (unos ajustes raros no rompen la página)
            hours, minutes = 0, 0
        result = results.get(t.name)
        page = _page_of(t.page) if t.page else None
        # El enlace va al campo del que depende (abre su pestaña): «#f-<ruta con guiones>», como el buscador
        field = t.field_of(cfg)
        page_url = (page.url() + ("#f-" + field.replace(".", "-") if field else "")) if page else ""
        choices = list(maintenance.SCHEDULE_CHOICES)
        if t.configurable and minutes not in choices:
            choices = sorted([*choices, minutes])
        last = maint_state.get(t.name)
        details, audit = task_links(t)
        described = link_figures(maintenance.describe(result), details, audit)
        running = maintenance.is_running(t.name)
        cal = t.calendar(cfg) if hours else None
        rows.append({"name": t.name, "label": t.label, "hint": t.hint, "icon": t.icon, "hours": hours,
                     "interval_text": how_often(t, cfg), "last": last, "running": running,
                     # A una hora (Programación): el modo y lo que lleva el formulario
                     **_calendar_fields(cal),
                     "result": described, "result_created_by": result.get("created_by") if result else None,
                     "configurable": t.configurable, "minutes": minutes, "default_minutes": t.minutes,
                     "available": t.available(cfg),
                     "choices": [(m, _every(m / 60)) for m in choices] if t.configurable else [],
                     "page_label": page.label if page else "", "page_url": page_url,
                     "field_label": fields.label(field) if field else "",
                     # Para las vistas de prueba: estado, «hace…», «en…», tema y cómo fueron las últimas
                     "tone": "run" if running else ("off" if not hours else (described["tone"] if described else "none")),
                     "headline": described["headline"] if described else _("No result yet"),
                     "last_rel": _ago(last), "next_rel": next_text(t, cfg, last), "next_at": _next_at(t, cfg, last, running),
                     "topic": t.topic,
                     "topic_label": GROUPS.get(t.topic, GROUPS["other"]), "tones": tones.get(t.name, []),
                     "details": details})
    view = forms.remembered("view", "maintenance_view", [k for k, _label, _icon in VIEWS], "compact")
    chosen = next((r for r in rows if r["name"] == request.args.get("task")), None) or \
        next((r for r in rows if r["tone"] in ("warn", "bad", "run")), rows[0] if rows else None)
    # ``?task=``: en Paneles, la elegida; en las demás vistas, la que enseña su historial debajo (sin JavaScript)
    pointed = maintenance.find_task(request.args.get("task", "")) if tab == "tasks" and view != "panels" else None
    history = {"name": pointed.name, "label": pointed.label, "runs": _runs(pointed.name)} if pointed is not None else None
    schedule_view = forms.remembered("schedule_view", "maintenance_schedule_view", [k for k, _label, _icon in SCHEDULE_VIEWS], "table")
    schedule_extras(rows)
    # Paneles: la elegida (también una que se programa en otra página: dice dónde), si no la primera de aquí
    schedule_task = next((r for r in rows if r["name"] == request.args.get("schedule_task")), None) or \
        next((r for r in rows if r["configurable"]), None)
    if schedule_task and schedule_view == "panels" and tab == "schedule":
        schedule_task["timeline"] = _timeline(schedule_task, maintenance.find_task(schedule_task["name"]), cfg)
    # La vista Agenda: lo que viene (por la próxima vez), lo último que corrió y las que solo van a mano
    agenda = {"next": sorted((r for r in rows if r["hours"] or r["running"]), key=lambda r: r["next_at"]),
              "latest": sorted((r for r in rows if r["last"]), key=lambda r: r["last"], reverse=True),
              "off_tasks": [r for r in rows if not r["hours"]]}
    db = db_context(cfg, maint_state) if tab == "database" else None
    services = services_context(cfg) if tab == "services" else \
        {"services_state": _services_state(blocking.closures(cfg))}
    out = {"tasks": rows, "agenda": agenda, "db_check_task": database.CHECK_TASK,
           "db_vacuum_task": database.VACUUM_TASK, "active_count": sum(1 for r in rows if r["hours"]), "history": history,
           "schedule_view": schedule_view, "schedule_views": SCHEDULE_VIEWS,
           "schedule_task": schedule_task, "week_days": _week_days(), "week_letters": _week_days("narrow"),
           "server_tz": maintenance.server_tz_label(),
           "views": VIEWS, "view": view, "chosen": chosen,
           "chosen_runs": _runs(chosen["name"], 5) if chosen and view == "panels" and tab == "tasks" else [],
           "groups": [(key, label, [r for r in rows if r["topic"] == key]) for key, label in GROUPS.items()
                      if any(r["topic"] == key for r in rows)],
           "db": db, "maint_band": band_context(cfg, rows, db["size"] if db else None), "maint_state": maint_state,
           "maint_tab": tab, "maint_tabs": _tabs(cfg, tab, rows, services["services_state"]), **services}
    if tab == "now":
        out["maint_now"] = now_context(cfg, maint_state)
    if tab == "background":
        out["background"] = background_context()
    if tab == "keep":
        out.update(keep_context(cfg, maint_state))
    return out


def keep_context(cfg: dict, maint_state: dict | None = None) -> dict:
    """La pestaña *Cuánto se guarda* (views/settings/retention.py): los temas con sus límites y lo que hay de cada uno
    (core/database.retention_facts, más las miniaturas del disco), la vista (``keep_view``: Lista y ficha, Interruptor o
    Tabla; se recuerda) y lo de la auditoría (cuántas entradas borraría lo escrito)."""
    from ....core.preview import thumbnails  # noqa: PLC0415
    conn = get_db()
    facts = database.retention_facts(conn, cfg, maint_state)
    thumbs = thumbnails.usage(boot_config()["data_dir"])["count"]
    facts["preview.thumbnail_keep_unused_days"] = {"count": thumbs, "oldest_at": None, "would": None,
                                                   "text": ngettext("%(num)s thumbnail", "%(num)s thumbnails", thumbs)}
    view = forms.remembered("keep_view", "maintenance_keep_view", list(retention.VIEWS), "panels")
    groups = retention.rows(cfg, facts)
    for g in groups:
        key = retention.PAGES.get(g["icon"], "")
        zone = next((z for z in nav.ZONES for page in z.pages if page.key == key), None) if key else None
        page = _page_of(key) if key else None
        g["url"], g["page_label"] = (page.url(), page.label) if page else ("", "")
        g["zone_label"] = zone.label if zone else ""
    return {"retention_groups": groups, "audit_retention": audit_page.retention(conn, cfg),
            "keep_view": view, "keep_views": retention.VIEW_LABELS, "keep_view_icons": retention.VIEW_ICONS,
            "keep_icons": retention.NOTE_ICONS}


def now_context(cfg: dict, maint_state: dict | None = None) -> dict:
    """La pestaña *Ahora* (core/maintenance_now): el periodo (``period``) y la vista (``now_view``: Resumen o
    Cuadrícula), los dos recordados, y lo de ese periodo con los textos ya hechos (tiempo, quién)."""
    period = forms.remembered("period", "maintenance_period", list(periods.PERIODS), periods.DEFAULT_PERIOD)
    view = forms.remembered("now_view", "maintenance_now_view", list(maintenance_now.VIEWS), "summary")
    found = maintenance_now.overview(get_db(), cfg, period, maint_state)
    found["view"] = view
    found["keep_days"] = maintenance.summary_keep_days(cfg)
    found["work"] = _took(found["totals"]["duration_seconds"])
    for s in found["slow"]:
        s["duration_text"] = _took(s["duration_seconds"])
    for day in found["story"]:
        for it in day["items"]:
            it["duration_text"] = _took(it["duration_seconds"])
    # La cuadrícula: el nombre de cada columna (uno de cada pocos, si son muchas) y lo que dice cada casilla
    heads = [_column_head(start, found["step"]) for start in found["frame"].starts]
    every = max(1, -(-len(heads) // 10))
    found["heads"] = [{"text": h, "show": i % every == 0 or i == len(heads) - 1} for i, h in enumerate(heads)]
    for row in found["grid"]:
        for cell, head in zip(row["cells"], heads, strict=True):
            cell["title"] = _cell_title(head, cell)
    found["warned_text"] = " · ".join(f"{t['label']} {t['warn']}" for t in found["warned"][:2])
    found["failed_text"] = " · ".join(f"{t['label']} {t['failed']}" for t in found["failed_tasks"][:2])
    found["last_failed_rel"] = _ago(found["last_failed"]) if found["last_failed"] else ""
    return {**found, "labels": periods.PERIOD_LABELS, "views": maintenance_now.VIEW_LABELS,
            "view_icons": maintenance_now.VIEW_ICONS, "outcome_labels": maintenance_now.OUTCOME_LABELS,
            "outcome_series": maintenance_now.OUTCOME_SERIES}


def _column_head(start, step: str) -> str:
    """El nombre de una columna de *Ahora*: la hora, el día o la semana."""
    if step == "hour":
        return format_time(start)
    if step == "week":
        return _("week of %(date)s", date=format_day(start.isoformat()))
    return format_day(start.isoformat())


def _cell_title(head: str, cell: dict) -> str:
    """Lo que dice una casilla de la cuadrícula al pasar el ratón: cuándo, cuántas veces y cómo fueron."""
    if not cell["runs"]:
        return f"{head} · {_('it did not run')}"
    parts = [ngettext("%(num)s time", "%(num)s times", cell["runs"])]
    if cell["fixed"]:
        parts.append(ngettext("%(num)s with changes", "%(num)s with changes", cell["fixed"]))
    if cell["warn"]:
        parts.append(ngettext("%(num)s with warnings", "%(num)s with warnings", cell["warn"]))
    if cell["failed"]:
        parts.append(ngettext("%(num)s failed", "%(num)s failed", cell["failed"]))
    return " · ".join([head, *parts])


def band_context(cfg: dict, rows: list[dict], db_size: int | None = None) -> dict:
    """La banda de arriba (en todas las pestañas): si el programador está en marcha, cuántas tareas activas de cuántas,
    la última vuelta, las que hay que revisar, los servicios cerrados y lo que ocupa la base de datos."""
    from flask import current_app  # noqa: PLC0415

    from ...background import scheduler_status  # noqa: PLC0415
    status = scheduler_status(current_app)
    review = [str(r["label"]) for r in rows if r["tone"] in ("warn", "bad")]
    closed = blocking.closures(cfg)
    return {"running": status["running"], "active_count": sum(1 for r in rows if r["hours"]), "total": len(rows),
            "last_rel": _ago(status["last_run_at"]) if status["last_run_at"] else "", "review": review,
            "review_text": format_list(review, locale=get_locale()) if review else "",
            "closed": [str(blocking.SERVICE_LABELS[s]) for s in blocking.CLOSABLE if s in closed],
            "db_size": database.size(get_db()) if db_size is None else db_size,
            "tone": "warn" if not status["running"] or review or closed else "ok"}


def _sizes_in_backups(cfg: dict) -> dict[str, int]:
    """Lo que ocupaba la base de datos el día de cada copia de seguridad (fecha → tamaño; la más nueva de cada día),
    para los días de *Cómo ha crecido* que no tienen nada apuntado. Solo las copias con su ficha al lado (el .json):
    abrir una copia para leerlo tarda."""
    from ....core import backups  # noqa: PLC0415
    from ....core.backups import archive  # noqa: PLC0415
    from ....core.backups import page as backups_page  # noqa: PLC0415
    boot = boot_config()
    folder, zone, out = backups.backup_dir(boot), zone_of(cfg), {}
    for item in backups.list_backups(boot):                 # la más nueva primero
        path = folder / item["name"]
        if not archive.info_path(path).exists():
            continue
        found = backups_page.sizes(path)
        size = found.get(archive.DB_FILE, 0) + found.get(archive.FINDER_FILE, 0)
        day = parse_iso(item["created_at"]).astimezone(zone).date().isoformat() if item.get("created_at") else ""
        if size and day:
            out.setdefault(day, int(size))
    return out


def db_context(cfg: dict, maint_state: dict | None = None) -> dict:
    """La pestaña *Base de datos* (core/database): la ficha, lo que guarda, cómo ha crecido y la última compactación
    (de la auditoría) con su antes y después."""
    conn = get_db()
    last = next(iter(audit.recent(conn, limit=1, action="db_vacuumed")), None)
    vacuum = None
    if last is not None:
        sizes = database.describe_vacuum(last["detail"] or "")
        vacuum = {"at": last["at"], "user": last["username"] or "", "uid": last["user_uid"],
                  "before": sizes[0] if sizes else "", "after": sizes[1] if sizes else ""}
    found = database.overview(conn, cfg, vacuum, audit.oldest(conn), maint_state, _sizes_in_backups(cfg))
    for part in found["parts"]["rows"]:
        page = _page_of(part["page"]) if part["page"] else None
        part["url"], part["page_label"] = (page.url(), page.label) if page else ("", "")
    growth = found["growth"]
    growth["per_day_text"] = (("+" if growth["per_day"] >= 0 else "−") + format_size(abs(round(growth["per_day"]))))\
        if growth["per_day"] is not None else ""
    return found


# --------------------------------------------------------------------------- Programación: los diseños de prueba

SCHEDULE_VIEWS = (("table", _l("Table"), "list"), ("groups", _l("By topic"), "folder"), ("panels", _l("Panels"), "panels"))
PRESETS = (10, 60, 360, 1440, 10080, 0)      # los botones de frecuencia (Paneles)
UNITS = (("minutes", 1, _l("minutes")), ("hours", 60, _l("hours")), ("days", 1440, _l("days")))


def schedule_extras(rows: list[dict]) -> None:
    """Lo que necesitan los diseños de la pestaña Programación: si va distinta de la de serie, número y unidad (el
    intervalo libre) y los botones de frecuencia."""
    for r in rows:
        minutes = r["minutes"] if r["configurable"] else 0
        base = minutes or r["default_minutes"] or 60
        unit = next(u for u in reversed(UNITS) if base % u[1] == 0)
        r.update({
            "modified": r["configurable"] and minutes != r["default_minutes"],
            "count": base // unit[1], "unit": unit[0],
            "presets": [(m, _short(m)) for m in PRESETS],
            "custom": r["configurable"] and minutes not in PRESETS,
            # Lo que tiene puesto (aunque ahora no se ejecute porque falta algo): «Cada 10 minutos», «Nunca»
            "schedule_text": r["calendar_short"] or (_every(minutes / 60) if minutes else _("Never (only by hand)")),
        })


TIMELINE_HOURS = 24      # Paneles: la línea va de 24 h antes de ahora a 24 h después


def _timeline(row: dict, task, cfg: dict) -> dict:
    """Paneles de Programación: las ejecuciones de las últimas 24 horas (con cómo fueron, del historial) y las que
    tocan en las próximas 24 (cada cuánto o a su hora fija: ``Task.upcoming``), como posiciones (%) en una línea de
    48 h con «ahora» en medio; y su escala. Las horas, en la zona de la programación."""
    now = utcnow()
    tz = maintenance.schedule_tz(cfg)
    span = timedelta(hours=TIMELINE_HOURS)
    start = now - span

    def left(moment: datetime) -> float:
        return round(max(0.0, min(1.0, (moment - start) / (2 * span))) * 100, 2)

    past = []
    for run in maintenance.history(get_db(), row["name"], 200):      # la más nueva primero
        try:
            when = datetime.fromisoformat(run["started_at"])
        except (TypeError, ValueError):
            continue
        if when < start:
            break
        who = run["created_by"] if run["by_hand"] else _("Scheduled")
        past.append({"left": left(when), "tone": run["result"]["tone"],
                     "title": f"{format_datetime(when.astimezone(tz))} · {who} · {run['result']['headline']}"})
    upcoming = [{"left": left(when), "title": format_datetime(when.astimezone(tz))}
                for when in (task.upcoming(cfg, row["last"], now, now + span) if task else [])]
    half = TIMELINE_HOURS // 2
    ticks = [(0.0, _("%(num)s h ago", num=TIMELINE_HOURS)), (25.0, _("%(num)s h ago", num=half)),
             (75.0, _("in %(num)s h", num=half)), (100.0, _("in %(num)s h", num=TIMELINE_HOURS))]
    # Muchas (cada hora o menos): rayas finas en lugar de puntos, que se taparían unos a otros
    return {"past": past, "next": upcoming, "ticks": ticks, "dense": max(len(past), len(upcoming)) > 12}


def _short(minutes: int) -> str:
    """La etiqueta corta de un botón de frecuencia: «10 min», «1 h», «6 h», «1 día», «1 sem.», «Nunca»."""
    if not minutes:
        return _("Never")
    if minutes < 60:
        return _("%(num)s min", num=minutes)
    if minutes < 1440:
        return _("%(num)s h", num=minutes // 60)
    if minutes % 10080 == 0:
        return _("%(num)s wk.", num=minutes // 10080)
    return ngettext("%(num)s day", "%(num)s days", minutes // 1440)


# --------------------------------------------------------------------------- En segundo plano

JOB_LABELS = {"delete": _l("Delete"), "move": _l("Move"), "copy": _l("Copy"), "restore": _l("Restore from the trash"),
              "purge": _l("Delete for good"), "empty": _l("Empty the trash")}
WAITING = "waiting"           # en marcha para quien la pidió, pero sin que le haya tocado (core/workers.py)
JOB_STATES = {jobs.RUNNING: _l("Running"), WAITING: _l("Waiting for its turn"), jobs.DONE: _l("Done"),
              jobs.CANCELLED: _l("Cancelled"), jobs.STOPPED: _l("Stopped"), jobs.FAILED: _l("It failed")}
JOB_TONES = {jobs.RUNNING: "run", WAITING: "off", jobs.DONE: "ok", jobs.CANCELLED: "warn", jobs.STOPPED: "warn"}
JOB_ICONS = {jobs.RUNNING: "sync", WAITING: "clock", jobs.DONE: "check", jobs.CANCELLED: "x", jobs.STOPPED: "x"}


def background_context() -> dict:
    """La pestaña *En segundo plano*: el programador, las tareas en segundo plano de todas las personas (en marcha y
    las que acaban de terminar) y los hilos del servicio, cada uno con un nombre que se entienda."""
    from flask import current_app  # noqa: PLC0415

    from ...background import scheduler_status  # noqa: PLC0415
    status = scheduler_status(current_app)
    now = time.time()
    status["next_rel"] = format_until(status["next_ts"] - now) if status["running"] and status["next_ts"] else ""
    status["last_rel"] = _ago(status["last_run_at"]) if status["last_run_at"] else ""
    status["started_rel"] = _ago(status["started_at"]) if status["started_at"] else ""
    labels = {t.name: str(t.label) for t in maintenance.tasks()}
    status["last_tasks"] = [labels.get(name, name) for name in status["last_tasks"]]
    rows, running = [], jobs.everyone()
    found = people.resolve(get_db(), ids=[job.user_id for job in running])     # quién, con su nombre de ahora
    for job in running:
        view = job.view()
        state = WAITING if job.waiting and job.state == jobs.RUNNING else job.state
        who = found.get(None, id=job.user_id)
        label = view["source_label"] if job.action == "maintenance" else \
            f"{JOB_LABELS.get(job.action, job.action)} · {ngettext('%(num)s item', '%(num)s items', job.total)}"
        where = "" if job.action == "maintenance" else \
            (f"{view['source_label']} → {view['destination_label']}" if view["destination_label"] else view["source_label"])
        if job.state == jobs.RUNNING:
            progress = f"{view['percent']} %" if state != WAITING and view["percent"] is not None else ""
            percent = view["percent"]
        else:
            progress = (view.get("result") or {}).get("headline") or f"{view['done']}/{view['total']}"
            percent = 100 if job.state == jobs.DONE else round(view["done"] * 100 / view["total"]) if view["total"] else 0
        rows.append({"label": label, "where": where, "who": who.name if who else "?", "state": state,
                     "state_label": JOB_STATES.get(state, state), "progress": progress,
                     "tone": JOB_TONES.get(state, "bad"), "icon": JOB_ICONS.get(state, "alert"),
                     "percent": percent, "current_item": view["current_item"] if job.state == jobs.RUNNING else "",
                     "started_text": _ago(job.started_at), "duration_text": _took(view["duration_seconds"])})
    last, last_end = parse_iso(status["last_run_at"]) if status["last_run_at"] else None, \
        parse_iso(status["last_ended_at"]) if status["last_ended_at"] else None
    status["duration_text"] = _took((last_end - last).total_seconds()) if last and last_end and last_end >= last else ""
    return {"scheduler": status, "jobs": rows, "threads": _threads(), "pulse": _pulse(status["rounds"], labels, now),
            "in_use": _in_use(), "no_room_count": int(metrics.total("storageweb_no_room_total")),
            "db_wait_text": _db_wait(),
            "running_count": sum(1 for r in rows if r["state"] == jobs.RUNNING),
            "waiting_count": sum(1 for r in rows if r["state"] == WAITING),
            "finished": sum(1 for r in rows if r["state"] not in (jobs.RUNNING, WAITING))}


# Qué es cada cosa de ``occupancy.usage`` y su icono
IN_USE = {"connections": (_l("Open connections"), "globe"), "threads": (_l("Requests being answered"), "sync"),
          "downloads": (_l("Downloads from the server disk"), "download"),
          "slow_downloads": (_l("ZIP files and downloads from remote locations"), "download"),
          "listings": (_l("Big folders listed by the network drive"), "folder"),
          "jobs": (_l("Background jobs"), "panels"), "searches": (_l("Searches"), "search")}


def _in_use() -> list[dict]:
    """Cuánto hay ocupado de cada cosa, de cuánto y cuánto espera."""
    from flask import current_app  # noqa: PLC0415
    out = []
    for kind, each in occupancy.usage(current_app).items():
        label, icon = IN_USE[kind]
        percent = min(round(each.used * 100 / each.limit), 100) if each.limit else None
        out.append({"kind": kind, "label": label, "icon": icon, "used": each.used, "limit": each.limit,
                    "waiting": each.waiting, "percent": percent,
                    "tone": "warn" if each.waiting or (percent or 0) >= 80 else ""})
    return out


def _db_wait() -> str:
    """Lo que espera de media un cambio para escribirse en la base de datos, desde que arrancó («0,4 ms»)."""
    count = metrics.total("storageweb_db_wait_seconds_count")
    if not count:
        return ""
    return f"{format_number(round(metrics.total('storageweb_db_wait_seconds_sum') * 1000 / count, 1))} ms"


PULSE_MINUTES = 60           # En segundo plano → Vueltas del programador: la última hora, una raya por minuto


def _pulse(rounds: list, labels: dict, now_ts: float) -> dict:
    """Las vueltas del programador de la última hora, una raya por minuto (la más antigua primero): ``ran`` = hizo
    alguna tarea (con cuáles, para el ``title``), ``idle`` = miró y no tocaba nada, ``none`` = no hubo vuelta (no estaba
    en marcha); y cuántos minutos de cada."""
    start = now_ts - PULSE_MINUTES * 60
    bars = [{"state": "none", "tasks": []} for _i in range(PULSE_MINUTES)]
    for at, ran in rounds:
        if at < start:
            continue
        bar = bars[min(PULSE_MINUTES - 1, int((at - start) // 60))]
        if ran:
            bar["state"] = "ran"
            bar["tasks"] += [labels.get(name, name) for name in ran if labels.get(name, name) not in bar["tasks"]]
        elif bar["state"] == "none":
            bar["state"] = "idle"
    for i, bar in enumerate(bars):
        ago = PULSE_MINUTES - i
        bar["title"] = (format_list(bar["tasks"], locale=get_locale()) if bar["tasks"] else
                        _("nothing was due") if bar["state"] == "idle" else _("no round")) + \
            " · " + ngettext("%(num)s minute ago", "%(num)s minutes ago", ago)
    return {"bars": bars, "ran": sum(1 for b in bars if b["state"] == "ran"),
            "idle": sum(1 for b in bars if b["state"] == "idle"),
            "tasks": sorted({t for b in bars for t in b["tasks"]})[:4]}


def _threads() -> list[dict]:
    """Los hilos del servicio (``storageweb-…``) con qué hacen; los de las tareas de arriba, como tales."""
    from ....core import advisories  # noqa: PLC0415
    from .... import siem  # noqa: PLC0415
    out = []
    for thread in sorted(threading.enumerate(), key=lambda t: t.name):
        name = thread.name
        if not name.startswith("storageweb-"):
            continue
        key = name[len("storageweb-"):]
        detail = ""
        if key == "scheduler":
            label = _("Task scheduler")
        elif key == "notify":
            label = _("Sending notifications")
        elif key == "downloads":
            label = _("Checking that the downloads in progress can go on")
            detail = _("Downloads: %(num)s", num=transfers.watched_count())
        elif key == "audit-forward":
            label = _("Sending the audit log to the SIEM")
            forward = siem.FORWARDER.status()
            detail = _("Queued: %(queued)s · sent: %(sent)s · dropped: %(dropped)s", queued=forward["queued"],
                       sent=forward["sent_count"], dropped=forward["dropped_count"])
        elif key.startswith("quota-"):
            label = _("Measuring the usage of «%(name)s»", name=key[len("quota-"):])
        elif key == "advisories":
            label = _("Checking the libraries for vulnerabilities")
            job = advisories.job_status()
            detail = f"{job.get('percent', 0)} %" if job.get("running") else ""
        elif key in JOB_LABELS or key == "maintenance":
            label = _("A background job (above)")
        else:
            label = key
        out.append({"name": name, "label": label, "detail": detail, "icon": THREAD_ICONS.get(key.split("-")[0], "sync")})
    return out


# El icono de cada hilo del servicio (por el principio de su nombre, storageweb-<clave>)
THREAD_ICONS = {"scheduler": "clock", "notify": "bell", "audit": "upload", "quota": "package", "advisories": "shield",
                "downloads": "download", "maintenance": "sync"}


# Las vistas de la lista de tareas (de prueba, para elegir una): clave, nombre, icono
VIEWS = (("compact", _l("Compact"), "numbered"), ("groups", _l("By topic"), "folder"),
         ("agenda", _l("Agenda"), "clock"), ("panels", _l("Panels"), "panels"), ("health", _l("Health"), "check-circle"))
GROUPS = {"access": _l("Sessions and access"), "files": _l("Files"), "trash": _l("Trash"),
          "records": _l("Backups and audit"), "monitoring": _l("Monitoring"), "other": _l("Other")}


def _ago(iso: str | None) -> str:
    if not iso:
        return _("Never")
    when = parse_iso(iso)
    return "" if when is None else format_age((utcnow() - when).total_seconds())


def _next_at(t, cfg: dict, last: str | None, running: bool) -> str:
    """Para ordenar por la próxima (la Agenda): en marcha o pendiente, la primera; desactivada, la última."""
    if running:
        return ""
    now = utcnow()
    when = t.next_run(cfg, last, now)
    if when is None:
        return "~"
    return "" if when <= now else when.astimezone(now.tzinfo).isoformat()


def next_text(t, cfg: dict, last: str | None) -> str:
    """Cuándo toca otra vez: «en 56 minutos», «Toca ya», «Solo a mano» (cada cuánto o a su hora fija)."""
    now = utcnow()
    when = t.next_run(cfg, last, now)
    if when is None:
        return _("Only by hand")
    left = (when - now).total_seconds()
    return format_until(left) if left > 60 else _("Due now")


def _week_days(width: str = "wide") -> list[tuple[int, str]]:
    """Los días de la semana en el idioma de la página, de lunes (1) a domingo (7): «lunes» o, ``narrow``, «L»."""
    names = get_day_names(width, locale=get_locale())
    return [(i + 1, str(names[i])) for i in range(7)]


def _times_text(cal: dict) -> str:
    return format_list([f"{h:02d}:{m:02d}" for h, m in cal["times"]], locale=get_locale())


def _calendar_text(cal: dict) -> str:
    """A una hora, para leerlo: «Todos los días a las 03:00», «Lunes, miércoles y viernes a las 03:00», «Cada mes,
    el día 1 a las 04:30»."""
    times = _times_text(cal)
    if cal["kind"] == "weekly":
        names = dict(_week_days())
        days = format_list([names[d] for d in cal["days"]], locale=get_locale())
        text = _("%(days)s at %(times)s", days=days, times=times)
        return text[:1].upper() + text[1:]
    if cal["kind"] == "monthly":
        days = format_list([str(d) for d in cal["days"]], locale=get_locale())
        return ngettext("Every month, on day %(days)s at %(times)s", "Every month, on days %(days)s at %(times)s",
                        len(cal["days"]), days=days, times=times)
    return _("Every day at %(times)s", times=times)


def _calendar_short(cal: dict) -> str:
    """Lo mismo, corto (la lista de Paneles): «03:00», «L X V 03:00», «día 1 04:30»."""
    times = ", ".join(f"{h:02d}:{m:02d}" for h, m in cal["times"])
    if cal["kind"] == "weekly":
        letters = dict(_week_days("narrow"))
        return f"{' '.join(letters[d] for d in cal['days'])} {times}"
    if cal["kind"] == "monthly":
        return _("day %(days)s %(times)s", days=",".join(str(d) for d in cal["days"]), times=times)
    return times


def _calendar_fields(cal: dict | None) -> dict:
    """Lo de «A una hora» para el formulario de Paneles (``cal_*``) y el resumen; sin ella, lo de serie (todos los
    días a las 03:00) para cuando se elija."""
    if cal is None:
        return {"cal_mode": "every", "cal_kind": "daily", "cal_days": [], "cal_mdays": "", "cal_times": "03:00",
                "calendar_short": ""}
    return {"cal_mode": "at", "cal_kind": cal["kind"], "cal_days": cal["days"] if cal["kind"] == "weekly" else [],
            "cal_mdays": ", ".join(str(d) for d in cal["days"]) if cal["kind"] == "monthly" else "",
            "cal_times": ", ".join(f"{h:02d}:{m:02d}" for h, m in cal["times"]),
            "calendar_short": _calendar_short(cal)}


def _runs(task: str, limit: int = 50) -> list[dict]:
    """El historial de ``task`` para enseñarlo: las fechas y la duración ya con el formato del idioma."""
    out, runs = [], maintenance.history(get_db(), task, limit)
    found = people.of_rows(get_db(), runs, id_column="created_by_id")       # quién la lanzó, con su nombre de ahora
    for run in runs:
        who = found.get(run["created_by"], id=run["created_by_id"])
        out.append({**run, "at_text": format_datetime(run["started_at"]), "duration_text": _took(run["duration_seconds"]),
                    "created_by_name": _("Scheduled") if run["created_by"] == "system" else (who.name if who else "")})
    return out


def _took(seconds: float) -> str:
    """«0,4 s», «12 s», «2 min 10 s», «1 h 5 min»."""
    if seconds < 10:
        return f"{format_number(round(seconds, 1))} s"
    s = round(seconds)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min" + (f" {s % 60} s" if s % 60 else "")
    return f"{s // 3600} h" + (f" {s % 3600 // 60} min" if s % 3600 // 60 else "")


@bp.route("/maintenance/keep/growth")
@admin_required
def maintenance_keep_growth():
    """*Cuánto se guarda*, ficha de un tema: «Cómo ha ido creciendo» un límite (``?field=``), el trozo de HTML que pide
    admin/maintenance.js al enseñar su ficha (no se calcula con la página: agrupa por meses toda la tabla)."""
    field = request.args.get("field", "")
    if field not in database.AGES:
        abort(404)
    chart = database.month_growth(get_db(), field, local_today(settings()))
    if chart is None:
        abort(404)
    return render_template("admin/settings/maintenance/_keep_growth.html", chart=chart)


@bp.route("/maintenance/history/<task>")
@admin_required
def maintenance_history(task: str):
    """El historial de una tarea: JSON para la ventana de la página (``admin/maintenance.js``); sin JavaScript, la
    página con su historial debajo de la tabla (``?task=``)."""
    found = maintenance.find_task(task)
    if found is None:
        abort(404)
    if not wants_json():
        return to_page("maintenance", anchor="mt-task-history", task=found.name)
    return jsonify(task=found.name, label=str(found.label), runs=_runs(found.name))


def parse_schedule() -> dict:
    """La pestaña *Programación*: cada cuánto, de las tareas que trae el formulario (un diseño puede traer solo una:
    las demás se quedan como estaban). Cada una llega como minutos (``schedule_<tarea>``), o como «custom» con número y
    unidad (``_amount``, ``_unit``; «Otra…» de los botones); o, en Paneles, «A una hora» (``_mode=at``): ``_calendar``
    daily|weekly|monthly, los días (``_week_days``, de la semana; ``_month_days``, del mes) y las horas (``_times``), que se guardan en
    ``maintenance.schedule_at``. Solo se guardan las que no van como las de serie (si cambia la de serie, las que no se
    tocaron la siguen)."""
    schedule = dict((settings().get("maintenance") or {}).get("schedule") or {})
    at = dict((settings().get("maintenance") or {}).get("schedule_at") or {})
    factors = {key: factor for key, factor, _label in UNITS}
    for t in maintenance.tasks():
        key = f"schedule_{t.name}"
        if not t.configurable or not any(name.startswith(key) for name in request.form):
            continue
        if request.form.get(f"{key}_mode") == "at":
            at[t.name] = _calendar_from_form(t, key)
            minutes = t.minutes or 1440                  # a una hora va activa (no «Nunca»)
            if minutes == t.minutes:
                schedule.pop(t.name, None)
            else:
                schedule[t.name] = minutes
            continue
        raw = request.form.get(key, "custom")
        if raw == "custom":
            amount = form_int(f"{key}_amount", "maintenance.schedule", str(t.label))
            minutes = amount * factors.get(request.form.get(f"{key}_unit", "minutes"), 1)
        else:
            minutes = form_int(key, "maintenance.schedule", str(t.label))
        if minutes == t.minutes:
            schedule.pop(t.name, None)
        else:
            schedule[t.name] = minutes
        at.pop(t.name, None)                            # cada cierto tiempo: ya no a una hora
    out = {"schedule": schedule, "schedule_at": at}
    if "maintenance_scheduler_seconds" in request.form:
        out["scheduler_seconds"] = form_int("maintenance_scheduler_seconds", "maintenance.scheduler_seconds",
                                            _("The scheduler looks every (seconds)"))
    return {"maintenance": out}


def _calendar_from_form(t, key: str) -> str:
    """«A una hora» del formulario como se guarda («1,3,5 03:00»); sin hora, o por días sin ninguno, el error."""
    kind = request.form.get(f"{key}_calendar", "daily")
    split = lambda name: [x for x in re.split(r"[,;\s]+", request.form.get(name, "")) if x]  # noqa: E731
    days = ([int(x) for x in request.form.getlist(f"{key}_week_days") if x.isdigit()] if kind == "weekly" else
            [int(x) for x in split(f"{key}_month_days") if x.isdigit()] if kind == "monthly" else [])
    times = split(f"{key}_times")
    if not times or (kind in ("weekly", "monthly") and not days):
        raise ConfigError(_("«%(name)s», at a time: say at what time and, by days, which ones.", name=t.label),
                          "maintenance.schedule_at")
    return calendar_spec(kind if kind in ("weekly", "monthly") else "daily", days, times)


def how_often(t, cfg: dict) -> str:
    """Cada cuánto va sola la tarea ``t``, para leerlo: «Todos los días a las 03:00», «Cada día», «Desactivada (solo a
    mano)» (la lista de tareas y, junto a su botón, las páginas de lo que hace una, como Vulnerabilidades)."""
    hours = t.hours(cfg)
    cal = t.calendar(cfg) if hours else None
    return _calendar_text(cal) if cal else _every(hours)


def _every(hours: float) -> str:
    """Cada cuánto, para leerlo: «Cada 10 minutos», «Cada hora», «Cada 2 días»…; 0 = desactivada."""
    if not hours:
        return _("Off (only by hand)")
    if hours < 1:
        minutes = max(round(hours * 60), 1)
        return ngettext("Every minute", "Every %(num)s minutes", minutes)
    if hours % 168 == 0:
        return ngettext("Every week", "Every %(num)s weeks", int(hours // 168))
    if hours % 24 == 0:
        return ngettext("Every day", "Every %(num)s days", int(hours // 24))
    whole = round(hours)
    return ngettext("Every hour", "Every %(num)s hours", whole)


@bp.route("/maintenance/run", methods=["POST"])
@admin_required
def maintenance_run():
    """«Ejecutar ahora» sin JavaScript (con él, ``jobs.js`` usa ``POST /jobs``): la misma tarea en segundo plano. En
    los tests se hace en la petición y la página dice lo que encontró. ``page_key``: la página de ajustes a la que se
    vuelve (la de un botón de otra página, como «Descargar ahora» de Contraseñas); si no, Mantenimiento."""
    wanted = request.form.get("page_key", "")
    page_key = wanted if re.fullmatch(r"[a-z_]{1,40}", wanted) else "maintenance"     # siempre una página de ajustes
    try:
        job = start_maintenance([n for n in request.form.getlist("task") if n], everything=request.form.get("all") == "1",
                                location=request.form.get("location", ""))
    except jobs.JobError as exc:
        flash(exc.message, "ok" if exc.status == 409 else "error")
        return to_page(page_key)
    if job.state == jobs.RUNNING:
        flash(_("«%(name)s» started: it runs in the background; reload the page to see when it finishes.",
                name=job.src_label), "info")
    elif job.state == jobs.DONE and len(job.runs) > 1:
        flash(_("Done: %(result)s", result=job.summary), "ok")
    elif job.state == jobs.DONE:
        flash(_("«%(name)s» done: %(result)s", name=job.src_label, result=job.summary), "ok")
    else:
        flash(_("«%(name)s» did not finish: %(reason)s", name=job.src_label, reason=job.reason), "error")
    return to_page(page_key)


search.action("sync", _l("Compact the database"), "settings.page", {"page_key":"maintenance"},
              words="base datos compactar vacuum", order=100)
search.action("sync", _l("Check the trash"), "settings.page", {"page_key":"maintenance"},
              words="papelera comprobar huérfanos orphan sw-trash mantenimiento tareas", order=101)


# --------------------------------------------------------------------------- servicios (pestaña Servicios)

def services_context(cfg: dict) -> dict:
    """La pestaña *Servicios*: WebDAV, la API y los enlaces para compartir (core/blocking/services: la web no se cierra), cuáles
    están cerrados ahora y lo que hace falta para la caja de cerrar uno."""
    closures = blocking.closures(cfg)
    conn = get_db()
    history = blocking.closure_history(conn)
    for h in history:
        h["duration_text"] = _took(h["duration_seconds"]) if h["duration_seconds"] is not None else ""
    rows = []
    for key in blocking.CLOSABLE:
        entry = closures.get(key)
        until = parse_iso(entry["until"]) if entry and entry.get("until") else None
        rows.append({"key": key, "label": blocking.SERVICE_LABELS[key],
                     "short": SERVICE_SHORT_LABELS.get(key) or blocking.SERVICE_LABELS[key],
                     "hint": blocking.SERVICE_HINTS[key],
                     "icon": SERVICE_ICONS[key], "closure": entry, "closed_by_name": _shown_by(conn, entry),
                     "since_text": _when_short(entry.get("closed_at"), cfg) if entry else "",
                     "until_text": _when_short(entry.get("until"), cfg) if entry else "",
                     "left": format_until((until - utcnow()).total_seconds()) if until else "",
                     "preview": blocking.closure_preview(key, entry), "use": _service_use(conn, key)})
    return {"closures": closures, "closable": blocking.CLOSABLE, "service_labels": blocking.SERVICE_LABELS,
            "service_hints": blocking.SERVICE_HINTS, "block_for": BLOCK_FOR, "svc_rows": rows, "svc_history": history,
            "services_state": _services_state(closures)}


def _services_state(closures: dict) -> str:
    """El punto de la pestaña *Servicios*: cuántos están cerrados (nada si ninguno)."""
    return ngettext("%(num)s service closed", "%(num)s services closed", len(closures)) if closures else ""


def _when_short(iso: str | None, cfg: dict) -> str:
    """Un momento en pocas letras (la franja de un servicio cerrado): «hoy 20:59», «ayer 08:00», «mañana 09:00» o
    «13 dic 20:59», en la zona de StorageWeb."""
    when = parse_iso(iso) if iso else None
    if when is None:
        return ""
    zone = zone_of(cfg)
    days = (when.astimezone(zone).date() - utcnow().astimezone(zone).date()).days
    hour = format_time(iso)
    if days == 0:
        return _("today %(time)s", time=hour)
    if days == -1:
        return _("yesterday %(time)s", time=hour)
    if days == 1:
        return _("tomorrow %(time)s", time=hour)
    return f"{format_day(when.astimezone(zone).date().isoformat())} {hour}"


def _service_use(conn, key: str) -> str:
    """Una línea con el uso de un servicio, si se sabe: los enlaces para compartir (cuántos activos y la última visita).
    De WebDAV y la API no se apunta cada petición (los clientes de sincronización preguntan sin parar)."""
    if key != "links":
        return ""
    count, last = links.active_count(conn), links.last_visit(conn)
    text = ngettext("%(num)s active link", "%(num)s active links", count)
    return text + (" · " + _("last visit %(time)s", time=_ago(last)) if last else "")


def _shown_by(conn, entry: dict | None) -> str:
    """Quién cerró un servicio, con el nombre con el que se enseña su cuenta (el cierre guarda el usuario)."""
    if not entry or not entry.get("closed_by"):
        return ""
    user = people.get_by_username(conn, entry["closed_by"])
    return people.shown_name(user) if user else entry["closed_by"]


SERVICE_ICONS = {"webdav": "server", "api": "code", "links": "link"}
SERVICE_SHORT_LABELS = {"links": _l("Links")}    # en los botones de «Lo que ve quien llega»
EXTEND_MINUTES = 60          # «Alargar 1 h»


@bp.route("/maintenance/services/close", methods=["POST"])
@admin_required
def service_close():
    """Cerrar un servicio para todos (``service``: WebDAV, la API o los enlaces para compartir) ``minutes`` (0 = hasta
    abrirlo), con un motivo que lee quien llega: para un mantenimiento. Ya cerrado, cambia su motivo y su hora. Sin
    recargar."""
    service = request.form.get("service", "")
    minutes = max(0, request.form.get("minutes", 0, type=int) or 0)
    note = request.form.get("note", "")
    if request.form.get("extend"):            # «Alargar 1 h»: lo que le quedaba y una hora más, con su motivo
        entry = blocking.closed(settings(), service)
        until = parse_iso(entry["until"]) if entry and entry.get("until") else None
        if until is None:
            return action_done("maintenance", "mt-service-closures", _("It is not closed for a set time."), ok=False)
        minutes = max(1, round((until - utcnow()).total_seconds() / 60)) + EXTEND_MINUTES
        note = entry.get("note") or ""
    try:
        entry = blocking.close(get_db(), service, by=g.user["username"], note=note, minutes=minutes)
    except blocking.ServiceError as exc:
        return action_done("maintenance", "mt-service-closures", exc.message, ok=False)
    audit_event("service_closed", service, blocking.closure_detail(entry))
    name = blocking.SERVICE_LABELS[service]
    return action_done("maintenance", "mt-service-closures",
                       _("%(service)s closed for %(time)s.", service=name, time=format_duration(minutes * 60))
                       if minutes else _("%(service)s closed until you open it.", service=name))


@bp.route("/maintenance/services/open", methods=["POST"])
@admin_required
def service_open():
    """Abrir un servicio cerrado (desde aquí o desde *Bloqueos → Ahora*). Sin recargar."""
    service = request.form.get("service", "")
    if service not in blocking.CLOSABLE:
        abort(400)
    if blocking.reopen(get_db(), service, by=g.user["username"]):
        audit_event("service_opened", service)
    return action_done("maintenance", "mt-service-closures", _("%(service)s is open.", service=blocking.SERVICE_LABELS[service]))
