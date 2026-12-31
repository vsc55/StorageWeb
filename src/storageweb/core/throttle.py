"""El límite de intentos de inicio de sesión (:class:`LoginThrottle`), por IP y por cuenta: lo usan la entrada con
contraseña, la verificación en dos pasos, la unidad de red y los enlaces con contraseña (cada uno con su ``scope``).
Los fallos se guardan en la base de datos (``login_failures``, esta es su única puerta): un reinicio no los olvida.
Una dirección de la lista de permitidas (core/blocking) no se frena por dirección: sus cuentas, sí."""
from __future__ import annotations

import math
import threading
import time
from collections import Counter

from .. import clock
from ..db.types import Connection
from ..db.repositories import login_failures as repo
from . import blocking, processes, seats


ATTEMPT_WAIT_SECONDS = 10.0      # lo más que espera un intento a que acaben los que van delante

_ended = threading.Condition()   # avisa cuando acaba alguno de este proceso


def _pending_name(key: str) -> str:
    """Los intentos en curso de una clave (``seats.py``): aún no se sabe si fallan."""
    return f"login|{key}"


class Attempt:
    """Un intento en curso (:meth:`LoginThrottle.start`): cuenta como un posible fallo hasta :meth:`end`."""

    def __init__(self, seat_ids: list[str]):
        self._seat_ids = seat_ids

    def end(self) -> None:
        """Ya se sabe (o no llegó a probarse): lo que hubiera que apuntar ya está apuntado."""
        with _ended:
            seats.release(*self._seat_ids)
            self._seat_ids = []
            _ended.notify_all()


def _now() -> float:
    """La hora de ahora en segundos desde 1970 (la del reloj de StorageWeb: el de desarrollo puede adelantarla)."""
    return clock.utcnow().timestamp()


