"""El límite de intentos de inicio de sesión (core/throttle.py): por IP, por cuenta con esperas que crecen hasta
bloquearla, lo que pasa al acertar, y que se guarda en la base de datos (un reinicio no lo olvida)."""
from storageweb.core import throttle
from storageweb.core.throttle import LoginThrottle


def test_login_throttle(monkeypatch, db_conn):
    now = [1000.0]
    monkeypatch.setattr(throttle, "_now", lambda: now[0])
    t = LoginThrottle(db_conn, ip_max_failures=3, block_seconds=60)
    for _ in range(3):
        assert not t.is_blocked("1.1.1.1", "ana")
        t.record_failure("1.1.1.1", "ana")
    assert t.wait("1.1.1.1", "otro") == 60       # la IP, bloqueada (con cualquier cuenta)
    assert t.is_blocked("2.2.2.2", "ANA")        # la cuenta desde otra IP: aún esperando (no bloqueada)
    assert t.wait("2.2.2.2", "ANA") == 1
    assert not t.is_blocked("2.2.2.2", "otro")
    now[0] += 61
    assert not t.is_blocked("1.1.1.1", "ana")


def test_account_waits_longer_then_locks(monkeypatch, db_conn):
    """Por cuenta, desde muchas IPs: los dos primeros fallos libres, luego cada uno espera el doble (hasta un minuto)
    y al llegar al límite, bloqueo. Así nadie deja fuera a una persona con cinco contraseñas malas."""
    now = [1000.0]
    monkeypatch.setattr(throttle, "_now", lambda: now[0])
    t = LoginThrottle(db_conn, ip_max_failures=1000, block_seconds=900, account_max_failures=8)
    waits = []
    for i in range(8):
        assert t.wait(f"10.0.0.{i}", "ana") == 0
        t.record_failure(f"10.0.0.{i}", "ana")
        waits.append(t.wait("10.9.9.9", "ANA"))
        now[0] += waits[-1] if i < 7 else 0
    assert waits[:7] == [0, 0, 1, 2, 4, 8, 16]
    assert 800 < waits[7] <= 900                 # el octavo: bloqueada lo que queda del cuarto de hora
    assert t.account_delay(30) == t.account_max_wait_seconds == 60
    # Configurable: sin fallos libres y como mucho 10 s entre intentos
    t.configure(1000, 900, 8, account_free_failures=0, account_max_wait_seconds=10)
    assert [t.account_delay(n) for n in range(1, 7)] == [1, 2, 4, 8, 10, 10]
    t.configure(1000, 900, 8)                    # otra vez los de serie
    now[0] += 900
    assert t.wait("10.9.9.9", "ana") == 0
    # Acertar borra la espera de la cuenta
    t.record_failure("1.1.1.1", "bea"), t.record_failure("1.1.1.1", "bea"), t.record_failure("1.1.1.1", "bea")
    assert t.wait("2.2.2.2", "bea") == 1
    t.record_success("1.1.1.1", "bea")
    assert t.wait("2.2.2.2", "bea") == 0


def test_login_throttle_success_resets_user(db_conn):
    t = LoginThrottle(db_conn, ip_max_failures=2, block_seconds=60)
    t.record_failure("1.1.1.1", "ana")
    t.record_success("1.1.1.1", "ana")
    t.record_failure("9.9.9.9", "ana")
    assert not t.is_blocked("9.9.9.9", "ana")


def test_failures_survive_a_restart(tmp_path, monkeypatch):
    """Los fallos están en la base de datos: otra conexión (el servidor reiniciado) sigue viendo la dirección frenada;
    los que ya no cuentan se borran con el siguiente fallo."""
    from storageweb.db import connect, migrate
    now = [1000.0]
    monkeypatch.setattr(throttle, "_now", lambda: now[0])
    first = connect(str(tmp_path / "sw.db"))
    migrate(first)
    t = LoginThrottle(first, ip_max_failures=2, block_seconds=60)
    t.record_failure("203.0.113.4", "ana", scope="dav"), t.record_failure("203.0.113.4", "ana", scope="dav")
    first.close()
    again = connect(str(tmp_path / "sw.db"))
    t = LoginThrottle(again, ip_max_failures=2, block_seconds=60)
    assert t.wait("203.0.113.4", None, scope="dav") == 60
    assert [f["ip"] for f in t.throttled_addresses()] == ["203.0.113.4"]
    now[0] += 61
    t.record_failure("198.51.100.1", None)
    assert again.execute("SELECT COUNT(*) FROM login_failures").fetchone()[0] == 1
    again.close()


def test_an_allowed_address_is_never_slowed_down(monkeypatch, db_conn, fresh_ipban):
    """Una dirección de la lista de permitidas no se frena por dirección (sus fallos ni cuentan), pero la cuenta sigue
    con su espera y su bloqueo: nadie prueba contraseñas sin límite contra una cuenta, ni desde una permitida. Una que
    ya estaba frenada deja de estarlo al permitirla."""
    from storageweb.core import blocking
    now = [1000.0]
    monkeypatch.setattr(throttle, "_now", lambda: now[0])
    t = LoginThrottle(db_conn, ip_max_failures=2, block_seconds=60, account_max_failures=50, account_free_failures=0)
    for _ in range(3):
        t.record_failure("203.0.113.4", None)
    assert t.wait("203.0.113.4", None) == 60 and [f["ip"] for f in t.throttled_addresses()] == ["203.0.113.4"]
    blocking.allow(db_conn, "203.0.113.0/24", by="root")
    assert t.wait("203.0.113.4", None) == 0 and t.throttled_addresses() == []        # ya no frena
    for _ in range(5):
        t.record_failure("203.0.113.9", "ana")
    assert t.wait("203.0.113.9", "otra") == 0                                      # la dirección, nunca
    assert t.wait("198.51.100.1", "ana") > 0                                       # la cuenta, sí
    assert db_conn.execute("SELECT COUNT(*) FROM login_failures WHERE key LIKE 'ip:203.0.113.9'").fetchone()[0] == 0
