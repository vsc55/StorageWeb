"""La comprobación en marcha. Tarda (decenas de peticiones a internet), así que va en un hilo y no ata una petición ni
depende de que la página siga abierta. Una a la vez para todos: el botón y la tarea periódica comparten este estado, y
la barra de progreso lo lee (si sirven varios procesos, de lo que comparten: ``processes.show``). Si
el servicio se reinicia a medias, se pierde la comprobación, no el último resultado (que está en la base de datos).
"""
from __future__ import annotations

import threading

from ... import changes
from ...clock import now_iso
from ...db import connect
from ...i18n import N_, _, _l
from .. import audit, claims, maintenance, processes
from ..audit.details import detail_of
from .common import RESULT_KEY, _log, error_text
from .rows import default_rows
from .vulns import check, keep_known


_JOB_LOCK = threading.Lock()


_JOB: dict = {"running": False}
CLAIM = "vulnerabilities"          # la tiene quien la está haciendo (``claims.py``)


# Peso de cada fase en la barra: las versiones son casi todo; luego la consulta a OSV y el detalle de cada aviso
# Lo que se está haciendo, para la ventana de la tarea de mantenimiento (los mismos textos que admin/advisories.js)
_PHASES = {"versions": N_("Newest versions: %(done)s of %(total)s"),
           "vulnerabilities": N_("Asking the vulnerability database…"),
           "details": N_("Severity of each vulnerability: %(done)s of %(total)s")}


_WEIGHTS = {"versions": (0, 70), "vulnerabilities": (70, 10), "details": (80, 20)}


SUMMARY_NAMES_SHOWN = 20          # los nombres que lleva el resumen de una comprobación (con vulnerabilidades, con versión nueva)


def job_status() -> dict:
    """``running``, ``phase``, ``done``, ``total``, ``percent``, ``started_at``, ``started_by`` y, al acabar, ``finished_at`` y
    ``summary`` (las cifras, ``checked`` y los nombres de las que tienen vulnerabilidades o versión nueva)."""
    if processes.alone():
        with _JOB_LOCK:
            job = dict(_JOB)
    else:
        job = {"running": False, **processes.shown(CLAIM)}
        job["running"] = job["running"] and claims.is_taken(CLAIM)      # si murió quien la hacía, se acabó
    base, span = _WEIGHTS.get(job.get("phase", ""), (0, 0))
    total = job.get("total") or 0
    job["percent"] = 100 if job.get("finished_at") and not job["running"] else int(
        base + (span * job.get("done", 0) / total if total else 0))
    if (job.get("summary") or {}).get("vulns_error"):         # el código y, en el idioma de quien pregunta, el motivo
        job["summary"] = {**job["summary"], "vulns_error_text": error_text(job["summary"]["vulns_error"])}
    return job


def try_start(by: str, total: int = 0) -> bool:
    """Reserva la comprobación para ``by``; ``False`` si ya hay una en marcha (no empieza otra)."""
    if not claims.take(CLAIM):
        return False
    with _JOB_LOCK:
        _JOB.clear()
    _tell(running=True, phase="versions", done=0, total=total, started_by=by, started_at=now_iso())
    return True


def _tell(**values) -> None:
    """Cómo va, para quien la mira."""
    with _JOB_LOCK:
        _JOB.update(values)
        job = dict(_JOB)
    if not processes.alone():
        processes.surely(lambda: processes.show(CLAIM, job))


def run_job(rows: list[dict], db_path: str, username: str, ip: str | None = None, run=None,
            min_days: int = 0, history_keep_days: int = 0) -> dict:
    """La comprobación reservada con :func:`try_start`: comprobar, guardar el resultado, auditarlo y apuntar que acabó
    pase lo que pase (un fallo no puede dejar el botón bloqueado para siempre). Devuelve el resumen. ``run``
    (``maintenance.Run``, la tarea de mantenimiento) va contando también. ``history_keep_days``: lo que se guarda del
    historial (pestaña Ahora, ``advisory_history``; 0 = nada)."""
    def progress(phase: str, done: int, total: int) -> None:
        _tell(phase=phase, done=done, total=total)
        if run is not None:
            run.total, run.done = total, done
            run.current_item = _(_PHASES[phase], done=done, total=total) if phase in _PHASES else phase

    summary: dict = {}
    try:
        result = check(rows, progress=progress, min_days=min_days)
        conn = connect(db_path)
        try:
            result = keep_known(result, maintenance.state(conn).get(RESULT_KEY))
            summary = {k: result.get(k, 0) for k in ("vuln_total", "vulnerable_count", "behind", "unknown", "vulns_ok",
                                                     "vulns_error", "checked_count")}
            # Para el modal al acabar: cuáles (las primeras; el resto, en la página)
            summary["vulnerable"] = [r["name"] for r in result["rows"] if r.get("vulns")][:SUMMARY_NAMES_SHOWN]
            behind = [r["name"] for r in result["rows"] if r.get("state") == "behind"]
            summary["behind_names"] = behind[:SUMMARY_NAMES_SHOWN]
            maintenance.put_state(conn, RESULT_KEY, result)
            from . import history as advisory_history  # noqa: PLC0415 (lee advisories: sin importarse en círculo)
            advisory_history.record(conn, result, history_keep_days)
            changes.bump(changes.ADVISORIES)        # la página, si está abierta, se pone al día sola (live.js)
            asked = result["vulns_ok"]       # si OSV no contestó, sus cifras son de otra comprobación: no se apuntan
            audit.log(conn, "vulnerabilities_checked", username=username, ip=ip,
                      detail=detail_of(checked_count=result["checked_count"],
                                       vulnerable_count=result["vulnerable_count"] if asked else None,
                                       advisory_count=result["vuln_total"] if asked else None,
                                       behind_count=result["behind"], error=None if asked else result["vulns_error"]))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        _log.exception("The dependency check failed")
        summary = {"vulns_ok": False, "vulns_error": "failed"}
    finally:
        _tell(running=False, finished_at=now_iso(), summary=summary)
        claims.release(CLAIM)
    return summary


@maintenance.task("vulnerability_check", minutes=1440, order=60, icon="shield", topic="monitoring", details_page="vulnerabilities",
                  label=_l("Vulnerabilities"),
                  hint=_l("Checks the installed libraries against the known vulnerabilities."))
def _periodic_check(conn, cfg: dict, run) -> None:
    """La comprobación automática (cada día de serie; se cambia en Mantenimiento → Programación): la misma que el
    botón, como ``system`` (o
    quien la ejecuta a mano). Si ya hay una en marcha (alguien pulsó el botón), esta vez no se hace."""
    rows = default_rows()
    if not try_start(run.by, len(rows)):
        run.note(N_("A check was already running (from Security → Vulnerabilities): this one was skipped."))
        return
    summary = run_job(rows, cfg["database"], run.by, ip=run.ip, run=run,
                      min_days=int((cfg.get("vulnerabilities") or {}).get("min_days") or 0),
                      history_keep_days=int((cfg.get("vulnerabilities") or {}).get("history_keep_days") or 0))
    if not summary.get("vulns_ok"):
        run.error = error_text(str(summary.get("vulns_error") or "failed"))[:200]
        return
    run.figure("packages", len(rows), N_("Libraries checked"))
    run.figure("vulnerable", summary["vulnerable_count"], N_("Libraries with vulnerabilities"))
    run.figure("advisories", summary["vuln_total"], N_("Known vulnerabilities"), "bad")
    run.figure("behind", summary["behind"], N_("With a newer version"), "warn")
