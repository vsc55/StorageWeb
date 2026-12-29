"""Mantenimiento: las tareas periódicas (declararlas, cuándo toca cada una, ejecutarlas, su historial). La base de
datos (su ficha, compactarla), en ``core/database``.

Las tareas se declaran con el decorador :func:`task` en el módulo que sabe de cada cosa (las sesiones en
``sessions``, la retención de la auditoría en ``audit``, las copias en ``backups``, los bloqueos de IP en ``ipban``…). ``run_due`` ejecuta las que
toquen según su intervalo y apunta cuándo se hizo cada una en el documento ``state:maintenance`` de
la tabla ``state``. La capa web la llama de vez en cuando en un hilo aparte.
"""
from __future__ import annotations

import copy
import inspect
import logging
import threading
import time
from calendar import monthrange
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from sqlite3 import Connection

from . import alerts, state as state_core
from .. import changes, registry, workload
from ..clock import now_iso, parse_iso, utcnow, zone_of
from ..db.connection import write_lock
from ..db.repositories import maintenance_hours as hours_repo
from ..db.repositories import maintenance_runs as runs_repo

from ..i18n import _, format_number, ngettext
from ..settings.checks import schedule_calendar

RUNS_KEPT = runs_repo.RUNS_KEPT      # las vueltas de cada tarea que guarda su historial, de serie (max_history_runs)


STATE_KEY = "state:maintenance"
_log = logging.getLogger(__name__)


def state(conn: Connection) -> dict:
    return state_core.get(conn, STATE_KEY) or {}


def _mark(conn: Connection, task: str) -> None:
    put_state(conn, task, now_iso())


def _save(conn: Connection, current: dict) -> None:
    state_core.put(conn, STATE_KEY, current, "system")
    changes.bump(changes.MAINTENANCE)              # el Resumen, abierto, se pone al día solo (static/js/live.js)


def change_state(conn: Connection, key: str, change: Callable):
    """Cambia un valor de ``state:maintenance`` a partir del que hay (``change(valor o None)`` devuelve el nuevo), en un
    solo paso: dos que añaden algo a la vez, las dos cosas quedan. ``change`` solo calcula: mientras dura nadie más
    escribe en la base de datos. Si devuelve lo mismo, no se guarda nada."""
    with write_lock(conn):
        current = state(conn)
        value = change(copy.deepcopy(current.get(key)))
        if key not in current or value != current[key]:
            _save(conn, {**current, key: value})
    return value


def put_state(conn: Connection, key: str, value) -> None:
    """Guarda ``value`` en ``state:maintenance`` (lo leen la página que lo enseña y los avisos del Resumen). Si depende
    del que hay, :func:`change_state`."""
    change_state(conn, key, lambda _before: value)


# --------------------------------------------------------------------------- tareas periódicas

