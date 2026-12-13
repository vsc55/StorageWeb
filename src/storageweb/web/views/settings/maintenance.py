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

from flask import abort, flash, g, jsonify, request

from ....clock import parse_iso, utcnow
from ....core import ipban, jobs, maintenance, people
from ....settings import ConfigError, fields
from ....settings.checks import calendar_spec
from ....i18n import (_, _l, format_age, format_datetime, format_duration, format_number, format_size, format_until,
                      get_locale, ngettext)
from ... import forms, nav, search
from ...context import boot_config, get_db, settings
from ...guards import admin_required, audit_event, wants_json
from ..jobs import link_figures, start_maintenance, task_links
from . import bp
from .common import BLOCK_FOR, action_done, form_int, to_section


def _page_of(key: str):
    """La página de ajustes ``key`` (su nombre y su dirección), o ``None``."""
    return next((page for zone in nav.ZONES for page in zone.pages if page.key == key), None)


def context(cfg: dict, state: dict) -> dict:
    """Lo que enseña la página: cada tarea con cada cuánto (horas; 0 = desactivada), la última vez, lo último que
    encontró y si está en marcha; lo de la pestaña *Programación* (las opciones, o la página del ajuste del que
    depende); con ``?history=<tarea>``, su historial (sin JavaScript); y la base de datos."""
    results = state.get(maintenance.RESULTS_KEY) or {}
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
        setting = t.setting_path(cfg)
        page_url = (page.url() + ("#f-" + setting.replace(".", "-") if setting else "")) if page else ""
        choices = list(maintenance.SCHEDULE_CHOICES)
        if t.configurable and minutes not in choices:
            choices = sorted([*choices, minutes])
        last = state.get(t.name)
        details, audit = task_links(t)
        described = link_figures(maintenance.describe(result), details, audit)
        running = maintenance.is_running(t.name)
        cal = t.calendar(cfg) if hours else None
        rows.append({"name": t.name, "label": t.label, "hint": t.hint, "icon": t.icon, "hours": hours,
                     "every": how_often(t, cfg), "last": last, "running": running,
                     # A una hora (Programación): el modo y lo que lleva el formulario
                     **_calendar_fields(cal),
                     "result": described, "result_by": result.get("by") if result else None,
                     "configurable": t.configurable, "minutes": minutes, "default_minutes": t.minutes,
                     "available": t.available(cfg),
                     "choices": [(m, _every(m / 60)) for m in choices] if t.configurable else [],
                     "page_label": page.label if page else "", "page_url": page_url, "setting_label": fields.label(setting) if setting else "",
                     # Para las vistas de prueba: estado, «hace…», «en…», tema y cómo fueron las últimas
                     "tone": "run" if running else ("off" if not hours else (described["tone"] if described else "none")),
                     "headline": described["headline"] if described else _("No result yet"),
                     "last_rel": _ago(last), "next_rel": next_text(t, cfg, last), "next_at": _next_at(t, cfg, last, running),
                     "group": t.group,
                     "group_label": GROUPS.get(t.group, GROUPS["other"]), "tones": tones.get(t.name, []),
                     "details": details})
    boot = boot_config()
    shown = request.args.get("history", "")
    history = None
    if shown:
        task = maintenance.find_task(shown)
        if task is not None:
            history = {"name": task.name, "label": task.label, "runs": _runs(task.name)}
    view = forms.remembered("view", "maintenance_view", [k for k, _label, _icon in VIEWS], "compact")
    chosen = next((r for r in rows if r["name"] == request.args.get("task")), None) or \
        next((r for r in rows if r["tone"] in ("warn", "bad", "run")), rows[0] if rows else None)
    sview = forms.remembered("sview", "maintenance_sview", [k for k, _label, _icon in SCHEDULE_VIEWS], "table")
    schedule_extras(rows)
    # Paneles: la elegida (también una que se programa en otra página: dice dónde), si no la primera de aquí
    stask = next((r for r in rows if r["name"] == request.args.get("stask")), None) or \
        next((r for r in rows if r["configurable"]), None)
    if stask and sview == "panels":
        stask["timeline"] = _timeline(stask, maintenance.find_task(stask["name"]), cfg)
    # La vista Agenda: lo que viene (por la próxima vez), lo último que corrió y las que solo van a mano
    agenda = {"next": sorted((r for r in rows if r["hours"] or r["running"]), key=lambda r: r["next_at"]),
              "latest": sorted((r for r in rows if r["last"]), key=lambda r: r["last"], reverse=True),
              "off": [r for r in rows if not r["hours"]]}
    return {"tasks": rows, "agenda": agenda, "active": sum(1 for r in rows if r["hours"]), "history": history,
            "background": background_context(), "sview": sview, "schedule_views": SCHEDULE_VIEWS,
            "stask": stask, "week_days": _week_days(), "week_letters": _week_days("narrow"),
            "server_tz": maintenance.server_tz_label(),
            "views": VIEWS, "view": view, "chosen": chosen,
            "chosen_runs": _runs(chosen["name"], 5) if chosen and view == "panels" else [],
            "groups": [(key, label, [r for r in rows if r["group"] == key]) for key, label in GROUPS.items()
                       if any(r["group"] == key for r in rows)],
            "db": maintenance.db_stats(get_db(), boot["database"]), "maint_state": state}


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
            "n": base // unit[1], "unit": unit[0],
            "presets": [(m, _short(m)) for m in PRESETS],
            "custom": r["configurable"] and minutes not in PRESETS,
            # Lo que tiene puesto (aunque ahora no se ejecute porque falta algo): «Cada 10 minutos», «Nunca»
            "interval_text": r["calendar_short"] or (_every(minutes / 60) if minutes else _("Never (only by hand)")),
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

    def left(when: datetime) -> float:
        return round(max(0.0, min(1.0, (when - start) / (2 * span))) * 100, 2)

    past = []
    for run in maintenance.history(get_db(), row["name"], 200):      # la más nueva primero
        try:
            when = datetime.fromisoformat(run["started"])
        except (TypeError, ValueError):
            continue
        if when < start:
            break
        who = run["by"] if run["by_hand"] else _("Scheduled")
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
JOB_STATES = {jobs.RUNNING: _l("Running"), jobs.DONE: _l("Done"), jobs.CANCELLED: _l("Cancelled"),
              jobs.STOPPED: _l("Stopped"), jobs.FAILED: _l("It failed")}


