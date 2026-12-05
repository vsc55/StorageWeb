"""Mantenimiento: tareas periódicas, retención de la auditoría, compactación y copias automáticas.

Las tareas se declaran con el decorador :func:`task` en el módulo que sabe de cada cosa (aquí las
sesiones, la auditoría y las copias; los bloqueos de IP en ``ipban``…). ``run_due`` ejecuta las que
toquen según su intervalo y apunta cuándo se hizo cada una en el documento ``maintenance_state`` de
la tabla ``settings``. La capa web la llama de vez en cuando en un hilo aparte.
"""
from __future__ import annotations

from contextlib import contextmanager

import inspect
from calendar import monthrange
import logging
import os
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from sqlite3 import Connection

from .. import registry, siem
from . import audit
from . import sessions
from ..db.repositories import maintenance_runs as runs_repo
from . import state as state_core
from ..i18n import N_, _, format_datetime, format_number, format_size, ngettext, _l
from . import backup, offsite
from .alerts import alert, source
from ..clock import file_stamp, iso_ago, iso_from_ts, now_iso, utcnow, zone_of
from ..db.connection import db_size, row_counts, vacuum as compact
from ..settings.checks import schedule_calendar

STATE_KEY = "maintenance_state"
_log = logging.getLogger(__name__)


def backup_dir(cfg: dict) -> Path:
    """Carpeta de las copias (la misma que usa ``storageweb backup`` por defecto)."""
    return Path(cfg["data_dir"]) / "backups"


def state(conn: Connection) -> dict:
    return state_core.get(conn, STATE_KEY) or {}


def _mark(conn: Connection, task: str) -> None:
    _put_state(conn, task, now_iso())


def _put_state(conn: Connection, key: str, value) -> None:
    current = state(conn)
    current[key] = value
    state_core.put(conn, STATE_KEY, current, "system")


def put_state(conn: Connection, key: str, value) -> None:
    """Guarda ``value`` en ``maintenance_state`` (lo leen la página que lo enseña y los avisos del Resumen)."""
    _put_state(conn, key, value)


def db_stats(conn: Connection, database: str) -> dict:
    tables = row_counts(conn, ("users", "audit_log", "sessions", "api_tokens", "ip_rules", "groups"))
    return {"size": db_size(database), "tables": tables, "audit_oldest": audit.oldest_ts(conn)}


def purge_audit(conn: Connection, days: int) -> int:
    """Borra las entradas de auditoría de hace más de ``days`` días."""
    if days <= 0:
        return 0
    return audit.purge_before(conn, iso_ago(days=days))


def vacuum(conn: Connection, database: str) -> tuple[int, int]:
    """Compacta la base de datos. Devuelve (tamaño antes, tamaño después)."""
    before = db_stats(conn, database)["size"]
    compact(conn)
    return before, db_stats(conn, database)["size"]


def list_backups(cfg: dict) -> list[dict]:
    result = []
    for path in reversed(backup.list_backups(backup_dir(cfg))):
        stat = path.stat()
        result.append({"name": path.name, "size": stat.st_size,
                       "created": iso_from_ts(stat.st_mtime)})
    return result


def backup_path(cfg: dict, name: str) -> Path | None:
    """Ruta de una copia por su nombre (solo nombres de copias existentes: nada de rutas)."""
    if os.sep in name or "/" in name or name.startswith("."):
        return None
    path = backup_dir(cfg) / name
    return path if path in backup.list_backups(backup_dir(cfg)) else None


def create_backup(cfg: dict, prune: bool = True) -> Path:
    keep = cfg["maintenance"]["backup_keep"] if prune else None
    return backup.create(cfg, backup_dir(cfg), keep=keep or None)


def backup_made(conn: Connection, cfg: dict, path: Path, actor: str, detail: str, *, ip: str | None = None,
                send: bool = True) -> str | None:
    """Lo que sigue a hacer una copia (la automática, la de la web y la de ``storageweb backup``): apuntarla
    (``backup_created``; ``detail`` dice cuál: auto, web, cli) y, salvo ``send=False``, enviarla fuera del servidor
    si está configurado. ``cfg`` son los ajustes efectivos. Devuelve el error del envío o ``None``."""
    audit.log(conn, "backup_created", path.name, username=actor, ip=ip, detail=detail)
    return send_offsite(conn, cfg, path, actor) if send else None


