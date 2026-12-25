"""Tareas de mantenimiento a una hora (``maintenance.schedule_at``, en la zona ``timezone``): todos los días, unos
días de la semana o del mes, a una o varias horas; cuándo toca de verdad (también tras un parón) y los ajustes."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from storageweb.core import maintenance
from storageweb.settings import ConfigError, load_config
from storageweb.settings.checks import calendar_spec, schedule_calendar

UTC = timezone.utc


def _cfg(task: str, at: str | None, minutes: int = 1440, tz: str = "UTC") -> dict:
    return {"timezone": tz, "maintenance": {"schedule": {task: minutes}, "schedule_at": {task: at} if at else {}}}


def test_the_format():
    assert schedule_calendar("03:00") == {"kind": "daily", "days": [], "times": [(3, 0)]}
    assert schedule_calendar("1,3,5 03:00") == {"kind": "weekly", "days": [1, 3, 5], "times": [(3, 0)]}
    assert schedule_calendar("m15,1 04:30") == {"kind": "monthly", "days": [1, 15], "times": [(4, 30)]}
    assert schedule_calendar("03:00, 15:00")["times"] == [(3, 0), (15, 0)]
    assert schedule_calendar("1,2,3,4,5,6,7 03:00")["kind"] == "daily"         # toda la semana: todos los días
    for bad in ("25:00", "8 03:00", "0 03:00", "m32 03:00", "lunes 03:00", "", "03"):
        assert schedule_calendar(bad) is None, bad
    assert calendar_spec("weekly", [1, 3, 5], ["03:00"]) == "1,3,5 03:00"
    assert calendar_spec("monthly", [1, 15], [(4, 30), (16, 0)]) == "m1,15 04:30,16:00"


def test_the_times_it_runs():
    backup = maintenance.find_task("backup")
    sunday = datetime(2026, 11, 29, tzinfo=UTC)

    def week(at):
        return [s.strftime("%a %H:%M") for s in backup.slots(_cfg("backup", at), sunday, sunday + timedelta(days=7))]

    assert week("03:00") == [f"{d} 03:00" for d in ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")]
    assert week("1,3,5 03:00") == ["Mon 03:00", "Wed 03:00", "Fri 03:00"]
    assert week("7 03:00,15:00") == ["Sun 03:00", "Sun 15:00"]
    # Cada mes: el 31, en febrero va el 28 (el último)
    jan = datetime(2027, 1, 1, tzinfo=UTC)
    month = backup.slots(_cfg("backup", "m31 04:30"), jan, jan + timedelta(days=59))
    assert [s.date().isoformat() for s in month] == ["2027-01-31", "2027-02-28"]
    # De media, para los avisos (que se hagan las copias): 24 h; 56 h (3 por semana)
    assert backup.hours(_cfg("backup", "03:00")) == 24 and backup.hours(_cfg("backup", "1,3,5 03:00")) == 56
    # «Nunca» manda: ni a su hora
    assert backup.calendar(_cfg("backup", "03:00", minutes=0)) is None and backup.hours(_cfg("backup", "03:00", 0)) == 0


def test_in_the_time_zone_of_storageweb():
    backup = maintenance.find_task("backup")
    cfg = _cfg("backup", "03:00", tz="Europe/Madrid")
    day = datetime(2026, 11, 29, tzinfo=UTC)
    assert backup.slots(cfg, day, day + timedelta(days=1))[0].astimezone(UTC).hour == 2      # 03:00 en Madrid (CET)
    summer = datetime(2026, 7, 1, tzinfo=UTC)
    assert backup.slots(cfg, summer, summer + timedelta(days=1))[0].astimezone(UTC).hour == 1  # en verano (CEST)


def test_when_it_is_due():
    backup = maintenance.find_task("backup")
    cfg = _cfg("backup", "03:00")

    def at(h, m=0):
        return datetime(2026, 11, 29, h, m, tzinfo=UTC)

    # Nunca se hizo: espera a su hora (no la de ayer)
    assert not backup.due(cfg, None, at(1)) and backup.next_run(cfg, None, at(1)) == at(3)
    assert backup.due(cfg, None, at(3, 0))
    # Hecha ayer a su hora: hoy, a las 03:00 y no antes; una vez hecha, no otra vez
    yesterday = "2026-11-28T03:00:40+00:00"
    assert not backup.due(cfg, yesterday, at(2, 59)) and backup.due(cfg, yesterday, at(3, 0))
    assert not backup.due(cfg, "2026-11-29T03:00:40+00:00", at(9))
    # El servicio estaba parado a las 03:00: la hace al arrancar
    assert backup.due(cfg, yesterday, at(11))
    # Los lunes, miércoles y viernes: el domingo no, aunque la última fuera el viernes
    weekly = _cfg("backup", "1,3,5 03:00")
    assert not backup.due(weekly, "2026-11-27T03:00:30+00:00", at(12))
    assert backup.next_run(weekly, "2026-11-27T03:00:30+00:00", at(12)) == datetime(2026, 11, 30, 3, tzinfo=UTC)
    # Cada cierto tiempo, como siempre: desde la última vez
    every = _cfg("backup", None)
    assert not backup.due(every, "2026-11-28T12:00:00+00:00", at(11)) and backup.due(every, "2026-11-28T12:00:00+00:00", at(12))


def test_the_settings_are_checked(tmp_path):
    path = tmp_path / "config.json"

    def load(doc):
        path.write_text(json.dumps(doc), encoding="utf-8")
        return load_config(path)

    cfg = load({"timezone": "Europe/Madrid",
                "maintenance": {"schedule_at": {"backup": "03:00", "vulnerability_check": "7 04:30", "link_cleanup": "m1 05:00"}}})
    assert cfg["maintenance"]["schedule_at"]["link_cleanup"] == "m1 05:00"
    assert cfg["timezone"] == "Europe/Madrid" and load({})["timezone"] == "Europe/Madrid"     # de serie
    assert load({"timezone": ""})["timezone"] == ""                              # vacía: la del sistema
    for bad in ({"maintenance": {"schedule_at": {"backup": "25:00"}}}, {"maintenance": {"schedule_at": {"backup": "8 03:00"}}},
                {"maintenance": {"schedule_at": ["03:00"]}}, {"timezone": "Marte/Olympus"}, {"timezone": "../etc"}):
        with pytest.raises(ConfigError):
            load(bad)


def test_the_time_zone_from_the_environment(tmp_path, monkeypatch):
    """Como cualquier ajuste: también con una variable de entorno (Docker, systemd)."""
    monkeypatch.setenv("STORAGEWEB_TIMEZONE", "America/Mexico_City")
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
    assert load_config(path)["timezone"] == "America/Mexico_City"
