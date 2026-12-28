"""Acceso → Carpetas personales (la sección ``homes``) y Acceso → Cuotas (``quotas``): lo que enseñan además de sus
ajustes (la banda, Ahora, las propias, las puestas a mano), de ``core/homes``; «Probar con una persona» es
``?q=`` en Cuotas."""
from __future__ import annotations

from ....core import homes, quota, storage
from ...context import get_db
from ...forms import query_arg


def context(page_key: str, cfg: dict) -> dict:
    """Lo de la página ``page_key`` (homes | quotas) con los ajustes efectivos ``cfg``."""
    if page_key == "homes":
        now = homes.overview(get_db(), cfg)
        first = now["rows"][0]["user"] if now["rows"] else None
        example = ({"username": first["username"], "path": storage.home_path_for({**dict(first), "home_path": None}, cfg)}
                   if first is not None else None)
        return {"homes": now, "homes_only_count": homes.without_shares([r["user"] for r in now["rows"]], cfg),
                "homes_band": homes.homes_band(now), "homes_example": example,
                "quota_sources": homes.SOURCE_LABELS}
    now = homes.quota_overview(get_db(), cfg)
    who = query_arg()
    return {"quotas_now": now, "quotas_band": homes.quotas_band(now), "warn_percent": quota.warn_percent(),
            "quota_query": who, "quota_tried": homes.explain(get_db(), cfg, who) if who else None}
