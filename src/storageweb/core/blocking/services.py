"""Los servicios de StorageWeb (a qué va cada petición: ``web/guards/gates.request_service``), en los que se puede
bloquear una dirección (``ip_rules.services``) o que se pueden **cerrar** del todo un tiempo, para todos.

Un servicio cerrado (la unidad de red, la API, los enlaces para compartir; la web nunca: dejaría fuera a quien lo abre)
contesta 503 ``service_closed`` con su motivo hasta su hora de vuelta (pasada, abierto otra vez solo) o hasta que un
administrador lo abre. Se guarda aparte de los ajustes (``settings/store``, ``state:service_closures``) y va en los
ajustes efectivos (``cfg["service_closures"]``, como los modos de las ubicaciones): cada petición lo sabe sin
consultarlo, y cambiarlo cambia su revisión, que se mira con la de los ajustes."""
from __future__ import annotations

import json
from sqlite3 import Connection

from .. import alerts
from ...settings import store
from ...clock import iso_in, now_iso, parse_iso
from ...i18n import _, _l, format_datetime
from ...settings.errors import UserError

# Los servicios en los que puede valer un bloqueo de IP (``ip_rules.services``, vacío = todos). «api» es todo lo que hace
# un programa: /api/v1, el canje de /connect (la conexión de VS Code) y cualquier petición con un token Bearer
SERVICES = ("web", "webdav", "api", "links")
SERVICE_LABELS = {"web": _l("Web"), "webdav": _l("WebDAV"), "api": _l("API"),
                  "links": _l("Share links")}
# Qué es cada uno, en una línea (la tabla de la pestaña Servicios)
SERVICE_HINTS = {"web": _l("The pages, with the session"), "webdav": _l("/dav: VS Code, mapped drives, rclone"),
                 "api": _l("/api/v1, connecting VS Code, any token"), "links": _l("/s/…: the share links")}
CLOSABLE = ("webdav", "api", "links")    # los que se pueden cerrar: la web, no


class ServiceError(UserError):
    pass


def services_of(row) -> tuple[str, ...]:
    """Los servicios de una regla (vacío = todos)."""
    return tuple(s for s in str(row["services"] or "").split(",") if s in SERVICES)


def services_text(row) -> str:
    """Los servicios de una regla, con sus nombres («WebDAV, API»); vacío = en todos."""
    return ", ".join(str(SERVICE_LABELS[s]) for s in services_of(row))


def clean_services(values) -> tuple[str, ...]:
    """Los servicios elegidos, en su orden (los que no lo son, fuera); todos = vacío (vale en todos)."""
    chosen = tuple(s for s in SERVICES if s in set(values or ()))
    return () if len(chosen) == len(SERVICES) else chosen


# --- Servicios cerrados -------------------------------------------------------------------------------------------

def _in_force(stored: dict) -> dict[str, dict]:
    now = now_iso()
    return {s: entry for s, entry in (stored or {}).items()
            if s in CLOSABLE and isinstance(entry, dict) and not (entry.get("until") and entry["until"] <= now)}


def closures(cfg: dict) -> dict[str, dict]:
    """Los servicios cerrados ahora, de los ajustes efectivos: ``{servicio: {note, until, closed_by, closed_at}}`` (los de hora de
    vuelta pasada, no)."""
    return _in_force(cfg.get("service_closures") or {})


def closed(cfg: dict, service: str) -> dict | None:
    """Si ``service`` está cerrado ahora, lo suyo (motivo, hora de vuelta, quién); si no, None."""
    return closures(cfg).get(service) if service in CLOSABLE else None


def stored(conn: Connection) -> dict[str, dict]:
    """Los cerrados ahora, leídos de la base de datos (justo después de cambiarlos, cuando los ajustes de la petición
    aún son los de antes)."""
    return _in_force(store.read_service_closures(conn))


def close(conn: Connection, service: str, *, by: str, note: str = "", minutes: int = 0) -> dict:
    """Cierra ``service`` para todos ``minutes`` (0 = hasta abrirlo); ya cerrado, cambia su motivo y su hora."""
    if service not in CLOSABLE:
        raise ServiceError(_("That service cannot be closed."))
    entry = {"note": note.strip()[:200], "until": iso_in(minutes=minutes) if minutes else None, "closed_by": by,
             "closed_at": now_iso()}
    store.put_service_closures(conn, {**stored(conn), service: entry}, username=by)
    return entry


def reopen(conn: Connection, service: str, *, by: str) -> bool:
    """Abre ``service`` (True si estaba cerrado)."""
    now = stored(conn)
    if service not in now:
        return False
    now.pop(service)
    store.put_service_closures(conn, now, username=by)
    return True


def detail(service: str, entry: dict) -> str:
    """El detalle de auditoría de un cierre (``service_closed``): el servicio, ``until=`` y el motivo."""
    return " ".join(p for p in (service, f"until={entry['until']}" if entry.get("until") else "", entry.get("note"))
                    if p)[:200]


