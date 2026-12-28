"""Sistema → Copias de seguridad (la sección ``backups``): *Ahora* (solo datos: ``core/backups/page``), *Copias* (la
lista con su origen, versión, si también está fuera y hasta cuándo se queda, subir una copia, Exportar), *Automáticas*
(cada cuánto —se programa en Mantenimiento—, con las últimas vueltas de la tarea), *Retención* (qué copias se guardan, por
escalones, aquí y fuera, con lo que se tendrá con el tiempo y las que se irían), *Fuera del servidor* (adónde,
cómo va el envío y, solo si se pide, las copias de allí) y *Restaurar* (la copia elegida, si se puede restaurar aquí,
lo que pasará y la confirmación). Las acciones (crear, enviar, borrar, proteger, subir, restaurar) son las rutas de
``backups_actions.py``."""
from __future__ import annotations

import os
from contextlib import suppress
from datetime import timedelta

from flask import abort, render_template, request, url_for

from ....clock import parse_iso, utcnow, zone_of
from ....core import backups, maintenance, periods
from ....core.audit.details import detail_of
from ....core.backups import archive, offsite, retention
from ....core.backups import page as backups_page
from ....core.backups.archive import BackupError
from ....i18n import _l
from ....settings.checks import BACKUP_KEEP_LIMITS
from ... import downloads
from ...context import boot_config, get_db, maintenance_state, people_for, runtime, settings
from ...forms import checked, remembered
from ...guards import admin_required, audit_event
from . import bp

EXPORT_COLUMNS = ("name", "created_at", "kind", "username", "storageweb_version", "schema_version", "restorable", "size",
                  "offsite", "protected", "kept", "reason", "kept_until")
PRESET_LABELS = {"simple": _l("Simple"), "balanced": _l("Balanced"), "long": _l("Long")}
RESTORE_ANCHOR = "f-backup-restore"     # la pestaña Restaurar (forms.js abre la de un ancla #f-…)
RESTORE_TABS = ("restore", "contents", "history")   # las pestañas de la ficha de una copia en Restaurar (?tab=)
RESTORE_WORD = _l("RESTORE")            # lo que hay que escribir para confirmar (backups.backup_restore lo comprueba)


def context(cfg: dict) -> dict:
    """Lo de la página: *Ahora* del periodo elegido (24 h, 7 días, 30 días o todo: core/periods, recordado), la lista,
    la tarea y su programación, el envío fuera, la copia elegida para restaurar (``?restore=``) y la banda."""
    conn = get_db()
    boot, effective = boot_config(), settings()
    folder = backups.backup_dir(boot)
    period = remembered("period", "backups_period", list(periods.PERIODS), periods.DEFAULT_PERIOD)
    every = _rows(conn, boot, effective, missing=True)
    rows = [r for r in every if not r["missing"]]
    missing = [r for r in every if r["missing"]]              # solo quedan sus datos: ni cuentan ni se restauran
    found = backups_page.overview(conn, cfg, period, rows, folder)
    state = maintenance_state()
    task = maintenance.find_task(backups_page.TASK)
    from .maintenance import how_often, next_text  # noqa: PLC0415 (importa este paquete)
    scheduled = bool(task.hours(effective))
    interval_text = how_often(task, effective)
    schedule = {"scheduled": scheduled, "interval_text": interval_text,
                "interval_inline": interval_text[:1].lower() + interval_text[1:],
                "next": next_text(task, effective, state.get(task.name)) if scheduled else "",
                "url": url_for("settings.page", page_key="maintenance", schedule_task=task.name, _anchor=f"f-schedule-{task.name}"),
                "zone": str(zone_of(effective)),
                "stale": _stale(effective, found["newest_backup"])}
    on = offsite.enabled(effective)
    last_sent = state.get("backup_offsite") if on and isinstance(state.get("backup_offsite"), dict) else None
    label = _offsite_label(effective)
    band = {"tone": "warn" if schedule["stale"] or found["none_usable"] or missing or (last_sent and not last_sent.get("ok", True))
            else ("ok" if rows else "off"), "offsite_label": label, "last_sent": last_sent}
    runs = backups_page.runs(conn)
    outlook = backups_page.outlook(rows, retention.policy(effective), _next_runs(effective), zone_of(effective), scheduled)
    story = [it for day in found["story"] for it in day["items"]]
    restore = restore_context(conn, effective, boot, rows, label)
    # Las personas que salen en la página, buscadas de una vez (si no, una consulta por cada una al pintarla)
    people_for([r for r in (*every, *story) if r.get("user_uid")], uid_column="user_uid")
    sends = backups_page.sends(conn) if on else []
    ctx = {**restore, "bk_rows": rows, "bk_now": found, "bk_outlook": outlook, "bk_list": backups_page.listing(cfg, rows, found["free"], missing), "bk_missing": backups_page.compatibility_groups(missing), "bk_schedule": schedule, "bk_band": band, "bk_runs": runs,
           "bk_sends": sends, "bk_sends_ok": sum(1 for x in sends if x["ok"]),
           "bk_retention": retention_context(cfg, effective, rows), "bk_task": task, "bk_origin_labels": backups_page.ORIGIN_LABELS, "bk_origin_series": backups_page.ORIGIN_SERIES,
           "period_labels": periods.PERIOD_LABELS, "maint_state": state,
           "bk_export_options": downloads.export_options("settings.backups_export",
                                                         _l("For programs: every backup with all its data"))}
    if on and request.args.get("remote") == "1":
        # Solo si se pide: listar la ubicación es una conexión (no cada vez que se abre la página)
        try:
            here = {r["name"] for r in rows}
            ctx.update(remote_backups=[{**b, "here": b["name"] in here} for b in offsite.list_remote(effective)],
                       remote_error="")
        except BackupError as exc:
            ctx.update(remote_backups=[], remote_error=exc.message)
    return ctx


