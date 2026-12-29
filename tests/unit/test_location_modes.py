"""El estado de las ubicaciones (core/locations/modes): cuándo cuenta, qué dice y cómo cambia las carpetas."""
from datetime import timedelta

import pytest

from storageweb.clock import utcnow, zone_of
from storageweb.core import backends, storage
from storageweb.core.locations import modes
from storageweb.settings.defaults import DEFAULTS
from tests.helpers import L

LOC = {"uid": L("nas"), "label": "NAS", "type": "s3", "bucket": "b", "prefix": "", "access_key": "a", "secret_key": "s"}


def _cfg(tmp_path, **entry):
    return {"data_dir": str(tmp_path), "timezone": "UTC", "trash": {},
            "storage": {**DEFAULTS["storage"], "locations": [LOC], "allowed_folders": []},
            "location_modes": {L("nas"): entry} if entry else {}}


def test_in_force_until_the_return_time(tmp_path):
    soon = (utcnow() + timedelta(hours=1)).isoformat()
    gone = (utcnow() - timedelta(minutes=1)).isoformat()
    assert modes.of(_cfg(tmp_path, mode="maintenance", until=soon), L("nas"))["mode"] == "maintenance"
    assert modes.of(_cfg(tmp_path, mode="maintenance", until=gone), L("nas")) is None       # ya volvió sola
    assert modes.of(_cfg(tmp_path), L("nas")) is None
    entry = {"mode": "maintenance", "note": "Cambio de discos", "until": None}
    assert modes.text(entry, "NAS") == "«NAS» está en mantenimiento: Cambio de discos."


def test_roots_follow_the_state(tmp_path):
    paused = storage.make_root(_cfg(tmp_path, mode="maintenance", message="x"), "d", "D", L("nas"), "docs", key="d")
    assert isinstance(paused["backend"], backends.PausedBackend) and "mantenimiento" in paused["backend"].message
    read_only = storage.make_root(_cfg(tmp_path, mode="read_only"), "d", "D", L("nas"), "docs", read_only=False, key="d")
    assert read_only["read_only"] is True and read_only["location_mode"]["mode"] == "read_only"
    assert not storage.make_root(_cfg(tmp_path), "d", "D", L("nas"), "docs", read_only=False, key="d")["read_only"]


def test_return_time_in_the_zone_of_storageweb(tmp_path):
    cfg = {**_cfg(tmp_path), "timezone": "Europe/Madrid"}
    when = (utcnow() + timedelta(days=2)).replace(second=0, microsecond=0)
    local = when.astimezone(zone_of(cfg)).strftime("%Y-%m-%dT%H:%M")
    assert modes.parse_until(local, cfg) == when.isoformat()
    assert modes.parse_until("", cfg) is None
    with pytest.raises(modes.ModeError):
        modes.parse_until("mañana", cfg)
