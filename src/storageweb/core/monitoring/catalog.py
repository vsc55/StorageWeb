"""Lo que se publica, para leerlo en la página (Sistema → Monitorización): cada métrica en su grupo, con lo que es (en
el idioma de la página: la ayuda de Prometheus va en inglés), su tipo, cuántas series y lo que vale ahora
(:func:`rows`), y unas cifras de un vistazo para *Ahora* (:func:`glance`). Sale de lo mismo que se envía
(``exposition.families``): nada se calcula aparte."""
from __future__ import annotations

import time

from ... import metrics
from ...clock import iso_from_ts
from ...i18n import _l

GROUPS = {"requests": _l("Requests"), "accounts": _l("Accounts and access"), "storage": _l("Storage"),
          "upkeep": _l("Maintenance and backups"), "security": _l("Security"), "alerts": _l("Alerts and audit"),
          "server": _l("The server")}
KIND_LABELS = {"counter": _l("counter"), "gauge": _l("gauge"), "summary": _l("summary")}
DURATION = "storageweb_http_request_duration_seconds"      # un resumen: llega en dos familias, _sum y _count
DB_WAIT = "storageweb_db_wait_seconds"                     # otro

# Cada métrica: su grupo, lo que es y cómo se lee su valor (unit: count —la suma—, bytes, time —la más reciente, una
# fecha—, duration —la media, en ms—, seconds —la suma, en segundos—, up —cuántas responden de cuántas—, ok —cuántas
# en 1 de cuántas—, fine —cuántas en 0 de cuántas—, flag —sí o no— o info —la versión—). En este orden en la página
METRICS = {
    "storageweb_http_requests_total": ("requests", _l("Requests by route, method and status code"), "count"),
    DURATION: ("requests", _l("What each route takes to answer"), "duration"),
    "storageweb_events_total": ("requests", _l("Actions of the audit log (sign-ins, uploads, downloads…)"), "count"),
    "storageweb_upload_bytes_total": ("requests", _l("Bytes uploaded, by way: web, API, WebDAV"), "bytes"),
    "storageweb_download_bytes_total": ("requests", _l("Bytes downloaded, by way: web, WebDAV"), "bytes"),
    "storageweb_quota_rejections_total": ("requests", _l("Writes that did not fit in the quota"), "count"),
    "storageweb_no_room_total": ("requests", _l("Requests answered 503: too much in progress already"), "count"),
    "storageweb_location_cuts_total": ("requests", _l("Times a storage location was left alone for not answering"),
                                       "count"),
    "storageweb_in_use": ("requests", _l("Connections, threads, downloads and jobs in use now, by kind"), "count"),
    "storageweb_in_use_limit": ("requests", _l("The most there can be of each at once"), "count"),
    "storageweb_waiting": ("requests", _l("Requests, jobs and searches waiting for their turn"), "count"),
    "storageweb_receiving_bytes": ("requests", _l("Disk space held for what is being received"), "bytes"),
    "storageweb_users": ("accounts", _l("Accounts by origin and state"), "count"),
    "storageweb_sessions": ("accounts", _l("Open web sessions"), "count"),
    "storageweb_api_tokens": ("accounts", _l("API tokens in force"), "count"),
    "storageweb_ip_bans": ("accounts", _l("Blocked addresses in force"), "count"),
    "storageweb_share_used_bytes": ("storage", _l("Space used by each shared folder (every 10 minutes)"), "bytes"),
    "storageweb_share_quota_bytes": ("storage", _l("Quota of each shared folder (0 = none)"), "bytes"),
    "storageweb_share_free_bytes": ("storage", _l("Free space where each shared folder is stored"), "bytes"),
    "storageweb_location_up": ("storage", _l("Whether each storage location answered its last test"), "up"),
    "storageweb_location_last_check_timestamp_seconds": ("storage", _l("When each location was last tested"), "time"),
    "storageweb_location_in_use": ("storage", _l("What is being asked to each storage location now"), "count"),
    "storageweb_location_in_use_limit": ("storage", _l("The most that is asked to each one at once"), "count"),
    "storageweb_location_cut": ("storage", _l("Whether it is left alone for not answering"), "flag"),
    "storageweb_trash_items": ("storage", _l("Items in the trash of each folder (home: all personal folders)"), "count"),
    "storageweb_trash_bytes": ("storage", _l("What the trash of each folder takes (home: all personal folders)"), "bytes"),
    "storageweb_maintenance_task_last_run_timestamp_seconds": ("upkeep", _l("When each maintenance task last ran"), "time"),
    "storageweb_maintenance_task_status": ("upkeep", _l("How each task went last time: 0 fine, 1 warnings, 2 problems"), "fine"),
    "storageweb_maintenance_task_failed": ("upkeep", _l("Tasks whose last run failed"), "count"),
    "storageweb_backups": ("upkeep", _l("Backups kept in this server"), "count"),
    "storageweb_backup_last_success_timestamp_seconds": ("upkeep", _l("When the newest backup was made"), "time"),
    "storageweb_backup_offsite_ok": ("upkeep", _l("Whether the last backup sent outside the server arrived"), "flag"),
    "storageweb_backup_offsite_last_timestamp_seconds": ("upkeep", _l("When a backup was last sent outside the server"), "time"),
    "storageweb_database_size_bytes": ("upkeep", _l("The database, with its WAL"), "bytes"),
    DB_WAIT: ("upkeep", _l("What a change waits to be written in the database, by file"), "duration"),
    "storageweb_integrity_open_cases": ("security", _l("Open cases of Integrity, by kind"), "count"),
    "storageweb_vulnerabilities": ("security", _l("Vulnerabilities of the last check, by severity"), "count"),
    "storageweb_dependencies_behind": ("security", _l("Libraries with a newer version to install"), "count"),
    "storageweb_vulnerabilities_last_check_timestamp_seconds": ("security", _l("When the vulnerabilities were last checked"), "time"),
    "storageweb_alerts": ("alerts", _l("The alerts of the Overview, by tone: red, amber or blue"), "count"),
    "storageweb_notifications": ("alerts", _l("Notifications waiting or failed for good, by channel"), "count"),
    "storageweb_notification_channel_ok": ("alerts", _l("Whether the last delivery of each channel arrived"), "ok"),
    "storageweb_audit_forward_errors_total": ("alerts", _l("Audit events that could not be forwarded"), "count"),
    "storageweb_audit_forward_dropped_total": ("alerts", _l("Audit events dropped: the queue was full"), "count"),
    "storageweb_info": ("server", _l("The StorageWeb version"), "info"),
    "storageweb_start_time_seconds": ("server", _l("When StorageWeb started"), "time"),
    "process_start_time_seconds": ("server", _l("When this process started (the usual name)"), "time"),
    "process_cpu_seconds_total": ("server", _l("CPU spent by the process"), "seconds"),
    "process_resident_memory_bytes": ("server", _l("Memory the process takes now"), "bytes"),
    "process_open_fds": ("server", _l("Files and connections the process has open"), "count"),
    "storageweb_threads": ("server", _l("Threads of the process"), "count"),
}


