"""El límite de intentos de inicio de sesión (core/throttle.py): por IP, por cuenta con esperas que crecen hasta
bloquearla, y lo que pasa al acertar."""
from storageweb.core import throttle
from storageweb.core.throttle import LoginThrottle


def test_login_throttle(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(throttle.time, "monotonic", lambda: now[0])
    t = LoginThrottle(max_failures=3, lockout_seconds=60)
    for _ in range(3):
        assert not t.is_blocked("1.1.1.1", "ana")
        t.failure("1.1.1.1", "ana")
    assert t.wait("1.1.1.1", "otro") == 60       # la IP, bloqueada (con cualquier cuenta)
    assert t.is_blocked("2.2.2.2", "ANA")        # la cuenta desde otra IP: aún esperando (no bloqueada)
    assert t.wait("2.2.2.2", "ANA") == 1
    assert not t.is_blocked("2.2.2.2", "otro")
    now[0] += 61
    assert not t.is_blocked("1.1.1.1", "ana")


def test_account_waits_longer_then_locks(monkeypatch):
    """Por cuenta, desde muchas IPs: los dos primeros fallos libres, luego cada uno espera el doble (hasta un minuto)
    y al llegar al límite, bloqueo. Así nadie deja fuera a una persona con cinco contraseñas malas."""
    now = [1000.0]
    monkeypatch.setattr(throttle.time, "monotonic", lambda: now[0])
    t = LoginThrottle(max_failures=1000, lockout_seconds=900, account_failures=8)
    waits = []
    for i in range(8):
        assert t.wait(f"10.0.0.{i}", "ana") == 0
        t.failure(f"10.0.0.{i}", "ana")
        waits.append(t.wait("10.9.9.9", "ANA"))
        now[0] += waits[-1] if i < 7 else 0
    assert waits[:7] == [0, 0, 1, 2, 4, 8, 16]
    assert 800 < waits[7] <= 900                 # el octavo: bloqueada lo que queda del cuarto de hora
    assert t.account_delay(30) == t.max_delay == 60
    # Configurable: sin fallos libres y como mucho 10 s entre intentos
    t.configure(1000, 900, 8, account_free=0, max_delay=10)
    assert [t.account_delay(n) for n in range(1, 7)] == [1, 2, 4, 8, 10, 10]
    t.configure(1000, 900, 8)                    # otra vez los de serie
    now[0] += 900
    assert t.wait("10.9.9.9", "ana") == 0
    # Acertar borra la espera de la cuenta
    t.failure("1.1.1.1", "bea"), t.failure("1.1.1.1", "bea"), t.failure("1.1.1.1", "bea")
    assert t.wait("2.2.2.2", "bea") == 1
    t.success("1.1.1.1", "bea")
    assert t.wait("2.2.2.2", "bea") == 0


def test_login_throttle_success_resets_user():
    t = LoginThrottle(max_failures=2, lockout_seconds=60)
    t.failure("1.1.1.1", "ana")
    t.success("1.1.1.1", "ana")
    t.failure("9.9.9.9", "ana")
    assert not t.is_blocked("9.9.9.9", "ana")
