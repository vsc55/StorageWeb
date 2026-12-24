"""Lo de la página que se pinta, para ``#sw-debug`` (:func:`page_info`): la sesión y los ajustes de la página con su
origen, la vista y su fichero; los secretos, tapados (por palabras de la clave) y cualquier valor, en JSON.
"""
from __future__ import annotations

import inspect

from flask import current_app, g, request, session

from ... import clock
from .common import _adv_sim, _outbox, _state
from .masking import _masked
from .panel import _pam_status
from .proxies import _proxy_sim
from .recorder import _summary
from .template_marks import _templates_on_disk, counts
from .unmasking import _unmasked_until


def _page_settings() -> list[dict]:
    """En una página de ajustes, cada campo de la página con su valor (los secretos, tapados), su origen y si está
    bloqueado (config.json o el entorno)."""
    if request.endpoint != "settings.page":
        return []
    from ...settings import fields  # noqa: PLC0415
    from ..context import get_db, runtime, settings  # noqa: PLC0415
    page_key = (request.view_args or {}).get("page_key")
    cfg = settings()
    origins = runtime().origins(get_db())
    rows = []
    for path in fields.FIELDS:
        if fields.page_of(path) != page_key:
            continue
        value = cfg
        for part in path.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        rows.append({"path": path, "label": str(fields.label(path)),
                     "value": "••••" if fields.is_secret(path) and value else value,
                     "origin": origins.get(path, "default"), "locked": runtime().lock_of(path) or ""})
    return rows


def _view_source() -> dict | None:
    """El fichero y la línea de la vista de esta página (para abrirla en el editor)."""
    view = current_app.view_functions.get(request.endpoint or "")
    if view is None:
        return None
    view = inspect.unwrap(view)
    try:
        return {"file": inspect.getsourcefile(view), "line": inspect.getsourcelines(view)[1],
                "name": f"{view.__module__}.{view.__qualname__}"}
    except (OSError, TypeError):
        return None


def page_info() -> dict:
    """Lo de esta petición hasta ahora (se pinta la página): para ``#sw-debug``."""
    notes = g.get("sw_dev")
    data = _summary(notes) if notes else {}
    data["session"] = {k: _masked(k, v) for k, v in session.items() if not k.startswith("_")}
    data["settings"] = _page_settings()
    data["view_as_lang"] = session.get("sw_dev_lang")
    data["view_as"] = g.get("sw_dev_as")
    data["view_source"] = _view_source()
    data["template_files"] = _templates_on_disk()
    data["request_id"] = notes["id"] if notes else None
    data["contexts"] = counts(notes["contexts"]) if notes else {}      # las variables, al abrirlas (/_dev/contexts)
    data["profiling"] = bool(notes and notes.get("profiler"))
    data["dev"] = {"capture": _state["capture"], "simulate": dict(_state), "clock_days": clock.offset().days,
                   "proxy": {"on": _proxy_sim["on"], "count": len(_proxy_sim["proxies"]), "behind": _proxy_sim["behind"]},
                   "outbox": len(_outbox), "unmasked_until": _unmasked_until(),
                   "advisories": {"on": _adv_sim["on"], "applied": _adv_sim["saved"] is not None},
                   "pam": _pam_status()["on"], "throttle": _throttle_counts()}
    return data


def _throttle_counts() -> dict:
    """Cuántas direcciones y cuentas frena ahora el límite de intentos (la pestaña Frenos y la píldora, que avisa). Por
    una conexión aparte, de solo lectura: sus consultas no son de la página (no salen en su SQL ni en su cuenta)."""
    from ..context import login_limiter  # noqa: PLC0415
    from .sql_console import _readonly  # noqa: PLC0415
    conn = _readonly()
    try:
        limiter = login_limiter(conn)
        return {"addresses": len(limiter.throttled_addresses()), "accounts": len(limiter.throttled_accounts())}
    finally:
        conn.close()