def _merged(families: list[metrics.Family]) -> list[metrics.Family]:
    """Las familias tal como las ve Prometheus: las dos mitades de un resumen, una sola (sus muestras, las de _count
    y _sum juntas, marcadas)."""
    out: dict[str, metrics.Family] = {}
    for fam in families:
        name, kind = fam.name, fam.kind
        if fam.kind == "counter" and name.endswith(("_sum", "_count")) and name.rsplit("_", 1)[0] in METRICS:
            half = name.rsplit("_", 1)[1]
            name, kind = name.rsplit("_", 1)[0], "summary"
            samples = [({**labels, "__half": half}, value) for labels, value in fam.samples]
        else:
            samples = list(fam.samples)
        target = out.setdefault(name, metrics.Family(name, kind, fam.help))
        target.samples.extend(samples)
    return list(out.values())


def _value(unit: str, samples: list[tuple[dict, float]]):
    """Lo que vale ahora una métrica, resumido en un dato según su ``unit``: la fecha más reciente, la media, cuántas
    están bien de cuántas… Si no es ninguna de las conocidas, la suma. ``None`` si no hay muestras."""
    if not samples:
        return None
    values = [v for _labels, v in samples]
    if unit == "time":
        return iso_from_ts(max(values))         # una fecha: la plantilla dice cuánto hace
    if unit == "duration":
        total = sum(v for labels, v in samples if labels.get("__half") == "sum")
        count = sum(v for labels, v in samples if labels.get("__half") == "count")
        return round(total * 1000 / count) if count else None
    if unit in ("up", "ok"):
        return {"ok_count": sum(1 for v in values if v), "total": len(values)}
    if unit == "fine":
        return {"ok_count": sum(1 for v in values if not v), "total": len(values)}
    if unit == "flag":
        return bool(values[-1])
    if unit == "seconds":
        return round(sum(values), 1)
    if unit == "info":
        return samples[0][0].get("version", "")
    return sum(values)


