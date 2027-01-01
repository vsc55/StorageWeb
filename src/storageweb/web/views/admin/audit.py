"""Auditoría: la página es *Seguridad → Auditoría* (la sección ``audit`` de los ajustes, web/views/settings/audit.py);
aquí, los filtros del registro (los mismos en la página y en la exportación), exportar y «Limpiar ahora»."""
from __future__ import annotations

from flask import abort, request
from ... import downloads
from ...forms import query_arg

from .... import audit_levels
from ....clock import utcnow
from ....core import audit, people, periods, tokens, vias
from ....core.audit import page as audit_page
from ....core.audit.details import detail_of
from ....i18n import _, _l, ngettext
from ...context import get_db, settings
from ...guards import admin_required, audit_event
from ... import search
from ..settings.common import action_done
from . import bp



def _who_filter() -> tuple[str | None, str | None, str]:
    """De quién (``?user_uid=`` el uid de una cuenta, o ``?username=`` un nombre escrito): ``(username, user_uid, el texto del
    campo)``. Una cuenta sale con todo lo suyo, también lo de antes de renombrarse (core/people.filter_of). El
    paginador y la exportación llevan los dos (``user_uid`` manda); el formulario, solo el texto."""
    uid = request.args.get("user_uid", "").strip() or None
    name = request.args.get("username", "").strip() or None
    username, user_uid = people.filter_of(get_db(), uid=uid, name=name)
    shown = name or ""
    if uid and not name:
        found = people.one(get_db(), uid=uid)
        shown = found.username if found is not None else ""
    return username, user_uid, shown


def _level_filter() -> str | None:
    """``?min_level=``: de ese nivel hacia arriba (``debug`` o nada = todos)."""
    level = request.args.get("min_level", "").strip()
    return level if level in audit_levels.RANK and level != "debug" else None


def _ip_filter() -> str:
    """``?ip=``: una dirección o una red (``203.0.113.0/24``), escrita como la deja ``ipaddress``; lo que no lo es,
    nada (vacío)."""
    import ipaddress  # noqa: PLC0415
    text = request.args.get("ip", "").strip()
    if not text:
        return ""
    try:
        return str(ipaddress.ip_network(text, strict=False)) if "/" in text else str(ipaddress.ip_address(text))
    except ValueError:
        return ""


def log_filters() -> dict:
    """Los filtros del registro de la petición: ``query`` (los argumentos de ``audit.recent``/``count``) y lo que la
    página enseña de ellos (``shown``: el texto de cada campo, los temas elegidos, el periodo) y ``args`` (los que hay
    puestos, para los enlaces y el paginador)."""
    from ....text import fold  # noqa: PLC0415
    from ....clock import date_filter, local_today  # noqa: PLC0415
    from ...forms import date_arg  # noqa: PLC0415
    username, user_uid, user_text = _who_filter()
    period = request.args.get("period", "all")
    period = period if period in (*periods.PERIODS, "custom") else "all"
    # «Fechas…»: de un día a otro (los dos incluidos, en la zona horaria de StorageWeb); uno vacío, sin ese límite
    start, end = (date_arg("from"), date_arg("to")) if period == "custom" else (None, None)
    if period == "custom" and not (start or end):
        period = "all"
    since, until = date_filter(settings(), "custom", start, end) if period == "custom" else (audit_page.since_of(period), None)
    ip = _ip_filter()
    # Los temas: repetidos (las casillas del desplegable «Qué») o separados por comas (los enlaces y el paginador)
    topics = list(dict.fromkeys(t for value in request.args.getlist("topic") for t in value.split(",")
                                if t in audit_page.TOPICS))
    text = query_arg("q")
    action = request.args.get("action", "").strip() or None
    level = _level_filter()
    query = {"username": username, "user_uid": user_uid, "action": action, "min_level": level,
             "since": since, "until": until, "actions": audit_page.topic_actions(topics) or None,
             "text": fold(text) if text else None, "ip": ip or None}
    args = {k: v for k, v in (("q", text), ("period", period if period != "all" else ""),
                               ("from", start.isoformat() if start else ""), ("to", end.isoformat() if end else ""),
                               ("topic", ",".join(topics)), ("min_level", level or ""), ("user_uid", request.args.get("user_uid", "").strip()),
                               ("username", request.args.get("username", "").strip()), ("action", action or ""), ("ip", ip)) if v}
    return {"query": query, "args": args, "text": text, "period": period, "topics": topics, "min_level": level or "",
            "username": user_text, "action": action or "", "user_uid": request.args.get("user_uid", "").strip(), "ip": ip,
            "from": start.isoformat() if start else "", "to": end.isoformat() if end else "",
            "today_date": local_today(settings()).isoformat()}


