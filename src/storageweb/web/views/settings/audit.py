"""Seguridad → Auditoría (la sección ``audit``): el registro (filtros, frases, por páginas, ordenable), el *Resumen*
(solo datos), los ajustes (retención, niveles, Mi actividad) y el envío a un SIEM; los ajustes, con la barra de guardar
(``security_forms._audit``). Se pone al día sola con cada entrada (static/js/live.js)."""
from __future__ import annotations

import re

from flask import jsonify, request, url_for

from .... import changes, siem
from ....core import audit, maintenance, people
from ....core.audit import page as audit_page
from ....i18n import _, _l
from ... import live, search
from ...context import get_db, settings
from ...forms import choice, page_of, per_page, remembered
from ...guards import admin_required, audit_event
from ..admin.audit import detail_names, export_options, log_filters
from . import bp
from .common import action_done


# Los formatos del SIEM: el ejemplo de cada uno (la pestaña SIEM lo enseña según el elegido)
SAMPLE = {"at": "2026-12-06T21:21:04+00:00", "level": "critical", "user": None, "user_uid": None,
          "action": "ip_banned", "target": "198.51.100.23", "target_uid": None, "ip": "198.51.100.23",
          "detail": "auto:trap:admin", "app": "storageweb"}
FORMATS = ("rfc5424", "json", "cef")


def context(cfg: dict) -> dict:
    """Lo de la página: el registro con sus filtros y su paginador, el resumen del periodo elegido (recordado), lo de
    la retención, el estado del envío al SIEM y un ejemplo de cada formato."""
    conn = get_db()
    found = log_filters()
    size, sizes = per_page("audit_per_page")
    # Va por páginas: ordena el servidor (?sort=&order=, las cabeceras de la tabla: tables.js)
    sort = choice("sort", tuple(audit.SORTS), "at")
    order = choice("order", ("asc", "desc"), "desc" if sort == "at" else "asc")
    # Todas las entradas, una sola vez (el «de N» del registro y la retención); con filtros, además las que pasan
    everything = audit.count(conn)
    total = audit.count(conn, **found["query"]) if any(v for v in found["query"].values()) else everything
    page, pages = page_of(total, size)
    rows = audit.recent(conn, limit=size, offset=(page - 1) * size, sort=sort, descending=order == "desc",
                        **found["query"])
    # Cada fila, en una frase (quién, con su nombre de ahora, y qué), y su detalle en pares «clave=valor» si lo es
    who = people.of_rows(conn, rows, uid_column="user_uid")
    items = [{"row": r, "sentence": audit_page.sentence(r, who.get(r["username"], uid=r["user_uid"])),
              "pairs": pairs_of(r["detail"])} for r in rows]
    period = remembered("speriod", "audit_summary_period", audit_page.SUMMARY_PERIODS, "24h")
    # El Resumen (cientos de ms con decenas de miles de entradas) solo cuando se pide: al abrir su pestaña la trae
    # (data-tab-load, admin/forms.js) con ?summary=1, y sus periodos llevan ?speriod=. Si no, la página no lo calcula
    wanted = bool(request.args.get("summary") or request.args.get("speriod"))
    status = siem.FORWARDER.status()
    au = cfg["audit"]
    args = found["args"]

    def log_url(anchor: str = "audit-log", **changes) -> str:
        """El registro con los filtros de ahora cambiados por ``changes`` (``None`` o vacío = quitarlo)."""
        merged = {k: v for k, v in {**args, **changes}.items() if v}
        return url_for("settings.section", section="audit", **merged) + (f"#{anchor}" if anchor else "")

    # La banda y el punto de la pestaña SIEM: naranja si el reenvío está encendido y no llega
    siem_on = bool(cfg["audit"]["syslog"] or cfg["audit"]["file"])
    failing = bool(siem_on and status.get("active") and status.get("failing"))
    return {"log": {"rows": rows, "entries": items, "total": total, "all": everything, "page": page, "pages": pages,
                    "size": size, "sizes": sizes, "sort": sort, "order": order, **found},
            "export_options": export_options(found["args"]), "detail_names": detail_names(),
            "topics": {k: v[0] for k, v in audit_page.TOPICS.items()}, "topic_hints": audit_page.TOPIC_HINTS,
            "summary": audit_page.summary(conn, cfg, period) if wanted else None,
            "retention": audit_page.retention(conn, cfg, total=everything),
            "last_purge": maintenance.state(conn).get("audit_purge"),
            "warnings_day": audit.count(conn, min_level="warning", since=audit_page.since_of("24h")),
            "siem_on": siem_on, "audit_band": {"tone": "warn" if failing else "ok", "failing": failing},
            "forward_status": status, "forward_hint": hint_of(status.get("last_error") or "", status.get("last_error_kind") or ""),
            "siem_samples": {f: sample_tokens(siem.format_syslog(SAMPLE, f, au.get("syslog_facility") or "local0",
                                                                  host="storageweb")) for f in FORMATS},
            "siem_parts": SAMPLE_PARTS,
            "live": live.config([changes.AUDIT]), "log_url": log_url,
            # Los nombres de los periodos, niveles y tramos (core/audit/page)
            "periods": audit_page.PERIOD_LABELS, "levels": audit_page.LEVEL_LABELS,
            "speriods": audit_page.SUMMARY_PERIOD_LABELS, "steps": audit_page.STEP_LABELS, "kinds": audit_page.KIND_LABELS}


