"""La base de datos de StorageWeb (*Sistema → Mantenimiento → Base de datos*): su ficha (lo que ocupa, lo que se
recuperaría al compactarla, la última comprobación de integridad, el esquema), lo que guarda cada parte, cómo ha
crecido (un tamaño por día, que anota la tarea diaria *Espacio del almacenamiento*: :func:`note_size`) y las dos
acciones, comprobar la integridad y compactar. Solo lee la base de datos y el estado del mantenimiento."""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path

from . import maintenance
from .audit.details import detail_of, detail_pairs, number_of
from ..clock import iso_ago, local_today, now_iso
from ..db.types import Connection
from ..db.sql import ALL
from ..db.connection import (count_before, count_by_month, db_file, db_size, file_size, finder_path, integrity_problems,
                             journal_mode, page_stats, row_counts, schema_version, sqlite_version, table_ages,
                             table_bytes, vacuum as compact)
from ..i18n import N_, _, _l, format_date, format_size, ngettext

SIZE_KEY = "db_size_history"         # estado del mantenimiento: [{date, size}], un tamaño por día
INTEGRITY_KEY = "db_integrity"       # la última comprobación: {at, ok, duration_seconds, checked_by, problems}
SIZE_DAYS = 90                       # los días de tamaño que se guardan
CHART_DAYS = 30                      # los que dibuja «Cómo ha crecido»
CHART_MONTHS = 12                    # los meses que dibuja «Cómo ha ido creciendo» de cada límite (Cuánto se guarda)
FOREVER_HINT = 365                   # con «Siempre», lo que se borraría con tantos días (el aviso de la ficha)
VACUUM_WORTH = 20                    # % de páginas libres a partir del que compactar compensa
TABLE_BYTES_CACHE_SECONDS = 600            # lo que ocupa cada tabla (dbstat recorre todo el fichero): se recuerda 10 minutos
# Lo que guarda, por partes: clave, nombre, tablas (las que empiezan por «prefijo_*» también, al medir con dbstat),
# la página de ajustes donde se ve (nav), y la tabla que se cuenta en su nota
PARTS = (("audit", _l("Audit log"), ("audit_log",), "audit"),
         ("finder", _l("Search index"), ("finder_files", "finder_folders", "finder_moves", "finder_text*"), "finder"),
         ("runs", _l("Task runs"), ("maintenance_runs",), ""),
         ("integrity", _l("Integrity"), ("integrity_events", "integrity_activity"), "integrity"),
         ("trash", _l("Trash"), ("trash_items", "trash_favorites", "trash_usage"), "trash"),
         ("links", _l("Share links"), ("share_links", "share_link_events"), "links"),
         ("notifications", _l("Notifications"), ("notifications",), "notifications"),
         ("people", _l("Users, groups, sessions and tokens"),
          ("users", "groups", "user_groups", "sessions", "api_tokens", "api_token_offers", "mfa_factors", "mfa_passkeys", "mfa_recovery_codes"),
          "users"))

_BYTES: dict[str, tuple[float, dict | None]] = {}


def _bytes(conn: Connection, key: str) -> dict[str, int] | None:
    hit = _BYTES.get(key)
    if hit is None or time.monotonic() - hit[0] > TABLE_BYTES_CACHE_SECONDS:
        hit = _BYTES[key] = (time.monotonic(), table_bytes(conn))
    return hit[1]


def table_sizes(conn: Connection) -> dict[str, int] | None:
    """Lo que ocupa cada tabla con sus índices (dbstat, recordado :data:`TABLE_BYTES_CACHE_SECONDS`), o None si este
    SQLite no lo sabe."""
    return _bytes(conn, db_file(conn) or "")


def _of_part(table: str, tables: tuple[str, ...]) -> bool:
    return any(table == t or (t.endswith("*") and table.startswith(t[:-1])) for t in tables)