def _rows(conn, boot: dict, cfg: dict, missing: bool = False) -> list[dict]:
    """Las copias de este servidor (con ``missing``, también las que solo tienen sus datos), con lo que será de cada una al
    hacer la próxima (:func:`backups_page.with_fates`). ``cfg``: los ajustes efectivos."""
    items = [*backups.list_backups(boot), *(backups.list_missing(boot) if missing else ())]
    return backups_page.with_fates(backups_page.rows(conn, items, backups.backup_dir(boot)), retention.policy(cfg),
                                   _next_at(cfg), zone_of(cfg))


def _next_at(cfg: dict):
    """Cuándo se hará la próxima automática; si no están programadas, como si fuera ahora."""
    task = maintenance.find_task(backups_page.TASK)
    return max(task.next_run(cfg, maintenance_state().get(task.name), utcnow()) or utcnow(), utcnow())


def _next_runs(cfg: dict) -> list:
    """Cuándo se harán las próximas automáticas (:func:`_next_at` la primera), para saber cuáles se irán en cada una."""
    task, now = maintenance.find_task(backups_page.TASK), utcnow()
    later = task.upcoming(cfg, maintenance_state().get(task.name), now, now + timedelta(days=maintenance.LOOKAHEAD_DAYS))
    return [_next_at(cfg), *later[1:backups_page.UPCOMING_RUNS]]


def retention_context(cfg: dict, effective: dict, rows: list[dict]) -> dict:
    """*Retención*: los límites de cada número, las políticas hechas, la puesta (``rules``; ``counts``: la de aquí,
    por escalón) y lo que se tendrá con el tiempo, aquí y fuera (``cfg``: lo que hay en pantalla; ``effective``: lo guardado, para la programación)."""
    rules = {place: _policy_of(cfg["maintenance"], place) for place in retention.PLACES}
    return {"rules": rules, "counts": dict(zip(retention.STEPS, rules["backup"].steps, strict=True)),
            "limits": BACKUP_KEEP_LIMITS, "settings": retention.STEP_SETTINGS,
            "presets": {key: {"label": PRESET_LABELS[key], "steps": steps} for key, steps in retention.PRESETS.items()},
            "forecasts": {place: _forecast(rule, effective, rows) for place, rule in rules.items()},
            "step_labels": backups_page.STEP_LABELS, "step_series": backups_page.STEP_SERIES}


def _forecast(rule: retention.Policy, cfg: dict, rows: list[dict]) -> dict:
    """Con lo que ocupa la más nueva y cada cuánto se hacen (sin programar, una al día)."""
    hours = maintenance.scheduled_hours(cfg, backups_page.TASK) or 24
    return backups_page.forecast(rule, hours, rows[0]["size"] if rows else 0, zone_of(cfg))


def _policy_of(maint: dict, place: str) -> retention.Policy:
    """La política de unos números que pueden estar a medio escribir: los que se pasan, en su límite."""
    clean = {key: min(max(int(maint[key]), low), high) for key, (low, high) in BACKUP_KEEP_LIMITS.items()}
    return retention.policy({"maintenance": {**maint, **clean}}, place)


