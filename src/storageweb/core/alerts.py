"""Avisos para los administradores: lo que necesita atención (Resumen y globo de la barra lateral).

Cada módulo de ``core`` aporta los suyos con el decorador :func:`source` (las copias en
``maintenance``, las carpetas en ``shares``, la red en ``network``, los métodos de inicio de sesión en
``auth``, que pregunta a cada proveedor); :func:`collect` los reúne sin saber de qué tratan.

Cada aviso dice en qué página se resuelve (``page``, una clave de ``web/nav.py``) para que la web
pueda enlazarlo. ``tone`` es ``bad``, ``warn`` o ``info``; los ``info`` no cuentan en el globo.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from .. import registry
from ..db.types import Connection
from ..db.connection import connect
from ..i18n import _, ngettext

TONE_RANK = {"bad": 0, "warn": 1, "info": 2}


@dataclass(frozen=True)
class Context:
    """Lo que necesitan las fuentes de avisos.

    ``cfg`` son los ajustes efectivos, ``boot`` los de arranque, ``maint_state`` lo que guarda
    ``maintenance.state`` (cuándo se intentó cada tarea), ``locked`` los campos fijados fuera de la
    web (``RuntimeSettings.locked()``), ``network`` el diagnóstico de la petición (``core.network``) y ``conn`` la
    conexión de quien los pide (la de la petición), si la tiene: las fuentes que leen la base de datos la usan con
    :meth:`database` (antes cada una abría la suya en cada página).
    """
    cfg: dict
    boot: dict
    maint_state: dict
    locked: dict
    network: dict | None
    conn: Connection | None = None
    scheduler: bool | None = None       # si el programador de tareas está en marcha (lo sabe la web; None = no se sabe)
    # Lo ya calculado en esta petición, compartido con la página (la web pasa el suyo): una fuente que necesita lo
    # mismo que una página no lo vuelve a calcular (p. ej. ``server_folders.overview``)
    memo: dict | None = None

    @contextmanager
    def database(self) -> Iterator[Connection]:
        """La conexión de quien pide los avisos o, sin ella, una propia que se cierra al acabar."""
        if self.conn is not None:
            yield self.conn
            return
        conn = connect(self.cfg["database"])
        try:
            yield conn
        finally:
            conn.close()


Source = Callable[[Context], Iterable[dict]]
_SOURCES: list[tuple[int, str, Source]] = []


def source(name: str, order: int = 50) -> Callable[[Source], Source]:
    """Registra una función que devuelve avisos (``alert(...)``) a partir del :class:`Context`."""
    def decorate(fn: Source) -> Source:
        if all(existing != name for _o, existing, _f in _SOURCES):
            _SOURCES.append((order, name, fn))
            _SOURCES.sort(key=lambda item: (item[0], item[1]))
        return fn
    return decorate


def alert(tone: str, key: str, title: str, detail: str, page: str, action_label: str, anchor: str = "",
          mark: bool = False, also: Iterable[str] = ()) -> dict:
    """Un aviso. ``mark``: uno informativo que pone, aun así, un punto (ámbar) en su página del menú de la zona: hay
    algo que hacer allí aunque no sea urgente (los de aviso o peligro lo ponen siempre, en rojo). ``also``: otras
    páginas que enseñan lo mismo (su banda o una pestaña) y llevan también el punto; el enlace va a ``page``."""
    if tone not in TONE_RANK:
        raise ValueError(tone)
    return {"tone": tone, "key": key, "title": title, "detail": detail, "page": page, "action_label": action_label,
            "anchor": anchor, "mark": bool(mark), "also": tuple(also)}


def collect(cfg: dict, boot: dict, maint_state: dict, locked: dict | None = None,
            network: dict | None = None, conn: Connection | None = None, scheduler: bool | None = None,
            memo: dict | None = None) -> list[dict]:
    """Avisos actuales, del más grave al menos (``conn``: la conexión que usarán las fuentes, si se tiene;
    ``scheduler``: si el programador está en marcha, cuando quien pregunta lo sabe; ``memo``: lo calculado ya en esta
    petición)."""
    registry.import_submodules("storageweb.core")  # las fuentes se registran al importar su módulo
    ctx = Context(cfg, boot, maint_state, locked or {}, network, conn, scheduler, memo)
    alerts: list[dict] = []
    for _order, _name, fn in _SOURCES:
        alerts.extend(fn(ctx))
    return sorted(alerts, key=lambda a: TONE_RANK[a["tone"]])


def count(alerts: list[dict]) -> int:
    return sum(1 for a in alerts if a["tone"] != "info")


# --------------------------------------------------------------------------- posponer (vista «Pendientes»)

SNOOZE_DAYS = (1, 7, 30)


def snoozable(alert_row: dict) -> bool:
    """Lo urgente no se pospone: un aviso ``bad`` sale hasta que se resuelve."""
    return alert_row["tone"] != "bad"


def split_snoozed(found: list[dict], snoozed: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """(los que se ven, los pospuestos con ``until``) según las claves pospuestas de un administrador."""
    shown, later = [], []
    for a in found:
        if snoozable(a) and a["key"] in snoozed:
            later.append({**a, "until": snoozed[a["key"]]})
        else:
            shown.append(a)
    return shown, later


def snooze(conn, user_id: int, key: str, days: int) -> str:
    """Pospone el aviso ``key`` para ``user_id`` ``days`` días (uno de :data:`SNOOZE_DAYS`). Devuelve hasta cuándo."""
    from ..clock import iso_in  # noqa: PLC0415
    from ..db.repositories import alert_snoozes  # noqa: PLC0415
    if days not in SNOOZE_DAYS:
        raise ValueError(days)
    until = iso_in(days=days)
    alert_snoozes.put(conn, user_id, key, until)
    return until


def snoozed(conn, user_id: int) -> dict[str, str]:
    from ..clock import now_iso  # noqa: PLC0415
    from ..db.repositories import alert_snoozes  # noqa: PLC0415
    return alert_snoozes.active(conn, user_id, now_iso())


def wake(conn, user_id: int, key: str) -> bool:
    from ..db.repositories import alert_snoozes  # noqa: PLC0415
    return alert_snoozes.delete(conn, user_id, key)


@source("locked", order=90)
def _locked(ctx: Context):
    """Ajustes fijados en config.json o en el entorno (no se pueden cambiar desde la web)."""
    if not ctx.locked:
        return []
    files = sum(1 for origin in ctx.locked.values() if origin == "file")
    envs = len(ctx.locked) - files
    parts = []
    if files:
        parts.append(ngettext("%(num)s in config.json", "%(num)s in config.json", files))
    if envs:
        parts.append(ngettext("%(num)s in environment variables", "%(num)s in environment variables", envs))
    return [alert("info", "locked", ngettext("%(num)s setting is locked", "%(num)s settings are locked",
                                             len(ctx.locked)),
                  " · ".join(parts), "about", _("See which ones"), "layers-title")]
