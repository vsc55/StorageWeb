"""Lo que se calcula al leer ``/metrics`` (``snapshot``) y el texto que se envía (``render``).

Solo se consulta la base de datos y lo que ya está en memoria: nunca se recorre una carpeta ni se conecta a una
ubicación remota, porque Prometheus lee cada pocos segundos y espera una respuesta rápida (eso lo hace la tarea de
:mod:`.measure`)."""
from __future__ import annotations

import logging

from ...clock import parse_iso
from ... import __version__, metrics
from ...db.types import Connection
from ...db.connection import db_size
from .. import (advisories, alerts, backends, backups, blocking, integrity, maintenance, notifications, people, quota,
                sessions, storage, tokens)
from .. import trash
from ..backups import offsite
from ..notifications import delivery as notify_delivery
from . import process
from .measure import location_states, share_roots

_log = logging.getLogger(__name__)
TASK_STATUS = {"ok": 0, "warn": 1, "bad": 2}      # storageweb_maintenance_task_status: cómo fue la última vez


def _ts(iso: str | None) -> float | None:
    when = parse_iso(iso)
    return None if when is None else when.timestamp()


def snapshot(conn: Connection, cfg: dict, boot: dict) -> list[metrics.Family]:
    """Las métricas calculadas al leer (sin recorrer carpetas ni conectar a nada)."""
    F = metrics.Family
    out = [F("storageweb_info", "gauge", "StorageWeb version.", [({"version": __version__}, 1)]),
           F("storageweb_start_time_seconds", "gauge", "When StorageWeb started (Unix time).",
             [({}, metrics.service_start())])]

    users = F("storageweb_users", "gauge", "Accounts by source and state.")
    for row in people.count_by_state(conn):
        users.samples.append(({"source": row["source"], "state": "enabled" if row["enabled"] else "disabled"}, row["count"]))
    out.append(users)
    out.append(F("storageweb_sessions", "gauge", "Open web sessions.",
                 [({}, sessions.count(conn))]))
    out.append(F("storageweb_api_tokens", "gauge", "API tokens that have not expired.",
                 [({}, tokens.count_valid(conn))]))
    out.append(F("storageweb_ip_bans", "gauge", "Blocked IP addresses or networks in force.",
                 [({}, blocking.count_bans_in_force(conn))]))

    used = F("storageweb_share_used_bytes", "gauge", "Space used by each shared folder (measured every 10 minutes).")
    limit = F("storageweb_share_quota_bytes", "gauge", "Quota of each shared folder (0 = none).")
    free = F("storageweb_share_free_bytes", "gauge", "Free space where each shared folder is stored, when known.")
    for root in share_roots(cfg):
        labels = {"address": root["address"]}
        limit.samples.append((labels, quota.limit_bytes(root)))
        hit = quota.peek(root)
        if hit is not None:
            used.samples.append((labels, hit[0]))
        try:
            space = root["backend"].space("") or {}
        except Exception:  # noqa: BLE001
            space = {}
        if "free" in space:
            free.samples.append((labels, space["free"]))
    out += [used, limit, free]

    known = location_states()
    up = F("storageweb_location_up", "gauge", "Whether each remote storage location answered its last check.")
    running = F("storageweb_location_in_use", "gauge", "What is being asked to each storage location right now.")
    most = F("storageweb_location_in_use_limit", "gauge", "The most that is asked to each storage location at once.")
    cut = F("storageweb_location_cut", "gauge", "Whether a storage location is left alone for not answering.")
    gates = backends.gates()
    checked = F("storageweb_location_last_check_timestamp_seconds", "gauge", "When each location was last checked.")
    for loc in cfg["storage"].get("locations", []):
        gate = gates.get(loc["uid"])
        if gate is not None:
            for family, value in ((running, gate.running), (most, gate.at_once), (cut, 1 if gate.cut_at else 0)):
                family.samples.append(({"location": loc["uid"]}, value))
        state = known.get(loc["uid"])
        if state is not None:
            # location = su uid (no cambia); label = su nombre, el que dicen las alertas
            up.samples.append(({"location": loc["uid"], "label": loc.get("label") or "", "type": loc.get("type", "")},
                               1 if state["ok"] else 0))
            checked.samples.append(({"location": loc["uid"]}, state["at"]))
    out += [up, checked, running, most, cut]

    # En el estado del mantenimiento hay más que la última vez de cada tarea (sus resultados, las vulnerabilidades,
    # la copia fuera del servidor…): solo las tareas, y solo si es una fecha
    state = maintenance.state(conn)
    names = {t.name for t in maintenance.tasks()}
    runs = F("storageweb_maintenance_task_last_run_timestamp_seconds", "gauge", "When each maintenance task last ran.")
    for task, iso in sorted(state.items()):
        when = _ts(iso) if task in names and isinstance(iso, str) else None
        if when is not None:
            runs.samples.append(({"task": task}, when))
    out.append(runs)
    out += _tasks(state, names)
    kept = backups.list_backups(boot)
    out.append(F("storageweb_backups", "gauge", "Backups kept in <data_dir>/backups.", [({}, len(kept))]))
    newest = _ts(kept[0]["created_at"]) if kept else None
    if newest is not None:
        out.append(F("storageweb_backup_last_success_timestamp_seconds", "gauge", "When the newest backup was made.",
                     [({}, newest)]))
    out += _offsite(cfg, state)
    size = db_size(boot["database"])
    out.append(F("storageweb_database_size_bytes", "gauge", "Size of the SQLite database (with its WAL).",
                 [({}, size)]))

    try:
        current = alerts.collect(cfg, boot, state)
    except Exception:  # noqa: BLE001 (un aviso roto no deja sin métricas)
        _log.exception("Alerts could not be collected for the metrics")
        current = []
    tones = {tone: 0 for tone in alerts.TONE_RANK}
    for item in current:
        tones[item["tone"]] = tones.get(item["tone"], 0) + 1
    out.append(F("storageweb_alerts", "gauge", "Alerts shown in the admin Overview, by tone.",
                 [({"tone": tone}, count) for tone, count in tones.items()]))
    out += _notifications(conn, state)
    out += _trash(conn, cfg)
    out += _integrity(conn)
    out += _advisories(state)
    out += metrics.from_sources()
    out += process.families()
    return out


