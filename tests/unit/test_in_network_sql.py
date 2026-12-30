"""``db/sql.in_network_sql``: «la IP está en la red» igual que mirándolo fila a fila, pero resuelto en SQL cuando se
puede (IPv4 con prefijo de octetos enteros) y, si no, pasando por Python solo las que pueden estar."""
from __future__ import annotations

import ipaddress

from storageweb.db.connection import connect
from storageweb.db.sql import in_network_sql


def _is_inside(ip: str | None, net: str) -> bool:
    try:
        return ipaddress.ip_address(ip or "") in ipaddress.ip_network(net, strict=False)
    except ValueError:
        return False


def test_it_finds_the_same_as_checking_every_row(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    conn.execute("CREATE TABLE t (ip TEXT)")
    ips = ["127.0.0.1", "127.255.0.9", "10.1.16.4", "10.1.31.255", "10.1.32.0", "10.1.1.5", "192.168.1.20",
           "203.0.113.7", "2001:db8::1", "2001:db9::1", "::1", None, "no es una ip"]
    conn.executemany("INSERT INTO t (ip) VALUES (?)", [(i,) for i in ips])
    for net in ("127.0.0.0/8", "127.0.0.1/32", "10.1.16.0/20", "10.0.0.0/8", "192.168.0.0/16", "203.0.113.0/24",
                "0.0.0.0/0", "2001:db8::/32", "::1/128", "::/0", "10.1.16.4", "basura", "10.1.16.0/33"):
        sql, args = in_network_sql("ip", net)
        fast = {r[0] for r in conn.execute(f"SELECT ip FROM t WHERE {sql}", args)}
        slow = {ip for ip in ips if _is_inside(ip, net)}
        assert fast == slow, net
