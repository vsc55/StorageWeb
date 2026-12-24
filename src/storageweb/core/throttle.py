"""El límite de intentos de inicio de sesión (:class:`LoginThrottle`), por IP y por cuenta: lo usan la entrada con
contraseña, la verificación en dos pasos, la unidad de red y los enlaces con contraseña (cada uno con su ``scope``).
Los fallos se guardan en la base de datos (``login_failures``, esta es su única puerta): un reinicio no los olvida.
Una dirección de la lista de permitidas (core/ipban) no se frena por dirección: sus cuentas, sí."""
from __future__ import annotations

import math
from sqlite3 import Connection

from .. import clock
from ..db.repositories import login_failures as repo
from . import ipban


def _now() -> float:
    """La hora de ahora en segundos desde 1970 (la del reloj de StorageWeb: el de desarrollo puede adelantarla)."""
    return clock.utcnow().timestamp()


class LoginThrottle:
    """Límite de intentos fallidos, por IP y por cuenta, sobre ``conn``.

    - **Por IP**: tras ``max_failures`` fallos, bloqueada ``lockout`` segundos.
    - **Por cuenta**: los primeros ``account_free`` fallos no cuentan; desde ahí, cada fallo obliga a esperar el
      doble que el anterior antes del siguiente intento (1 s, 2 s, 4 s… hasta ``max_delay``), y al llegar a
      ``account_failures`` se bloquea ``lockout`` segundos. Bloquearla a la primera dejaba a cualquiera, desde
      cualquier sitio, dejar fuera a una persona (a un administrador) con cinco contraseñas malas; así, quien prueba
      contraseñas de una cuenta desde muchas IPs va a un intento por ``max_delay``, y bloquearla cuesta un buen rato.

    Lo que llega antes de tiempo se rechaza sin mirar la contraseña y no cuenta como fallo (esperar en el servidor
    dejaría a un atacante ocupar todos sus hilos). ``scope`` separa contadores: los fallos de la unidad de red
    (``"webdav"``) no bloquean el inicio de sesión en la web, y al revés (una unidad mal configurada reintenta sola).
    Los valores son los de ``security.*`` (``web/context.login_limiter`` hace uno por petición con los de ahora).
    """

    def __init__(self, conn: Connection, max_failures: int = 5, lockout_seconds: int = 900,
                 account_failures: int = 20, account_free: int = 2, max_delay: int = 60):
        self.conn = conn
        self.configure(max_failures, lockout_seconds, account_failures, account_free, max_delay)

    def configure(self, max_failures: int, lockout_seconds: int, account_failures: int = 20, account_free: int = 2,
                  max_delay: int = 60) -> None:
        self.max_failures = max_failures
        self.lockout = lockout_seconds
        self.account_failures = account_failures
        self.account_free = account_free
        self.max_delay = max_delay

    def account_delay(self, failures: int) -> int:
        """Segundos que hay que esperar tras ``failures`` fallos de una cuenta (sin llegar al bloqueo)."""
        if failures <= self.account_free:
            return 0
        return min(2 ** min(failures - self.account_free - 1, 30), self.max_delay)

    @staticmethod
    def _keys(ip: str, username: str | None, scope: str = "") -> list[str]:
        """Las claves que cuentan: la IP y la cuenta. ``username=None``, solo la IP (un intento que no nombra
        ninguna cuenta, como una passkey desconocida: contarlo en una clave común bloquearía a todo el mundo)."""
        prefix = f"{scope}:" if scope else ""
        return [f"{prefix}ip:{ip}"] + ([f"{prefix}user:{username.lower()}"] if username is not None else [])

    def _allowed(self, ip: str) -> bool:
        """Si ``ip`` está en la lista de permitidas: entonces no se frena por dirección (la cuenta sigue con lo suyo)."""
        return bool(ip) and ipban.is_allowed(self.conn, ip)

    def wait(self, ip: str, username: str | None, scope: str = "") -> int:
        """Segundos que faltan para poder intentarlo otra vez (``0`` = ya): el bloqueo de la IP, el de la cuenta o la
        espera de la cuenta tras su último fallo, lo que acabe más tarde."""
        now_ts = _now()
        since = now_ts - self.lockout
        keys = self._keys(ip, username, scope)
        until = [now_ts]
        fails = [] if self._allowed(ip) else repo.times(self.conn, keys[0], since)
        if len(fails) >= self.max_failures:
            until.append(fails[-self.max_failures] + self.lockout)
        if len(keys) > 1 and (fails := repo.times(self.conn, keys[1], since)):
            if len(fails) >= self.account_failures:
                until.append(fails[-self.account_failures] + self.lockout)
            else:
                until.append(fails[-1] + self.account_delay(len(fails)))
        return math.ceil(max(until) - now_ts)

    def is_blocked(self, ip: str, username: str | None, scope: str = "") -> bool:
        return self.wait(ip, username, scope) > 0

    def failure(self, ip: str, username: str | None, scope: str = "") -> None:
        """Un fallo más (de paso, se olvidan los que ya no cuentan, de todos). Desde una dirección permitida, solo el de
        la cuenta."""
        now_ts = _now()
        repo.prune(self.conn, now_ts - self.lockout)
        keys = self._keys(ip, username, scope)
        repo.add(self.conn, keys[1:] if self._allowed(ip) else keys, now_ts)

    def held(self) -> tuple[list[dict], list[dict]]:
        """Lo frenado ahora, de una sola lectura: las direcciones (:meth:`frozen_addresses`) y las cuentas
        (:meth:`waiting`)."""
        now_ts = _now()
        recent = repo.recent(self.conn, now_ts - self.lockout)
        return self.frozen_addresses(recent, now_ts), self.waiting(recent, now_ts)

    def frozen_addresses(self, recent: dict | None = None, now_ts: float | None = None) -> list[dict]:
        """Las direcciones frenadas ahora (las que llegaron a ``max_failures`` fallos), en cada entrada (``scope``: la
        web, ``webdav`` la unidad de red, ``links`` los enlaces con contraseña): ``{"ip", "scope", "failures",
        "wait_seconds", "held_since", "held_until"}`` (las dos, en ISO), la que más falta primero (*Seguridad → Bloqueos → Ahora*: no son bloqueos de IP, se pasan
        solos)."""
        now_ts = _now() if now_ts is None else now_ts
        found: list[dict] = []
        for key, fails in (repo.recent(self.conn, now_ts - self.lockout) if recent is None else recent).items():
            head, sep, ip = key.partition("ip:")
            if (not sep or (head and not head.endswith(":")) or "user:" in head or len(fails) < self.max_failures
                    or self._allowed(ip)):
                continue
            start = fails[-self.max_failures]
            left = math.ceil(start + self.lockout - now_ts)
            if left > 0:
                found.append({"ip": ip, "scope": head.rstrip(":"), "failures": len(fails), "wait_seconds": left,
                              "held_since": clock.iso_from_ts(start), "held_until": clock.iso_from_ts(start + self.lockout)})
        return sorted(found, key=lambda w: -w["wait_seconds"])

    def release(self, *, ip: str | None = None, username: str | None = None) -> int:
        """Quita el freno de una dirección o de una cuenta, en todas sus entradas (se olvidan sus fallos): cuántos
        contadores borró (0: no estaba frenada)."""
        wanted = f"ip:{ip}" if ip else f"user:{username.lower()}" if username else None
        return repo.forget_same(self.conn, wanted, _now() - self.lockout) if wanted else 0

    def clear(self) -> None:
        """Olvida todos los fallos (el simulador del panel DEV)."""
        repo.clear(self.conn)

    def waiting(self, recent: dict | None = None, now_ts: float | None = None) -> list[dict]:
        """Las cuentas que ahora no pueden intentarlo (esperando tras unos fallos o bloqueadas), de cualquier
        ``scope``: ``{"username", "wait_seconds", "blocked", "failures", "held_since", "held_until"}`` (las dos, en ISO), la que más falta
        primero (*Seguridad → Bloqueos → Cuentas*)."""
        now_ts = _now() if now_ts is None else now_ts
        found: dict[str, dict] = {}
        for key, fails in (repo.recent(self.conn, now_ts - self.lockout) if recent is None else recent).items():
            head, sep, name = key.partition("user:")
            if not sep or (head and not head.endswith(":")) or "ip:" in head:
                continue
            blocked = len(fails) >= self.account_failures
            until = (fails[-self.account_failures] + self.lockout if blocked
                     else fails[-1] + self.account_delay(len(fails)))
            left = math.ceil(until - now_ts)
            if left > 0 and left > found.get(name, {}).get("wait_seconds", 0):
                found[name] = {"username": name, "wait_seconds": left, "blocked": blocked, "failures": len(fails),
                               "held_since": clock.iso_from_ts(fails[0]), "held_until": clock.iso_from_ts(until)}
        return sorted(found.values(), key=lambda w: -w["wait_seconds"])

    def success(self, ip: str, username: str, scope: str = "") -> None:
        repo.forget(self.conn, self._keys(ip, username, scope)[-1])