@dataclass(frozen=True)
class Task:
    """Una tarea periódica. Cada cuánto, de una de dos formas:

    * ``minutes``: la de serie, que se cambia en *Sistema → Mantenimiento → Programación* (``maintenance.schedule``:
      minutos por tarea, 0 = desactivada); ``needs(cfg)``, si la tarea solo tiene sentido con algo activado (las
      miniaturas, las métricas…), y ``page``, la página de ese ajuste;
    * ``every(cfg)``: las horas salen de un ajuste de otra página (``page``): la copia automática, las
      vulnerabilidades, la revisión del directorio.

    ``field``: la ruta de ese ajuste (el intervalo de ``every`` o lo que pide ``needs``), o ``fn(cfg)`` que la da;
    la página enlaza directamente con el campo (``#f-…``), que puede estar en una pestaña de la página."""
    name: str
    every: Callable[[dict], float | None] | None  # horas según un ajuste de otra página; 0 o None = desactivada
    run: Callable[..., None]
    order: int = 50
    label: object = ""      # su nombre (texto traducible, _l) y qué hace: la página Sistema → Mantenimiento
    hint: object = ""
    takes_run: bool = False     # ``fn(conn, cfg, run)``: cuenta cómo va y lo que encontró (:class:`Run`)
    cancellable: bool = False   # mira ``run.cancel`` y para a medias sin dejar nada roto
    icon: str = "settings"      # su icono en la página (un id de templates/_icons.html, sin «i-»)
    minutes: int | None = None  # cada cuánto de serie (se puede cambiar); None = lo dice ``every``
    needs: Callable[[dict], bool] | None = None
    page: str = ""              # la página del ajuste del que depende (sección de ajustes)
    topic: str = "other"        # su tema en la página (access, files, trash, records, monitoring)
    details_page: str = ""           # la página de la administración donde se ve lo que encontró (clave de web/nav.py)
    audit_links: dict = field(default_factory=dict)   # cifra → la acción de la auditoría que apunta cada caso
    field: object = ""          # la ruta del ajuste del que depende, o fn(cfg) → ruta
    hand_label: object = ""     # cómo se llama lanzada a mano, si no es como la programada («Copia de seguridad»)

    @property
    def shown_hand(self):
        """El nombre de una vuelta lanzada a mano (el título de su modal): ``hand_label`` o, si no, ``label``."""
        return self.hand_label or self.label

    def field_of(self, cfg: dict) -> str:
        """La ruta del ajuste del que depende (``""`` si no se sabe)."""
        try:
            return str((self.field(cfg) if callable(self.field) else self.field) or "")
        except (KeyError, TypeError):
            return ""

    @property
    def configurable(self) -> bool:
        return self.minutes is not None

    def available(self, cfg: dict) -> bool:
        """Si lo que necesita está activado (sin ``needs``, siempre)."""
        try:
            return self.needs is None or bool(self.needs(cfg))
        except (KeyError, TypeError):
            return False

    def interval(self, cfg: dict) -> int:
        """Los minutos que tiene puestos (``maintenance.schedule`` o los de serie), aunque ahora no esté disponible."""
        if self.minutes is None:
            return round((self.every(cfg) or 0) * 60)
        schedule = (cfg.get("maintenance") or {}).get("schedule") or {}
        return int(schedule.get(self.name, self.minutes))

    def hours(self, cfg: dict) -> float:
        """Cada cuántas horas toca ahora (0 = desactivada, o no disponible). A una hora: de media (todos los días a
        las 03:00, 24; lunes, miércoles y viernes, 56): para los avisos que miran si se hace."""
        if not self.available(cfg) or not self.interval(cfg):
            return 0
        cal = self.calendar(cfg)
        if cal is None:
            return self.interval(cfg) / 60
        per_day = {"daily": 1.0, "weekly": len(cal["days"]) / 7, "monthly": len(cal["days"]) * 12 / 365}[cal["kind"]]
        return 24 / (per_day * len(cal["times"]))

    # --- a una hora (``maintenance.schedule_at``): todos los días, unos días de la semana o del mes

    def calendar(self, cfg: dict) -> dict | None:
        """Si va a una hora: ``{"kind", "days", "times"}`` (:func:`settings.checks.schedule_calendar`); si no (cada
        cierto tiempo, o *Nunca*), ``None``."""
        if not self.configurable or not self.interval(cfg):
            return None
        raw = ((cfg.get("maintenance") or {}).get("schedule_at") or {}).get(self.name)
        return schedule_calendar(raw) if raw else None

    def slots(self, cfg: dict, start: datetime, end: datetime) -> list[datetime]:
        """Las horas que le tocan entre ``start`` y ``end`` (incluidas), en la zona horaria de StorageWeb: la hora
        del reloj de esa zona (un cambio de hora no la mueve)."""
        cal = self.calendar(cfg)
        if cal is None:
            return []
        tz = schedule_tz(cfg)
        found = []
        current = start.astimezone(tz).date() - timedelta(days=1)
        while current <= end.astimezone(tz).date():
            if _day_matches(cal, current):
                found += [datetime(current.year, current.month, current.day, h, m, tzinfo=tz) for h, m in cal["times"]]
            current += timedelta(days=1)
        return [s for s in sorted(found) if start <= s <= end]

    def due(self, cfg: dict, last: str | None, now: datetime) -> bool:
        """Si le toca ya: a una hora, si desde la última que pasó no se ha hecho (también al arrancar, si el servicio
        estaba parado a esa hora; si nunca se hizo, espera a su hora); cada cierto tiempo, si ha pasado su intervalo
        desde la última vez (con medio minuto de margen: el programador mira cada poco y no debe irse a la vuelta
        siguiente por unos segundos)."""
        hours = self.hours(cfg)
        if not hours:
            return False
        done = _when(last)
        if self.calendar(cfg) is not None:
            passed = self.slots(cfg, now - timedelta(days=LOOKAHEAD_DAYS), now)
            if not passed:
                return False
            if done is None:            # nunca se hizo: espera a su hora (no la de ayer), con una de margen
                return passed[-1] >= now - timedelta(hours=1)
            return done < passed[-1]
        return done is None or done < now - timedelta(seconds=hours * 3600 - 30)

    def next_run(self, cfg: dict, last: str | None, now: datetime) -> datetime | None:
        """Cuándo toca la siguiente (``now`` si ya toca), o ``None`` si va solo a mano."""
        hours = self.hours(cfg)
        if not hours:
            return None
        if self.due(cfg, last, now):
            return now
        if self.calendar(cfg) is not None:
            ahead = self.slots(cfg, now, now + timedelta(days=LOOKAHEAD_DAYS))
            return ahead[0] if ahead else None
        return _when(last) + timedelta(hours=hours)

    def upcoming(self, cfg: dict, last: str | None, now: datetime, until: datetime) -> list[datetime]:
        """Las que tocan de ``now`` a ``until`` (como mucho 200): la línea de Paneles."""
        nxt = self.next_run(cfg, last, now)
        if nxt is None:
            return []
        if self.calendar(cfg) is not None:
            later = [s for s in self.slots(cfg, now, until) if s > nxt]
            return ([nxt] + later)[:200]
        step, out = timedelta(hours=self.hours(cfg)), []
        while nxt <= until and len(out) < 200:
            out.append(nxt)
            nxt += step
        return out