def background_context() -> dict:
    """La pestaña *En segundo plano*: el programador, las tareas en segundo plano de todas las personas (en marcha y
    las que acaban de terminar) y los hilos del servicio, cada uno con un nombre que se entienda."""
    from flask import current_app  # noqa: PLC0415

    from ...background import scheduler_status  # noqa: PLC0415
    status = scheduler_status(current_app)
    now = time.time()
    status["next_rel"] = format_until(status["next"] - now) if status["running"] and status["next"] else ""
    status["last_rel"] = _ago(status["last"]) if status["last"] else ""
    status["started_rel"] = _ago(status["started"]) if status["started"] else ""
    labels = {t.name: str(t.label) for t in maintenance.tasks()}
    status["last_ran"] = [labels.get(name, name) for name in status["last_ran"]]
    rows, running = [], jobs.everyone()
    found = people.resolve(get_db(), ids=[job.user_id for job in running])     # quién, con su nombre de ahora
    for job in running:
        view = job.view()
        who = found.get(None, id=job.user_id)
        what = view["source"] if job.action == "maintenance" else \
            f"{JOB_LABELS.get(job.action, job.action)} · {ngettext('%(num)s item', '%(num)s items', job.total)}"
        where = "" if job.action == "maintenance" else \
            (f"{view['source']} → {view['destination']}" if view["destination"] else view["source"])
        progress = (f"{view['percent']} %" if view["percent"] is not None else "") if job.state == jobs.RUNNING else \
            ((view.get("result") or {}).get("headline") or f"{view['done']}/{view['total']}")
        rows.append({"what": what, "where": where, "who": who.name if who else "?", "state": job.state,
                     "state_label": JOB_STATES.get(job.state, job.state), "progress": progress,
                     "current": view["current"] if job.state == jobs.RUNNING else "",
                     "started": _ago(job.started), "elapsed": _took(view["elapsed"])})
    return {"scheduler": status, "jobs": rows, "threads": _threads()}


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
            what = _("Task scheduler")
        elif key == "audit-forward":
            what = _("Sending the audit log to the SIEM")
            forward = siem.FORWARDER.status()
            detail = _("Queued: %(queued)s · sent: %(sent)s · dropped: %(dropped)s", queued=forward["queued"],
                       sent=forward["sent"], dropped=forward["dropped"])
        elif key.startswith("quota-"):
            what = _("Measuring the usage of «%(name)s»", name=key[len("quota-"):])
        elif key == "advisories":
            what = _("Checking the libraries for vulnerabilities")
            job = advisories.job_status()
            detail = f"{job.get('percent', 0)} %" if job.get("running") else ""
        elif key in JOB_LABELS or key == "maintenance":
            what = _("A background task (above)")
        else:
            what = key
        out.append({"name": name, "what": what, "detail": detail})
    return out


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
    found = people.of_rows(get_db(), runs, id="by_id")       # quién la lanzó, con su nombre de ahora
    for run in runs:
        who = found.get(run["by"], id=run["by_id"])
        out.append({**run, "when": format_datetime(run["started"]), "took": _took(run["seconds"]),
                    "who": _("Scheduled") if run["by"] == "system" else (who.name if who else "")})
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


