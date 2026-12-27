"""Sistema → Archivos (la sección ``files``): *Ahora* (solo datos: ``core/files/page``), los ajustes de cada pestaña
(*Subidas*, *Ocultos*, *Carpetas compartidas*, *Al día*: el formulario de ``system_forms._files``) y sus acciones, que
contestan sin recargar: descartar una subida a medias, exportar la tabla y probar rutas con los patrones escritos."""
from __future__ import annotations

from flask import abort, jsonify, request

from .... import patterns
from ....clock import iso_ago
from ....core import audit, periods, storage, uploads, vias
from ....core.audit.details import detail_of
from ....core.files import FilesError, page as files_page
from ....i18n import _, _l
from ...context import get_db, people_for, settings
from ...forms import remembered
from ...guards import admin_required, audit_event
from ... import downloads
from . import bp
from .common import action_done

# Lo que renuevan las acciones de la tabla de subidas a medias (data-quiet-swap): la banda, la tabla y la de Ahora
SWAP = "#files-band, #files-pending, #files-now"
# La tabla de subidas a medias, en CSV o JSON
EXPORT_COLUMNS = ("name", "username", "folder", "received", "size", "created_at", "updated_at", "expires_at")
# Ocultos → Probar una ruta: cuántas rutas a la vez como mucho
TEST_PATHS = 20
# Ocultos → Añadir de un clic: lo que suelen dejar otros sistemas (los que ya están en la lista no salen)
HIDDEN_SUGGESTIONS = (
    ("@eaDir/", _l("Synology: thumbnails and indexes")),
    ("Thumbs.db", _l("Windows: thumbnails")),
    ("desktop.ini", _l("Windows: folder settings")),
    ("$RECYCLE.BIN/", _l("Windows: recycle bin of a drive")),
    (".DS_Store", _l("macOS: folder settings")),
    ("._*", _l("macOS: extra data of files copied from a Mac")),
    (".Trashes/", _l("macOS: trash of a drive")),
    ("~$*", _l("Office: files open right now")),
    ("*.tmp", _l("Temporary files")),
    ("*.part", _l("Unfinished downloads")),
    ("*.crdownload", _l("Unfinished Chrome downloads")),
)


def context(cfg: dict) -> dict:
    """Lo de la página: *Ahora* del periodo elegido (24 h, 7 días, 30 días o todo: core/periods, recordado), las
    subidas a medias de todos, lo que ha supuesto el tamaño máximo, la última limpieza, cómo están las carpetas
    compartidas y la banda (las últimas 24 horas, sea cual sea el periodo)."""
    conn = get_db()
    period = remembered("period", "files_period", list(periods.PERIODS), periods.DEFAULT_PERIOD)
    pending = files_page.pending(conn, cfg)
    day = audit.counts_since(conn, (*files_page.UPLOAD_ACTIONS, *files_page.REFUSED_ACTIONS), iso_ago(hours=24))
    band = {"tone": "ok", "uploads": sum(day[a] for a in files_page.UPLOAD_ACTIONS),
            "refused": sum(day[a] for a in files_page.REFUSED_ACTIONS),
            "pending_count": len(pending), "pending_size": sum(p["received"] for p in pending)}
    live = cfg["storage"]["live_seconds"]
    found = files_page.overview(conn, cfg, period)
    # Lo que ha supuesto el tamaño máximo (un mes de subidas: con VS Code, decenas de miles) solo cuando se pide: al
    # abrir la pestaña Subidas la trae (data-tab-load, admin/forms.js) con ?limits=1. Si no, la página no lo calcula
    limits = files_page.limits(conn, cfg) if request.args.get("limits") else None
    # Las personas que salen en la página, buscadas de una vez (si no, una consulta por cada una al pintarla)
    shown = [*found["people"], *(it for day in found["story"] for it in day["items"]), *pending,
             *(limits["largest"] if limits else ())]
    people_for([r for r in shown if r.get("user_uid")], uid_column="user_uid")
    return {"files": found, "files_pending": pending, "files_band": band,
            "files_limits": limits, "files_cleanup": files_page.last_cleanup(conn),
            "files_shares": files_page.shares(cfg), "period_labels": periods.PERIOD_LABELS,
            "via_labels": vias.VIA_LABELS, "via_series": files_page.SERIES,
            "refusal_labels": files_page.REFUSALS, "refusal_series": files_page.REFUSAL_SERIES,
            "files_swap": SWAP, "pending_export_options": pending_export_options(),
            # Al día: lo que cuesta (preguntas por minuto de cada pestaña que se ve)
            "live_per_minute": round(60 / live, 1) if live else 0,
            "max_pending": uploads.MAX_PENDING, "hidden_suggestions": hidden_suggestions(cfg)}


def hidden_suggestions(cfg: dict) -> list[dict]:
    """*Ocultos → Añadir de un clic*: las de :data:`HIDDEN_SUGGESTIONS` que no están ya en la lista (sin mirar
    mayúsculas, como los patrones)."""
    have = {p.lower() for p in cfg["storage"].get("hidden_patterns") or ()}
    return [{"pattern": p, "hint": hint} for p, hint in HIDDEN_SUGGESTIONS if p.lower() not in have]


def pending_export_options() -> list[dict]:
    """Las opciones del desplegable Exportar de *Subidas a medias*: CSV y JSON."""
    return downloads.export_options("settings.files_pending_export", _l("For programs: every upload with all its data"))


@bp.route("/files/uploads/export")
@admin_required
def files_pending_export():
    """La tabla de subidas a medias en CSV o JSON (``?format=``)."""
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    rows = [[p["name"], p["username"], p["where"], p["received"], p["size"], p["created_at"], p["updated_at"],
             p["expires_at"]] for p in files_page.pending(get_db(), settings())]
    audit_event("uploads_exported", None, detail_of(format=fmt, count=len(rows)))
    return downloads.table_response(fmt, EXPORT_COLUMNS, rows, "uploads-unfinished")


@bp.route("/files/uploads/<upload_id>/discard", methods=["POST"])
@admin_required
def files_upload_discard(upload_id: str):
    """Descartar una subida a medias: se borra lo que llevaba (la persona tendría que empezar de nuevo). Sin recargar."""
    row = uploads.discard_one(get_db(), upload_id)
    if row is None:
        return action_done("files", "files-pending", _("That upload was no longer there."), False)
    owner = files_page.pending_owner(get_db(), row)
    rel = f"{row['dir_rel']}/{row['name']}" if row["dir_rel"] else row["name"]
    audit_event("upload_discarded", storage.target_of(settings(), row["root_key"], rel), detail_of(size=row["size"], owner=owner))
    return action_done("files", "files-pending", _("Upload of «%(name)s» discarded.", name=row["name"]))


@bp.route("/files/hidden/check", methods=["POST"])
@admin_required
def files_hidden_check():
    """*Ocultos → Probar una ruta*: con los patrones escritos (``pattern``, uno por campo, aunque no estén guardados), si
    cada ruta (``path``) queda oculta y por qué. JSON ``{ok, results}``; si los patrones no valen, ``{ok: false, message}``
    (que la página enseña donde el resultado)."""
    lines = request.form.getlist("pattern")[:patterns.MAX_PATTERNS + 1]
    paths = [p[:1000] for p in request.form.getlist("path")][:TEST_PATHS]
    try:
        return jsonify(ok=True, results=files_page.test_paths(lines, paths))
    except FilesError as exc:
        return jsonify(ok=False, message=exc.message)