LOOKAHEAD_DAYS = 32         # a una hora: lo más que puede haber entre dos (cada mes)


def _day_matches(cal: dict, day) -> bool:
    """Si ``day`` (una fecha) es de los suyos: todos; esos días de la semana; esos del mes (o el último, si el mes no
    llega a alguno: el 31 en febrero va el 28)."""
    if cal["kind"] == "weekly":
        return day.isoweekday() in cal["days"]
    if cal["kind"] == "monthly":
        last = monthrange(day.year, day.month)[1]
        return day.day in cal["days"] or (day.day == last and any(d > last for d in cal["days"]))
    return True


def schedule_tz(cfg: dict):
    """La zona de las horas fijas: la de StorageWeb (``timezone``, *Sistema → General*) o, vacía, la del sistema
    (``TZ``): :func:`clock.zone_of`."""
    return zone_of(cfg)


def server_tz_label() -> str:
    """La zona del servidor para leerla: «UTC+01:00 (CET)» (el nombre, solo si es corto: en Windows es una frase)."""
    now = datetime.now().astimezone()
    offset = now.strftime("%z") or "+0000"
    name = now.tzname() or ""
    return f"UTC{offset[:3]}:{offset[3:]}" + (f" ({name})" if name and len(name) <= 6 else "")


_when = parse_iso          # una fecha guardada (ISO) con zona (sin zona, UTC); None si no hay