def _hint(key: str, counts: dict[str, int], oldest: str | None, keep: int) -> str:
    """Lo que dice cada parte en su línea, con sus filas."""
    if key == "audit":
        text = ngettext("%(num)s entry", "%(num)s entries", counts["audit_log"])
        return text + (" · " + _("since %(date)s", date=format_date(oldest)) if oldest else "")
    if key == "finder":
        return ngettext("%(num)s file", "%(num)s files", counts["finder_files"]) + " · " + \
            ngettext("%(num)s folder", "%(num)s folders", counts["finder_folders"])
    if key == "runs":
        kept = (_("the last %(num)s of each task are kept", num=keep) if keep else _("all of them are kept"))
        return ngettext("%(num)s run", "%(num)s runs", counts["maintenance_runs"]) + " · " + kept
    if key == "integrity":
        return ngettext("%(num)s case", "%(num)s cases", counts["integrity_events"])
    if key == "trash":
        return ngettext("%(num)s item", "%(num)s items", counts["trash_items"])
    if key == "links":
        return ngettext("%(num)s link", "%(num)s links", counts["share_links"]) + " · " + \
            ngettext("%(num)s event", "%(num)s events", counts["share_link_events"])
    if key == "notifications":
        return ngettext("%(num)s notification", "%(num)s notifications", counts["notifications"])
    return " · ".join((ngettext("%(num)s user", "%(num)s users", counts["users"]),
                       ngettext("%(num)s group", "%(num)s groups", counts["groups"]),
                       ngettext("%(num)s session", "%(num)s sessions", counts["sessions"]),
                       ngettext("%(num)s token", "%(num)s tokens", counts["api_tokens"])))


def parts(conn: Connection, oldest: str | None, keep: int = maintenance.RUNS_KEPT, path: str = "") -> dict:
    """Lo que guarda cada parte: su texto (``hint``: las filas) y su barra (``percent`` frente a la mayor), por lo que ocupa si este
    SQLite lo sabe (``measured_in`` = ``bytes``, con ``size``) o, si no, por filas (``measured_in`` = ``rows``)."""
    # finder_text no se cuenta: es FTS5 y contarla recorre todo el índice (150 ms con unos miles de archivos)
    plain = sorted({t for _k, _l2, tables, _p in PARTS for t in tables if not t.endswith("*")})
    counts = row_counts(conn, plain)
    sizes = _bytes(conn, path or db_file(conn))
    out = []
    for key, label, tables, page in PARTS:
        if sizes is not None:
            measure = sum(v for t, v in sizes.items() if _of_part(t, tables))
        else:
            measure = sum(counts.get(t, 0) for t in tables if not t.endswith("*"))
        out.append({"key": key, "label": label, "page": page, "hint": _hint(key, counts, oldest, keep), "measure": measure,
                    "size": measure if sizes is not None else None})
    if sizes is not None:      # lo que no es de ninguna parte (ajustes, ubicaciones, bloqueos…)
        rest = sum(v for t, v in sizes.items() if not any(_of_part(t, tables) for _k, _l2, tables, _p in PARTS))
        out.append({"key": "other", "label": _l("Everything else"), "page": "", "measure": rest, "size": rest,
                    "hint": _("settings, locations, blocking, favorites…")})
    top = max((p["measure"] for p in out), default=0) or 1
    for p in out:
        p["percent"] = max(1, round(p["measure"] * 100 / top)) if p["measure"] else 0
    out.sort(key=lambda p: -p["measure"])
    return {"rows": out, "measured_in": "bytes" if sizes is not None else "rows"}


def growth(maint_state: dict, today: date, now: int | None = None, known: dict[str, int] | None = None) -> dict:
    """Cómo ha crecido: un tamaño por día de los últimos :data:`CHART_DAYS` (``bars`` con su ``percent`` frente al
    mayor), el primero y el último, y cuánto por día de media (``per_day``; None con menos de dos días). Lo apuntado
    (la tarea diaria, compactar) y, para los días sin nada, ``known`` (fecha → tamaño: lo que ocupaba en cada copia de
    seguridad); hoy, ``now`` (lo de ahora: después de compactar se ve al momento)."""
    days = dict(known or {})
    days.update({h["date"]: h["size"] for h in maint_state.get(SIZE_KEY) or [] if h.get("date") and h.get("size") is not None})
    if now is not None:
        days[today.isoformat()] = now
    history = [{"date": d, "size": days[d]} for d in sorted(days)][-CHART_DAYS:]
    top = max((h["size"] for h in history), default=0) or 1
    bars = [{"date": h["date"], "size": h["size"], "percent": max(2, round(h["size"] * 100 / top)),
             "today": h["date"] == today.isoformat()} for h in history]
    per_day = None
    if len(history) >= 2:
        days = (date.fromisoformat(history[-1]["date"]) - date.fromisoformat(history[0]["date"])).days
        per_day = (history[-1]["size"] - history[0]["size"]) / days if days else None
    return {"bars": bars, "first": history[0] if history else None, "last": history[-1] if history else None,
            "per_day": per_day}


