"""Auditoría: la página es *Seguridad → Auditoría* (la sección ``audit`` de los ajustes, web/views/settings/audit.py);
aquí, los filtros del registro (los mismos en la página y en la exportación), exportar, «Limpiar ahora» y la dirección
de antes (``/admin/audit``), que lleva a la página con los mismos filtros."""
from __future__ import annotations

from datetime import datetime, timezone

from flask import abort, redirect, request, url_for
from ... import downloads
from ...forms import query_arg

from .... import audit_levels
from ....core import audit, people
from ....core.audit import page as audit_page
from ....i18n import _, _l, ngettext
from ...context import get_db, settings
from ...guards import admin_required, audit_event
from ... import search
from ..settings.common import action_done
from . import bp

# Los argumentos de los filtros del registro (la página, el paginador, la exportación y los enlaces de cada fila)
FILTER_ARGS = ("q", "period", "from", "to", "t", "level", "u", "user", "action", "ip")


def _who_filter() -> tuple[str | None, str | None, str]:
    """De quién (``?u=`` el uid de una cuenta, o ``?user=`` un nombre escrito): ``(username, user_uid, el texto del
    campo)``. Una cuenta sale con todo lo suyo, también lo de antes de renombrarse (core/people.filter_of). El
    paginador y la exportación llevan los dos (``u`` manda); el formulario, solo el texto."""
    uid = request.args.get("u", "").strip() or None
    name = request.args.get("user", "").strip() or None
    username, user_uid = people.filter_of(get_db(), uid=uid, name=name)
    shown = name or ""
    if uid and not name:
        found = people.one(get_db(), uid=uid)
        shown = found.username if found is not None else ""
    return username, user_uid, shown


def _level_filter() -> str | None:
    """``?level=``: de ese nivel hacia arriba (``debug`` o nada = todos)."""
    level = request.args.get("level", "").strip()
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
    period = period if period in (*audit_page.PERIODS, "custom") else "all"
    # «Fechas…»: de un día a otro (los dos incluidos, en la zona horaria de StorageWeb); uno vacío, sin ese límite
    start, end = (date_arg("from"), date_arg("to")) if period == "custom" else (None, None)
    if period == "custom" and not (start or end):
        period = "all"
    since, until = date_filter(settings(), "custom", start, end) if period == "custom" else (audit_page.since_of(period), None)
    ip = _ip_filter()
    # Los temas: repetidos (las casillas del desplegable «Qué») o separados por comas (los enlaces y el paginador)
    topics = list(dict.fromkeys(t for value in request.args.getlist("t") for t in value.split(",")
                                if t in audit_page.TOPICS))
    text = query_arg("q")
    action = request.args.get("action", "").strip() or None
    level = _level_filter()
    query = {"username": username, "user_uid": user_uid, "action": action, "min_level": level,
             "since": since, "until": until, "actions": audit_page.topic_actions(topics) or None,
             "text": fold(text) if text else None, "ip": ip or None}
    args = {k: v for k, v in (("q", text), ("period", period if period != "all" else ""),
                               ("from", start.isoformat() if start else ""), ("to", end.isoformat() if end else ""),
                               ("t", ",".join(topics)), ("level", level or ""), ("u", request.args.get("u", "").strip()),
                               ("user", request.args.get("user", "").strip()), ("action", action or ""), ("ip", ip)) if v}
    return {"query": query, "args": args, "text": text, "period": period, "topics": topics, "level": level or "",
            "user": user_text, "action": action or "", "uid": request.args.get("u", "").strip(), "ip": ip,
            "from": start.isoformat() if start else "", "to": end.isoformat() if end else "",
            "today": local_today(settings()).isoformat()}