@bp.route("/maintenance/history/<task>")
@admin_required
def maintenance_history(task: str):
    """El historial de una tarea: JSON para la ventana de la página (``admin/maintenance.js``); sin JavaScript, la
    página con su historial debajo de la tabla (``?history=``)."""
    found = maintenance.find_task(task)
    if found is None:
        abort(404)
    if not wants_json():
        return to_section("maintenance", anchor="task-history", history=found.name)
    return jsonify(task=found.name, label=str(found.label), runs=_runs(found.name))


def parse_schedule() -> dict:
    """La pestaña *Programación*: cada cuánto, de las tareas que trae el formulario (un diseño puede traer solo una:
    las demás se quedan como estaban). Cada una llega como minutos (``schedule_<tarea>``), o como «custom» con número y
    unidad (``_n``, ``_unit``; «Otra…» de los botones); o, en Paneles, «A una hora» (``_mode=at``): ``_cal``
    daily|weekly|monthly, los días (``_wd``, de la semana; ``_md``, del mes) y las horas (``_times``), que se guardan en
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
            amount = form_int(f"{key}_n", "maintenance.schedule", str(t.label))
            minutes = amount * factors.get(request.form.get(f"{key}_unit", "minutes"), 1)
        else:
            minutes = form_int(key, "maintenance.schedule", str(t.label))
        if minutes == t.minutes:
            schedule.pop(t.name, None)
        else:
            schedule[t.name] = minutes
        at.pop(t.name, None)                            # cada cierto tiempo: ya no a una hora
    out = {"schedule": schedule, "schedule_at": at}
    if "scheduler_seconds" in request.form:
        out["scheduler_seconds"] = form_int("scheduler_seconds", "maintenance.scheduler_seconds",
                                            _("The scheduler looks every (seconds)"))
    return {"maintenance": out}


def _calendar_from_form(t, key: str) -> str:
    """«A una hora» del formulario como se guarda («1,3,5 03:00»); sin hora, o por días sin ninguno, el error."""
    kind = request.form.get(f"{key}_cal", "daily")
    split = lambda name: [x for x in re.split(r"[,;\s]+", request.form.get(name, "")) if x]  # noqa: E731
    days = ([int(x) for x in request.form.getlist(f"{key}_wd") if x.isdigit()] if kind == "weekly" else
            [int(x) for x in split(f"{key}_md") if x.isdigit()] if kind == "monthly" else [])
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
    los tests se hace en la petición y la página dice lo que encontró. ``back``: la página de ajustes a la que se
    vuelve (la de un botón de otra página, como «Descargar ahora» de Contraseñas); si no, Mantenimiento."""
    back = request.form.get("back", "")
    section = back if re.fullmatch(r"[a-z_]{1,40}", back) else "maintenance"     # siempre una página de ajustes
    try:
        job = start_maintenance([n for n in request.form.getlist("task") if n], every=request.form.get("all") == "1")
    except jobs.JobError as exc:
        flash(exc.message, "info" if exc.status == 409 else "error")
        return to_section(section)
    if job.state == jobs.RUNNING:
        flash(_("«%(name)s» started: it runs in the background; reload the page to see when it finishes.",
                name=job.src_label), "info")
    elif job.state == jobs.DONE and len(job.runs) > 1:
        flash(_("Done: %(result)s", result=job.summary), "info")
    elif job.state == jobs.DONE:
        flash(_("«%(name)s» done: %(result)s", name=job.src_label, result=job.summary), "info")
    else:
        flash(_("«%(name)s» did not finish: %(reason)s", name=job.src_label, reason=job.reason), "error")
    return to_section(section)