@dataclass
class Run:
    """Una ejecución de una tarea: lo que va contando mientras (``total``, ``done``, ``current_item``; ``total`` 0 = no se
    sabe cuánto falta) y lo que encontró: cifras con nombre y tipo (:meth:`figure`) y, si hace falta, una nota
    (:meth:`note`). Los nombres van marcados con ``N_`` y se traducen al enseñarlos (:func:`describe`); las cifras
    van a la auditoría como ``clave=valor``. ``by_hand``: «Ejecutar ahora» (la tarea hace la vuelta entera, sin el
    límite de tiempo de la programada). ``cancel`` lo pone «Cancelar» (solo las ``cancellable``). ``plan``: los pasos
    que va a dar, si se saben de antemano (la copia de seguridad): su modal los enseña todos, el de ahora es el
    ``done``-ésimo (cada :meth:`step` pasa al siguiente). ``location``: la vuelta, acotada a algo (``finder_index``: el
    uid de una ubicación, «Indexar ahora» de su ficha)."""
    task: str
    by: str = "system"
    by_hand: bool = False
    ip: str | None = None
    total: int = 0
    done: int = 0
    current_item: str = ""
    plan: list = field(default_factory=list)
    figures: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    error: str = ""
    cancel: bool = False
    location: str = ""
    started_at: str = ""
    started_mono: float = 0.0

    def step(self, current_item: str | None = None, done: int = 1) -> None:
        """Uno (o ``done``) más hecho; ``current_item``: lo que se está haciendo ahora."""
        self.done += done
        if current_item is not None:
            self.current_item = current_item

    def figure(self, key: str, value: int, label: str, kind: str = "info", **params) -> None:
        """Una cifra de lo que encontró: ``label`` (``N_``, con ``params``) y su tipo, que decide el titular y el
        color: ``info`` (lo revisado), ``fixed`` (lo que se arregló o limpió), ``warn`` (para revisar) o ``bad`` (un
        problema)."""
        if kind not in FIGURE_KINDS:
            raise ValueError(kind)
        self.figures.append({"key": key, "value": int(value or 0), "label": label, "kind": kind, "params": params})

    def note(self, text: str, **params) -> None:
        """Algo que no es una cifra (``N_``, con ``params``): «Copia X hecha», «parte de la vuelta»…"""
        self.notes.append({"text": text, "params": params})

    def result(self) -> dict:
        """Lo que se guarda en ``task_results`` (sin traducir) y lee :func:`describe`."""
        return {"figures": self.figures, "notes": self.notes, "error": self.error, "cancelled": self.cancel}

    def summary(self) -> str:
        return result_text(self.result())

    def detail(self) -> str:
        """Para la auditoría: la tarea (``task=``), sus cifras y, si falló, por qué (``error=``)."""
        from .audit.details import detail_of  # noqa: PLC0415 (audit declara sus tareas con este módulo)
        return detail_of(task=self.task, **{f["key"]: f["value"] for f in self.figures}, error=self.error[:300])


FIGURE_KINDS = ("info", "fixed", "warn", "bad")


def describe(result: dict | None) -> dict | None:
    """Lo que encontró una ejecución (:meth:`Run.result` o lo guardado), traducido para enseñarlo: ``headline``
    («Todo en orden», «4 cambios hechos, 1 problema», «Falló»), ``tone`` (ok, warn, bad), ``figures`` (cada una con
    ``label``, ``value``, ``text`` —el número con el formato del idioma— y ``kind``) y ``notes``."""
    if not result:
        return None
    translate = _       # los textos vienen guardados (marcados con N_ donde se escriben): no hay nada que extraer aquí
    figures = [{"key": f["key"], "label": translate(f["label"], **(f.get("params") or {})), "value": f["value"],
                "text": format_number(f["value"]), "kind": f["kind"]} for f in result.get("figures") or []]
    notes = [translate(n["text"], **(n.get("params") or {})) for n in result.get("notes") or []]
    if result.get("error"):
        headline, tone = _("It failed"), "bad"
        notes.append(result["error"])
    elif result.get("cancelled"):
        headline, tone = _("Cancelled"), "warn"
    else:
        headline, tone = _headline(figures)
        if not figures and headline == _("All in order"):
            headline = _("Done")
    return {"headline": headline, "tone": tone, "figures": figures, "notes": notes}


