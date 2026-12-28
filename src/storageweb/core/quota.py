"""Cuotas de espacio de las carpetas (personales y compartidas).

La cuota de una carpeta es ``root["quota_mb"]`` (0 = sin cuota): la personal sale del usuario
(``users.home_quota_mb``), de sus grupos (``quotas.group_quotas``) o de ``quotas.home_quota_mb``; la compartida, de
``storage.shares[].quota_mb``. Avisan a partir del 90 % y, con ``quotas.enforce`` (por defecto), además
**impiden escribir** lo que no quepa: :func:`check` antes de cada subida, copia o traslado a otra carpeta.

El uso se mide sumando lo que hay en la carpeta (todo, también lo oculto: ocupa espacio igual) y se guarda en
memoria. Como hacen otros (Nextcloud, ownCloud), **se lleva la cuenta** de lo que escribe y borra StorageWeb
(:func:`record`: subidas, copias, ediciones por la web, la API y WebDAV) y **se reconcilia en segundo plano**: si
la medida tiene más de lo que dice la tarea ``quota_measure`` (o algo la dejó dudosa, :func:`invalidate`, p. ej. al
borrar una carpeta), se vuelve a medir en un hilo aparte, con más tiempo que en una petición, mientras se sigue
usando la anterior. Así se ve lo que otros cambien directamente en el almacenamiento (otro programa en el mismo
bucket o NAS) sin recorrer nunca una carpeta remota grande mientras alguien espera. Solo la primera medida de una
carpeta desde que arranca el servicio se hace en el momento (acotada a :data:`MAX_SECONDS`; la tarea
``monitoring`` ya mide las compartidas al arrancar): sin ella no se podría aplicar la cuota. Si no da tiempo a
recorrerla entera, el uso es «al menos» lo contado (``size_complete = False``).

La tarea de mantenimiento ``quota_measure`` (*Uso de las cuotas*, cada hora de serie) las vuelve a medir todas a su
hora, empezando por las que llevan más sin medirse, aunque nadie entre; su intervalo es también cuándo una medida se
considera vieja al pedirla (sin la tarea, una hora).
"""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass

from sqlite3 import Connection

from .. import metrics
from ..fsutil import MB
from ..i18n import N_, _, _l, format_age, format_size, ngettext
from . import alerts, backends, maintenance
from ..settings.errors import UserError
from ..clock import iso_from_ts

WARN_PERCENT = 90        # a partir de aquí se avisa (quotas.warn_percent; este, sin ajustes)
MAX_SECONDS = 10.0       # la primera medida, en la petición
MAX_ENTRIES = 500_000
BACKGROUND_SECONDS = 600.0   # las de segundo plano: nadie espera
BACKGROUND_ENTRIES = 10_000_000
BACKGROUND_WORKERS = 2       # recorridos a la vez como mucho


@dataclass
class _Usage:
    measured_mono: float      # time.monotonic() de la medida
    measured_at: float        # time.time() de la medida (para «medido hace X»)
    used: int
    size_complete: bool
    stale: bool = False  # hay que volver a medirla (se usa mientras tanto)


