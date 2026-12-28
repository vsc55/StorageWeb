"""Los periodos de la administración: una sola lista (:data:`ALL_LABELS`), de la que cada página ofrece los que sus datos
pueden contar, siempre con la misma clave, el mismo nombre y en el mismo orden (:func:`labels`):

- :data:`PERIODS`, los de una pestaña *Ahora*: 24 horas, 7 días, 30 días o todo. Una página con datos de menos tiempo
  quita los que no puede llenar (las pruebas de las ubicaciones se guardan 30 días).
- :data:`LONG_PERIODS`, los de lo que se mira a meses vista (las vulnerabilidades, las estadísticas de una dirección):
  30 días, 6 meses, 1 año o todo.

:func:`frame` dice desde cuándo contar y en qué columnas repartir el gráfico: por horas (24 h), por días (7 y 30 días) y,
con todo, por días o, si hay mucho, por semanas. Las columnas, en la zona horaria de StorageWeb.

Las listas de cada persona (*Recientes*, la papelera, *Mi actividad*) no van por periodos sino por fechas: Hoy, los
últimos 7 o 30 días o cualquiera (``web/forms.date_filter``)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo

from ..clock import iso, parse_iso, utcnow
from ..i18n import _l, _lp

PERIODS = ("24h", "7d", "30d", "all")
LONG_PERIODS = ("30d", "6m", "1y", "all")
ALL_LABELS = {"24h": _l("24 hours"), "7d": _l("7 days"), "30d": _l("30 days"), "6m": _l("6 months"), "1y": _l("1 year"),
              "all": _lp("period", "All")}
DEFAULT_PERIOD = "7d"
PERIOD_DAYS = {"7d": 7, "30d": 30, "6m": 182, "1y": 365}        # «24h» va por horas y «all» no tiene fin
WEEKLY_AFTER_DAYS = 92            # con todo: más días que estos, una columna por semana


@dataclass
class Frame:
    """Un periodo ya resuelto: ``since`` (ISO en UTC, ``None`` = desde siempre), ``step`` (``hour``, ``day`` o
    ``week``) y el comienzo de cada columna (``starts``, en la zona)."""
    period: str
    since: str | None
    step: str
    zone: tzinfo
    starts: list[datetime] = field(default_factory=list)

    def place(self, at: str) -> int | None:
        """La columna de un momento (ISO), o ``None`` si cae fuera."""
        if not self.starts:
            return None
        when = parse_iso(at).astimezone(self.zone)
        first = self.starts[0]
        if self.step == "hour":
            at = int((when.replace(minute=0, second=0, microsecond=0) - first).total_seconds() // 3600)
        else:
            at = (when.date() - first.date()).days // (7 if self.step == "week" else 1)
        return at if 0 <= at < len(self.starts) else None

    def columns(self, counts: list[dict], top: int = 0) -> list[dict]:
        """Las columnas del gráfico apilado (``stacked_column``): ``start``, ``step``, ``parts`` (lo de cada serie),
        ``total`` y ``percent`` (su alto), de ``counts`` (una por columna). ``top``: lo que mide la más alta (sin él, la mayor de
        ellas), si la gráfica enseña además otra cosa."""
        top = top or max((sum(c.values()) for c in counts), default=0) or 1
        return [{"start": s, "step": self.step, "parts": c, "total": sum(c.values()), "percent": round(sum(c.values()) * 100 / top)}
                for s, c in zip(self.starts, counts, strict=True)]


def labels(keys) -> dict:
    """Los periodos ``keys`` con su nombre, en el orden de siempre (los botones: ``period_segments``)."""
    return {key: label for key, label in ALL_LABELS.items() if key in keys}


PERIOD_LABELS = labels(PERIODS)


def pick(period: str | None) -> str:
    """Un periodo válido (el pedido o el de serie)."""
    return period if period in PERIODS else DEFAULT_PERIOD


def frame(period: str, zone: tzinfo, oldest: str | None = None, now: datetime | None = None) -> Frame:
    """El periodo ``period`` en la zona ``zone``. Con todo (``all``), ``oldest`` (ISO) es lo más antiguo que hay: las
    columnas empiezan ese día (sin nada, hoy)."""
    period = pick(period)
    now = (now or utcnow()).astimezone(zone)
    if period == "24h":
        first = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=23)
        return Frame(period, iso(now - timedelta(hours=24)), "hour", zone, [first + timedelta(hours=n) for n in range(24)])
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period in PERIOD_DAYS:
        days = PERIOD_DAYS[period]
        first = today - timedelta(days=days - 1)
        return Frame(period, iso(first), "day", zone, [first + timedelta(days=n) for n in range(days)])
    start = parse_iso(oldest).astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0) if oldest else today
    span = (today - start).days + 1
    if span <= WEEKLY_AFTER_DAYS:
        return Frame(period, None, "day", zone, [start + timedelta(days=n) for n in range(span)])
    start -= timedelta(days=start.weekday())                      # semanas de lunes a domingo
    return Frame(period, None, "week", zone, [start + timedelta(weeks=n) for n in range((today - start).days // 7 + 1)])


def by_day(items: list[dict], zone: tzinfo, now: datetime | None = None) -> list[dict]:
    """Las cronologías por días (*Hoy*, *Ayer*, la fecha) de las pestañas *Ahora* y de *Estado de la seguridad*: cada
    suceso con ``last`` (su fecha ISO), lo más reciente primero → ``[{"day", "today", "yesterday", "items"}]``
    (admin/settings/_timeline.html). ``now``: el «hoy» (de serie, ahora)."""
    today = (now or utcnow()).astimezone(zone).date()
    days: list[dict] = []
    for item in items:
        day = parse_iso(item["last_at"]).astimezone(zone).date()
        if not days or days[-1]["day"] != day:
            days.append({"day": day, "today": day == today, "yesterday": day == today - timedelta(days=1), "items": []})
        days[-1]["items"].append(item)
    return days
