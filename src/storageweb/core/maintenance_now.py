"""*Sistema → Mantenimiento → Ahora*: lo que ha hecho el mantenimiento en un periodo (24 horas, 7 días, 30 días o todo
lo que se guarda: :mod:`periods`), solo datos. Sale del resumen por tarea y hora (``maintenance.hours_since``, que
cuenta todas las ejecuciones) y, para la cronología, del historial de ejecuciones enteras (``maintenance.runs_since``).

Dos vistas con la misma cabecera y las mismas cifras: *Resumen* (las ejecuciones por columna según cómo fueron, lo que
más tiempo lleva y lo que ha pasado) y *Cuadrícula* (cada tarea en cada columna, del color del peor resultado, lo que
quedó para revisar y lo que hizo)."""
from __future__ import annotations

from datetime import timezone

from . import maintenance, periods
from ..clock import iso, parse_iso, zone_of
from ..i18n import _, _l, format_number

OUTCOMES = ("ok", "fixed", "warn", "failed")          # de mejor a peor
OUTCOME_LABELS = {"ok": _l("All in order"), "fixed": _l("With changes"), "warn": _l("With warnings"),
                  "failed": _l("Failed ones")}
OUTCOME_SERIES = {"ok": "series-1", "fixed": "series-2", "warn": "warn", "failed": "bad"}   # los colores del gráfico
VIEWS = ("summary", "grid")
VIEW_LABELS = {"summary": _l("Summary"), "grid": _l("Task grid")}
VIEW_ICONS = {"summary": "trend", "grid": "grid"}
TIME_TOP = 5                 # «Lo que más tiempo lleva»
STORY_ITEMS = 12             # «Lo que ha pasado»
STORY_SCAN = 400             # las ejecuciones que se miran para encontrarlo
DONE_TOP = 6                 # «Lo que hizo»


def _figure_labels(conn, tasks, runs: list[dict], results: dict) -> dict[tuple[str, str], str]:
    """El nombre de cada cifra de cada tarea (``(tarea, clave)``): de las ejecuciones del periodo (``runs``), de la
    última de cada una en el historial y de lo que guarda el mantenimiento."""
    out = {}
    for row in [*reversed(runs), *maintenance.runs_last_of(conn, [t.name for t in tasks])]:
        for f in (row.get("result") or {}).get("figures") or []:
            out[(row["task"], f["key"])] = _(f["label"], **(f.get("params") or {}))
    for name, result in results.items():
        for f in result.get("figures") or []:
            out.setdefault((name, f["key"]), _(f["label"], **(f.get("params") or {})))
    return out


def _split(figure: str) -> tuple[str, str]:
    """«fixed:changed» → (``fixed``, ``changed``): la clase y la clave de una suma del resumen por hora."""
    kind, _sep, key = figure.partition(":")
    return (kind, key) if key else ("fixed", kind)


def overview(conn, cfg: dict, period: str, maint_state: dict | None = None) -> dict:
    """Todo lo de la pestaña para ``period``: ``frame`` (las columnas), ``totals`` (ejecuciones, a mano, tiempo, con
    cambios, con avisos, fallidas, cosas hechas), ``columns`` (el gráfico apilado), ``warned`` (las tareas con avisos,
    de más a menos), ``last_failed``, ``slow`` (lo que más tiempo lleva), ``grid`` (cada tarea en cada columna),
    ``review`` (lo que quedó para revisar), ``done`` (lo que hizo, sumado) y ``story`` (lo que ha pasado, por días)."""
    zone = zone_of(cfg)
    frame = periods.frame(period, zone, maintenance.hours_oldest(conn))
    since = iso(parse_iso(frame.since).astimezone(timezone.utc)) if frame.since else None
    tasks = maintenance.tasks()
    names = {t.name: t.label for t in tasks}
    order = {t.name: i for i, t in enumerate(tasks)}
    hours = maintenance.hours_since(conn, since)
    totals = {"run_count": 0, "manual_runs": 0, "duration_seconds": 0.0, "fixed": 0, "warn": 0, "failed": 0, "done_count": 0}
    counts = [dict.fromkeys(OUTCOMES, 0) for _start in frame.starts]
    per_task: dict[str, dict] = {}
    runs = maintenance.runs_since(conn, since, STORY_SCAN)          # las enteras del periodo (lo que ha pasado)
    results = (maintenance.state(conn) if maint_state is None else maint_state).get(maintenance.RESULTS_KEY) or {}
    labels = _figure_labels(conn, tasks, runs, results)
    for row in hours:
        col = frame.place(row["hour"])
        if col is None:
            continue
        task = per_task.setdefault(row["task"], {"name": row["task"], "label": names.get(row["task"], row["task"]),
                                                 "runs": 0, "fixed": 0, "warn": 0, "failed": 0, "duration_seconds": 0.0,
                                                 "figures": {}, "cells": [None] * len(frame.starts)})
        ok = row["runs"] - row["fixed"] - row["warn"] - row["failed"]
        for key, value in (("ok", ok), ("fixed", row["fixed"]), ("warn", row["warn"]), ("failed", row["failed"])):
            counts[col][key] += value
        for key in ("runs", "fixed", "warn", "failed", "duration_seconds"):
            task[key] += row[key]
            totals["run_count" if key == "runs" else key] += row[key]
        totals["manual_runs"] += row["manual_runs"]
        cell = task["cells"][col] or {"runs": 0, "fixed": 0, "warn": 0, "failed": 0}
        for key in ("runs", "fixed", "warn", "failed"):
            cell[key] += row[key]
        task["cells"][col] = cell
        for key, value in row["figures"].items():
            task["figures"][key] = task["figures"].get(key, 0) + value
    for task in per_task.values():
        task["done_count"] = sum(v for k, v in task["figures"].items() if _split(k)[0] == "fixed")
        totals["done_count"] += task["done_count"]
    rows = sorted(per_task.values(), key=lambda t: order.get(t["name"], 999))
    return {"period": frame.period, "step": frame.step, "frame": frame, "totals": totals,
            "columns": frame.columns(counts),
            "warned": sorted((t for t in rows if t["warn"]), key=lambda t: -t["warn"]),
            "failed_tasks": sorted((t for t in rows if t["failed"]), key=lambda t: -t["failed"]),
            "last_failed": maintenance.hours_last_failed(conn),
            "slow": _slow(rows), "grid": _grid(rows, frame), "review": _review(results, rows, labels),
            "done": _done(rows, labels), "story": _story(runs, names, zone)}


