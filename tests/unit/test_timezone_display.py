"""Las fechas de la web, en la zona horaria de StorageWeb (``timezone``): se guardan en UTC y se enseñan en la suya."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from storageweb import i18n
from storageweb.clock import zone_of


def test_dates_are_shown_in_the_zone():
    token, zone = i18n.set_locale("es"), i18n.set_timezone(ZoneInfo("Europe/Madrid"))
    try:
        assert i18n.format_datetime("2026-11-29T02:00:00+00:00") == "29/11/26, 3:00"          # invierno: +1
        assert i18n.format_datetime("2026-07-01T02:00:00+00:00") == "1/7/26, 4:00"            # verano: +2
        assert i18n.format_datetime("2026-11-29T02:00:00") == "29/11/26, 3:00"                # sin zona: UTC
        assert i18n.format_date("2026-11-29T23:30:00+00:00", "short") == "30/11/26"           # ya es el día siguiente
        assert i18n.format_date("2026-11-28", "short") == "28/11/26"                          # solo el día: ese día
    finally:
        i18n.reset_timezone(zone)
        i18n.reset_locale(token)
    assert i18n.format_datetime(datetime(2026, 11, 29, 2, tzinfo=timezone.utc), "short") != ""  # sin fijar: como viene


def test_the_zone_of_the_settings():
    assert str(zone_of({"timezone": "America/Mexico_City"})) == "America/Mexico_City"
    assert zone_of({"timezone": ""}) is not None and zone_of({"timezone": "Marte/Olympus"}) is not None  # la del sistema


def test_the_web_shows_them_in_its_zone(make_app):
    """Una página: la auditoría, con la entrada a las 02:00 UTC enseñada a las 03:00 de Madrid."""
    from storageweb.db.repositories import audit
    from storageweb.web.context import get_db
    from tests.helpers import add_user, login
    app = make_app({"timezone": "Europe/Madrid"})
    add_user(app, "jefa", role="admin")
    with app.app_context():
        get_db().execute("INSERT INTO audit_log (ts, action, level) VALUES ('2026-11-29T02:00:00+00:00', 'hora_prueba', 'info')")
        get_db().commit()
    client = app.test_client()
    login(client, "jefa")
    html = client.get("/admin/settings/audit?action=hora_prueba").get_data(as_text=True)
    cell = html[html.index('title="2026-11-29T02:00:00+00:00"'):]
    assert cell[cell.index(">") + 1:cell.index("</td>")] == "29 nov 2026, 3:00:00"     # en la celda, la de Madrid


def test_parse_iso_reads_what_python_3_9_does_not():
    """Las fechas que llegan de fuera (Microsoft Graph) acaban en «Z» y pueden traer 7 cifras de fracción: antes de
    Python 3.11 ``fromisoformat`` no las lee y el aviso de caducidad de un secreto no salía (``clock.parse_iso``)."""
    from datetime import datetime, timedelta, timezone

    from storageweb.clock import days_until, parse_iso
    utc = timezone.utc
    assert parse_iso("2028-11-13T00:00:00Z") == datetime(2028, 11, 13, tzinfo=utc)
    assert parse_iso("2028-11-13T10:00:00.1234567Z") == datetime(2028, 11, 13, 10, 0, 0, 123456, tzinfo=utc)
    assert parse_iso("2028-11-13T10:00:00.5+01:00") == datetime(2028, 11, 13, 9, 0, 0, 500000, tzinfo=utc)
    assert parse_iso("2028-11-13T10:00:00") == datetime(2028, 11, 13, 10, tzinfo=utc)          # sin zona: UTC
    assert parse_iso("") is None and parse_iso(None) is None and parse_iso("no es una fecha") is None
    soon = (datetime.now(utc) + timedelta(days=10, hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert days_until(soon) == 10