@bp.route("/settings/audit/people", methods=["POST"])
@admin_required
def audit_people():
    """El buscador de «Quién» del registro (SW.combo, admin/audit-log.js; el texto en el cuerpo, nunca en la dirección):
    las cuentas que coinciden (con su nombre, ``u:<uid>``), StorageWeb y la CLI (``n:system``, ``n:cli``) y, al final,
    los nombres de la auditoría que no son una cuenta de ahora («sin cuenta»: un intento con un usuario que no existe,
    una cuenta borrada; ``n:<nombre>``, filtra por ese nombre tal cual)."""
    from ....text import fold, initials  # noqa: PLC0415
    text = str((request.get_json(silent=True) or {}).get("q") or "")[:100].strip()
    # Por grupos (``group``: el desplegable pone un título a cada uno): las cuentas, lo del sistema y lo que no es
    # una cuenta
    found = []
    accounts = people.search(get_db(), text)
    for user in accounts[:20]:
        choice = people.choice(user)
        found.append({"value": "u:" + choice["uid"], "label": choice["label"], "detail": choice["detail"],
                      "initials": choice["initials"], "enabled": choice["enabled"], "group": "accounts"})
    for name, label in (("system", "StorageWeb"), ("cli", _("Command line"))):
        if not text or fold(text) in fold(f"{name} {label}"):
            found.append({"value": f"n:{name}", "label": label, "detail": name, "initials": initials(label),
                          "group": "system"})
    # Los nombres de la auditoría sin cuenta de ahora (los de las cuentas ya salen arriba, con su nombre)
    names = audit.names_like(get_db(), fold(text), 40)
    known = set(people.by_usernames(get_db(), names))
    loose = [n for n in names if n not in known and n not in ("system", "cli")][:10]
    for name in loose:
        found.append({"value": f"n:{name}", "label": name, "detail": str(_("no account")), "initials": initials(name),
                      "enabled": False, "group": "loose"})
    groups = {"accounts": str(_("Accounts")), "system": str(_("From the system")),
              "loose": str(_("Only in the audit log"))}
    return {"options": found, "more_count": max(0, len(accounts) - 20), "groups": groups}


def detail_names() -> dict:
    """Cómo se llaman, en el modal de una entrada, las claves conocidas de un detalle «clave=valor» y algunos de sus
    valores (admin/audit-log.js; las demás, tal cual)."""
    from ....core import integrity  # noqa: PLC0415
    return {"keys": {"kind": _("Kind"), "size": _("Size"), "size_before": _("Size before"), "size_after": _("Size now"),
                     "count": _("How many"), "via": _("Way"), "token": _("Token"), "result": _("Result"),
                     "error": _("Error"), "reason": _("Reason"), "method": _("Method"), "role": _("Role"),
                     "source": _("Source"), "member": _("Member"), "owner": _("Owner"), "note": _("Note"),
                     "label": _("Name"), "prefix": _("Token starts with"), "scope": _("Scope"), "replaces": _("Replaces"),
                     "from": _("From"), "to": _("To"), "since": _("Since"), "until": _("Until"), "task": _("Task"),
                     "section": _("Page"), "fields": _("Fields"), "path": _("Path"), "where": _("Where"),
                     "query": _("Search"), "format": _("Format"), "sessions_closed": _("Sessions closed"),
                     "sha256_before": _("Fingerprint before (SHA-256)"), "sha256_after": _("Fingerprint now (SHA-256)")},
            "values": {"kind": {k: str(v) for k, v in integrity.KIND_SHORT_LABELS.items()},
                       "via": {k: str(v) for k, v in vias.VIA_LABELS.items()},
                       "scope": {k: str(v) for k, v in tokens.SCOPE_LABELS.items()}}}


@bp.route("/settings/audit/cleanup", methods=["POST"])
@admin_required
def audit_cleanup():
    """Limpiar ya: borra las entradas más antiguas que la retención (lo mismo que hace cada día la tarea
    *Retención de la auditoría*). Sin recargar (``action_done``)."""
    days = settings()["maintenance"]["audit_keep_days"]
    if not days:
        return action_done("audit", "", _("Set the audit retention first."), False)
    removed = audit.delete_before_days(get_db(), days)
    audit_event("audit_cleaned", None, detail_of(count=removed))
    return action_done("audit", "", ngettext("%(num)s audit entry deleted.", "%(num)s audit entries deleted.", removed))


def export_options(args: dict) -> list[dict]:
    """Las opciones del desplegable Exportar (CSV, JSON), con los filtros que hay puestos (``args``)."""
    return downloads.export_options("admin.audit_export", _l("For programs: every event with all its data"), **args)


@bp.route("/settings/audit/export")
@admin_required
def audit_export():
    """Toda la auditoría (o la filtrada) en CSV (con BOM para que Excel respete los acentos) o JSON (``?format=``);
    las fechas en UTC."""
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    rows = audit.recent(get_db(), limit=1_000_000, **log_filters()["query"])
    audit_event("audit_exported", None, detail_of(format=fmt, count=len(rows)))
    cells = audit.csv_cells(rows) if fmt == "csv" else ([r[c] for c in audit.EXPORT_COLUMNS] for r in rows)
    return downloads.table_response(fmt, audit.EXPORT_COLUMNS, cells,
                                    f"storageweb-audit-{utcnow():%Y%m%d-%H%M}")


search.action("audit", _l("Export the audit log (CSV)"), "admin.audit_export", words="auditoría exportar csv",
              order=90)
