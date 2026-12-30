"""«Recientes»: lo último que cada persona abrió, descargó, subió o editó desde la web (tabla ``recent_items``).

- **Qué se apunta** (:func:`note`, lo llama ``web/guards.audit_path``): abrir en el visor, descargar, subir y editar
  un archivo desde la web; no lo de la unidad de red ni lo hecho con un token (la sincronización de VS Code lo
  llenaría), ni las descargas en ZIP ni lo descargado de la papelera.
- **Qué se enseña** (:func:`page`): por páginas y con buscador, solo lo de carpetas de StorageWeb que la persona puede
  abrir ahora y no oculto (``storage.hidden_patterns``). Lo que está en la papelera sale en gris con *Restaurar*; lo eliminado
  para siempre ya no (``core/trash/recent.py``).
- **Al día**: renombrar o mover lo arrastra (:func:`moved`), eliminar para siempre lo quita (:func:`deleted`); como
  los favoritos, en la carpeta personal solo las filas de su dueño.
- **Quitar uno o limpiar la lista** (:func:`remove`, :func:`clear`) es solo de la lista: el archivo y la auditoría no se tocan.
- **Lo antiguo se borra** (tarea diaria *Recientes antiguos*): lo de hace más de ``storage.recent_keep_days`` días
  (``0`` = nunca), en *Mantenimiento → Cuánto se guarda*.
- **Cuatro vistas** (:data:`VIEWS`) sobre lo mismo: por días (:func:`by_day`), por carpeta (:func:`by_folder`), en
  frases (por días, contado) y el calendario del mes (:func:`month`, :func:`calendar`, :func:`day`); todas con el
  buscador y el filtro por acción (``action``: :data:`ACTIONS`).
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta

from ..clock import day_start, iso_ago, local_today, now_iso, tz_offset, zone_of
from ..db.types import Connection
from ..db.repositories import recent as repo
from ..i18n import N_, _, _l, format_date
from ..text import fold
from . import backends, maintenance, storage

times_of = repo.times_of          # cuándo usó la persona cada ruta (columna «Abierto por ti» del explorador)

ACTIONS = ("download", "upload", "edit", "copy")
VIEWS = ("days", "folders", "story", "calendar")    # la página: por días, por carpeta, en frases, calendario


def note(conn: Connection, user, root_key: str, rel: str, action: str) -> None:
    """``user`` acaba de abrir, descargar, subir, editar o crear con una copia ``rel`` en la carpeta de StorageWeb
    ``root_key``."""
    rel = (rel or "").strip("/")
    if user is None or action not in ACTIONS or not rel:
        return
    repo.touch(conn, user["id"], root_key, rel, fold(rel), action, now_iso())


def _actions(action: str) -> tuple[str, ...]:
    """El filtro de la página: una de :data:`ACTIONS` (vacío o cualquier otra cosa: todas)."""
    return (action,) if action in ACTIONS else ()


def count(conn: Connection, user, cfg: dict, query: str = "", action: str = "", dates: tuple = (None, None)) -> int:
    """Cuántos recientes tiene ``user`` en las carpetas que puede abrir ahora (con ``query``: los que casan; con
    ``action``: solo los de esa acción; con ``dates``: solo los de ese rango, :func:`date_range`)."""
    roots = {r["key"] for r in storage.available_roots(user, cfg)}
    return repo.count(conn, user["id"], roots, _queries(query), _actions(action), *dates)


def counts(conn: Connection, user, cfg: dict, query: str = "", dates: tuple = (None, None)) -> dict[str, int]:
    """Cuántos de cada acción (los filtros de la página) y en total (``all``)."""
    roots = {r["key"] for r in storage.available_roots(user, cfg)}
    found = repo.count_by_action(conn, user["id"], roots, _queries(query), *dates)
    return {**{a: found.get(a, 0) for a in ACTIONS}, "all": sum(found.values())}


def _queries(query: str) -> tuple[str, ...]:
    """Lo que se busca: sin acentos ni mayúsculas y, para lo traído de la auditoría al instalar (la migración solo
    sabe pasarlo a minúsculas), también en minúsculas tal cual."""
    query = (query or "").strip()
    return (fold(query), query.lower()) if query else ()


def page(conn: Connection, user, cfg: dict, query: str = "", limit: int = 30, offset: int = 0,
         action: str = "", dates: tuple = (None, None)) -> list[dict]:
    """Un trozo de los recientes de ``user`` (lo más nuevo primero) en las carpetas que puede abrir ahora; ``query``
    busca en la ruta sin mirar acentos ni mayúsculas y ``action`` deja solo una acción. Cada elemento: ``{address (de
    su carpeta), root_key (su clave), root_label, rel, name, parent_rel, last_used_at, action}``."""
    roots = {r["key"]: r for r in storage.available_roots(user, cfg)}
    return _items(cfg, roots, repo.page(conn, user["id"], roots, _queries(query), limit, offset, _actions(action),
                                        *dates))


def _items(cfg: dict, roots: dict, rows) -> list[dict]:
    items = []
    for row in rows:
        if storage.is_hidden(cfg, row["rel"]):
            continue                    # oculto para todos desde que se apuntó: ni se enseña
        # «address», la dirección de su carpeta (los enlaces de la página); «root_key», su clave (lo guardado: quitarlo de la
        # lista, la papelera)
        items.append({"address": roots[row["root_key"]]["address"], "root_key": row["root_key"], "root_label": roots[row["root_key"]]["label"],
                      "rel": row["rel"],
                      "name": backends.name_of(row["rel"]), "parent_rel": backends.parent_rel(row["rel"]),
                      "last_used_at": row["last_used_at"], "action": row["action"]})
    return items


# --------------------------------------------------------------------------- las vistas

def local_day(cfg: dict, at: str) -> date:
    """El día de una fecha guardada (UTC) en la zona horaria de StorageWeb."""
    return datetime.fromisoformat(at).astimezone(zone_of(cfg)).date()


def day_label(day: date, now: date) -> str:
    """«Hoy», «Ayer», el día de la semana en los últimos 7 días («Lunes») o la fecha («28 de noviembre de 2026»)."""
    ago = (now - day).days
    if ago == 0:
        return _("Today")
    if ago == 1:
        return _("Yesterday")
    if 1 < ago < 7:
        return format_date(day.isoformat(), "EEEE").capitalize()
    return format_date(day.isoformat(), "long")


def by_day(cfg: dict, items: list[dict]) -> list[dict]:
    """Los elementos (ya en orden, lo más nuevo primero) en grupos por día: ``{day, label, items}``."""
    now, groups = local_today(cfg), []
    for item in items:
        day = local_day(cfg, item["last_used_at"])
        if not groups or groups[-1]["day"] != day:
            groups.append({"day": day, "label": day_label(day, now), "items": []})
        groups[-1]["items"].append(item)
    return groups


def by_folder(items: list[dict]) -> list[dict]:
    """Los elementos en grupos por carpeta (la que se usó hace menos, primero; dentro, en su orden):
    ``{address, root_label, parent_rel, last_used_at, items}``."""
    groups: dict[tuple[str, str], dict] = {}
    for item in items:
        key = (item["root_key"], item["parent_rel"])
        if key not in groups:
            groups[key] = {"address": item["address"], "root_label": item["root_label"], "parent_rel": item["parent_rel"],
                           "last_used_at": item["last_used_at"], "items": []}
        groups[key]["items"].append(item)
    return list(groups.values())


def month(conn: Connection, user, cfg: dict, first: date, query: str = "", action: str = "") -> dict[str, int]:
    """Cuántos recientes hay cada día del mes que empieza en ``first`` (``{"2026-12-04": 3}``)."""
    after = (first + timedelta(days=32)).replace(day=1)
    roots = {r["key"] for r in storage.available_roots(user, cfg)}
    return repo.per_day(conn, user["id"], roots, day_start(cfg, first), day_start(cfg, after), tz_offset(cfg),
                        _queries(query), _actions(action))


INTENSITIES = (1, 3, 6)          # a partir de cuántos un día sale más oscuro en el calendario (0 = ninguno)


def calendar(first: date, per_day: dict[str, int], selected: date, now: date) -> list[list[dict]]:
    """Las semanas del mes (de lunes a domingo) para pintarlo: cada casilla ``{day, date, count, intensity, selected,
    today}``; las de fuera del mes, ``day`` None."""
    start = first - timedelta(days=first.weekday())
    after = (first + timedelta(days=32)).replace(day=1)
    weeks, cursor = [], start
    while cursor < after:
        week = []
        for _offset in range(7):
            inside = first <= cursor < after
            n = per_day.get(cursor.isoformat(), 0) if inside else 0
            week.append({"day": cursor.day if inside else None, "date": cursor.isoformat(), "count": n,
                         "intensity": sum(1 for limit in INTENSITIES if n >= limit), "selected": inside and cursor == selected,
                         "today": cursor == now})
            cursor += timedelta(days=1)
        weeks.append(week)
    return weeks


def day(conn: Connection, user, cfg: dict, on: date, query: str = "", action: str = "", limit: int = 500) -> list[dict]:
    """Lo de un día (en la zona horaria de StorageWeb), lo más nuevo primero, como :func:`page`."""
    roots = {r["key"]: r for r in storage.available_roots(user, cfg)}
    rows = repo.between(conn, user["id"], roots, day_start(cfg, on), day_start(cfg, on + timedelta(days=1)),
                        _queries(query), _actions(action), limit)
    return _items(cfg, roots, rows)


CHANGED_SLACK = 5          # segundos: subir o editar deja la fecha del archivo casi a la vez que se apunta
STAT_BUDGET_SECONDS = 1.0          # segundos para mirar las fechas en almacenamiento remoto (lo que no da tiempo, sin marca)


def marks(cfg: dict, user, items: list[dict], now_ts: float | None = None) -> None:
    """Pone en cada elemento de :func:`page` su marca (``mark``): ``changed`` si el archivo cambió después de que la
    persona lo usara por última vez (lo que tiene en la mano ya no es lo último) y, si no, ``recent`` si se modificó
    en las últimas ``storage.recent_hours``; y su fecha (``mtime_text``). Mira la fecha de cada uno: en disco local,
    siempre; en almacenamiento remoto, mientras quede :data:`STAT_BUDGET_SECONDS`. Nada con ``recent_hours`` a 0."""
    hours = cfg["storage"].get("recent_hours") or 0
    if not hours or not items:
        return
    now_ts = time.time() if now_ts is None else now_ts
    roots = {r["key"]: r for r in storage.available_roots(user, cfg)}
    deadline = time.monotonic() + STAT_BUDGET_SECONDS
    for item in items:
        root = roots.get(item["root_key"])
        if item.get("trash") or root is None:
            continue
        backend = root["backend"]
        if backend.local_path("") is None and time.monotonic() > deadline:
            continue
        try:
            entry = backend.stat(item["rel"])
        except Exception:  # noqa: BLE001 (una ubicación que no responde: sin marca)
            continue
        if entry is None or entry.is_dir or not entry.mtime:
            continue
        item["mtime_text"] = storage.mtime_text(entry.mtime)
        used = datetime.fromisoformat(item["last_used_at"]).timestamp()
        if entry.mtime > used + CHANGED_SLACK:
            item["mark"] = "changed"
        elif entry.mtime >= now_ts - hours * 3600:
            item["mark"] = "recent"


def remove(conn: Connection, user, root_key: str, rel: str) -> bool:
    return repo.remove(conn, user["id"], root_key, (rel or "").strip("/")) > 0


def remove_many(conn: Connection, user, items) -> int:
    """Quita de la lista de ``user`` varios ``(root_key, rel)`` de una vez."""
    return repo.remove_many(conn, user["id"], items)


def clear(conn: Connection, user) -> int:
    return repo.clear(conn, user["id"])


def moved(conn: Connection, user, root_key: str, rel: str, new_root_key: str, new_rel: str) -> None:
    repo.moved(conn, root_key, rel, new_root_key, new_rel, fold, storage.home_owner(user, root_key, new_root_key))


def deleted(conn: Connection, user, root_key: str, rel: str) -> None:
    """Eliminado para siempre ``rel`` de ``root_key`` (``user``: quien lo hace; en la carpeta personal, su dueño)."""
    repo.deleted(conn, root_key, rel, storage.home_owner(user, root_key))


def purged(conn: Connection, root_key: str, owner_id: int | None, rel: str) -> None:
    """Lo mismo que :func:`deleted` desde la papelera, donde se sabe el dueño de la carpeta personal pero no hay cuenta
    (la limpieza, la comprobación)."""
    repo.deleted(conn, root_key, rel, owner_id if root_key == storage.HOME else None)


KEEP_DAYS = 365                 # lo que se guarda, de serie (storage.recent_keep_days; 0 = siempre)


def keep_days(cfg: dict) -> int:
    """Cuántos días se guarda lo apuntado en «Recientes» (``storage.recent_keep_days``; 0 = siempre)."""
    return int((cfg.get("storage") or {}).get("recent_keep_days", KEEP_DAYS) or 0)


@maintenance.task("recent_cleanup", minutes=1440, order=13, icon="clock", topic="files",
                  needs=lambda cfg: bool(keep_days(cfg)), page="maintenance", field="storage.recent_keep_days",
                  label=_l("Old recent files"),
                  hint=_l("Removes from everyone's Recent what was opened, downloaded, uploaded or edited too long ago "
                          "(the files are not touched)."))
def _cleanup_task(conn: Connection, cfg: dict, run) -> None:
    days = keep_days(cfg)
    removed = repo.delete_before(conn, iso_ago(days=days)) if days else 0
    run.figure("removed", removed, N_("Entries older than %(days)s days removed from Recent"), "fixed", days=days)