def _headline(figures: list, failed: int = 0) -> tuple[str, str]:
    """El titular y el tono de unas cifras (ya descritas): lo arreglado son cambios, lo raro «para revisar», los
    problemas aparte (y ``failed``, las tareas que fallaron); sin nada de eso, «Todo en orden»."""
    total = {k: sum(f["value"] for f in figures if f["kind"] == k) for k in FIGURE_KINDS}
    parts = []
    if failed:
        parts.append(ngettext("%(num)s task failed", "%(num)s tasks failed", failed))
    if total["fixed"]:
        parts.append(ngettext("%(num)s change made", "%(num)s changes made", total["fixed"]))
    if total["warn"]:
        parts.append(ngettext("%(num)s to look at", "%(num)s to look at", total["warn"]))
    if total["bad"]:
        parts.append(ngettext("%(num)s problem", "%(num)s problems", total["bad"]))
    headline = ", ".join(parts) if parts else _("All in order")
    return headline[:1].upper() + headline[1:], _tone_of(total, failed)


def _tone_of(total: dict, failed: int = 0) -> str:
    return "bad" if total["bad"] or failed else "warn" if total["warn"] else "ok"


def tone(result: dict | None) -> str | None:
    """Solo el tono de una ejecución (el de :func:`describe`), sin traducir ni dar formato a nada: para muchas a la
    vez (las últimas de cada tarea en la página de Mantenimiento)."""
    if not result:
        return None
    if result.get("error"):
        return "bad"
    if result.get("cancelled"):
        return "warn"
    figures = result.get("figures") or []
    return _tone_of({k: sum(f["value"] for f in figures if f["kind"] == k) for k in FIGURE_KINDS})


def outcome(result: dict | None) -> str:
    """Cómo fue una ejecución, para contarla (*Ahora*): ``failed`` (un error), ``warn`` (cancelada o alguna cifra de
    aviso), ``fixed`` (alguna cifra de arreglo) u ``ok``."""
    result = result or {}
    if result.get("error"):
        return "failed"
    figures = [f for f in result.get("figures") or [] if f.get("value")]
    if result.get("cancelled") or any(f["kind"] in ("warn", "bad") for f in figures):
        return "warn"
    return "fixed" if any(f["kind"] == "fixed" for f in figures) else "ok"


# El resumen por tarea y hora (Mantenimiento → Ahora): todas las ejecuciones, los últimos días
OUTCOMES = hours_repo.OUTCOMES                       # cómo fue una ejecución, de mejor a peor
hours_since = hours_repo.since
hours_oldest = hours_repo.oldest
hours_last_failed = hours_repo.last_failed
runs_since = runs_repo.since              # las ejecuciones enteras de un periodo (lo que ha pasado)
runs_last_of = runs_repo.last_per_task          # la última ejecución entera de cada tarea (los nombres de sus cifras)


def max_history_runs(cfg: dict) -> int:
    """Cuántas ejecuciones enteras se guardan de cada tarea (``maintenance.max_history_runs``; 0 = todas)."""
    return int((cfg.get("maintenance") or {}).get("max_history_runs", RUNS_KEPT))


def summary_keep_days(cfg: dict) -> int:
    """Cuántos días se guarda el resumen por tarea y hora (``maintenance.summary_keep_days``; 0 = siempre)."""
    return int((cfg.get("maintenance") or {}).get("summary_keep_days", hours_repo.KEEP_DAYS))


def _note_hour(conn: Connection, run: Run, seconds: float, keep_days: int) -> None:
    """Suma la ejecución a su hora (todas, también las que no dejan nada en el historial)."""
    result = run.result()
    when = parse_iso(run.started_at or now_iso()).astimezone(timezone.utc)
    figures = {f"{f['kind']}:{f['key']}": f["value"] for f in result.get("figures") or []
               if f.get("value") and f["kind"] != "info"}         # la clase con cada cifra
    hours_repo.add(conn, run.task, when.strftime("%Y-%m-%dT%H:00:00+00:00"), outcome(result), run.by_hand, seconds,
                   figures, keep_days)


