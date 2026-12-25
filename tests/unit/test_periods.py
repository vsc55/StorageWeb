"""Los periodos de la administración salen de una sola lista (core/periods), y las listas se buscan al escribir."""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from storageweb.core import overview, periods
from storageweb.core.advisories import history
from storageweb.core.audit import page as audit_page
from storageweb.core.blocking import page as blocking_page
from storageweb.core.locations import page as location_page
from storageweb.web.views.settings import integrity

TEMPLATES = Path(__file__).resolve().parents[2] / "src" / "storageweb" / "web" / "templates"


def test_every_page_offers_periods_of_the_common_list_in_its_order():
    order = list(periods.ALL_LABELS)
    for keys in (periods.PERIODS, periods.LONG_PERIODS, overview.PERIODS, history.PERIODS, location_page.PERIODS,
                 integrity.PERIODS, audit_page.SUMMARY_PERIODS, tuple(blocking_page.STATS_PERIOD_DAYS)):
        assert [k for k in order if k in keys] == list(keys), keys
        assert list(periods.labels(keys)) == list(keys)
    assert history.DEFAULT_PERIOD in history.PERIODS and set(periods.PERIOD_DAYS) == set(order) - {"24h", "all"}


def test_the_columns_of_each_period():
    now = datetime(2026, 12, 25, 12, 30, tzinfo=timezone.utc)
    for period, step, count in (("24h", "hour", 24), ("7d", "day", 7), ("30d", "day", 30)):
        frame = periods.frame(period, timezone.utc, now=now)
        assert (frame.step, len(frame.starts)) == (step, count)
        assert frame.place(now.isoformat()) == count - 1 and frame.place((now - timedelta(days=40)).isoformat()) is None


def test_a_list_is_searched_while_typing():
    """Un formulario GET con un buscador que se envía al escribir no enseña su botón: solo sin JavaScript (<noscript>),
    y sus desplegables se envían solos."""
    found = 0
    for path in TEMPLATES.rglob("*.html"):
        for form in re.findall(r"<form method=\"get\".*?</form>|<form class=\"[\w-]+\" method=\"get\".*?</form>", path.read_text(encoding="utf-8"), re.S):
            if 'data-autosubmit="typing"' not in form:
                continue
            found += 1
            bare = re.sub(r"<noscript>.*?</noscript>", "", form, flags=re.S)
            for button in re.findall(r"<button\b[^>]*type=\"submit\"[^>]*>", bare):
                assert "sr-only" in button or " form=" in button, f"{path.name}: {button}"
            for select in re.findall(r"<select\b[^>]*>", bare):
                assert "data-autosubmit" in select, f"{path.name}: {select}"
    assert found >= 8