_cache: dict[str, _Usage] = {}
_running: set[str] = set()
_lock = threading.Lock()
_workers = threading.BoundedSemaphore(BACKGROUND_WORKERS)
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
    sobrescribe) deja la carpeta por encima de su cuota. Sin cuota, o si no se aplican, no hace nada."""
    limit = limit_bytes(root)
    if limit <= 0 or not enforced(cfg):
        return
    used, _complete = usage(root)
    if used - max(freed, 0) + max(incoming, 0) > limit:
        metrics.inc("storageweb_quota_rejections_total")
        free = max(limit - used, 0)
        raise QuotaExceeded(_("Not enough quota in «%(folder)s»: %(free)s free of %(limit)s, and this needs "
                              "%(size)s. Free some space or ask an administrator.", folder=root.get("label") or
                              root.get("address"), free=format_size(free), limit=format_size(limit),
                              size=format_size(max(incoming - max(freed, 0), 0))))


def record(root: dict, delta: int) -> None:
    """Se escribieron (o liberaron, si es negativo) ``delta`` bytes: ajusta el uso guardado sin volver a recorrer
    la carpeta. Si no había nada guardado, se calculará cuando haga falta."""
    with _lock:
        hit = _cache.get(_key(root))
        if hit is not None:
            hit.used = max(hit.used + delta, 0)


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
    with _lock:
        hit = _cache.get(_key(root))
    return (hit.used, hit.size_complete) if hit and time.monotonic() - hit.measured_mono < _refresh_seconds * 3 else None


def invalidate(*roots: dict) -> None:
    """Algo cambió en esas carpetas y no se sabe cuánto (borrar una carpeta): se vuelven a medir en segundo plano;
    mientras, vale la medida anterior (por arriba: nunca deja escribir de más)."""
    for root in roots:
        with _lock:
            hit = _cache.get(_key(root))
            if hit is not None:
                hit.stale = True
        if hit is not None:
            _schedule(root)


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _measure(root: dict, seconds: float = MAX_SECONDS, max_entries: int = MAX_ENTRIES) -> tuple[int, bool]:
    return _walk(root["backend"], "", seconds, max_entries, skip=tuple(root.get("quota_skip") or ()))


def _store(root: dict, used: int, size_complete: bool) -> None:
    with _lock:
        _cache[_key(root)] = _Usage(time.monotonic(), time.time(), used, size_complete)


def _schedule(root: dict) -> None:
    """Mide la carpeta en un hilo aparte (una vez a la vez por carpeta)."""
    key = _key(root)
    with _lock:
        if key in _running:
            return
        _running.add(key)

    def work():
        try:
            with _workers:
                used, size_complete = _measure(root, BACKGROUND_SECONDS, BACKGROUND_ENTRIES)
            _store(root, used, size_complete)
        except Exception:  # noqa: BLE001 (se reintentará en la siguiente)
            pass
        finally:
            with _lock:
                _running.discard(key)

    threading.Thread(target=work, name=f"storageweb-quota-{root.get('address')}", daemon=True).start()


def measuring(root: dict) -> bool:
    with _lock:
        return _key(root) in _running


def _walk(backend, start: str, seconds: float = MAX_SECONDS, max_entries: int = MAX_ENTRIES,
          skip: tuple[str, ...] = ()) -> tuple[int, bool]:
    """Lo que ocupa ``start`` con todo lo de dentro. ``skip``: carpetas de la raíz que no cuentan (la papelera)."""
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
        except (backends.BackendError, OSError):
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
    with _lock:
        hit = _cache.get(_key(root))
    if hit is not None and not refresh:
        if hit.stale or time.monotonic() - hit.measured_mono >= _refresh_seconds:
            _schedule(root)
        return hit.used, hit.size_complete
    used, size_complete = _measure(root, *((BACKGROUND_SECONDS, BACKGROUND_ENTRIES) if refresh else ()))
    _store(root, used, size_complete)
    return used, size_complete


def measured_at(root: dict) -> float | None:
    """Cuándo se midió (``time.time()``), o ``None``."""
    with _lock:
        hit = _cache.get(_key(root))
    return hit.measured_at if hit else None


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
        for user in people.list_all(conn, enabled=True):
            mb = storage.home_quota_mb(user, cfg)
            if mb:
                found.append((user["username"], True, location, storage.home_path_for(user, cfg), mb))
    out = []
    for label, home, location_uid, path, mb in found:
        if location_uid in exempt:          # «No cuenta para la cuota»: sus carpetas no tienen
            continue
        root = {"location_uid": location_uid, "path": path, "quota_mb": mb}
        hit = peek(root)
        used, limit = hit[0] if hit else None, limit_bytes(root)
        percent, tone = level(used, limit)
        out.append({"label": label, "home": home, "limit": limit, "used": used, "percent": percent, "tone": tone or "ok"})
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
    except sqlite3.Error:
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