def send_offsite(conn: Connection, cfg: dict, path: Path, actor: str) -> str | None:
    """Envía la copia ``path`` fuera del servidor, si está configurado (``maintenance.offsite_location``), y
    apunta el resultado (el aviso del *Resumen* y la página de copias lo leen). Devuelve el error o ``None``.
    ``cfg`` son los ajustes efectivos (necesita las ubicaciones)."""
    if not offsite.enabled(cfg):
        return None
    where = offsite.where(cfg)
    try:
        removed = offsite.send(cfg, path)
    except backup.BackupError as exc:
        _log.warning("Could not send the backup %s to %s: %s", path.name, where, exc)
        _put_state(conn, "offsite", {"at": now_iso(), "ok": False, "name": path.name, "error": str(exc)[:300]})
        audit.log(conn, "backup_offsite_failed", path.name, username=actor, detail=f"{where}: {exc}"[:300])
        return str(exc)
    _put_state(conn, "offsite", {"at": now_iso(), "ok": True, "name": path.name, "error": ""})
    audit.log(conn, "backup_offsite", path.name, username=actor,
              detail=where + (f" (-{len(removed)})" if removed else ""))
    return None


# --------------------------------------------------------------------------- restaurar con el servicio en marcha

_restoring = threading.Lock()
RESTORING = threading.Event()   # mientras está puesto, la web responde 503 «en mantenimiento»
SAFETY_PREFIX = "antes-de-restaurar"


def add_backup(cfg: dict, upload: Path, filename: str) -> Path:
    """Guarda una copia subida desde la web (de este u otro servidor) junto a las demás, si es válida."""
    backup.check_restorable(upload)
    stamp = file_stamp()
    name = Path(filename or "").name
    if not backup.is_backup_name(name) or "/" in name or "\\" in name:
        name = f"{backup.PREFIX}subida-{stamp}{backup.SUFFIX}"
    target = backup_dir(cfg) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    n = 1
    while target.exists():
        target = backup_dir(cfg) / name.replace(backup.SUFFIX, f"-{n}{backup.SUFFIX}")
        n += 1
    shutil.copyfile(upload, target)
    os.chmod(target, 0o600)  # contiene hashes de contraseñas y secretos
    return target


def restore_backup(conn_factory: Callable[[], Connection], cfg: dict, name: str, *, actor: str,
                   ip: str | None = None) -> dict:
    """Restaura la copia ``name`` con el servicio en marcha:

    1. pone el servicio en mantenimiento (:data:`RESTORING`: el resto de peticiones reciben 503);
    2. hace antes una copia de lo actual (no se borra en la rotación; queda en la lista para volver atrás);
    3. sustituye la base de datos (``backup.restore_online``) y aplica las migraciones;
    4. cierra todas las sesiones (las de la copia no deben revivir) y anota la restauración en la auditoría.

    ``conn_factory`` abre una conexión nueva (la de la petición puede quedar vieja). Devuelve el manifiesto
    con ``safety`` (el nombre de la copia previa). :class:`backup.BackupError` si no se puede.
    """
    path = backup_path(cfg, name)
    if path is None:
        raise backup.BackupError(_("The backup %(name)s does not exist.", name=name))
    backup.check_restorable(path)
    if not _restoring.acquire(blocking=False):
        raise backup.BackupError(_("Another restore is already in progress."))
    RESTORING.set()
    try:
        named = backup.create(cfg, backup_dir(cfg), keep=None, label=SAFETY_PREFIX)
        manifest = backup.restore_online(cfg, path)
        conn = conn_factory()
        try:
            closed = sessions.delete_all(conn)  # las de la copia no deben revivir
            audit.log(conn, "backup_restored", name, username=actor, ip=ip,
                      detail=f"schema {manifest.get('schema_version')}->{manifest.get('restored_schema_version')}; "
                             f"safety {named.name}; sessions {closed}")
        finally:
            conn.close()
        manifest["safety"] = named.name
        return manifest
    finally:
        RESTORING.clear()
        _restoring.release()


# --------------------------------------------------------------------------- tareas periódicas