def _slow(rows: list[dict]) -> list[dict]:
    """Las tareas que más tiempo llevan en el periodo, con su parte frente a la que más."""
    top = sorted((t for t in rows if t["duration_seconds"] >= 0.5), key=lambda t: -t["duration_seconds"])[:TIME_TOP]
    most = top[0]["duration_seconds"] if top else 1
    return [{"label": t["label"], "duration_seconds": t["duration_seconds"], "percent": max(2, round(t["duration_seconds"] * 100 / most))}
            for t in top]


def _worst(cell: dict | None) -> str:
    if not cell or not cell["runs"]:
        return "none"
    return "failed" if cell["failed"] else "warn" if cell["warn"] else "fixed" if cell["fixed"] else "ok"


def _grid(rows: list[dict], frame) -> list[dict]:
    """Cada tarea con una casilla por columna: ``outcome`` (el peor resultado, o ``none``), cuántas veces y de cada
    clase (para su ``title``)."""
    out = []
    for task in rows:
        cells = [{"outcome": _worst(c), "runs": c["runs"] if c else 0, "fixed": c["fixed"] if c else 0,
                  "warn": c["warn"] if c else 0, "failed": c["failed"] if c else 0, "start": start}
                 for c, start in zip(task["cells"], frame.starts)]
        out.append({"name": task["name"], "label": task["label"], "cells": cells})
    return out


def _review(results: dict, rows: list[dict], labels: dict) -> list[dict]:
    """Lo que quedó para revisar: cada tarea con avisos o fallos en el periodo, con cuántas veces y lo último que
    dijo (su titular, de lo que guarda el mantenimiento)."""
    out = []
    for task in rows:
        if not (task["warn"] or task["failed"]):
            continue
        described = maintenance.describe(results.get(task["name"]))
        warn_figures = [f"{format_number(v)} · {labels[(task['name'], _split(k)[1])]}"
                        for k, v in task["figures"].items()
                        if _split(k)[0] in ("warn", "bad") and (task["name"], _split(k)[1]) in labels]
        out.append({"name": task["name"], "label": task["label"], "warn": task["warn"], "failed": task["failed"],
                    "headline": described["headline"] if described else "", "figures": warn_figures[:2],
                    "tone": "bad" if task["failed"] else "warn"})
    return sorted(out, key=lambda r: (-r["failed"], -r["warn"]))


def _done(rows: list[dict], labels: dict) -> list[dict]:
    """Lo que hizo el mantenimiento en el periodo, sumado: cada cifra de arreglo de cada tarea, de más a menos."""
    found = []
    for task in rows:
        for key, value in task["figures"].items():
            kind, name = _split(key)
            if value and kind == "fixed" and (task["name"], name) in labels:     # sin su nombre, no se sabe qué es
                found.append({"value": value, "label": labels[(task["name"], name)], "task": task["label"]})
    return sorted(found, key=lambda d: -d["value"])[:DONE_TOP]


def _story(runs: list[dict], names: dict, zone) -> list[dict]:
    """Lo que ha pasado: las ejecuciones que cambiaron algo, avisaron, fallaron o se lanzaron a mano (las de «todo
    en orden» programadas, no), por días (:func:`periods.by_day`)."""
    out = []
    for row in runs:
        how = maintenance.outcome(row["result"])
        if how == "ok" and not row["by_hand"]:
            continue
        described = maintenance.describe(row["result"]) or {}
        out.append({"kind": how if not (row["by_hand"] and how == "ok") else "hand", "task": row["task"],
                    "label": names.get(row["task"], row["task"]), "first_at": row["started_at"], "last_at": row["started_at"],
                    "by_hand": bool(row["by_hand"]), "created_by": row["created_by"], "created_by_id": row.get("created_by_id"),
                    "headline": described.get("headline", ""), "duration_seconds": row["duration_seconds"]})
        if len(out) >= STORY_ITEMS:
            break
    return periods.by_day(out, zone)
