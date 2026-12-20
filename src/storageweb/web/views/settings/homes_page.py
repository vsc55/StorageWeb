"""Acceso → Carpetas personales (la sección ``storage``) y Acceso → Cuotas (``quotas``): lo que enseñan además de sus
ajustes (la banda, Ahora, las propias, las puestas a mano), de ``core/home_folders``; «Probar con una persona» es
``?who=`` en Cuotas."""
from __future__ import annotations

from ....core import home_folders, quota, storage
from ...context import get_db
from ...forms import query_arg


def context(section: str, cfg: dict) -> dict:
    """Lo de la página ``section`` (storage | quotas) con los ajustes efectivos ``cfg``."""
    if section == "storage":
        homes = home_folders.overview(get_db(), cfg)
        first = homes["rows"][0]["user"] if homes["rows"] else None
        example = ({"user": first["username"], "path": storage.home_path_for({**dict(first), "home_path": None}, cfg)}
                   if first is not None else None)
        return {"homes": homes, "homes_band": home_folders.homes_band(homes), "homes_example": example,
                "quota_sources": home_folders.SOURCE_TEXT}
    now = home_folders.quota_overview(get_db(), cfg)
    who = query_arg("who")
    return {"quotas_now": now, "quotas_band": home_folders.quotas_band(now), "warn_percent": quota.warn_percent(),
            "quota_query": who, "quota_tried": home_folders.explain(get_db(), cfg, who) if who else None}
