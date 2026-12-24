"""Bloqueo de IPs (core/blocking) con direcciones IPv4 vistas como IPv6 («::ffff:a.b.c.d»): las da un servidor que
escucha en «::» con doble pila (Linux, bindv6only=0). ``TrustedProxyFix`` ya las trata como IPv4; ``ipban`` no."""
import pytest

from storageweb.core import blocking
from storageweb.web.context import get_db

from tests.helpers import add_user

V4 = "203.0.113.7"
MAPPED = f"::ffff:{V4}"


def _ban(app, network=V4):
    with app.app_context():
        blocking.ban(get_db(), network, by="root")
    blocking.invalidate()


def test_plain_ipv4_ban_blocks(app):
    _ban(app)
    resp = app.test_client().get("/login", environ_base={"REMOTE_ADDR": V4})
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "ip_banned"


def test_loopback_never_auto_banned(make_app):
    app = make_app({"security": {"ip_ban_enabled": True, "ip_ban_threshold": 2}})
    with app.app_context():
        for _ in range(5):
            assert not blocking.record_offense(get_db(), app.config["SW"] | {"security": {**app.config["SW"]["security"],
                                     "ip_ban_enabled": True, "ip_ban_threshold": 2,
                                     "ip_ban_window_minutes": 10, "ip_ban_minutes": 10}}, "127.0.0.1", "login_failed")


def _two_failures(make_app, addrs):
    app = make_app({"security": {"ip_ban_enabled": True, "ip_ban_threshold": 2, "ip_ban_window_minutes": 10,
                                 "ip_ban_minutes": 10}})
    add_user(app, "ana")
    client = app.test_client()
    from tests.helpers import get_csrf
    for addr in addrs:
        token = get_csrf(client)
        client.post("/login", data={"username": "ana", "password": "mala-mala-mala", "_csrf": token},
                    environ_base={"REMOTE_ADDR": addr})
    blocking.invalidate()
    return client


def test_two_failures_ban_plain_ipv4(make_app):
    """Control: dos fallos desde la misma IPv4 con umbral 2 → bloqueada."""
    client = _two_failures(make_app, (V4, V4))
    assert client.get("/login", environ_base={"REMOTE_ADDR": V4}).status_code == 403


def test_ipv4_mapped_address_is_still_banned(app):
    _ban(app)
    resp = app.test_client().get("/login", environ_base={"REMOTE_ADDR": MAPPED})
    assert resp.status_code == 403, resp.status_code


def test_ipv4_mapped_offenses_count_with_ipv4(make_app):
    client = _two_failures(make_app, (V4, MAPPED))
    assert client.get("/login", environ_base={"REMOTE_ADDR": V4}).status_code == 403