# Cuánto se guarda: de qué tabla sale lo que hay de cada límite (tabla, columna de fecha, condición), cómo se cuenta
# (``noun``: n → «76.015 entradas») y en qué cuenta «se borraría» (``days`` u ``hours``, por su fecha; None: no
# tiene sentido)
AGES = {
    "maintenance.audit_keep_days": ("audit_log", "at", ALL, lambda n: ngettext("%(num)s entry", "%(num)s entries", n), "days"),
    "links.keep_days": ("share_links", "created_at", ALL, lambda n: ngettext("%(num)s link", "%(num)s links", n), None),
    "links.history_keep_days": ("share_link_events", "at", ALL, lambda n: ngettext("%(num)s event", "%(num)s events", n), "days"),
    "security.api_token_keep_days": ("api_tokens", "COALESCE(revoked_at, expired_at)", "COALESCE(revoked_at, expired_at) IS NOT NULL",
                                     lambda n: ngettext("%(num)s ended token", "%(num)s ended tokens", n), "days"),
    "notifications.history_keep_days": ("notifications", "created_at", ALL, lambda n: ngettext("%(num)s notification", "%(num)s notifications", n), "days"),
    "integrity.activity_keep_days": ("integrity_activity", "bucket", ALL, lambda n: ngettext("%(num)s interval", "%(num)s intervals", n), None),
    "integrity.closed_keep_days": ("integrity_events", "closed_at", "state != 'open'", lambda n: ngettext("%(num)s case", "%(num)s cases", n),
                              "days"),
    "finder.moves_keep_days": ("finder_moves", "at", ALL, lambda n: ngettext("%(num)s move", "%(num)s moves", n), "days"),
    "finder.gone_keep_hours": ("finder_files", "gone_at", "gone_at IS NOT NULL",
                                  lambda n: ngettext("%(num)s file gone", "%(num)s files gone", n), "hours"),
    "storage.recent_keep_days": ("recent_items", "last_used_at", ALL, lambda n: ngettext("%(num)s entry", "%(num)s entries", n), "days"),
    "uploads.keep_unused_hours": ("uploads", "updated_at", ALL,
                                   lambda n: ngettext("%(num)s unfinished upload", "%(num)s unfinished uploads", n), "hours"),
    "vulnerabilities.history_keep_days": ("advisory_checks", "at", ALL, lambda n: ngettext("%(num)s check", "%(num)s checks", n), "days"),
    "maintenance.max_history_runs": ("maintenance_runs", "started_at", ALL, lambda n: ngettext("%(num)s run", "%(num)s runs", n), None),
    "metrics.reads_keep_days": ("metrics_reads", "hour", ALL, lambda n: ngettext("%(num)s hour and address", "%(num)s hours and addresses", n), "days"),
    "maintenance.summary_keep_days": ("maintenance_hours", "hour", ALL, lambda n: ngettext("%(num)s hour", "%(num)s hours", n), "days"),
}


def retention_facts(conn: Connection, cfg: dict, maint_state: dict | None = None) -> dict[str, dict]:
    """Lo que hay de cada límite de *Cuánto se guarda*: ``count``, ``text`` («76.015 entradas»), ``oldest`` (ISO o
    fecha) y ``would`` (cuántas borraría esta noche la limpieza con el valor de ahora; None si no va por días o se
    guarda siempre). Una consulta para las tablas; lo demás, del estado del mantenimiento."""
    maint_state = maintenance.state(conn) if maint_state is None else maint_state
    found = table_ages(conn, {path: spec[:3] for path, spec in AGES.items()})
    tables = table_sizes(conn)
    out: dict[str, dict] = {}
    for path, (table, column, where, noun, unit) in AGES.items():
        count, oldest = found[path]
        section, key = path.split(".", 1)
        value = int((cfg.get(section) or {}).get(key) or 0)
        would = count_before(conn, table, column, iso_ago(**{unit: value}), where) if unit and value and count else None
        if unit == "days" and not value and count:
            notice = {"tone": "forever", "text": _("Everything is kept. With %(days)s days, %(what)s would go tonight.",
                                                 days=FOREVER_HINT, what=noun(count_before(
                                                     conn, table, column, iso_ago(days=FOREVER_HINT), where)))}
        elif unit == "days" and not value:
            notice = {"tone": "forever", "text": _("Everything is kept.")}
        elif would:
            text = (ngettext("Tonight %(what)s would go: older than %(num)s day.",
                             "Tonight %(what)s would go: older than %(num)s days.", value, what=noun(would))
                    if unit == "days" else
                    ngettext("At the next cleanup %(what)s would go: older than %(num)s hour.",
                             "At the next cleanup %(what)s would go: older than %(num)s hours.", value, what=noun(would)))
            notice = {"tone": "would", "text": text}
        elif unit and count:
            notice = {"tone": "none", "text": _("Nothing would go: everything is newer.")}
        else:
            notice = None
        # Lo que ocupa: solo si este SQLite lo sabe y el límite es de toda la tabla
        size = tables.get(table) if tables is not None and where == ALL else None
        out[path] = {"count": count, "text": noun(count), "oldest_at": oldest, "would": would, "notice": notice,
                     "size": size, "chart": unit == "days"}
    sizes = maint_state.get(SIZE_KEY) or []
    out["maintenance.db_size_keep_days"] = {"count": len(sizes), "text": ngettext("%(num)s day", "%(num)s days", len(sizes)),
                                       "oldest_at": sizes[0]["date"] if sizes else None, "would": None}
    space = (maint_state.get("storage_space") or {}).get("history") or []
    out["maintenance.space_history_keep_days"] = {"count": len(space), "oldest_at": space[0].get("date") if space else None,
                                                  "text": ngettext("%(num)s day", "%(num)s days", len(space)), "would": None}
    measures = sum(len(v) for v in (maint_state.get("location_explore_sizes") or {}).values() if isinstance(v, dict))
    out["maintenance.location_max_sizes"] = {"count": measures, "oldest_at": None, "would": None,
                                             "text": ngettext("%(num)s measure", "%(num)s measures", measures)}
    return out