# El ejemplo del SIEM, por partes (cada una con su color y su título: la pestaña SIEM lo enseña así para distinguir
# los datos). La cabecera RFC 5424 es igual en los tres formatos; detrás, los datos estructurados (rfc5424), el JSON o
# el CEF. Se parte la línea que sale de siem.format_syslog, la misma que se envía
SAMPLE_PARTS = {
    "pri": _l("Priority: facility × 8 + severity"), "ver": _l("Syslog version"), "at": _l("Date (UTC)"),
    "host": _l("Server"), "app": _l("Application"), "proc": _l("Process"), "msgid": _l("Action"),
    "sdid": _l("Structured data"), "key": _l("Field"), "val": _l("Value"), "cef": _l("CEF header"), "msg": _l("Message"),
}
_HEADER = re.compile(r"(<\d+>)(\d+) (\S+) (\S+) (\S+) (\S+) (\S+) ")
_SD_PAIR = re.compile(r'( )([\w.-]+)(=)("(?:[^"\\]|\\.)*")')
_JSON_TOKEN = re.compile(r'("(?:[^"\\]|\\.)*")(\s*:)?|(-?\d+(?:\.\d+)?|true|false|null)|([{}\[\],:\s]+)')
_CEF_PAIR = re.compile(r"(\w+)(=)(.*?)(?= \w+=|$)")


def sample_tokens(line: str) -> list[tuple[str, str]]:
    """Una línea de syslog en ``(clase, texto)``: la clase dice qué es cada trozo (:data:`SAMPLE_PARTS`; vacía = un
    separador). Lo que no se reconoce va entero como mensaje: el ejemplo se enseña igual, sin colores."""
    head = _HEADER.match(line)
    if not head:
        return [("msg", line)]
    out: list[tuple[str, str]] = []
    for kind, text in zip(("pri", "ver", "at", "host", "app", "proc", "msgid"), head.groups()):
        out += [(kind, text)] + ([("", " ")] if kind != "pri" else [])         # «<130>1»: la versión, pegada
    rest = line[head.end():]
    if rest.startswith("[") and "]" in rest:                   # datos estructurados: [id clave="valor" …]
        pos = min(i for i in (rest.find(" "), rest.find("]")) if i > 0)
        out += [("", "["), ("sdid", rest[1:pos])]
        while (m := _SD_PAIR.match(rest, pos)):
            out += [("", m.group(1)), ("key", m.group(2)), ("", m.group(3)), ("val", m.group(4))]
            pos = m.end()
        out.append(("", rest[pos]))                            # «]»
        rest = rest[pos + 1:]
    elif rest.startswith("-"):
        out.append(("", "-"))
        rest = rest[1:]
    if rest.startswith(" "):
        out.append(("", " "))
        rest = rest[1:]
    if rest.startswith("{"):                                   # JSON: claves y valores
        for m in _JSON_TOKEN.finditer(rest):
            if m.group(1):
                out += [("key", m.group(1)), ("", m.group(2))] if m.group(2) else [("val", m.group(1))]
            elif m.group(3):
                out.append(("val", m.group(3)))
            else:
                out.append(("", m.group(4)))
    elif rest.startswith("CEF:"):                              # CEF: la cabecera con «|» y luego clave=valor
        head_parts = re.split(r"(?<!\\)\|", rest, maxsplit=7)
        for part in head_parts[:-1]:
            out += [("cef", part), ("", "|")]
        for i, m in enumerate(_CEF_PAIR.finditer(head_parts[-1])):
            out += ([("", " ")] if i else []) + [("key", m.group(1)), ("", m.group(2)), ("val", m.group(3))]
    elif rest:
        out.append(("msg", rest))
    return out


