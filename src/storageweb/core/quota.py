"""Cuotas de espacio de las carpetas (personales y compartidas).

La cuota de una carpeta es ``root["quota_mb"]`` (0 = sin cuota): la personal sale del usuario
(``users.home_quota_mb``), de sus grupos (``quotas.group_quotas``) o de ``quotas.home_quota_mb``; la compartida, de
``storage.shares[].quota_mb``. Avisan a partir del 90 % y, con ``quotas.enforce`` (por defecto), además
**impiden escribir** lo que no quepa. Quien escribe **reserva** el sitio (:func:`reserve`) mientras guarda: mirar si
cabe y apartarlo es un solo paso, así que dos a la vez no entran donde solo cabe uno; al acabar bien, la reserva pasa
al uso, y si falla se devuelve. :func:`check` solo mira, para no empezar en vano.

El uso se mide sumando lo que hay en la carpeta (todo, también lo oculto: ocupa espacio igual) y se guarda
(``quota_ledger.py``: en memoria o, si sirven varios procesos, en lo que comparten). Como hacen otros (Nextcloud,
ownCloud), **se lleva la cuenta** de lo que escribe y borra StorageWeb (las reservas y :func:`record`: por la web, la
API y WebDAV) y **se reconcilia en segundo plano**: si la medida tiene más de lo que dice la tarea ``quota_measure`` (o
algo la dejó dudosa, :func:`invalidate`, p. ej. al borrar una carpeta), se vuelve a medir en un hilo aparte, con más
tiempo que en una petición, mientras se sigue usando la anterior. Así se ve lo que otros cambien directamente en el
almacenamiento (otro programa en el mismo bucket o NAS) sin recorrer nunca una carpeta remota grande mientras alguien
espera. Solo la primera medida de una carpeta desde que arranca el servicio se hace en el momento (acotada a
:data:`MAX_SECONDS`; la tarea ``monitoring`` ya mide las compartidas al arrancar): sin ella no se podría aplicar la
cuota. Si no da tiempo a recorrerla entera, el uso es «al menos» lo contado (``size_complete = False``), y nunca baja
el que ya se sabía. Una ubicación que no responde no se mide: vale lo anterior y se vuelve a probar pasado
:data:`RETRY_SECONDS`.

La tarea de mantenimiento ``quota_measure`` (*Uso de las cuotas*, cada hora de serie) las vuelve a medir todas a su
hora, empezando por las que llevan más sin medirse, aunque nadie entre; su intervalo es también cuándo una medida se
considera vieja al pedirla (sin la tarea, una hora).
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque

from ..db.types import Connection, DatabaseError
from .. import metrics
from ..fsutil import MB
from ..i18n import N_, _, _l, format_age, format_size, ngettext
from . import alerts, backends, maintenance, processes, quota_ledger as ledger
from ..settings.errors import UserError
from ..clock import iso_from_ts

log = logging.getLogger(__name__)

WARN_PERCENT = 90        # a partir de aquí se avisa (quotas.warn_percent; este, sin ajustes)
MAX_SECONDS = 10.0       # la primera medida, en la petición
MAX_ENTRIES = 500_000
BACKGROUND_SECONDS = 600.0   # las de segundo plano: nadie espera
BACKGROUND_ENTRIES = 10_000_000
BACKGROUND_WORKERS = 2       # recorridos a la vez como mucho
RETRY_SECONDS = 60.0         # una carpeta que no se pudo medir, otra vez


_running: set[str] = set()                     # las que esperan o se miden en segundo plano
_queue: deque[dict] = deque()
_workers = 0
_lock = threading.Lock()
_refresh_seconds = 60 * 60.0
_warn_percent = WARN_PERCENT


DEFAULT_REFRESH_MINUTES = 60
TASK_SECONDS = 300.0         # la tarea: como mucho, por vuelta (sigue por las que lleven más sin medirse)


def refresh_minutes(cfg: dict) -> int:
    """Cuándo una medida es vieja: lo que diga la tarea ``quota_measure`` (Programación); si está en *Nunca*, una
    hora (se sigue volviendo a medir al pedirla)."""
    found = maintenance.find_task("quota_measure")
    return (found.interval(cfg) if found else 0) or DEFAULT_REFRESH_MINUTES


def configure(refresh_minutes: int, warn_percent: int = WARN_PERCENT) -> None:
    """``refresh_minutes`` (:func:`refresh_minutes`): cada cuánto se vuelve a medir una carpeta en segundo plano;
    ``quotas.warn_percent``: desde qué porcentaje se avisa."""
    global _refresh_seconds, _warn_percent  # ajustes del proceso
    _refresh_seconds = max(int(refresh_minutes or 0), 1) * 60.0
    _warn_percent = int(warn_percent or WARN_PERCENT)


def warn_percent() -> int:
    """Desde qué porcentaje de la cuota se avisa (``quotas.warn_percent``, aplicado por :func:`configure`)."""
    return _warn_percent


def level(used: int | None, limit: int) -> tuple[int | None, str | None]:
    """El porcentaje de la cuota y su tono (``ok``, ``warn`` desde el aviso, ``bad`` si la pasa), o ``(None, None)`` sin
    medir o sin cuota."""
    if used is None or not limit:
        return None, None
    percent = round(used * 100 / limit)
    return percent, "bad" if used > limit else "warn" if percent >= _warn_percent else "ok"


def _key(root: dict) -> str:
    return str(root.get("quota_key") or f"{root.get('location_uid', '')}:{root.get('path')}")


class QuotaExceeded(UserError):
    """No cabe en la cuota de la carpeta. ``message`` es para la persona (HTTP 507)."""


def limit_bytes(root: dict) -> int:
    return int(root.get("quota_mb") or 0) * MB


def enforced(cfg: dict) -> bool:
    return bool(cfg["quotas"].get("enforce", True))


def check(root: dict, cfg: dict, incoming: int, freed: int = 0) -> None:
    """:class:`QuotaExceeded` si escribir ``incoming`` bytes (liberando ``freed``, p. ej. el archivo que se
    sobrescribe) deja la carpeta por encima de su cuota, con lo que otros están guardando. Sin cuota, si no se aplican
    o si no ocupa más que antes, no hace nada. Solo mira: quien va a escribir, :func:`reserve`."""
    _fit(root, cfg, incoming, freed)


class Reservation:
    """El sitio que alguien tiene apartado en una carpeta mientras guarda (:func:`reserve`)."""

    def __init__(self, root: dict, cfg: dict):
        self._root, self._cfg = root, cfg
        self.id = uuid.uuid4().hex
        self.held = 0                # lo apartado
        self.delta = 0               # lo que cambiará el uso si sale bien
        self.uncertain = False       # no se sabe del todo cuánto era: al acabar se mide otra vez

    def resize(self, incoming: int, freed: int = 0) -> None:
        """Ahora se sabe mejor cuánto es: aparta eso en su lugar. :class:`QuotaExceeded` si no cabe (lo que había
        apartado sigue así hasta que se cierra la reserva)."""
        _fit(self._root, self._cfg, incoming, freed, self)

    def __enter__(self) -> Reservation:
        return self

    def __exit__(self, kind, _exc, _tb) -> None:
        processes.surely(lambda: self._close(kind is None))
        if kind is None and self.uncertain:
            invalidate(self._root)

    def _close(self, saved: bool) -> None:
        with ledger.change(_key(self._root)) as folder:
            folder.held.pop(self.id, None)
            if saved:
                _record(folder, self.delta)


def reserve(root: dict, cfg: dict, incoming: int, freed: int = 0) -> Reservation:
    """Aparta el sitio de lo que se va a guardar, para usarlo con ``with``: dentro se escribe, y al salir se suma al uso
    (o se devuelve, si salió una excepción). :class:`QuotaExceeded` si no cabe, como :func:`check`."""
    reservation = Reservation(root, cfg)
    reservation.resize(incoming, freed)
    return reservation


def _fit(root: dict, cfg: dict, incoming: int, freed: int, reservation: Reservation | None = None) -> None:
    """Mira si cabe y, con ``reservation``, lo aparta: las dos cosas en el mismo paso."""
    growth = max(incoming, 0) - max(freed, 0)
    limit, key = limit_bytes(root), _key(root)
    limited = limit > 0 and growth > 0 and enforced(cfg)
    known = _known(root) if limited else 0          # puede tardar (la primera medida): fuera del candado
    if reservation is None:
        if not limited:
            return
        used = _taken(ledger.look(key), known)
    else:
        with ledger.change(key) as folder:
            used = _taken(folder, known, reservation)
            if not limited or used + growth <= limit:
                reservation.held = folder.held[reservation.id] = max(growth, 0)
                reservation.delta = growth
                return
    if used + growth <= limit:
        return
    metrics.inc("storageweb_quota_rejections_total")
    raise QuotaExceeded(_("Not enough quota in «%(folder)s»: %(free)s free of %(limit)s, and this needs "
                          "%(size)s. Free some space or ask an administrator.", folder=root.get("label") or
                          root.get("address"), free=format_size(max(limit - used, 0)), limit=format_size(limit),
                          size=format_size(growth)))


def _taken(folder: ledger.Folder, known: int, reservation: Reservation | None = None) -> int:
    """Lo que ocupa, con lo que tienen apartado los demás. ``known``: lo que ocupaba al empezar a mirar."""
    used = folder.usage.used if folder.usage is not None else known
    return used + sum(size for each, size in folder.held.items() if reservation is None or each != reservation.id)


def record(root: dict, delta: int) -> None:
    """Se liberaron (negativo) o se escribieron ``delta`` bytes: ajusta el uso guardado sin volver a recorrer la
    carpeta. Si no había nada guardado, se calculará cuando haga falta. Lo que se escribe, con :func:`reserve`."""
    with ledger.change(_key(root)) as folder:
        _record(folder, delta)


def _record(folder: ledger.Folder, delta: int) -> None:
    if folder.usage is not None:
        folder.usage.used = max(folder.usage.used + delta, 0)
    for seen in folder.measures.values():
        seen.added += max(delta, 0)
        seen.removed += max(-delta, 0)


def size_of(backend, rel: str) -> int:
    """Lo que ocupa un archivo o una carpeta (para comprobar la cuota antes de copiarla)."""
    return measure(backend, rel)[0]


def measure(backend, rel: str, seconds: float = MAX_SECONDS, max_entries: int | None = MAX_ENTRIES) -> tuple[int, bool]:
    """``(bytes, si se pudo contar todo)`` de un archivo o una carpeta con todo lo de dentro, como mucho ``seconds``
    y ``max_entries`` (``None``: sin límite de entradas; la papelera termina de medir en segundo plano)."""
    entry = backend.stat(rel)
    if entry is None:
        return 0, True
    if not entry.is_dir:
        return max(int(entry.size or 0), 0), True
    return _walk(backend, rel, seconds=seconds, max_entries=max_entries if max_entries is not None else 1 << 62)


def peek(root: dict) -> tuple[int, bool] | None:
    """El uso guardado, sin recorrer nada (las métricas no pueden esperar a un recorrido)."""
    hit = ledger.look(_key(root)).usage
    return (hit.used, hit.size_complete) if _is_recent(hit) else None


def _is_recent(hit: ledger.Usage | None) -> bool:
    return hit is not None and not hit.unknown and time.monotonic() - hit.measured_mono < _refresh_seconds * 3


def invalidate(*roots: dict) -> None:
    """Algo cambió en esas carpetas y no se sabe cuánto (borrar una carpeta): se vuelven a medir en segundo plano;
    mientras, vale la medida anterior (por arriba: nunca deja escribir de más)."""
    for root in roots:
        with ledger.change(_key(root)) as folder:
            known = folder.usage is not None
            if folder.usage is not None:
                folder.usage.stale = True
            for seen in folder.measures.values():
                seen.doubtful = True
        if known:
            _schedule(root)


def clear_cache() -> None:
    ledger.clear()


def _store(root: dict, used: int, size_complete: bool) -> None:
    with ledger.change(_key(root)) as folder:
        folder.usage = ledger.Usage(time.monotonic(), time.time(), used, size_complete)


def _measure(root: dict, seconds: float = MAX_SECONDS, max_entries: int = MAX_ENTRIES) -> tuple[int, bool]:
    """Mide la carpeta y guarda la medida. Si no responde, la excepción de su almacenamiento: vale lo que se sabía."""
    key, measure_id = _key(root), uuid.uuid4().hex
    with ledger.change(key) as folder:
        folder.measures[measure_id] = ledger.Meanwhile()
    try:
        found = (0, True) if _not_created(root) else _walk(
            root["backend"], "", seconds, max_entries, skip=tuple(root.get("quota_skip") or ()), strict=True)
        with ledger.change(key) as folder:
            hit = folder.usage = _merged(folder.usage, *found, folder.measures.pop(measure_id))
            return hit.used, hit.size_complete
    except (backends.BackendError, OSError):
        with ledger.change(key) as folder:
            now = time.monotonic()
            hit = folder.usage = folder.usage or ledger.Usage(now, time.time(), 0, False, unknown=True)
            hit.stale, hit.retry_mono = True, now + RETRY_SECONDS
        raise
    finally:
        processes.surely(lambda: _end_measure(key, measure_id))


def _end_measure(key: str, measure_id: str) -> None:
    with ledger.change(key) as folder:
        folder.measures.pop(measure_id, None)


def _not_created(root: dict) -> bool:
    """La carpeta todavía no existe (una personal, hasta que su dueño entra). Si antes ocupaba algo, es que ahora no se
    llega a ella (un disco sin montar): eso no es estar vacía."""
    hit = ledger.look(_key(root)).usage
    return not (hit and hit.used) and root["backend"].stat("") is None


def _merged(before: ledger.Usage | None, measured: int, size_complete: bool, seen: ledger.Meanwhile) -> ledger.Usage:
    """La medida nueva con lo que se apuntó mientras se hacía. Lo escrito entonces puede estar contado o no, así que el
    uso está entre ``measured - removed`` y ``measured + added``: si la cuenta que se llevaba cae ahí, es la buena."""
    low, high = max(measured - seen.removed, 0), measured + seen.added
    if before is None or before.unknown:
        used = high
    else:
        used = min(max(before.used, low), high)
        if not size_complete:                      # «al menos» esto: no quita lo que ya se sabía
            used = max(used, before.used)
    return ledger.Usage(time.monotonic(), time.time(), used, size_complete, stale=seen.doubtful)


def _schedule(root: dict) -> None:
    """Mide la carpeta en segundo plano: una vez a la vez cada una, y :data:`BACKGROUND_WORKERS` a la vez."""
    global _workers  # los hilos en marcha
    key = _key(root)
    hit = ledger.look(key).usage
    with _lock:
        if key in _running or (hit is not None and time.monotonic() < hit.retry_mono):
            return
        _running.add(key)
        _queue.append(root)
        if _workers >= BACKGROUND_WORKERS:
            return
        _workers += 1
    threading.Thread(target=_work, name="storageweb-quota", daemon=True).start()


def _work() -> None:
    """Un hilo que mide lo que haya en la cola y termina cuando no queda nada."""
    global _workers  # los hilos en marcha
    while True:
        with _lock:
            if not _queue:
                _workers -= 1
                return
            root = _queue.popleft()
        try:
            if not ledger.look(_key(root)).measures:      # si ya se está midiendo (otro proceso), vale esa
                _measure(root, BACKGROUND_SECONDS, BACKGROUND_ENTRIES)
        except Exception as exc:  # noqa: BLE001 (se reintentará en la siguiente)
            log.info("Could not measure the folder %s: %s", root.get("address"), exc)
        finally:
            with _lock:
                _running.discard(_key(root))


def measuring(root: dict) -> bool:
    with _lock:
        if _key(root) in _running:
            return True
    return bool(ledger.look(_key(root)).measures)


def _walk(backend, start: str, seconds: float = MAX_SECONDS, max_entries: int = MAX_ENTRIES,
          skip: tuple[str, ...] = (), strict: bool = False) -> tuple[int, bool]:
    """Lo que ocupa ``start`` con todo lo de dentro. ``skip``: carpetas de la raíz que no cuentan (la papelera).
    Una carpeta de dentro que no responde deja la cuenta en «al menos»; la que se ha borrado mientras tanto o no se
    puede leer, no. ``strict``: si falla la primera, la excepción."""
    total, entries, size_complete = 0, 0, True
    deadline = time.monotonic() + seconds
    pending = [start]
    while pending:
        if time.monotonic() > deadline or entries >= max_entries:
            size_complete = False
            break
        rel = pending.pop()
        try:
            items = backend.listdir(rel)
        except (backends.BackendError, OSError) as exc:
            if strict and rel == start:
                raise
            if not isinstance(exc, (FileNotFoundError, PermissionError)):
                size_complete = False
            continue
        for entry in items:
            entries += 1
            if not backends.is_safe_name(entry.name):
                continue
            if not rel and entry.name in skip:
                continue
            if entry.is_dir:
                pending.append(backends.join_rel(rel, entry.name))
            else:
                total += max(int(entry.size or 0), 0)
    return total, size_complete


def usage(root: dict, *, refresh: bool = False) -> tuple[int, bool]:
    """(bytes usados, si se ha podido contar todo). La medida guardada; si es vieja o dudosa, se vuelve a medir
    en segundo plano y se devuelve la que hay. ``refresh``: medir ya (la tarea ``monitoring``, en su hilo)."""
    hit = ledger.look(_key(root)).usage
    if hit is not None and not refresh:
        if hit.stale or time.monotonic() - hit.measured_mono >= _refresh_seconds:
            _schedule(root)
        return hit.used, hit.size_complete
    if refresh:
        return _measure(root, BACKGROUND_SECONDS, BACKGROUND_ENTRIES)
    return _first(root)


def _first(root: dict) -> tuple[int, bool]:
    """La primera medida, en el momento. Si el almacenamiento no responde, lo apuntado hasta ahora («al menos»)."""
    try:
        return _measure(root)
    except (backends.BackendError, OSError):
        hit = ledger.look(_key(root)).usage
        return (hit.used if hit else 0), False


def _known(root: dict) -> int:
    """Lo que ocupa, para decidir si algo cabe: si aún no se ha podido medir, se prueba ahora."""
    hit = ledger.look(_key(root)).usage
    return (_first(root) if hit is not None and hit.unknown else usage(root))[0]


def measured_at(root: dict) -> float | None:
    """Cuándo se midió (``time.time()``), o ``None``."""
    hit = ledger.look(_key(root)).usage
    return hit.measured_at if hit and not hit.unknown else None


def status(root: dict) -> dict | None:
    """La cuota de una carpeta lista para mostrar, o ``None`` si no tiene:
    ``{used, limit, percent, tone (ok|warn|bad), used_text, limit_text, size_complete}``."""
    limit = limit_bytes(root)
    if limit <= 0:
        return None
    used, size_complete = usage(root)
    percent, tone = level(used, limit)
    at = measured_at(root)
    return {"used": used, "limit": limit, "percent": percent, "tone": tone, "size_complete": size_complete,
            "used_text": format_size(used), "limit_text": format_size(limit), "measuring": measuring(root),
            "measured_at": iso_from_ts(at) if at else None,
            "measured_text": format_age(time.time() - at) if at else ""}


# --------------------------------------------------------------------------- todas a la vez

def levels(conn: Connection, cfg: dict, memo: dict | None = None) -> list[dict]:
    """Las carpetas con cuota, de más llena a menos, con lo que se midió por última vez: ``label``, ``home`` (si es la
    personal de alguien), ``limit``, ``used`` (``None`` sin medir), ``percent`` y ``tone`` (:func:`level`). Es para el
    Resumen y los avisos, que se calculan en cada página: no mide nada ni prepara el acceso a cada carpeta
    (:func:`quota_roots`, unos 2 ms por persona). ``memo``: lo ya calculado en esta petición."""
    if memo is not None and "quota_levels" in memo:
        return memo["quota_levels"]
    from . import people  # noqa: PLC0415 (people importa storage, que importa de aquí)
    from . import storage  # noqa: PLC0415 (importa de aquí)
    exempt = {loc["uid"] for loc in cfg["storage"].get("locations") or [] if loc.get("quota_exempt")}
    found = [(s.get("label") or s["address"], False, s.get("location_uid", ""), s["path"], s["quota_mb"])
             for s in cfg["storage"]["shares"] if s.get("quota_mb")]
    location = cfg["storage"].get("home_location", "")
    if storage.homes_enabled(cfg) and location not in exempt:
        for user in people.active(conn, memo):
            mb = storage.home_quota_mb(user, cfg)
            if mb:
                found.append((user["username"], True, location, storage.home_path_for(user, cfg), mb))
    out, usages = [], ledger.usages()
    for label, home, location_uid, path, mb in found:
        if location_uid in exempt:          # «No cuenta para la cuota»: sus carpetas no tienen
            continue
        root = {"location_uid": location_uid, "path": path, "quota_mb": mb}
        hit = usages.get(_key(root))
        used, limit = hit.used if hit and _is_recent(hit) else None, limit_bytes(root)
        percent, tone = level(used, limit)
        out.append({"label": label, "home": home, "limit": limit, "used": used, "percent": percent,
                    "tone": tone or "ok"})
    out.sort(key=lambda r: -(r["percent"] if r["percent"] is not None else -1))
    if memo is not None:
        memo["quota_levels"] = out
    return out


ALERT_SHOWN = 3              # las que dice el aviso por su nombre; el resto, con cuántas más


@alerts.source("quotas", order=65)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Las carpetas que pasan de su cuota (aviso) y las que pasan solo del aviso (informativo con punto): lo que pone
    en rojo o en naranja las bandas de *Cuotas*, *Carpetas personales* y *Carpetas compartidas*."""
    if not ctx.cfg.get("database") or "storage" not in ctx.cfg:
        return []
    try:
        with ctx.database() as conn:
            rows = levels(conn, ctx.cfg, ctx.memo)
    except DatabaseError:
        return []
    out = []
    for tone, key, title in (("bad", "quota_over", _("Some folder is over its quota")),
                             ("warn", "quota_near", _("Some folder is close to its quota"))):
        found = [r for r in rows if r["tone"] == tone]
        if not found:
            continue
        detail = ", ".join(f"{r['label']} ({r['percent']} %)" for r in found[:ALERT_SHOWN])
        if len(found) > ALERT_SHOWN:
            detail += " " + ngettext("and %(num)s more", "and %(num)s more", len(found) - ALERT_SHOWN)
        also = [page for page, home in (("homes", True), ("shares", False)) if any(r["home"] is home for r in found)]
        out.append(alerts.alert("warn" if tone == "bad" else "info", key, title, detail, "quotas", _("See them"),
                                "q-over-title", mark=True, also=also))
    return out