def describe_many(done: list) -> dict:
    """Lo que encontraron varias tareas ejecutadas juntas (``done``: ``(nombre, Run)`` en orden): un titular con
    todas sus cifras, ``detail`` (cuántas) y ``tasks``, cada una con su nombre, su titular y su tono."""
    shown = [(label, describe(run.result())) for label, run in done]
    figures = [f for _label, one in shown for f in one["figures"]]
    failed = sum(1 for _label, run in done if run.error)
    headline, tone = _headline(figures, failed)
    if any(one["tone"] == "warn" for _label, one in shown) and tone == "ok":
        tone = "warn"                                   # alguna se canceló
    return {"headline": headline, "tone": tone, "figures": [], "notes": [],
            "detail": ngettext("%(num)s task run", "%(num)s tasks run", len(done)),
            "tasks": [{"label": str(label), "headline": one["headline"], "tone": one["tone"]} for label, one in shown]}


def result_text(result: dict | None) -> str:
    """Lo mismo en una línea («Todo en orden. Elementos revisados: 2 · Papeleras: 2»): el aviso sin JavaScript."""
    shown = describe(result)
    if not shown:
        return ""
    figures = " · ".join(f"{f['label']}: {f['text']}" for f in shown["figures"])
    return " ".join(part for part in (shown["headline"] + ".", figures, *shown["notes"]) if part)


_TASKS: dict[str, Task] = {}
_RUNNING: set[str] = set()          # las que están en marcha en este proceso (la programada o «Ejecutar ahora»)
_RUNNING_LOCK = threading.Lock()
RESULTS_KEY = "task_results"        # en state:maintenance: lo último que encontró cada tarea


def task(name: str, every: Callable[[dict], float | None] | None = None, order: int = 50, label=None, hint=None,
         cancellable: bool = False, icon: str = "settings", minutes: int | None = None,
         needs: Callable[[dict], bool] | None = None, page: str = "", topic: str = "other", details_page: str = "",
         audit_links: dict | None = None, field: object = "", hand_label=None):
    """Registra ``fn(conn, cfg)`` o ``fn(conn, cfg, run)`` (:class:`Run`) como tarea periódica. ``name`` es la clave
    en ``state:maintenance`` y en ``maintenance.schedule``; ``label`` y ``hint`` (``_l``), cómo se llama y qué hace,
    para la página de Mantenimiento (``hand_label``: el de una vuelta lanzada a mano, si no es el mismo: la copia
    automática, hecha a mano, es «Copia de seguridad»); ``minutes`` o ``every``, cada cuánto (:class:`Task`)."""
    if (minutes is None) == (every is None):
        raise ValueError(f"{name}: minutes or every, one of them")

    def decorate(fn):
        takes_run = len(inspect.signature(fn).parameters) >= 3
        _TASKS.setdefault(name, Task(name, every, fn, order, label or name, hint or "", takes_run, cancellable, icon,
                                     minutes, needs, page, topic, details_page, dict(audit_links or {}), field,
                                     hand_label or ""))
        return fn
    return decorate


SCHEDULE_CHOICES = (0, 5, 10, 15, 30, 60, 120, 360, 720, 1440, 10080)   # minutos que ofrece la página (0 = nunca)


def tasks() -> list[Task]:
    registry.import_submodules("storageweb.core")  # las tareas se registran al importar su módulo
    return sorted(_TASKS.values(), key=lambda t: (t.order, t.name))


def find_task(name: str) -> Task | None:
    return next((t for t in tasks() if t.name == name), None)


def scheduled_hours(cfg: dict, name: str) -> float:
    """Cada cuántas horas va ahora la tarea ``name`` (0 = nunca o no disponible): para los avisos que dependen de
    ella (las copias automáticas)."""
    found = find_task(name)
    return found.hours(cfg) if found else 0