@bp.route("/audit/people", methods=["POST"])
@admin_required
def audit_people():
    """El buscador de «Quién» del registro (SW.combo, admin/audit.js; el texto en el cuerpo, nunca en la dirección):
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
        found.append({"value": "u:" + choice["uid"], "label": choice["label"], "sub": choice["sub"],
                      "initials": choice["initials"], "enabled": choice["enabled"], "group": "accounts"})
    for name, label in (("system", "StorageWeb"), ("cli", _("Command line"))):
        if not text or fold(text) in fold(f"{name} {label}"):
            found.append({"value": f"n:{name}", "label": label, "sub": name, "initials": initials(label),
                          "group": "system"})
    # Los nombres de la auditoría sin cuenta de ahora (los de las cuentas ya salen arriba, con su nombre)
    names = audit.names_like(get_db(), fold(text), 40)
    known = set(people.by_usernames(get_db(), names))
    loose = [n for n in names if n not in known and n not in ("system", "cli")][:10]
    for name in loose:
        found.append({"value": f"n:{name}", "label": name, "sub": str(_("no account")), "initials": initials(name),
                      "enabled": False, "group": "loose"})
    groups = {"accounts": str(_("Accounts")), "system": str(_("From the system")),
              "loose": str(_("Only in the audit log"))}
    return {"options": found, "more": max(0, len(accounts) - 20), "groups": groups}


@bp.route("/audit")
@admin_required
def audit_log():
    """La dirección de antes: a *Seguridad → Auditoría* con los mismos filtros (los enlaces del Resumen, de la ficha
    de una persona…)."""
    return redirect(url_for("settings.section", name="audit", _anchor="audit-log",
                            **{k: v for k, v in request.args.items() if k in (*FILTER_ARGS, "page", "per_page",
                                                                              "sort", "order")}))


def detail_names() -> dict:
    """Cómo se llaman, en el modal de una entrada, las claves conocidas de un detalle «clave=valor» y algunos de sus
    valores (admin/audit.js; las demás, tal cual)."""
    from ....core import integrity  # noqa: PLC0415
    return {"keys": {"change": _("What happened"), "size": _("Size"),
                     "sha256_before": _("Fingerprint before (SHA-256)"), "sha256_after": _("Fingerprint now (SHA-256)")},
            "values": {"change": {k: str(v) for k, v in integrity.SHORT.items()}}}


@bp.route("/audit/purge", methods=["POST"])
@admin_required
def audit_purge():
    """Limpiar ya: borra las entradas más antiguas que la retención (lo mismo que hace cada día la tarea
    *Retención de la auditoría*). Sin recargar (``action_done``)."""
    days = settings()["maintenance"]["audit_retention_days"]
    if not days:
        return action_done("audit", "", _("Set the audit retention first."), False)
    removed = audit.purge_older(get_db(), days)
    audit_event("audit_purged", None, str(removed))
    return action_done("audit", "", ngettext("%(num)s audit entry removed.", "%(num)s audit entries removed.", removed))


def export_options(args: dict) -> list[dict]:
    """Las opciones del desplegable Exportar (CSV, JSON), con los filtros que hay puestos (``args``)."""
    return downloads.export_options("admin.audit_export", _l("For programs: every event with all its data"), **args)


@bp.route("/audit/export")
@admin_required
def audit_export():
    """Toda la auditoría (o la filtrada) en CSV (con BOM para que Excel respete los acentos) o JSON (``?format=``);
    las fechas en UTC."""
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    rows = audit.recent(get_db(), limit=1_000_000, **log_filters()["query"])
    audit_event("audit_exported", None, f"{fmt} {len(rows)} rows")
    cells = audit.csv_cells(rows) if fmt == "csv" else ([r[c] for c in audit.CSV_COLUMNS] for r in rows)
    return downloads.table_response(fmt, audit.CSV_COLUMNS, cells,
                                    f"storageweb-audit-{datetime.now(timezone.utc):%Y%m%d-%H%M}")


search.action("audit", _l("Export the audit log (CSV)"), "admin.audit_export", words="auditoría exportar csv",
              order=90)
