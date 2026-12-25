"""Sistema → Copias de seguridad (la sección ``backups``): *Ahora* (solo datos: ``core/backups/page``), *Copias* (la
lista con su origen, versión y si también está fuera, subir una copia, Exportar), *Automáticas* (cada cuánto —se
programa en Mantenimiento— y cuántas se guardan, con las últimas vueltas de la tarea), *Fuera del servidor* (adónde,
cómo va el envío y, solo si se pide, las copias de allí) y *Restaurar* (la copia elegida, si se puede restaurar aquí,
lo que pasará y la confirmación). Las acciones (crear, enviar, borrar, subir, restaurar) son las rutas de
``backups_actions.py``."""
from __future__ import annotations

from datetime import timedelta

from flask import abort, render_template, request

from ....clock import parse_iso, utcnow, zone_of
from ....core import backups, maintenance, periods
from ....core.audit.details import detail_of
from ....core.backups import archive, offsite
from ....core.backups import page as backups_page
from ....core.backups.archive import BackupError
from ....i18n import _l
from ... import downloads
from ...context import boot_config, get_db, maintenance_state, people_for, settings
from ...forms import remembered
from ...guards import admin_required, audit_event
from . import bp

EXPORT_COLUMNS = ("name", "created_at", "kind", "username", "storageweb_version", "schema_version", "size", "rotates",
                  "offsite")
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
    rows = backups_page.rows(conn, backups.list_backups(boot), folder)
    found = backups_page.overview(conn, cfg, period, rows, folder)
    state = maintenance_state()
    task = maintenance.find_task(backups_page.TASK)
    from .maintenance import how_often, next_text  # noqa: PLC0415 (importa este paquete)
    scheduled = bool(task.hours(effective))
    interval_text = how_often(task, effective)
    schedule = {"scheduled": scheduled, "interval_text": interval_text,
                "interval_inline": interval_text[:1].lower() + interval_text[1:],
                "next": next_text(task, effective, state.get(task.name)) if scheduled else "", "zone": str(zone_of(effective)),
                "stale": _stale(effective, found["newest_backup"])}
    on = offsite.enabled(effective)
    last_sent = state.get("backup_offsite") if on and isinstance(state.get("backup_offsite"), dict) else None
    label = _offsite_label(effective)
    band = {"tone": "warn" if schedule["stale"] or (last_sent and not last_sent.get("ok", True))
            else ("ok" if rows else "off"), "offsite_label": label, "last_sent": last_sent}
    runs = backups_page.runs(conn)
    story = [it for day in found["story"] for it in day["items"]]
    restore = restore_context(conn, effective, boot, rows, label)
    # Las personas que salen en la página, buscadas de una vez (si no, una consulta por cada una al pintarla)
    people_for([r for r in (*rows, *story) if r.get("user_uid")], uid_column="user_uid")
    sends = backups_page.sends(conn) if on else []
    ctx = {**restore, "bk_rows": rows, "bk_now": found, "bk_list": backups_page.listing(cfg, rows, found["free"]), "bk_schedule": schedule, "bk_band": band, "bk_runs": runs,
           "bk_sends": sends, "bk_sends_ok": sum(1 for x in sends if x["ok"]),
           "bk_task": task, "bk_origin_labels": backups_page.ORIGIN_LABELS, "bk_origin_series": backups_page.ORIGIN_SERIES,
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


def restore_context(conn, cfg: dict, boot: dict, rows: list[dict], label: str) -> dict:
    """Lo que necesita la pestaña *Restaurar* (``_restore.html``): la página entera y su parte sola
    (:func:`backup_restore_part`, al elegir otra copia o pestaña). ``label``: el nombre de la ubicación de fuera."""
    on = offsite.enabled(cfg)
    restore = _restore_choice(conn, boot, rows)
    restorations = backups_page.restorations(conn)
    history = [it for day in ((restore or {}).get("history") or ()) for it in day["items"]]
    people_for([r for r in (*restorations, *history) if r.get("user_uid")], uid_column="user_uid")
    return {"bk_restore": restore, "bk_restorations": restorations, "restore_word": RESTORE_WORD,
            "bk_kinds": backups_page.KIND_LABELS, "bk_kind_icons": backups_page.KIND_ICONS,
            "backup_folder": str(backups.backup_dir(boot)), "offsite_where": offsite.where(cfg) if on else "",
            "restore_anchor": RESTORE_ANCHOR, "bk_offsite_label": label}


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
    rows = backups_page.rows(conn, backups.list_backups(boot), backups.backup_dir(boot))
    return render_template("admin/settings/backups/_restore.html",
                           **restore_context(conn, cfg, boot, rows, _offsite_label(cfg)), bk_rows=rows, cfg=cfg)


@bp.route("/backups/<filename>/info")
@admin_required
def backup_info(filename: str):
    """El contenido de la ventana ⓘ de una copia en *Copias* (admin/backups.js): todo lo que se sabe de ella sin
    abrirla —su origen, su manifiesto y si se puede restaurar aquí, lo que lleva fichero a fichero y su historial—."""
    conn, boot, cfg = get_db(), boot_config(), settings()
    path = backups.backup_path(boot, filename)
    if path is None:
        abort(404)
    rows = backups_page.rows(conn, backups.list_backups(boot), backups.backup_dir(boot))
    row = next(r for r in rows if r["name"] == filename)
    found = backups_page.peek(path)
    manifest, problem = found.get("manifest"), found.get("error")
    if manifest and not problem:
        try:
            archive.check_version(manifest)
        except BackupError as exc:
            problem = exc.message
    events, more = backups_page.latest(conn, filename)
    people_for([r for r in (row, *events) if r.get("user_uid")], uid_column="user_uid")
    return render_template("admin/settings/backups/_info.html", backup=row, manifest=manifest, problem=problem,
                           contents=backups_page.contents(path), events=events, more_events=more,
                           current_schema=archive.current_schema(conn), bk_kinds=backups_page.KIND_LABELS,
                           bk_kind_icons=backups_page.KIND_ICONS,
                           offsite_where=offsite.where(cfg) if offsite.enabled(cfg) else "",
                           bk_offsite_label=_offsite_label(cfg), restore_anchor=RESTORE_ANCHOR)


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
    """*Restaurar*: la copia elegida (``?restore=``, si no la más nueva), su manifiesto y si se puede restaurar aquí
    (``problem``), la lista de la izquierda (``choices``: si cada una se puede restaurar aquí) y la pestaña abierta de su
    ficha (``?tab=``: restaurar, lo que lleva o su historial, que solo se leen si se abren); ``None`` sin copias."""
    if not rows:
        return None
    names = [r["name"] for r in rows]
    name = request.args.get("restore") or ""
    name = name if name in names else names[0]
    path = backups.backup_path(boot, name)
    # Con su manifiesto (leído de su principio y recordado: abrir entera una copia de 100 MB tarda casi un segundo);
    # lo demás que lleva se comprueba al restaurarla de verdad (backups.backup_restore → archive.check_restorable)
    found = backups_page.peek(path)
    manifest, problem = found.get("manifest"), found.get("error")
    if manifest and not problem:
        try:
            archive.check_version(manifest)
        except BackupError as exc:
            problem = exc.message
    row = rows[names.index(name)]
    current = archive.current_schema(conn)
    # La lista de la izquierda: si cada una se puede restaurar aquí, con lo que ya se sabe de ella (su manifiesto,
    # leído una vez por fichero): que se lea y que su esquema no sea más nuevo que el de aquí
    choices = [{**r, "restorable": r["readable"] and (r["schema_version"] or 0) <= current, "chosen": r["name"] == name}
               for r in rows]
    tab = request.args.get("tab") if request.args.get("tab") in RESTORE_TABS else RESTORE_TABS[0]
    return {"name": name, "row": row, "manifest": manifest, "problem": problem, "choices": choices, "tab": tab,
            "restorable": sum(1 for c in choices if c["restorable"]),
            "contents": backups_page.contents(path) if tab == "contents" else None,
            "history": backups_page.history(conn, settings(), name) if tab == "history" else [],
            "made": (manifest or {}).get("created_at") or row["created_at"], "files": (manifest or {}).get("files") or [],
            "current_schema": current}


@bp.route("/backups/export")
@admin_required
def backups_export():
    """La lista de copias en CSV o JSON (``?format=``)."""
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    boot = boot_config()
    rows = [[r["name"], r["created_at"], r["kind"], r["username"], r["storageweb_version"], r["schema_version"] or "",
             r["size"], r["rotates"],
             r["offsite"]] for r in backups_page.rows(get_db(), backups.list_backups(boot), backups.backup_dir(boot))]
    audit_event("backups_exported", None, detail_of(format=fmt, count=len(rows)))
    return downloads.table_response(fmt, EXPORT_COLUMNS, rows, "backups")