def _tasks(maint_state: dict, names: set[str]) -> list[metrics.Family]:
    """Cómo fue la última ejecución de cada tarea con resultado: 0 bien, 1 con avisos, 2 con problemas; y si falló
    (lanzó un error: no llegó a terminar)."""
    F = metrics.Family
    status = F("storageweb_maintenance_task_status", "gauge",
               "How the last run of each maintenance task went: 0 fine, 1 with warnings, 2 with problems.")
    failed = F("storageweb_maintenance_task_failed", "gauge", "Whether the last run of each maintenance task failed (1).")
    for task, result in sorted((maint_state.get(maintenance.RESULTS_KEY) or {}).items()):
        if task not in names or not isinstance(result, dict):
            continue
        tone = maintenance.tone(result)
        if tone in TASK_STATUS:
            status.samples.append(({"task": task}, TASK_STATUS[tone]))
        failed.samples.append(({"task": task}, 1 if result.get("error") else 0))
    return [status, failed]


def _offsite(cfg: dict, maint_state: dict) -> list[metrics.Family]:
    """El último envío de una copia fuera del servidor (solo si está configurado y se ha enviado alguna)."""
    sent = maint_state.get("backup_offsite") if offsite.enabled(cfg) else None
    if not isinstance(sent, dict) or not sent.get("at"):
        return []
    F = metrics.Family
    out = [F("storageweb_backup_offsite_ok", "gauge", "Whether the last backup sent outside the server arrived (1).",
             [({}, 1 if sent.get("ok") else 0)])]
    when = _ts(sent["at"])
    if when is not None:
        out.append(F("storageweb_backup_offsite_last_timestamp_seconds", "gauge",
                     "When a backup was last sent outside the server (or tried).", [({}, when)]))
    return out