def month_growth(conn: Connection, path: str, today: date) -> dict | None:
    """Cómo ha ido creciendo lo que guarda un límite de *Cuánto se guarda* (``path``, de :data:`AGES`): lo que hay
    ahora, acumulado por la fecha de cada fila, al final de cada uno de los últimos :data:`CHART_MONTHS` meses
    (``bars`` con ``month``, ``count`` y ``percent`` frente al mayor). None si no es de los que van por días."""
    spec = AGES.get(path)
    if not spec or spec[4] != "days":
        return None
    table, column, where = spec[:3]
    months = count_by_month(conn, table, column, where)
    shown = []
    year, month = today.year, today.month
    for _i in range(CHART_MONTHS):
        shown.append(f"{year:04d}-{month:02d}")
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    shown.reverse()
    total = sum(n for m, n in months.items() if m < shown[0])
    bars = []
    for m in shown:
        total += months.get(m, 0)
        bars.append({"month": m, "count": total, "added_count": months.get(m, 0)})
    top = max((b["count"] for b in bars), default=0) or 1
    for b in bars:
        b["percent"] = max(2, round(b["count"] * 100 / top)) if b["count"] else 0
        b["label"] = format_date(b["month"] + "-01", "MMM yyyy")
    return {"bars": bars, "noun": spec[3], "first": bars[0]["label"], "last": bars[-1]["label"]}


def note_size(conn: Connection, cfg: dict) -> int:
    """Anota lo que ocupa hoy la base de datos (la tarea *Espacio del almacenamiento*, una vez al día): uno por día,
    los últimos :data:`SIZE_DAYS`."""
    size = db_size(db_file(conn)) if db_file(conn) else 0
    today = local_today(cfg).isoformat()
    days = int((cfg.get("maintenance") or {}).get("db_size_keep_days", SIZE_DAYS))

    def with_today(before: list | None) -> list:
        history = [*(h for h in before or [] if h.get("date") != today), {"date": today, "size": size}]
        return history[-days:] if days else history
    maintenance.change_state(conn, SIZE_KEY, with_today)
    return size


def size(conn: Connection) -> int:
    """Lo que ocupa ahora la base de datos en el disco, con su WAL (la banda de *Mantenimiento*)."""
    path = db_file(conn)
    return db_size(path) if path else 0


def check_integrity(conn: Connection, by: str) -> dict:
    """``PRAGMA integrity_check`` ahora: lo guarda (la ficha lo enseña) y lo devuelve (``ok``, ``problems``,
    ``duration_seconds``)."""
    start = time.monotonic()
    problems = integrity_problems(conn)
    found = {"at": now_iso(), "ok": not problems, "problems": problems, "duration_seconds": round(time.monotonic() - start, 2),
             "checked_by": by}
    maintenance.put_state(conn, INTEGRITY_KEY, found)
    return found


CHECK_TASK = "db_check"


@maintenance.task(CHECK_TASK, minutes=0, order=96, icon="check-circle", topic="records", details_page="maintenance",
                  label=_l("Check the database"),
                  hint=_l("Reads the whole database file looking for damage (PRAGMA integrity_check). It changes nothing; "
                          "on a large database it takes a while. From Maintenance → Database, or scheduled."))
