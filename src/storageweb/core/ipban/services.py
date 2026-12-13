"""Los servicios de StorageWeb (a qué va cada petición: ``web/guards/gates.request_service``), en los que se puede
bloquear una dirección (``ip_rules.services``) o que se pueden **cerrar** del todo un tiempo, para todos.

Un servicio cerrado (la unidad de red, la API, los enlaces públicos; la web nunca: dejaría fuera a quien lo abre)
contesta 503 ``service_closed`` con su motivo hasta su hora de vuelta (pasada, abierto otra vez solo) o hasta que un
administrador lo abre. Se guarda aparte de los ajustes (``settings/store``, ``state:service_closures``) y va en los
ajustes efectivos (``cfg["service_closures"]``, como los modos de las ubicaciones): cada petición lo sabe sin
consultarlo, y cambiarlo cambia su revisión, que se mira con la de los ajustes."""
from __future__ import annotations

from sqlite3 import Connection

from .. import alerts
from ...settings import store
from ...clock import iso_in, now_iso
from ...i18n import _, _l, format_datetime

# Los servicios en los que puede valer un bloqueo de IP (``ip_rules.services``, vacío = todos). «api» es todo lo que hace
# un programa: /api/v1, el canje de /connect (la conexión de VS Code) y cualquier petición con un token Bearer
SERVICES = ("web", "dav", "api", "links")
SERVICE_LABELS = {"web": _l("Web"), "dav": _l("WebDAV"), "api": _l("API"),
                  "links": _l("Public share links")}
# Qué es cada uno, en una línea (la tabla de la pestaña Servicios)
SERVICE_HINTS = {"web": _l("The pages, with the session"), "dav": _l("/dav: VS Code, mapped drives, rclone"),
                 "api": _l("/api/v1, connecting VS Code, any token"), "links": _l("/s/…: the share links")}
CLOSABLE = ("dav", "api", "links")    # los que se pueden cerrar: la web, no


class ServiceError(Exception):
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
    """Los servicios cerrados ahora, de los ajustes efectivos: ``{servicio: {reason, until, by, at}}`` (los de hora de
    vuelta pasada, no)."""
    return _in_force(cfg.get("service_closures") or {})


def closed(cfg: dict, service: str) -> dict | None:
    """Si ``service`` está cerrado ahora, lo suyo (motivo, hora de vuelta, quién); si no, None."""
    return closures(cfg).get(service) if service in CLOSABLE else None


def stored(conn: Connection) -> dict[str, dict]:
    """Los cerrados ahora, leídos de la base de datos (justo después de cambiarlos, cuando los ajustes de la petición
    aún son los de antes)."""
    return _in_force(store.read_service_closures(conn))


def close(conn: Connection, service: str, *, by: str, reason: str = "", minutes: int = 0) -> dict:
    """Cierra ``service`` para todos ``minutes`` (0 = hasta abrirlo); ya cerrado, cambia su motivo y su hora."""
    if service not in CLOSABLE:
        raise ServiceError(_("That service cannot be closed."))
    entry = {"reason": reason.strip()[:200], "until": iso_in(minutes=minutes) if minutes else None, "by": by,
             "at": now_iso()}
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
    return " ".join(p for p in (service, f"until={entry['until']}" if entry.get("until") else "", entry.get("reason"))
                    if p)[:200]


def closed_text(service: str, entry: dict) -> str:
    """Lo que lee quien llega a un servicio cerrado: cuál, por qué y hasta cuándo."""
    text = _("%(service)s is closed for now.", service=SERVICE_LABELS[service])
    if entry.get("reason"):
        text += " " + entry["reason"].rstrip(".") + "."
    if entry.get("until"):
        text += " " + _("Back around %(time)s.", time=format_datetime(entry["until"]))
    return text


@alerts.source("service_closures", order=62)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Un aviso informativo por servicio cerrado (en *Seguridad → Bloqueos*, donde se abre)."""
    out = []
    for service, entry in closures(ctx.cfg).items():
        text = _("Since %(time)s.", time=format_datetime(entry["at"])) if entry.get("at") else ""
        if entry.get("reason"):
            text = f"{entry['reason'].rstrip('.')}. {text}".strip()
        if entry.get("until"):
            text += " " + _("Back around %(time)s.", time=format_datetime(entry["until"]))
        out.append(alerts.alert("info", f"service_closed_{service}",
                                _("%(service)s is closed", service=SERVICE_LABELS[service]), text.strip(), "security",
                                _("Open it"), "service-closures", mark=True))
    return out