def _written_policy(place: str) -> retention.Policy:
    """La política que hay escrita en el formulario, sin guardar; lo que no es un número o no llega (fijado fuera de la web),
    como está guardado."""
    maint = dict(settings()["maintenance"])
    for key in BACKUP_KEEP_LIMITS:
        with suppress(KeyError, ValueError):
            maint[key] = int(request.form[f"maintenance_{key}"])
    if not runtime().lock_of("maintenance.backup_rotate_manual"):
        maint["backup_rotate_manual"] = checked("maintenance_backup_rotate_manual")
    return _policy_of(maint, place)


def _place() -> str:
    place = request.args.get("place", retention.PLACES[0])
    if place not in retention.PLACES:
        abort(404)
    return place


@bp.route("/backups/retention/forecast", methods=["POST"])
@admin_required
def backup_retention_forecast():
    """*Retención → Lo que tendrás con el tiempo* con lo que hay escrito en el formulario (admin/backups.js), sin guardarlo."""
    boot, cfg, place = boot_config(), settings(), _place()
    rule = _written_policy(place)
    rows = backups.list_backups(boot)
    return render_template("admin/settings/backups/_forecast.html", place=place, forecast=_forecast(rule, cfg, rows),
                           step_labels=backups_page.STEP_LABELS, step_series=backups_page.STEP_SERIES)


@bp.route("/backups/retention/preview", methods=["POST"])
@admin_required
def backup_retention_preview():
    """La ventana «Ver qué copias se irían» (admin/backups.js): con lo escrito en el formulario, las que se eliminarán con la
    próxima copia y las que se quedan. Las de fuera se leen de la ubicación."""
    boot, cfg, place = boot_config(), settings(), _place()
    rule, zone, when, error = _written_policy(place), zone_of(cfg), _next_at(cfg), ""
    rows = backups_page.rows(get_db(), backups.list_backups(boot), backups.backup_dir(boot))
    if place == "offsite":
        if not offsite.enabled(cfg):
            abort(404)
        try:
            kept_here = {r["name"]: r["marks"] for r in rows if r["protected"]}
            rows = [{**b, "missing": False, "compatibility": "ok", "marks": kept_here.get(b["name"], {}),
                     "protected": b["name"] in kept_here} for b in offsite.list_remote(cfg)]
        except BackupError as exc:
            rows, error = [], exc.message
    found = backups_page.leaving(backups_page.with_fates(rows, rule, when, zone))
    return render_template("admin/settings/backups/_leaving.html", place=place, leaving=found, error=error, rule=rule,
                           steps_text=backups_page.steps_text(rule), when=when.isoformat(), scheduled=bool(maintenance.scheduled_hours(cfg, backups_page.TASK)))


def restore_context(conn, cfg: dict, boot: dict, rows: list[dict], label: str) -> dict:
    """Lo que necesita la pestaña *Restaurar* (``_restore.html``): la página entera y su parte sola
    (:func:`backup_restore_part`, al elegir otra copia o pestaña). ``label``: el nombre de la ubicación de fuera."""
    on = offsite.enabled(cfg)
    restore = _restore_choice(conn, boot, rows)
    restorations = backups_page.restorations(conn)
    history = [it for day in ((restore or {}).get("history") or ()) for it in day["items"]]
    people_for([r for r in (*restorations, *history) if r.get("user_uid")], uid_column="user_uid")
    return {"current_schema": archive.current_schema(), "bk_restore": restore, "bk_restorations": restorations, "restore_word": RESTORE_WORD,
            "bk_kinds": backups_page.KIND_LABELS, "bk_kind_icons": backups_page.KIND_ICONS,
            "backup_folder": _folder_text(boot), "offsite_where": offsite.where(cfg) if on else "",
            "restore_anchor": RESTORE_ANCHOR, "backup_task": backups_page.TASK, "bk_offsite_label": label}


def _folder_text(boot: dict) -> str:
    """La carpeta de las copias, para enseñarla o copiarla: sin los ``..`` de una ``data_dir`` relativa a config.json."""
    return os.path.normpath(backups.backup_dir(boot))


def _offsite_label(cfg: dict) -> str:
    m = cfg["maintenance"]
    return next((loc.get("label") or loc["uid"] for loc in cfg["storage"]["locations"]
                 if loc["uid"] == m.get("offsite_location")), m.get("offsite_location") or "")