# «stage=passkey error=bad_code» → pares (como admin/audit.js): solo si TODO el detalle tiene esa forma; un valor puede
# llevar espacios, hasta la siguiente «clave=»
PAIR_SPLIT = re.compile(r"\s+(?=[\w.-]+=)")


def pairs_of(detail: str | None) -> list[tuple[str, str]] | None:
    """El detalle de una entrada en pares ``(clave, valor)``, o ``None`` si no es de esa forma (se enseña tal cual)."""
    parts = PAIR_SPLIT.split((detail or "").strip())
    if not detail or not all("=" in p and p.split("=", 1)[0] for p in parts):
        return None
    return [tuple(p.split("=", 1)) for p in parts]


def hint_of(error: str, kind: str = "") -> str:
    """Una pista de por qué no llega al SIEM, por la clase del error (``kind``: el sistema puede dar el texto
    traducido) o, si no se sabe, por lo que dijo (vacío si no hay pista)."""
    text = error.lower()
    if kind in ("SSLError", "SSLCertVerificationError") or "certificate" in text or "ssl" in text:
        return _("Is the CA of the collector missing (CA of the collector, PEM)?")
    if kind == "ConnectionRefusedError" or "refused" in text:
        return _("Is the collector running and its port open?")
    if kind in ("TimeoutError", "timeout") or "timed out" in text or "timeout" in text:
        return _("A firewall may be stopping it, or the address is wrong.")
    if kind == "gaierror" or "name or service" in text or "getaddrinfo" in text or "nodename" in text:
        return _("The name of the collector cannot be resolved.")
    if kind == "PermissionError" or "permission" in text or "denied" in text:
        return _("The service cannot write that file: check its folder and permissions.")
    return ""


@bp.route("/audit/would-remove")
@admin_required
def audit_would_remove():
    """Cuántas entradas borraría una retención de ``?days=`` (sin guardarla): la pestaña Ajustes lo dice mientras se
    escribe (static/js/admin/audit-settings.js)."""
    days = max(0, request.args.get("days", 0, type=int) or 0)
    return jsonify(days=days, count=audit_page.would_remove(get_db(), days), total=audit.count(get_db()))


search.action("audit", _l("Clean the audit log now"), "settings.section", {"section": "audit"}, "audit-settings",
              words="auditoría limpiar retención borrar purge", order=91)


@bp.route("/maintenance/audit-forward/test", methods=["POST"])
@admin_required
def audit_forward_test():
    """Envía un evento de prueba al syslog o al fichero de ``audit.*`` (los ajustes guardados), sin la cola."""
    options = settings()["audit"]
    if not (options["syslog"] or options["file"]):
        return action_done("audit", "siem-title", _("Set a syslog address or a file first."), False)
    error = siem.FORWARDER.test(options)
    audit_event("audit_forward_test", options["syslog"] or options["file"], error or "ok")
    if error:
        return action_done("audit", "siem-title", _("The test event could not be sent: %(error)s", error=error), False)
    return action_done("audit", "siem-title", _("Test event sent. Look for «audit_forward_test» in the SIEM or in the file."))
