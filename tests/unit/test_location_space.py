"""El espacio de las ubicaciones (core/locations/space): qué se enseña en cada caso, el ritmo, lo que se guarda y el
aviso; y lo que dicen de su espacio WebDAV (cuotas, RFC 4331) y SFTP (statvfs@openssh.com)."""

import pytest
from tests.helpers import L

from storageweb.core.locations import space
from storageweb.core import maintenance
from storageweb.core.backends import webdav
from storageweb.settings.defaults import DEFAULTS
from storageweb.settings.errors import ConfigError
from storageweb.settings.loader import normalize

GB = 1024 ** 3
SMB = {"uid": L("nas"), "label": "NAS", "type": "smb"}


def test_states():
    assert space.view(SMB, None)["state"] == "never"
    assert space.view({**SMB, "type": "s3"}, None)["state"] == "unlimited"       # S3 no tiene límite: ni se mide
    assert space.view({**SMB, "type": "ftp"}, None)["state"] == "not_told"       # FTP no lo dice nunca
    assert space.view(SMB, {"ok": True})["state"] == "silent"                    # el servidor no lo dijo
    failed = space.view(SMB, {"ok": False, "error": "timeout", "last_good": {"total": 10, "free": 5, "at": None}})
    assert failed["state"] == "failed" and failed["error"] == "timeout" and failed["previous"]["free"] == 5


def test_levels_and_parts_of_the_bar():
    got = {"ok": True, "total": 100 * GB, "free": 30 * GB,
           "ours": {"used": 20 * GB, "size_complete": True, "folders": [{"kind": "share", "used": 20 * GB}]}}
    view = space.view(SMB, got)
    assert (view["state"], view["tone"], view["percent"]) == ("ok", "ok", 70)
    assert view["ours_percent"] == 20 and view["others_percent"] == 50 and view["others"] == 50 * GB
    assert space.view(SMB, {**got, "free": 15 * GB})["tone"] == "warn"      # 85 % usado
    assert space.view(SMB, {**got, "free": 6 * GB})["tone"] == "bad"           # menos del 10 % libre
    assert space.view({**SMB, "low_space_percent": 5}, {**got, "free": 6 * GB})["tone"] == "warn"
    assert space.view({**SMB, "low_space_percent": 0}, {**got, "free": 1 * GB})["tone"] == "warn"   # 0 = no avisar


def test_pace_and_when_it_fills():
    history = [{"date": f"2026-11-{d:02d}", "used": (50 + d) * GB} for d in range(20, 28)]
    assert space.rate(history) == pytest.approx(GB)                    # 1 GB al día los últimos 7
    assert space.rate(history[:1]) is None
    view = space.view(SMB, {"ok": True, "total": 100 * GB, "free": 10 * GB, "history": history})
    assert view["days_left"] == 10 and view["full_in"]
    flat = space.view(SMB, {"ok": True, "total": 100 * GB, "free": 10 * GB,
                            "history": [{"date": "2026-11-01", "used": 5}, {"date": "2026-11-02", "used": 5}]})
    assert flat["rate"] == 0 and flat["days_left"] is None


def test_note_keeps_history_last_good_and_ours(db_conn):
    cfg = {"timezone": "UTC", "storage": {"locations": [SMB]}}
    ours = {"used": 3, "size_complete": True, "folders": []}
    space.note(db_conn, cfg, {L("nas"): {"ok": True, "total": 100, "free": 40, "at": "x", "ours": ours}})
    space.note(db_conn, cfg, {L("nas"): {"ok": False, "error": "caído", "at": "y"}, L("borrada"): {"ok": True}})
    got = space.last(maintenance.state(db_conn))
    assert list(got) == [L("nas")]                                        # la que ya no existe, olvidada
    assert got[L("nas")]["last_good"] == {"total": 100, "free": 40, "at": "x"} and got[L("nas")]["ours"] == ours
    assert [h["used"] for h in got[L("nas")]["history"]] == [60]          # un día, una medida (la buena)


def test_alert_when_little_space_is_left():
    from storageweb.core import alerts
    state = {space.SPACE_KEY: {"locations": {L("nas"): {"ok": True, "total": 100 * GB, "free": 5 * GB}}}}
    ctx = alerts.Context({"storage": {"locations": [SMB]}}, {}, state, {}, None)
    found = space._alerts(ctx)
    assert [a["key"] for a in found] == [f"location_space:{L('nas')}"] and found[0]["anchor"] == f"loc-{L('nas')}"
    assert not space._alerts(alerts.Context({"storage": {"locations": [{**SMB, "low_space_percent": 3}]}}, {}, state,
                                            {}, None))


def test_webdav_quota_properties():
    xml = (b'<?xml version="1.0"?><d:multistatus xmlns:d="DAV:"><d:response><d:href>/dav/</d:href><d:propstat><d:prop>'
           b"<d:quota-available-bytes>%d</d:quota-available-bytes><d:quota-used-bytes>%d</d:quota-used-bytes>"
           b"</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response></d:multistatus>")
    assert webdav._parse_quota(xml % (30, 70)) == {"total": 100, "free": 30}
    assert webdav._parse_quota(xml % (-3, 70)) is None                 # Nextcloud sin cuota: no se sabe
    assert webdav._parse_quota(b'<d:multistatus xmlns:d="DAV:"/>') is None


def test_sftp_statvfs(monkeypatch):
    from storageweb.core.backends.sftp import SFTPBackend
    paramiko_sftp = pytest.importorskip("paramiko.sftp")

    class Msg:
        def __init__(self, *values):
            self.values = list(values)

        def get_int64(self):
            return self.values.pop(0)

    class Client:
        reply = (paramiko_sftp.CMD_EXTENDED_REPLY, Msg(4096, 4096, 1000, 300, 250))

        def _request(self, *args):
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply

    backend = SFTPBackend.__new__(SFTPBackend)
    client = Client()
    monkeypatch.setattr(backend, "_sftp", lambda: client, raising=False)
    monkeypatch.setattr(backend, "_p", lambda rel: "/datos", raising=False)
    assert backend.measure_space() == {"total": 4096 * 1000, "free": 4096 * 250}
    client.reply = OSError("Operation unsupported")                    # un servidor sin la extensión
    assert backend.measure_space() is None


def test_the_warning_threshold_is_validated(tmp_path):
    base = {"storage": {"locations": [{**SMB, "host":"nas", "share": "files"}]}}
    cfg = normalize(base, tmp_path / "config.json")
    assert cfg["storage"]["locations"][0]["low_space_percent"] == space.LOW_DEFAULT
    with pytest.raises(ConfigError):
        normalize({"storage": {"locations": [{**base["storage"]["locations"][0], "low_space_percent": 100}]}},
                  tmp_path / "config.json")


def test_measure_reads_the_backend_without_listing(monkeypatch, tmp_path):
    from storageweb.core import backends
    from tests.fakes import FakeSMB
    root = tmp_path / "smb"
    (root / "nas" / "files").mkdir(parents=True)
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "smb", lambda loc: FakeSMB(root))
    monkeypatch.setattr(FakeSMB, "volume", (100, 25))
    backends.clear_cache()
    try:
        loc = {**SMB, "host":"nas", "share": "files", "path": "", "port": 445, "encrypt": True}
        got = space.measure({"data_dir": str(tmp_path), "storage": DEFAULTS["storage"]}, loc)
    finally:
        backends.clear_cache()
    assert got["ok"] and (got["total"], got["free"]) == (100, 25) and got["at"]