def _notifications(conn: Connection, maint_state: dict) -> list[metrics.Family]:
    """Las notificaciones que esperan y las que fallaron del todo, por canal; y si el último envío de cada canal llegó."""
    F = metrics.Family
    queue = F("storageweb_notifications", "gauge", "Notifications waiting (pending) or that failed for good, by channel.",
              [({"channel": channel, "state": kind}, n) for channel, kind, n in notifications.queue_counts(conn)])
    health = F("storageweb_notification_channel_ok", "gauge", "Whether the last delivery of each notification channel arrived (1).",
               [({"channel": channel}, 1 if got.get("ok") else 0)
                for channel, got in sorted(notify_delivery.health(maint_state).items()) if isinstance(got, dict)])
    return [queue, health]


def _trash(conn: Connection, cfg: dict) -> list[metrics.Family]:
    """Lo que hay en la papelera de cada raíz (``home``: todas las carpetas personales juntas, nunca por persona). La
    etiqueta ``address`` es su dirección (``home`` o el nombre de la compartida), no la clave guardada (su uid)."""
    F = metrics.Family
    rows = [(storage.address_of(cfg, root), items, size) for root, items, size in trash.totals_by_root(conn)]
    return [F("storageweb_trash_items", "gauge", "Items in the trash, by folder (home = every personal folder).",
              [({"address": address}, items or 0) for address, items, _size in rows]),
            F("storageweb_trash_bytes", "gauge", "Bytes in the trash, by folder (home = every personal folder).",
              [({"address": address}, size or 0) for address, _items, size in rows])]


def _integrity(conn: Connection) -> list[metrics.Family]:
    """Los casos abiertos de Integridad, por tipo (cambiado o creado fuera de StorageWeb, huella distinta, masivo)."""
    found = integrity.counts_by_kind(conn)
    return [metrics.Family("storageweb_integrity_open_cases", "gauge", "Open cases of Integrity, by kind.",
                           [({"kind": kind}, n) for kind, n in sorted(found.items())])]


def _advisories(maint_state: dict) -> list[metrics.Family]:
    """La última comprobación de vulnerabilidades (solo si se ha hecho alguna): las distintas por gravedad, las
    bibliotecas con una versión más nueva y cuándo."""
    last = maint_state.get(advisories.RESULT_KEY)
    if not isinstance(last, dict) or not last.get("at"):
        return []
    F = metrics.Family
    seen: dict[str, str] = {}
    for row in last.get("rows") or []:
        for vuln in row.get("vulns") or []:
            seen.setdefault(vuln["id"], vuln.get("severity") or "unknown")
    by_severity: dict[str, int] = {}
    for severity in seen.values():
        by_severity[severity] = by_severity.get(severity, 0) + 1
    out = [F("storageweb_vulnerabilities", "gauge", "Vulnerabilities found in the last check, by severity.",
             [({"severity": sev}, n) for sev, n in sorted(by_severity.items())]),
           F("storageweb_dependencies_behind", "gauge", "Libraries with a newer installable version.",
             [({}, int(last.get("behind") or 0))])]
    when = _ts(advisories.asked_at(last))         # cuándo contestó OSV, no cuándo se intentó
    if when is not None:
        out.append(F("storageweb_vulnerabilities_last_check_timestamp_seconds", "gauge",
                     "When the vulnerabilities were last checked.", [({}, when)]))
    return out


def families(conn: Connection, cfg: dict, boot: dict) -> list[metrics.Family]:
    """Todo lo que se publica: lo calculado al leer y los contadores del proceso."""
    return [*snapshot(conn, cfg, boot), *metrics.counters()]


def render(conn: Connection, cfg: dict, boot: dict) -> str:
    return metrics.render(families(conn, cfg, boot))


def export(conn: Connection, cfg: dict, boot: dict, fmt: str = metrics.DEFAULT_FORMAT,
           only: tuple[str, ...] = ()) -> tuple[str, str]:
    """``(cuerpo, tipo de contenido)`` en ``fmt``: ``prometheus`` (el de serie), ``json``, ``xml`` o ``rows``
    (``metrics.FORMATS``; ValueError si no es uno de ellos); ``only``: solo esas métricas (``metrics.select``)."""
    return metrics.export(families(conn, cfg, boot), fmt, only)