@dataclass(frozen=True)
class Task:
    """Una tarea periódica. Cada cuánto, de una de dos formas:

    * ``minutes``: la de serie, que se cambia en *Sistema → Mantenimiento → Programación* (``maintenance.schedule``:
      minutos por tarea, 0 = desactivada); ``needs(cfg)``, si la tarea solo tiene sentido con algo activado (las
      miniaturas, las métricas…), y ``page``, la página de ese ajuste;
    * ``every(cfg)``: las horas salen de un ajuste de otra página (``page``): la copia automática, las
      vulnerabilidades, la revisión del directorio.

    ``setting``: la ruta de ese ajuste (el intervalo de ``every`` o lo que pide ``needs``), o ``fn(cfg)`` que la da;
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
    group: str = "other"        # su tema en la página (access, files, trash, records, monitoring)
    details: str = ""           # la página de la administración donde se ve lo que encontró (clave de web/nav.py)
    audit_links: dict = field(default_factory=dict)   # cifra → la acción de la auditoría que apunta cada caso
    setting: object = ""        # la ruta del ajuste del que depende, o fn(cfg) → ruta

    def setting_path(self, cfg: dict) -> str:
        """La ruta del ajuste del que depende (``""`` si no se sabe)."""
        try:
            return str((self.setting(cfg) if callable(self.setting) else self.setting) or "")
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


def _when(iso: str | None) -> datetime | None:
    """Una fecha guardada (ISO) como ``datetime`` con zona (las de antes sin zona, UTC); ``None`` si no hay."""
    if not iso:
        return None
    try:
        found = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


@dataclass
class Run:
    """Una ejecución de una tarea: lo que va contando mientras (``total``, ``done``, ``current``; ``total`` 0 = no se
    sabe cuánto falta) y lo que encontró: cifras con nombre y tipo (:meth:`figure`) y, si hace falta, una nota
    (:meth:`note`). Los nombres van marcados con ``N_`` y se traducen al enseñarlos (:func:`describe`); las cifras
    van a la auditoría como ``clave=valor``. ``by_hand``: «Ejecutar ahora» (la tarea hace la vuelta entera, sin el
    límite de tiempo de la programada). ``cancel`` lo pone «Cancelar» (solo las ``cancellable``)."""
    task: str
    by: str = "system"
    by_hand: bool = False
    ip: str | None = None
    total: int = 0
    done: int = 0
    current: str = ""
    figures: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    error: str = ""
    cancel: bool = False
    started: str = ""
    t0: float = 0.0

    def step(self, current: str | None = None, done: int = 1) -> None:
        """Uno (o ``done``) más hecho; ``current``: lo que se está haciendo ahora."""
        self.done += done
        if current is not None:
            self.current = current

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
        """Para la auditoría: ``task=… clave=valor …`` (la ventana de la entrada lo separa en campos)."""
        parts = [f"task={self.task}", *(f"{f['key']}={f['value']}" for f in self.figures)]
        if self.error:
            parts.append(f"error={self.error}")
        return " ".join(parts)[:500]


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
    tone = "bad" if total["bad"] or failed else "warn" if total["warn"] else "ok"
    return headline[:1].upper() + headline[1:], tone


def describe_many(done: list) -> dict:
    """Lo que encontraron varias tareas ejecutadas juntas (``done``: ``(nombre, Run)`` en orden): un titular con
    todas sus cifras, ``sub`` (cuántas) y ``tasks``, cada una con su nombre, su titular y su tono."""
    shown = [(label, describe(run.result())) for label, run in done]
    figures = [f for _label, one in shown for f in one["figures"]]
    failed = sum(1 for _label, run in done if run.error)
    headline, tone = _headline(figures, failed)
    if any(one["tone"] == "warn" for _label, one in shown) and tone == "ok":
        tone = "warn"                                   # alguna se canceló
    return {"headline": headline, "tone": tone, "figures": [], "notes": [],
            "sub": ngettext("%(num)s task run", "%(num)s tasks run", len(done)),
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
RESULTS_KEY = "task_results"        # en maintenance_state: lo último que encontró cada tarea


def task(name: str, every: Callable[[dict], float | None] | None = None, order: int = 50, label=None, hint=None,
         cancellable: bool = False, icon: str = "settings", minutes: int | None = None,
         needs: Callable[[dict], bool] | None = None, page: str = "", group: str = "other", details: str = "",
         audit_links: dict | None = None, setting: object = ""):
    """Registra ``fn(conn, cfg)`` o ``fn(conn, cfg, run)`` (:class:`Run`) como tarea periódica. ``name`` es la clave
    en ``maintenance_state`` y en ``maintenance.schedule``; ``label`` y ``hint`` (``_l``), cómo se llama y qué hace,
    para la página de Mantenimiento; ``minutes`` o ``every``, cada cuánto (:class:`Task`)."""
    if (minutes is None) == (every is None):
        raise ValueError(f"{name}: minutes or every, one of them")

    def decorate(fn):
        takes_run = len(inspect.signature(fn).parameters) >= 3
        _TASKS.setdefault(name, Task(name, every, fn, order, label or name, hint or "", takes_run, cancellable, icon,
                                     minutes, needs, page, group, details, dict(audit_links or {}), setting))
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
    (``maintenance_run``), programada (``maintenance_scheduled``, como ``system``), o ``maintenance_failed`` si falló.
    ``None`` si ya estaba en marcha."""
    if not _claim(t.name):
        return None
    run = run or Run(t.name)
    run.started, run.t0 = now_iso(), time.monotonic()
    try:
        try:
            if t.takes_run:
                t.run(conn, cfg, run)
            else:
                t.run(conn, cfg)
        except Exception as exc:  # noqa: BLE001 (una tarea rota no para las demás; se reintenta en su intervalo)
            _log.exception("Maintenance task %s failed", t.name)
            conn.rollback()
            run.error = (str(exc) or type(exc).__name__)[:200]
        _finish(conn, run)
    finally:
        _release(t.name)
    return run