# --------------------------------------------------------------------------- la tarea

def quota_roots(conn: Connection, cfg: dict) -> list[dict]:
    """Las carpetas con cuota: las compartidas y, si hay personales, las de las cuentas habilitadas que la tienen."""
    from . import people  # noqa: PLC0415 (people importa storage, que importa de aquí)
    from . import storage  # noqa: PLC0415 (importa de aquí)
    roots = [storage.share_root(cfg, s, quota_mb=s.get("quota_mb", 0)) for s in cfg["storage"]["shares"]
             if s.get("quota_mb")]
    for user in people.list_all(conn, enabled=True) if storage.homes_enabled(cfg) else ():
        mb = storage.home_quota_mb(user, cfg)
        if mb:
            roots.append(storage.make_root(cfg, storage.HOME, user["username"], cfg["storage"].get("home_location", ""),
                                           storage.home_path_for(user, cfg), key=storage.HOME, quota_mb=mb))
    return [r for r in roots if limit_bytes(r) > 0]    # las de una ubicación que no cuenta, sin cuota


@maintenance.task("quota_measure", minutes=DEFAULT_REFRESH_MINUTES, page="quotas", order=62, icon="package",
                  topic="files", details_page="quotas",
                  label=_l("Quota usage"),
                  hint=_l("Measures again how much each folder with a quota uses, to pick up what others change "
                          "directly in the storage."))
