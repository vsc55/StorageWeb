"""El bloqueo de IPs (core/blocking/, sin Flask): las redes, el bloqueo automático tras los fallos, las direcciones que
nunca se bloquean, el bloqueo a mano y los que caducan."""
from datetime import datetime, timedelta, timezone

import pytest

from storageweb.core import blocking
from storageweb.db.repositories import audit, ip_rules
from storageweb.settings import load_config
from tests.helpers import config_file


@pytest.fixture
def cfg(tmp_path):
    return load_config(config_file(tmp_path, {"data_dir": str(tmp_path / "data"), "security": {
        "ip_ban_threshold": 3, "ip_ban_window_minutes": 10, "ip_ban_minutes": 60}}))


pytestmark = pytest.mark.usefixtures("fresh_ipban")


@pytest.mark.parametrize("text, expected", [("203.0.113.7", "203.0.113.7"), ("10.1.2.3/8", "10.0.0.0/8"),
                                            ("2001:db8::1", "2001:db8::1"), (" 192.168.1.0/24 ", "192.168.1.0/24")])
def test_normalize_network(text, expected):
    assert blocking.normalize_network(text) == expected


def test_normalize_network_invalid():
    with pytest.raises(blocking.IPBanError):
        blocking.normalize_network("no-es-ip")


def test_automatic_ban_after_threshold(db_conn, cfg):
    ip = "203.0.113.7"
    assert not blocking.record_offense(db_conn, cfg, ip, "login_failed")
    assert not blocking.record_offense(db_conn, cfg, ip, "csrf")
    assert blocking.record_offense(db_conn, cfg, ip, "login_failed")         # tercera: bloqueada
    rule = blocking.banned(db_conn, ip)
    assert rule and rule["automatic"] and rule["expires_at"]
    assert blocking.banned(db_conn, "203.0.113.8") is None
    assert [r["action"] for r in audit.recent(db_conn, 5)] == ["ip_banned"]


def test_loopback_allow_list_and_disabled_never_banned(db_conn, cfg):
    for _ in range(5):
        blocking.record_offense(db_conn, cfg, "127.0.0.1", "login_failed")
    assert blocking.banned(db_conn, "127.0.0.1") is None
    blocking.allow(db_conn, "198.51.100.0/24", by="root")
    for _ in range(5):
        blocking.record_offense(db_conn, cfg, "198.51.100.20", "login_failed")
    assert blocking.banned(db_conn, "198.51.100.20") is None
    off = {**cfg, "security": {**cfg["security"], "ip_ban_enabled": False}}
    for _ in range(5):
        blocking.record_offense(db_conn, off, "192.0.2.1", "login_failed")
    assert blocking.banned(db_conn, "192.0.2.1") is None


def test_manual_ban_network_and_self_protection(db_conn):
    with pytest.raises(blocking.IPBanError, match="usando"):
        blocking.ban(db_conn, "192.0.2.0/24", by="root", current_ip="192.0.2.50")
    net = blocking.ban(db_conn, "192.0.2.0/24", by="root", note="pruebas", current_ip="198.51.100.1")
    assert blocking.banned(db_conn, "192.0.2.77")["network"] == net
    blocking.allow(db_conn, "192.0.2.77", by="root")
    assert blocking.banned(db_conn, "192.0.2.77") is None            # la lista de permitidas gana


def test_expired_ban_ignored_and_pruned(db_conn, cfg):
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds")
    ip_rules.add(db_conn, "ban", "203.0.113.9", expires_at=past)
    blocking.invalidate()
    assert blocking.banned(db_conn, "203.0.113.9") is None
    blocking.cleanup(db_conn, cfg)
    assert ip_rules.list_all(db_conn) == []