def _finish(conn: Connection, run: Run) -> None:
    """Cuándo se hizo y lo que encontró, de una vez (una sola escritura de ``maintenance_state``)."""
    current = state(conn)
    current[run.task] = now_iso()
    if run.figures or run.notes or run.error:
        results = dict(current.get(RESULTS_KEY) or {})
        results[run.task] = {"at": current[run.task], **run.result(), "by": run.by}
        current[RESULTS_KEY] = results
    state_core.put(conn, STATE_KEY, current, "system")
    if run.figures or run.notes or run.error or run.by_hand:
        runs_repo.add(conn, run.task, run.started or current[run.task], current[run.task],
                      time.monotonic() - run.t0 if run.t0 else 0, run.by, run.by_hand, run.result())
    if run.by_hand:
        audit.log(conn, "maintenance_failed" if run.error else "maintenance_run", None, username=run.by, ip=run.ip,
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
    for row in runs_repo.latest(conn, per):
        shown = describe(row["result"]) or {"tone": "ok"}
        out.setdefault(row["task"], []).append(shown["tone"])
    return {task: list(reversed(tones)) for task, tones in out.items()}


def history(conn: Connection, task: str, limit: int = 50) -> list[dict]:
    """Las últimas ejecuciones de ``task`` (la más nueva primero) para enseñarlas: cuándo, quién (``by``: su nombre
    de entonces, ``system`` la programada; ``by_id``: su cuenta), si fue a mano, cuánto tardó y lo que encontró
    (:func:`describe`)."""
    return [{"started": row["started"], "finished": row["finished"], "seconds": row["seconds"], "by": row["by_user"],
             "by_id": row["by_id"], "by_hand": bool(row["by_hand"]),
             "result": describe(row["result"]) or describe({"notes": []})}
            for row in runs_repo.recent(conn, task, limit)]


def run_due(conn: Connection, cfg: dict) -> list[str]:
    """Ejecuta las tareas pendientes. Devuelve las que se hicieron (también las que fallaron)."""
    done = []
    current = state(conn)
    now = utcnow()
    for t in tasks():
        if not t.due(cfg, current.get(t.name), now):     # cada cuánto o a su hora fija (Task.due)
            continue
        if run_task(conn, cfg, t):
            done.append(t.name)
    return done


@task("cleanup", minutes=60, order=10, icon="logout", group="access", details="sessions",
      label=_l("Close expired sessions"),
      hint=_l("Removes the sessions that went past their lifetime."))
def _close_idle_sessions(conn: Connection, cfg: dict, run: Run) -> None:
    max_hours = cfg["session"].get("max_hours") or 0
    closed = sessions.delete_idle(conn, iso_ago(hours=cfg["session"]["lifetime_hours"]),
                                  iso_ago(hours=max_hours) if max_hours else None)
    run.figure("closed", closed, N_("Expired sessions closed"), "fixed")


@task("audit_purge", minutes=1440, needs=lambda cfg: bool(cfg["maintenance"]["audit_retention_days"]),
      page="audit_settings", setting="maintenance.audit_retention_days", order=20, icon="audit", group="records",
      details="audit",
      audit_links={"removed": "audit_purged"},
      label=_l("Audit retention"),
      hint=_l("Deletes the audit entries older than the retention."))
def _purge_audit(conn: Connection, cfg: dict, run: Run) -> None:
    days = cfg["maintenance"]["audit_retention_days"]
    if not days:
        run.note(N_("The audit retention is off (0 days): nothing is deleted."))
        return
    removed = purge_audit(conn, days)
    if removed:
        audit.log(conn, "audit_purged", None, username=run.by, ip=run.ip, detail=str(removed))
    run.figure("removed", removed, N_("Entries older than %(days)s days deleted"), "fixed", days=days)


# De serie, nunca: dónde y cuántas se guardan es de *Copias de seguridad*; el timer de systemd puede hacerlas en su lugar
@task("backup", minutes=0, order=30, icon="save", group="records", details="backups",
      label=_l("Automatic backup"),
      hint=_l("Makes a backup (and sends it outside the server if set up)."))
def _automatic_backup(conn: Connection, cfg: dict, run: Run) -> None:
    run.current = _("Making the backup")
    try:
        path = create_backup(cfg)
    except Exception as exc:  # noqa: BLE001 (se registra y se reintenta en el siguiente intervalo)
        _log.exception("Automatic backup failed")
        audit.log(conn, "backup_failed", None, username=run.by, ip=run.ip, detail=str(exc)[:200])
        run.error = str(exc)[:200] or type(exc).__name__
        return
    if offsite.enabled(cfg):
        run.current = _("Sending it outside the server")
    error = backup_made(conn, cfg, path, run.by, "web" if run.by_hand else "auto", ip=run.ip)
    size = path.stat().st_size if path.exists() else 0
    run.note(N_("Backup %(name)s made (%(size)s)."), name=path.name, size=format_size(size))
    if error:
        run.figure("offsite_failed", 1, N_("Not sent outside the server: %(error)s"), "bad", error=error[:200])


@source("audit_forward", order=35)
def _audit_forward_failing(ctx):
    """El reenvío de la auditoría al SIEM falla (lo último que se intentó no llegó)."""
    status = siem.FORWARDER.status()
    if not status["active"] or not status["failing"]:
        return []
    return [alert("warn", "audit_forward_failing", _("The audit log is not reaching the SIEM"),
                  status["last_error"], "audit_settings", _("See the settings"), "siem-title")]


@source("offsite_backup", order=31)
def _offsite_failed(ctx):
    last = ctx.maint_state.get("offsite")
    if not offsite.enabled(ctx.cfg) or not isinstance(last, dict) or last.get("ok", True):
        return []
    return [alert("danger", "offsite_failed", _("The last backup could not be sent outside the server"),
                  last.get("error") or "", "backups", _("See the backups"))]


@source("backups", order=30)
def _stale_backups(ctx):
    hours = scheduled_hours(ctx.cfg, "backup")
    if not hours:
        return []
    backups = list_backups(ctx.boot)
    newest = backups[0]["created"] if backups else None
    limit = utcnow() - timedelta(hours=hours * 2 + 1)
    tried = ctx.maint_state.get("backup")  # sin copias y sin intento aún: recién instalado, no es un aviso
    if (newest is None and tried) or (newest is not None and datetime.fromisoformat(newest) < limit):
        return [alert("warn", "backup_stale", _("Automatic backups are not being made"),
                      _("The newest backup is from %(date)s.", date=format_datetime(newest)) if newest
                      else _("There is no backup yet."), "backups", _("See the backups"))]
    return []