class LoginThrottle:
    """Límite de intentos fallidos, por IP y por cuenta, sobre ``conn``.

    - **Por IP**: tras ``ip_max_failures`` fallos, bloqueada ``block_seconds`` segundos.
    - **Por cuenta**: los primeros ``account_free_failures`` fallos no cuentan; desde ahí, cada fallo obliga a esperar el
      doble que el anterior antes del siguiente intento (1 s, 2 s, 4 s… hasta ``account_max_wait_seconds``), y al llegar a
      ``account_max_failures`` se bloquea ``block_seconds`` segundos. Bloquearla a la primera dejaba a cualquiera, desde
      cualquier sitio, dejar fuera a una persona (a un administrador) con cinco contraseñas malas; así, quien prueba
      contraseñas de una cuenta desde muchas IPs va a un intento por ``account_max_wait_seconds``, y bloquearla cuesta
      un buen rato.

    Lo que llega antes de tiempo se rechaza sin mirar la contraseña y no cuenta como fallo (esperar en el servidor
    dejaría a un atacante ocupar todos sus hilos). ``scope`` separa contadores: los fallos de la unidad de red
    (``"webdav"``) no bloquean el inicio de sesión en la web, y al revés (una unidad mal configurada reintenta sola).
    Quien va a comprobar una contraseña empieza con :meth:`start`: varias a la vez no pasan del límite.
    Los valores son los de ``security.*`` (``web/context.login_limiter`` hace uno por petición con los de ahora).
    """

    def __init__(self, conn: Connection, ip_max_failures: int = 5, block_seconds: int = 900,
                 account_max_failures: int = 20, account_free_failures: int = 2, account_max_wait_seconds: int = 60):
        self.conn = conn
        self.configure(ip_max_failures, block_seconds, account_max_failures, account_free_failures, account_max_wait_seconds)

    def configure(self, ip_max_failures: int, block_seconds: int, account_max_failures: int = 20, account_free_failures: int = 2,
                  account_max_wait_seconds: int = 60) -> None:
        self.ip_max_failures = ip_max_failures
        self.block_seconds = block_seconds
        self.account_max_failures = account_max_failures
        self.account_free_failures = account_free_failures
        self.account_max_wait_seconds = account_max_wait_seconds

    def account_delay(self, failures: int) -> int:
        """Segundos que hay que esperar tras ``failures`` fallos de una cuenta (sin llegar al bloqueo)."""
        if failures <= self.account_free_failures:
            return 0
        return min(2 ** min(failures - self.account_free_failures - 1, 30), self.account_max_wait_seconds)

    @staticmethod
    def _keys(ip: str, username: str | None, scope: str = "") -> list[str]:
        """Las claves que cuentan: la IP y la cuenta. ``username=None``, solo la IP (un intento que no nombra
        ninguna cuenta, como una passkey desconocida: contarlo en una clave común bloquearía a todo el mundo)."""
        prefix = f"{scope}:" if scope else ""
        return [f"{prefix}ip:{ip}"] + ([f"{prefix}user:{username.lower()}"] if username is not None else [])

    def _allowed(self, ip: str) -> bool:
        """Si ``ip`` está en la lista de permitidas: entonces no se frena por dirección (la cuenta sigue con lo suyo)."""
        return bool(ip) and blocking.is_allowed(self.conn, ip)

    def wait(self, ip: str, username: str | None, scope: str = "") -> int:
        """Segundos que faltan para poder intentarlo otra vez (``0`` = ya): el bloqueo de la IP, el de la cuenta o la
        espera de la cuenta tras su último fallo, lo que acabe más tarde."""
        now_ts = _now()
        since = now_ts - self.block_seconds
        keys = self._keys(ip, username, scope)
        until = [now_ts]
        fails = [] if self._allowed(ip) else repo.times(self.conn, keys[0], since)
        if len(fails) >= self.ip_max_failures:
            until.append(fails[-self.ip_max_failures] + self.block_seconds)
        if len(keys) > 1 and (fails := repo.times(self.conn, keys[1], since)):
            if len(fails) >= self.account_max_failures:
                until.append(fails[-self.account_max_failures] + self.block_seconds)
            else:
                until.append(fails[-1] + self.account_delay(len(fails)))
        return math.ceil(max(until) - now_ts)

    def start(self, ip: str, username: str | None, scope: str = "") -> tuple[int, Attempt | None]:
        """Va a probarse una contraseña o un código: ``(segundos que faltan, None)`` si todavía no se puede
        (:meth:`wait`) o ``(0, el intento)``, que hay que cerrar (:meth:`Attempt.end`) después de apuntar cómo ha ido.

        Los intentos en curso cuentan como si fueran a fallar: si con ellos se llegara al límite, este espera a que
        acaben (no es un fallo suyo: en una oficina entran varias personas a la vez por la misma dirección). Si no,
        cuantos más hilos, más contraseñas se podrían probar antes de apuntar el primer fallo."""
        limits = [self.ip_max_failures, min(self.account_free_failures + 1, self.account_max_failures)]
        counted = list(zip(self._keys(ip, username, scope), limits, strict=False))
        if self._allowed(ip):
            counted = counted[1:]
        until = time.monotonic() + ATTEMPT_WAIT_SECONDS
        with _ended:
            while (attempt := self._take_room(counted)) is None:
                if wait := self.wait(ip, username, scope):       # ya no puede: no hay a quién esperar
                    return wait, None
                left = until - time.monotonic()
                if left <= 0:
                    return 1, None
                _ended.wait(left if processes.alone() else min(left, seats.AGAIN_SECONDS))
        # Los fallos se leen con el intento ya abierto: los que se apunten desde ahora cuentan con él
        try:
            wait = self.wait(ip, username, scope)
        except BaseException:
            attempt.end()
            raise
        if wait:
            attempt.end()
            return wait, None
        return 0, attempt

    def _take_room(self, counted: list[tuple[str, int]]) -> Attempt | None:
        """El intento, si aunque fallen todos los que hay en curso ninguna clave llega a su límite (desde ahí, la
        dirección se bloquea y la cuenta va de uno en uno)."""
        since = _now() - self.block_seconds
        with seats.change(*(_pending_name(key) for key, _limit in counted)) as going:
            pending = Counter(each.name for each in going.values())
            if any((ahead := pending[_pending_name(key)]) and len(repo.times(self.conn, key, since)) + ahead >= limit
                   for key, limit in counted):
                return None
            mine = [seats.Seat(_pending_name(key)) for key, _limit in counted]
            going.update({each.id: each for each in mine})
        return Attempt([each.id for each in mine])

    def is_blocked(self, ip: str, username: str | None, scope: str = "") -> bool:
        return self.wait(ip, username, scope) > 0

    def record_failure(self, ip: str, username: str | None, scope: str = "") -> None:
        """Un fallo más (de paso, se olvidan los que ya no cuentan, de todos). Desde una dirección permitida, solo el de
        la cuenta."""
        now_ts = _now()
        repo.delete_before(self.conn, now_ts - self.block_seconds)
        keys = self._keys(ip, username, scope)
        repo.add(self.conn, keys[1:] if self._allowed(ip) else keys, now_ts)

    def throttled(self) -> tuple[list[dict], list[dict]]:
        """Lo frenado ahora, de una sola lectura: las direcciones (:meth:`throttled_addresses`) y las cuentas
        (:meth:`throttled_accounts`)."""
        now_ts = _now()
        recent = repo.recent(self.conn, now_ts - self.block_seconds)
        return self.throttled_addresses(recent, now_ts), self.throttled_accounts(recent, now_ts)

    def throttled_addresses(self, recent: dict | None = None, now_ts: float | None = None) -> list[dict]:
        """Las direcciones frenadas ahora (las que llegaron a ``ip_max_failures`` fallos), en cada entrada (``scope``: la
        web, ``webdav`` la unidad de red, ``links`` los enlaces con contraseña): ``{"ip", "scope", "failures",
        "wait_seconds", "throttled_since", "throttled_until"}`` (las dos, en ISO), la que más falta primero
        (*Seguridad → Bloqueos → Ahora*: no son bloqueos de IP, se pasan solos)."""
        now_ts = _now() if now_ts is None else now_ts
        found: list[dict] = []
        for key, fails in (repo.recent(self.conn, now_ts - self.block_seconds) if recent is None else recent).items():
            head, sep, ip = key.partition("ip:")
            if (not sep or (head and not head.endswith(":")) or "user:" in head or len(fails) < self.ip_max_failures
                    or self._allowed(ip)):
                continue
            start = fails[-self.ip_max_failures]
            left = math.ceil(start + self.block_seconds - now_ts)
            if left > 0:
                found.append({"ip": ip, "scope": head.rstrip(":"), "failures": len(fails), "wait_seconds": left,
                              "throttled_since": clock.iso_from_ts(start), "throttled_until": clock.iso_from_ts(start + self.block_seconds)})
        return sorted(found, key=lambda w: -w["wait_seconds"])

    def remove(self, *, ip: str | None = None, username: str | None = None) -> int:
        """Quita el freno de una dirección o de una cuenta, en todas sus entradas (se olvidan sus fallos): cuántos
        contadores borró (0: no estaba frenada)."""
        wanted = f"ip:{ip}" if ip else f"user:{username.lower()}" if username else None
        return repo.forget_same(self.conn, wanted, _now() - self.block_seconds) if wanted else 0

    def clear(self) -> None:
        """Olvida todos los fallos (el simulador del panel DEV)."""
        repo.delete_all(self.conn)

    def throttled_accounts(self, recent: dict | None = None, now_ts: float | None = None) -> list[dict]:
        """Las cuentas que ahora no pueden intentarlo (esperando tras unos fallos o bloqueadas), de cualquier
        ``scope``: ``{"username", "wait_seconds", "blocked", "failures", "throttled_since",
        "throttled_until"}`` (las dos, en ISO), la que más falta primero (*Seguridad → Bloqueos → Cuentas*)."""
        now_ts = _now() if now_ts is None else now_ts
        found: dict[str, dict] = {}
        for key, fails in (repo.recent(self.conn, now_ts - self.block_seconds) if recent is None else recent).items():
            head, sep, name = key.partition("user:")
            if not sep or (head and not head.endswith(":")) or "ip:" in head:
                continue
            blocked = len(fails) >= self.account_max_failures
            until = (fails[-self.account_max_failures] + self.block_seconds if blocked
                     else fails[-1] + self.account_delay(len(fails)))
            left = math.ceil(until - now_ts)
            if left > 0 and left > found.get(name, {}).get("wait_seconds", 0):
                found[name] = {"username": name, "wait_seconds": left, "blocked": blocked, "failures": len(fails),
                               "throttled_since": clock.iso_from_ts(fails[0]), "throttled_until": clock.iso_from_ts(until)}
        return sorted(found.values(), key=lambda w: -w["wait_seconds"])

    def record_success(self, ip: str, username: str, scope: str = "") -> None:
        repo.forget(self.conn, self._keys(ip, username, scope)[-1])
