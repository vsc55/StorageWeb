"""Sistema → General (diseño G3): lo que enseñan sus tres tarjetas además de los campos. El nombre, con la muestra de
dónde sale; cada idioma, con unos textos de la web en ese idioma; y la zona horaria, con la hora de allí, cómo se ven
las fechas y la próxima tarea que va a una hora fija (que es lo que mueve cambiarla)."""
from __future__ import annotations

from datetime import timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

from babel import Locale
from babel.core import get_global

from ....clock import utcnow, zone_of
from ....core import maintenance
from ....i18n import (LOCALES, N_, format_date, format_datetime, format_time, get_locale, locale_display_name,
                      reset_timezone, set_timezone, translations)

# Unos textos de la web para ver cómo habla cada idioma (los de siempre: ya están traducidos)
SAMPLES = (N_("Upload files"), N_("Trash"), N_("Recent"))


def _languages() -> list[dict]:
    here = get_locale()
    out = []
    for code in LOCALES:
        words = translations(code)
        out.append({"code": code, "native": locale_display_name(code),
                    "here": Locale.parse(code).get_display_name(here),
                    "samples": [words.gettext(text) for text in SAMPLES]})
    return out


@lru_cache(maxsize=8)
def _zone_names(locale: str) -> tuple[tuple[str, str, str], ...]:
    """Las zonas que se ofrecen (las de «Región/Ciudad» y UTC, sin las antiguas como US/Eastern o Etc/GMT+5), cada una
    con su ciudad y su país en ese idioma (los datos de Babel; la ciudad, si no los tiene, la del propio nombre)."""
    data = Locale.parse(locale)
    cities, countries = data.time_zones, data.territories
    where = get_global("zone_territories")
    out = []
    for name in sorted(available_timezones()):
        region = name.split("/", 1)[0]
        if name != "UTC" and ("/" not in name or region in ("Etc", "SystemV", "US", "Brazil", "Canada", "Chile", "Mexico")):
            continue
        city = (cities.get(name) or {}).get("city") or name.rsplit("/", 1)[-1].replace("_", " ")
        out.append((name, city, countries.get(where.get(name, ""), "")))
    return tuple(out)


@lru_cache(maxsize=1)
def _zone_objects() -> dict[str, ZoneInfo]:
    """Las zonas, cargadas una vez por proceso. ``ZoneInfo`` solo guarda en caché las que algo sigue usando: sin
    esto, cada carga de la página leía del disco el fichero de las ~490 (unos 400 ms en Windows)."""
    return {name: ZoneInfo(name) for name, _city, _country in _zone_names("en")}


def _zones(now) -> list[list]:
    """Para el buscador de la zona horaria (admin/general.js): nombre, ciudad, país y minutos de diferencia con UTC
    ahora (con el horario de verano de hoy)."""
    zones = _zone_objects()
    return [[name, city, country, int(now.astimezone(zones[name]).utcoffset().total_seconds() // 60)]
            for name, city, country in _zone_names(get_locale()) if name in zones]


def _offset(now) -> str:
    raw = now.strftime("%z") or "+0000"
    return f"UTC{raw[:3]}:{raw[3:]}"


def _next_fixed(cfg: dict, now) -> dict | None:
    """La próxima tarea de mantenimiento que va a una hora fija (en la hora del reloj de la zona): su nombre y cuándo."""
    soonest = None
    for task in maintenance.tasks():
        ahead = task.slots(cfg, now, now + timedelta(days=maintenance.LOOKAHEAD_DAYS))
        if ahead and (soonest is None or ahead[0] < soonest[1]):
            soonest = (task, ahead[0])
    if soonest is None:
        return None
    return {"label": str(soonest[0].label), "when": format_datetime(soonest[1])}


def _clock(now, zone) -> dict:
    """La hora de ``zone`` ahora como la enseña la web: la hora, la fecha larga, la diferencia con UTC y una fecha."""
    token = set_timezone(zone)
    try:
        return {"time": format_time(now), "date": format_date(now, "full"), "offset": _offset(now.astimezone(zone)),
                "sample": format_datetime(now)}
    finally:
        reset_timezone(token)


def context(cfg: dict) -> dict:
    now = utcnow()
    system = zone_of({})
    return {"languages": _languages(), "clock": _clock(now, zone_of(cfg)),
            # La del sistema: para cuando se deja el campo vacío (el navegador no sabe cuál es)
            "system_clock": _clock(now, system),
            "next_fixed": _next_fixed(cfg, now), "zones": _zones(now)}