def is_running(name: str) -> bool:
    with _RUNNING_LOCK:
        return name in _RUNNING


def _claim(name: str) -> bool:
    """Si la tarea no está ya en marcha en este proceso, la marca como en marcha (``True``)."""
    with _RUNNING_LOCK:
        if name in _RUNNING:
            return False
        _RUNNING.add(name)
        return True


def _release(name: str) -> None:
    with _RUNNING_LOCK:
        _RUNNING.discard(name)


@contextmanager
def holding(name: str):
    """Mientras dura, la tarea ``name`` no arranca en este proceso (ni la programada ni «Ejecutar ahora»): para lo que
    chocaría con ella (vaciar el índice de búsqueda mientras se rellena). Da ``False`` si ya está en marcha (entonces
    no se retiene nada)."""
    if not _claim(name):
        yield False
        return
    try:
        yield True
    finally:
        _release(name)


def run_task(conn: Connection, cfg: dict, t: Task, run: Run | None = None) -> Run | None:
    """Ejecuta ``t`` una vez (la programada y «Ejecutar ahora»): nunca dos veces a la vez en el proceso. Un fallo se
    registra y la tarea queda hecha igualmente (se reintenta en su intervalo). Apunta cuándo y, si la tarea lo
    cuenta, lo que encontró (``task_results``) y una entrada de auditoría con ello: a mano
    (``maintenance_ran``), programada (``maintenance_scheduled``, como ``system``), o ``maintenance_failed`` si falló.
    ``None`` si ya estaba en marcha, o si una programada se dejó a medias porque el servidor se para."""
    if not _claim(t.name):
        return None
    run = run or Run(t.name)
    run.started_at, run.started_mono = now_iso(), time.monotonic()
    try:
        try:
            with workload.doing(t.name, cancel=lambda: setattr(run, "cancel", True)):
                if t.takes_run:
                    t.run(conn, cfg, run)
                else:
                    t.run(conn, cfg)
        except Exception as exc:  # noqa: BLE001 (una tarea rota no para las demás; se reintenta en su intervalo)
            _log.exception("Maintenance task %s failed", t.name)
            conn.rollback()
            run.error = (str(exc) or type(exc).__name__)[:200]
        if run.cancel and not run.by_hand:       # el servidor se para o se restaura una copia: se hará entera después
            return None
        _finish(conn, run, cfg)
    finally:
        _release(t.name)
    return run


def _finish(conn: Connection, run: Run, cfg: dict) -> None:
    """Cuándo se hizo y lo que encontró, de una vez (una sola escritura de ``state:maintenance``)."""
    from . import audit  # noqa: PLC0415 (audit declara sus tareas con este módulo)
    finished_at = now_iso()
    with write_lock(conn):
        current = state(conn)
        current[run.task] = finished_at
        if run.figures or run.notes or run.error:
            results = dict(current.get(RESULTS_KEY) or {})
            results[run.task] = {"at": finished_at, **run.result(), "created_by": run.by}
            current[RESULTS_KEY] = results
        _save(conn, current)
    seconds = time.monotonic() - run.started_mono if run.started_mono else 0
    _note_hour(conn, run, seconds, summary_keep_days(cfg))
    if run.figures or run.notes or run.error or run.by_hand:
        runs_repo.add(conn, run.task, run.started_at or finished_at, finished_at, seconds, run.by,
                      run.by_hand, run.result(), max_history_runs(cfg))
    if run.by_hand:
        audit.log(conn, "maintenance_failed" if run.error else "maintenance_ran", None, username=run.by, ip=run.ip,
                  detail=run.detail())
    elif run.error:
        audit.log(conn, "maintenance_failed", None, username=run.by, detail=run.detail())
    else:
        # La programada, como «system»: «info» si cambió algo o encontró algo que mirar; si todo estaba en orden,
        # «debug» (una entrada cada pocos minutos diciendo que no había nada llenaría la auditoría)
        noteworthy = any(f["value"] and f["kind"] != "info" for f in run.figures)
        audit.log(conn, "maintenance_scheduled", None, username=run.by, detail=run.detail(),
                  level="info" if noteworthy else "debug")