@bp.route("/maintenance/vacuum", methods=["POST"])
@admin_required
def maintenance_vacuum():
    before, after = maintenance.vacuum(get_db(), boot_config()["database"])
    audit_event("db_vacuum", None, f"{before}->{after}")
    flash(_("Database compacted: %(before)s → %(after)s.", before=format_size(before), after=format_size(after)), "info")
    return to_section("maintenance")


search.action("sync", _l("Compact the database"), "settings.section", {"name": "maintenance"},
              words="base datos compactar vacuum", order=100)
search.action("sync", _l("Check the trash"), "settings.section", {"name": "maintenance"},
              words="papelera comprobar huérfanos orphan sw-trash mantenimiento tareas", order=101)


# --------------------------------------------------------------------------- servicios (pestaña Servicios)

def services_context(cfg: dict) -> dict:
    """La pestaña *Servicios*: WebDAV, la API y los enlaces públicos (core/ipban/services: la web no se cierra), cuáles
    están cerrados ahora y lo que hace falta para la caja de cerrar uno."""
    closures = ipban.closures(cfg)
    return {"closures": closures, "closable": ipban.CLOSABLE, "service_labels": ipban.SERVICE_LABELS,
            "service_hints": ipban.SERVICE_HINTS, "block_for": BLOCK_FOR,
            "services_state": ngettext("%(num)s service closed", "%(num)s services closed", len(closures))
            if closures else ""}


@bp.route("/maintenance/service/close", methods=["POST"])
@admin_required
def service_close():
    """Cerrar un servicio para todos (``service``: WebDAV, la API o los enlaces públicos) ``minutes`` (0 = hasta
    abrirlo), con un motivo que lee quien llega: para un mantenimiento. Ya cerrado, cambia su motivo y su hora. Sin
    recargar."""
    service = request.form.get("service", "")
    minutes = max(0, request.form.get("minutes", 0, type=int) or 0)
    try:
        entry = ipban.close(get_db(), service, by=g.user["username"], reason=request.form.get("reason", ""),
                            minutes=minutes)
    except ipban.ServiceError as exc:
        return action_done("maintenance", "service-closures", str(exc), ok=False)
    audit_event("service_closed", service, ipban.closure_detail(service, entry))
    name = ipban.SERVICE_LABELS[service]
    return action_done("maintenance", "service-closures",
                       _("%(service)s closed for %(time)s.", service=name, time=format_duration(minutes * 60))
                       if minutes else _("%(service)s closed until you open it.", service=name))


@bp.route("/maintenance/service/open", methods=["POST"])
@admin_required
def service_open():
    """Abrir un servicio cerrado (desde aquí o desde *Bloqueos → Ahora*). Sin recargar."""
    service = request.form.get("service", "")
    if service not in ipban.CLOSABLE:
        abort(400)
    if ipban.reopen(get_db(), service, by=g.user["username"]):
        audit_event("service_opened", service)
    return action_done("maintenance", "service-closures", _("%(service)s is open.", service=ipban.SERVICE_LABELS[service]))