def _measure_task(conn: Connection, cfg: dict, run) -> None:
    """La tarea que mide lo que ocupan las carpetas con cuota, primero las que llevan más sin medirse. La programada
    para a los ``TASK_SECONDS``; a mano, las mide todas. Avisa a quien tiene su carpeta personal casi llena."""
    roots = quota_roots(conn, cfg)
    roots.sort(key=lambda r: measured_at(r) or 0)       # primero las que llevan más sin medirse (o nunca)
    run.total = len(roots)
    deadline = time.monotonic() + (float("inf") if run.by_hand else TASK_SECONDS)
    measured = incomplete = near = over = 0
    for root in roots:
        if run.cancel or time.monotonic() > deadline:
            break
        run.step(str(root.get("label") or root["address"]))
        try:
            used, size_complete = usage(root, refresh=True)
        except Exception:  # noqa: BLE001 (una carpeta que no responde no para las demás)
            continue
        measured += 1
        incomplete += 0 if size_complete else 1
        limit = limit_bytes(root)
        if used > limit:
            over += 1
        elif used * 100 >= limit * _warn_percent:
            near += 1
        if root["address"] == "home" and used * 100 >= limit * _warn_percent:
            from .notifications.tasks import quota_near  # noqa: PLC0415 (notify importa medio core)
            quota_near(conn, str(root["label"]), used, limit)   # a su dueño, si lo quiere (como mucho, una vez a la semana)
    run.figure("measured", measured, N_("Folders with a quota measured"))
    run.figure("pending", len(roots) - measured, N_("Left for the next time"))
    run.figure("incomplete", incomplete, N_("Too big to count whole (at least the measure)"))
    run.figure("near", near, N_("Close to their quota"), "warn")
    run.figure("over", over, N_("Over their quota"), "warn")