def recent_tones(conn: Connection, per: int = 12) -> dict[str, list[str]]:
    """Cómo fueron las últimas ``per`` ejecuciones de cada tarea (ok, warn, bad…), de la más antigua a la más nueva:
    una sola consulta para todas (la vista «Salud» de la página)."""
    out: dict[str, list[str]] = {}
    for row in runs_repo.recent_per_task(conn, per):
        out.setdefault(row["task"], []).append(tone(row["result"]) or "ok")
    return {task: list(reversed(tones)) for task, tones in out.items()}


def history(conn: Connection, task: str, limit: int = 50) -> list[dict]:
    """Las últimas ejecuciones de ``task`` (la más nueva primero) para enseñarlas: cuándo, quién (``created_by``: su nombre
    de entonces, ``system`` la programada; ``created_by_id``: su cuenta), si fue a mano, cuánto tardó y lo que encontró
    (:func:`describe`)."""
    return [_shown(row) for row in runs_repo.recent_of(conn, task, limit)]


def last_runs(conn: Connection, names) -> dict[str, dict]:
    """La última ejecución de cada una de ``names`` (como en :func:`history`), de una vez: tarea → ejecución (las que
    no han pasado nunca no están)."""
    return {row["task"]: _shown(row) for row in runs_repo.last_per_task(conn, names)}


def _shown(row) -> dict:
    """Una ejecución guardada para enseñarla (:func:`history`)."""
    return {"started_at": row["started_at"], "finished_at": row["finished_at"], "duration_seconds": row["duration_seconds"], "created_by": row["created_by"],
            "created_by_id": row["created_by_id"], "by_hand": bool(row["by_hand"]),
            "result": describe(row["result"]) or describe({"notes": []})}


def run_due(conn: Connection, cfg: dict) -> list[str]:
    """Ejecuta las tareas pendientes. Devuelve las que se hicieron (también las que fallaron)."""
    done = []
    current = state(conn)
    now = utcnow()
    for t in tasks():
        if workload.stopping():
            break
        if not t.due(cfg, current.get(t.name), now):     # cada cuánto o a su hora fija (Task.due)
            continue
        if run_task(conn, cfg, t):
            done.append(t.name)
    return done


def to_review(cfg: dict, maint_state: dict) -> list[str]:
    """Las tareas activas cuya última vuelta acabó con avisos o mal, por su nombre (su aviso y el Resumen)."""
    results = (maint_state or {}).get(RESULTS_KEY) or {}
    review = []
    for task in tasks():
        try:
            if task.hours(cfg) and tone(results.get(task.name)) in ("warn", "bad"):
                review.append(str(task.label))
        except Exception:  # noqa: BLE001 (unos ajustes raros no rompen los avisos)
            continue
    return review


@alerts.source("maintenance", order=64)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Lo que pone en naranja *Sistema → Mantenimiento*: el programador parado (solo cuando la web lo sabe:
    ``ctx.scheduler``) y las tareas activas cuya última vuelta acabó con avisos o mal (los servicios cerrados ya
    tienen el suyo, que marca también esta página)."""
    out = []
    if ctx.scheduler is False:
        out.append(alerts.alert("info", "scheduler_stopped", _("The scheduled tasks are not running"),
                                _("Nothing runs by itself in this process: copies, cleanups, the index… Restart the "
                                  "service."), "maintenance", _("See it"), mark=True))
    review = to_review(ctx.cfg, ctx.maint_state)
    if review:
        out.append(alerts.alert("info", "maintenance_review",
                                ngettext("%(num)s task to review", "%(num)s tasks to review", len(review)),
                                ", ".join(review), "maintenance", _("See them"), mark=True))
    return out