@bp.route("/backups/restore/part")
@admin_required
def backup_restore_part():
    """Solo la pestaña *Restaurar* (``#bk-restore``) con la copia (``?restore=``) y la pestaña de su ficha (``?tab=``)
    elegidas: lo que pide admin/backups.js al cambiar de copia o de pestaña, sin calcular el resto de la página."""
    conn, boot, cfg = get_db(), boot_config(), settings()
    rows = _rows(conn, boot, cfg)
    return render_template("admin/settings/backups/_restore.html",
                           **restore_context(conn, cfg, boot, rows, _offsite_label(cfg)), bk_rows=rows, cfg=cfg)


@bp.route("/backups/<filename>/info")
@admin_required
def backup_info(filename: str):
    """El contenido de la ventana ⓘ de una copia en *Copias* (admin/backups.js): todo lo que se sabe de ella sin
    abrirla —su origen, su manifiesto y si se puede restaurar aquí, lo que lleva fichero a fichero y su historial—. Si falta
    su archivo, otra ventana: cómo recuperarla."""
    conn, boot, cfg = get_db(), boot_config(), settings()
    path = backups.backup_path(boot, filename) or backups.missing_path(boot, filename)
    if path is None:
        abort(404)
    rows = _rows(conn, boot, cfg, missing=True)
    row = next(r for r in rows if r["name"] == filename)
    events, more = backups_page.latest(conn, filename)
    people_for([r for r in (row, *events) if r.get("user_uid")], uid_column="user_uid")
    return render_template(f"admin/settings/backups/{'_info_missing' if row['missing'] else '_info'}.html", backup=row,
                           manifest=backups_page.peek(path).get("manifest"),
                           contents=backups_page.contents(path), events=events, more_events=more,
                           current_schema=archive.current_schema(), bk_kinds=backups_page.KIND_LABELS,
                           bk_kind_icons=backups_page.KIND_ICONS, latest_count=cfg["maintenance"]["backup_keep_count"],
                           offsite_where=offsite.where(cfg) if offsite.enabled(cfg) else "",
                           bk_offsite_label=_offsite_label(cfg), restore_anchor=RESTORE_ANCHOR,
                           backup_folder=_folder_text(boot))


def _stale(cfg: dict, newest: dict | None) -> bool:
    """Si las automáticas no se están haciendo (como el aviso del *Resumen*): programadas y la más nueva, de hace más
    de dos veces el intervalo (o ninguna, si la tarea ya lo intentó)."""
    hours = maintenance.scheduled_hours(cfg, backups_page.TASK)
    if not hours:
        return False
    if newest is None:
        return bool(maintenance_state().get(backups_page.TASK))
    return parse_iso(newest["created_at"]) < utcnow() - timedelta(hours=hours * 2 + 1)


def _restore_choice(conn, boot: dict, rows: list[dict]) -> dict | None:
    """*Restaurar*: la copia elegida (``?restore=``, si no la más nueva), su manifiesto,
    la lista de la izquierda por si sirven aquí (``groups``), la más nueva que sí (``best``) y la pestaña abierta de su
    ficha (``?tab=``: restaurar, lo que lleva o su historial, que solo se leen si se abren); ``None`` sin copias."""
    if not rows:
        return None
    names = [r["name"] for r in rows]
    name = request.args.get("restore") or ""
    name = name if name in names else names[0]
    path = backups.backup_path(boot, name)
    manifest = backups_page.peek(path).get("manifest")
    row = rows[names.index(name)]
    tab = request.args.get("tab") if request.args.get("tab") in RESTORE_TABS else RESTORE_TABS[0]
    return {"name": name, "row": row, "manifest": manifest, "tab": tab,
            "groups": backups_page.by_compatibility(rows), "best": next((r for r in rows if r["restorable"]), None),
            "contents": backups_page.contents(path) if tab == "contents" else None,
            "history": backups_page.history(conn, settings(), name) if tab == "history" else [],
            "made": (manifest or {}).get("created_at") or row["created_at"], "files": (manifest or {}).get("files") or []}


@bp.route("/backups/export")
@admin_required
def backups_export():
    """La lista de copias en CSV o JSON (``?format=``)."""
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    boot = boot_config()
    rows = [[r["name"], r["created_at"], r["kind"], r["username"], r["storageweb_version"], r["schema_version"] or "",
             r["restorable"], r["size"], r["offsite"], r["protected"], r["fate"].keep, r["fate"].reason,
             r["fate"].until.isoformat() if r["fate"].until else ""] for r in _rows(get_db(), boot, settings())]
    audit_event("backups_exported", None, detail_of(format=fmt, count=len(rows)))
    return downloads.table_response(fmt, EXPORT_COLUMNS, rows, "backups")