def rows(families: list[metrics.Family]) -> list[dict]:
    """*Qué se publica*: los grupos (``key``, ``label``) con sus métricas, en el orden de :data:`METRICS`: ``name``,
    ``kind`` (su nombre), ``series``, ``about``, ``unit`` y ``value`` (None si aún no tiene muestras). Una que no
    esté en :data:`METRICS` va a *El servidor* con su ayuda tal cual."""
    found = {fam.name: fam for fam in _merged(families)}
    order = {name: n for n, name in enumerate(METRICS)}
    groups = {key: {"key": key, "label": label, "items": []} for key, label in GROUPS.items()}
    for name in sorted(found, key=lambda n: (order.get(n, len(order)), n)):
        fam = found[name]
        group, about, unit = METRICS.get(name, ("server", fam.help, "count"))
        series = len(fam.samples) // (2 if fam.kind == "summary" else 1)
        groups[group]["items"].append({"name": name, "kind": KIND_LABELS.get(fam.kind, fam.kind), "series": series,
                                       "about": about, "unit": unit, "value": _value(unit, fam.samples)})
    return [g for g in groups.values() if g["items"]]


def counts(families: list[dict]) -> dict:
    """Cuántas métricas y series hay en :func:`rows`."""
    items = [it for g in families for it in g["items"]]
    return {"metrics": len(items), "series": sum(it["series"] for it in items)}


def glance(families: list[metrics.Family]) -> list[dict]:
    """*Lo que verá Prometheus ahora*: unas cifras de lo que se publica, cada una con la página donde se ve
    (``page``: la clave de nav; ``""`` = ninguna), ``tone`` (``""``, ``warn`` o ``bad``) y lo que dice debajo
    (``note``: texto y valores, ``kind`` para la plantilla)."""
    by_name = {fam.name: fam.samples for fam in _merged(families)}

    def total(name: str, **match) -> float:
        return sum(v for labels, v in by_name.get(name, ()) if all(str(labels.get(k, "")).startswith(m)
                                                                   for k, m in match.items()))
    requests = total("storageweb_http_requests_total")
    errors = total("storageweb_http_requests_total", code="5")
    places = [v for _labels, v in by_name.get("storageweb_location_up", ())]
    up = sum(1 for v in places if v)
    last_backup = max((v for _l, v in by_name.get("storageweb_backup_last_success_timestamp_seconds", ())), default=None)
    alerts = {labels.get("tone"): v for labels, v in by_name.get("storageweb_alerts", ())}
    return [
        {"key": "requests", "page": "", "value": int(requests), "errors": int(errors),
         "since": iso_from_ts(metrics.service_start()), "tone": "warn" if errors else ""},
        {"key": "sessions", "page": "sessions", "value": int(total("storageweb_sessions")),
         "tokens": int(total("storageweb_api_tokens")), "tone": ""},
        {"key": "locations", "page": "locations", "value": up, "of": len(places),
         "tone": "warn" if up < len(places) else ""},
        {"key": "backups", "page": "backups", "value": iso_from_ts(last_backup) if last_backup else None,
         "kept": int(total("storageweb_backups")),
         "tone": "" if last_backup and time.time() - last_backup < 2 * 86400 else "warn"},
        {"key": "alerts", "page": "overview", "bad_count": int(alerts.get("bad", 0)), "warn_count": int(alerts.get("warn", 0)),
         "tone": "bad" if alerts.get("bad") else ("warn" if alerts.get("warn") else "")},
        {"key": "bans", "page": "blocking", "value": int(total("storageweb_ip_bans")), "tone": ""},
    ]