def _check_task(conn: Connection, cfg: dict, run) -> None:
    """La comprobación de integridad como tarea: con su ventana de progreso al lanzarla a mano (Base de datos →
    Comprobar la base de datos) y programable; lo que encuentra queda en la ficha (:func:`check_integrity`)."""
    run.current_item = _("Reading the database file")          # sin total: SQLite no dice cuánto lleva (barra sin %)
    found = check_integrity(conn, run.by or "system")
    run.figure("problems", len(found["problems"]), N_("Problems found"), "bad" if found["problems"] else "info")
    for problem in found["problems"][:3]:
        run.note(N_("Problem: %(text)s"), text=problem)


VACUUM_TASK = "db_vacuum"


@maintenance.task(VACUUM_TASK, minutes=0, order=97, icon="minimize", topic="records", details_page="maintenance",
                  label=_l("Compact the database"),
                  hint=_l("Rewrites the database file without its free space. Meanwhile the web waits (a few seconds; "
                          "longer on a large database). From Maintenance → Database, or scheduled."))
def _vacuum_task(conn: Connection, cfg: dict, run) -> None:
    """Compactar como tarea: con su ventana de progreso al lanzarla a mano (Base de datos → Compactar) y programable;
    queda en la auditoría (``db_vacuumed``, con el antes y el después) como al compactar desde la API."""
    from . import audit  # noqa: PLC0415 (audit declara sus tareas con maintenance)
    run.current_item = _("Compacting the database")             # sin total: VACUUM no dice cuánto lleva (barra sin %)
    before, after = vacuum(conn)
    note_size(conn, cfg)                                    # el tamaño de hoy, ya compactado (Cómo ha crecido)
    audit.log(conn, "db_vacuumed", None, username=run.by or "system", detail=vacuum_detail(before, after))
    run.figure("freed", max(0, before - after) // 1024, N_("KB freed"), "fixed" if before > after else "info")
    run.note(N_("From %(before)s to %(after)s."), before=format_size(before), after=format_size(after))


def vacuum(conn: Connection) -> tuple[int, int]:
    """Compacta la base de datos. Devuelve (tamaño antes, tamaño después)."""
    path = db_file(conn)
    before = db_size(path)
    compact(conn)
    _BYTES.pop(path, None)
    return before, db_size(path)


def overview(conn: Connection, cfg: dict, last_vacuum: dict | None, oldest: str | None,
             maint_state: dict | None = None, known: dict[str, int] | None = None) -> dict:
    """La ficha de la pestaña: lo que ocupa (el fichero, su WAL y el índice de Buscar), las páginas libres (lo que se
    recuperaría y si compensa), la última comprobación de integridad, el esquema y su modo, lo que guarda cada parte y cómo ha crecido;
    ``last_vacuum`` = la última compactación (de la auditoría: cuándo, quién, antes y después)."""
    path = db_file(conn)
    wal = Path(f"{path}-wal")
    wal_size = wal.stat().st_size if path and wal.exists() else 0
    pages = page_stats(conn)
    free = pages["free"] * pages["page_size"]
    percent = round(pages["free"] * 100 / pages["pages"], 1) if pages["pages"] else 0
    maint_state = maintenance.state(conn) if maint_state is None else maint_state
    return {"size": db_size(path) if path else 0, "file": path, "wal_size": wal_size,
            "file_size": (file_size(path) - wal_size) if path else 0,
            "finder_size": file_size(finder_path(path)) if path else 0,
            "pages": pages, "free": free, "free_percent": percent, "worth": percent >= VACUUM_WORTH,
            "integrity": maint_state.get(INTEGRITY_KEY), "schema_version": schema_version(conn),
            "journal": journal_mode(conn), "sqlite": sqlite_version(),
            "parts": parts(conn, oldest, maintenance.max_history_runs(cfg), path),
            "growth": growth(maint_state, local_today(cfg), db_size(path) if path else None, known),
            "last_vacuum": last_vacuum}


def vacuum_detail(before: int, after: int) -> str:
    """El detalle de ``db_vacuumed`` en la auditoría: el tamaño antes y después, en bytes."""
    return detail_of(size_before=before, size_after=after)


def describe_vacuum(detail: str) -> tuple[str, str] | None:
    """El antes y el después de una compactación (:func:`vacuum_detail`), en palabras."""
    found = detail_pairs(detail)
    if not (found.get("size_before") and found.get("size_after")):
        return None
    return format_size(number_of(detail, "size_before")), format_size(number_of(detail, "size_after"))