def closed_text(service: str, entry: dict) -> str:
    """Lo que lee quien llega a un servicio cerrado: cuál, por qué y hasta cuándo."""
    text = _("%(service)s is closed for now.", service=SERVICE_LABELS[service])
    if entry.get("note"):
        text += " " + entry["note"].rstrip(".") + "."
    if entry.get("until"):
        text += " " + _("Back around %(time)s.", time=format_datetime(entry["until"]))
    return text


HISTORY = 10                 # *Mantenimiento → Servicios*: los últimos cierres
HISTORY_ROWS = 300           # lo que se lee de la auditoría para juntarlos


def _parse(detail: str) -> tuple[str, str | None, str]:
    """El detalle de ``service_closed`` (:func:`detail`): el servicio, su hora de vuelta y el motivo."""
    words = (detail or "").split(" ")
    service, rest = (words[0], words[1:]) if words else ("", [])
    until = rest[0][len("until="):] if rest and rest[0].startswith("until=") else None
    return service, until, " ".join(rest[1:] if until else rest)


def history(conn: Connection, limit: int = HISTORY) -> list[dict]:
    """Los últimos cierres, de la auditoría (``service_closed`` y ``service_opened``), lo más reciente primero: cuál,
    cuándo y quién, el motivo, hasta cuándo, cuánto duró (``duration_seconds``) y cómo acabó (``end_reason``: ``open`` = en curso, ``manual`` =
    abierto a mano, por quién, ``timer`` = se abrió solo a su hora). Cerrar uno ya cerrado (alargarlo, cambiar su
    motivo) sigue siendo el mismo cierre."""
    from .. import audit  # noqa: PLC0415 (audit importa de aquí al cargar los módulos de core)
    rows = audit.recent(conn, limit=HISTORY_ROWS, actions=("service_closed", "service_opened"))
    current: dict[str, dict] = {}
    out: list[dict] = []
    now = now_iso()
    for row in reversed(rows):                 # de la más antigua a la más nueva
        service = row["target"] or ""
        if row["action"] == "service_closed":
            _service, until, note = _parse(row["detail"] or "")
            entry = current.get(service)
            if entry is not None and (not entry["until"] or entry["until"] > row["at"]):
                entry.update(until=until, note=note or entry["note"])     # el mismo cierre, alargado
                continue
            entry = {"service": service, "label": SERVICE_LABELS.get(service, service), "closed_at": row["at"],
                     "closed_by": row["username"] or "", "closed_by_uid": row["user_uid"], "note": note, "until": until,
                     "end_reason": "open", "ended_at": None, "opened_by": "", "opened_by_uid": None}
            current[service] = entry
            out.append(entry)
        else:
            entry = current.pop(service, None)
            if entry is not None and not (entry["until"] and entry["until"] <= row["at"]):
                entry.update(end_reason="manual", ended_at=row["at"], opened_by=row["username"] or "", opened_by_uid=row["user_uid"])
    for entry in out:
        if entry["end_reason"] == "open" and entry["until"] and entry["until"] <= now:
            entry.update(end_reason="timer", ended_at=entry["until"])
        start, end = parse_iso(entry["closed_at"]), parse_iso(entry["ended_at"]) if entry["ended_at"] else None
        entry["duration_seconds"] = (end - start).total_seconds() if start and end else None
    return list(reversed(out))[:limit]


def preview(service: str, entry: dict | None) -> dict:
    """Lo que ve quien llega a ``service`` cerrado (el de ahora, o uno de ejemplo de una hora si está abierto): el
    texto (:func:`closed_text`) y cómo llega: una página (los enlaces), texto (WebDAV) o JSON (la API)."""
    entry = entry or {"note": "", "until": iso_in(minutes=60)}
    text = closed_text(service, entry)
    kind = {"webdav": "text", "api": "json", "links": "page"}.get(service, "page")
    return {"service": service, "label": SERVICE_LABELS[service], "kind": kind, "text": text,
            "json": json.dumps({"error": text}, ensure_ascii=False), "example": entry.get("closed_at") is None}


@alerts.source("service_closures", order=62)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Un aviso informativo por servicio cerrado (en *Seguridad → Bloqueos*, donde se abre; también lo dicen la banda
    y la pestaña *Servicios* de *Mantenimiento*)."""
    out = []
    for service, entry in closures(ctx.cfg).items():
        text = _("Since %(time)s.", time=format_datetime(entry["closed_at"])) if entry.get("closed_at") else ""
        if entry.get("note"):
            text = f"{entry['note'].rstrip('.')}. {text}".strip()
        if entry.get("until"):
            text += " " + _("Back around %(time)s.", time=format_datetime(entry["until"]))
        out.append(alerts.alert("info", f"service_closed:{service}",
                                _("%(service)s is closed", service=SERVICE_LABELS[service]), text.strip(), "blocking",
                                _("Open it"), "mt-service-closures", mark=True, also=("maintenance",)))
    return out
