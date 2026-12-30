"""La tarea de mantenimiento ``monitoring`` (cada 10 minutos mientras las métricas estén activas): lo caro, fuera de la
lectura de ``/metrics``. Calcula lo que ocupa cada carpeta compartida (la caché de ``quota``) y prueba cada ubicación
remota; lo que encuentra queda en memoria para :mod:`.exposition`."""
from __future__ import annotations

import logging
import threading
import time

from ...db.types import Connection
from ...clock import iso_from_ts
from ...i18n import N_, _l
from .. import locations, maintenance, quota, storage
from ..locations import modes as location_modes
from .access import enabled

_log = logging.getLogger(__name__)
_lock = threading.Lock()
_locations: dict[str, dict] = {}   # uid → {"type", "ok", "at", "error"}


def share_roots(cfg: dict) -> list[dict]:
    return [storage.share_root(cfg, s, quota_mb=s.get("quota_mb", 0)) for s in cfg["storage"]["shares"]]


def refresh(cfg: dict, run=None) -> dict:
    """Lo caro, fuera de la lectura: el uso de cada carpeta compartida y el estado de cada ubicación remota.
    ``run`` (``maintenance.Run``) va contando. Devuelve cuántas carpetas, ubicaciones y ubicaciones que responden."""
    roots = share_roots(cfg)
    locs = cfg["storage"].get("locations", [])
    if run is not None:
        run.total = len(roots) + len(locs)
    for root in roots:
        if run is not None:
            run.current_item = str(root.get("label") or root["address"])
        try:
            quota.usage(root)
        except Exception:  # noqa: BLE001 (una carpeta que falla no para las demás)
            _log.exception("Usage of %s could not be measured", root["address"])
        if run is not None:
            run.step()
    found = {}
    for loc in locs:
        if run is not None:
            run.current_item = str(loc.get("label") or loc["uid"])
        if (location_modes.of(cfg, loc["uid"]) or {}).get("mode") == location_modes.MAINTENANCE:
            if run is not None:          # en mantenimiento: ni se conecta (ni cuenta como caída)
                run.step()
            continue
        error = locations.connection_error(cfg, loc)
        if run is not None:
            run.step()
        found[loc["uid"]] = {"type": loc.get("type", ""), "ok": error is None, "at": time.time(), "error": error}
    with _lock:
        _locations.clear()
        _locations.update(found)
    return {"shares": len(roots), "locations": len(found), "answering": sum(1 for f in found.values() if f["ok"])}


@maintenance.task("monitoring_measure", minutes=10, needs=enabled, page="monitoring", field="metrics.enabled", order=60,
                  icon="monitor",
                  topic="monitoring", details_page="locations",
                  label=_l("Monitoring measures"),
                  hint=_l("Measures the shared folders and tests the storage locations for the metrics."))
def _refresh(conn: Connection, cfg: dict, run) -> None:
    done = refresh(cfg, run)
    with _lock:      # la última prueba de cada ubicación, para Almacenamiento externo
        tested = {name: {"ok": got["ok"], "error": got["error"], "ms": None, "at": iso_from_ts(got["at"]), "test_origin": "task"}
                  for name, got in _locations.items()}
    if tested:
        locations.note_tests(conn, tested)
    run.figure("shares", done["shares"], N_("Shared folders measured"))
    run.figure("locations", done["locations"], N_("Storage locations tested"))
    run.figure("down", done["locations"] - done["answering"], N_("Storage locations not answering"), "bad")


def location_states() -> dict[str, dict]:
    with _lock:
        return dict(_locations)


def clear_cache() -> None:
    with _lock:
        _locations.clear()
