"""El límite de intentos de inicio de sesión (:class:`LoginThrottle`), en memoria, por IP y por cuenta: lo usan la
entrada con contraseña, la verificación en dos pasos, la unidad de red y los enlaces con contraseña (cada uno con su
``scope``)."""
from __future__ import annotations

import math
import threading
import time



class LoginThrottle:
    """Límite de intentos fallidos, por IP y por cuenta. En memoria.

    - **Por IP**: tras ``max_failures`` fallos, bloqueada ``lockout`` segundos.
    - **Por cuenta**: los primeros ``account_free`` fallos no cuentan; desde ahí, cada fallo obliga a esperar el
      doble que el anterior antes del siguiente intento (1 s, 2 s, 4 s… hasta ``max_delay``), y al llegar a
      ``account_failures`` se bloquea ``lockout`` segundos. Bloquearla a la primera dejaba a cualquiera, desde
      cualquier sitio, dejar fuera a una persona (a un administrador) con cinco contraseñas malas; así, quien prueba
      contraseñas de una cuenta desde muchas IPs va a un intento por ``max_delay``, y bloquearla cuesta un buen rato.

    Lo que llega antes de tiempo se rechaza sin mirar la contraseña y no cuenta como fallo (esperar en el servidor
    dejaría a un atacante ocupar todos sus hilos). ``scope`` separa contadores: los fallos de la unidad de red
    (``"dav"``) no bloquean el inicio de sesión en la web, y al revés (una unidad mal configurada reintenta sola).
    Los valores son los de ``security.*`` (``web/context.login_limiter`` los aplica en cada petición).
    """

    def __init__(self, max_failures: int = 5, lockout_seconds: int = 900, account_failures: int = 20,
                 account_free: int = 2, max_delay: int = 60):
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()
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

    def _prune(self, key: str, now: float) -> list[float]:
        items = [t for t in self._fails.get(key, []) if now - t < self.lockout]
        if items:
            self._fails[key] = items
        else:
            self._fails.pop(key, None)
        return items

    def wait(self, ip: str, username: str | None, scope: str = "") -> int:
        """Segundos que faltan para poder intentarlo otra vez (``0`` = ya): el bloqueo de la IP, el de la cuenta o la
        espera de la cuenta tras su último fallo, lo que acabe más tarde."""
        now = time.monotonic()
        with self._lock:
            keys = self._keys(ip, username, scope)
            until = [now]
            fails = self._prune(keys[0], now)
            if len(fails) >= self.max_failures:
                until.append(fails[-self.max_failures] + self.lockout)
            if len(keys) > 1 and (fails := self._prune(keys[1], now)):
                if len(fails) >= self.account_failures:
                    until.append(fails[-self.account_failures] + self.lockout)
                else:
                    until.append(fails[-1] + self.account_delay(len(fails)))
            return math.ceil(max(until) - now)

    def is_blocked(self, ip: str, username: str | None, scope: str = "") -> bool:
        return self.wait(ip, username, scope) > 0

    def failure(self, ip: str, username: str | None, scope: str = "") -> None:
        now = time.monotonic()
        with self._lock:
            for k in self._keys(ip, username, scope):
                self._prune(k, now)
                self._fails.setdefault(k, []).append(now)

    def waiting(self) -> list[dict]:
        """Las cuentas que ahora no pueden intentarlo (esperando tras unos fallos o bloqueadas), de cualquier
        ``scope``: ``{"username", "seconds", "blocked"}``, la que más falta primero (*Seguridad → Bloqueos → Ahora*)."""
        now = time.monotonic()
        found: dict[str, dict] = {}
        with self._lock:
            for key in list(self._fails):
                head, sep, name = key.partition("user:")
                if not sep or (head and not head.endswith(":")) or "ip:" in head:
                    continue
                fails = self._prune(key, now)
                if not fails:
                    continue
                blocked = len(fails) >= self.account_failures
                until = (fails[-self.account_failures] + self.lockout if blocked
                         else fails[-1] + self.account_delay(len(fails)))
                left = math.ceil(until - now)
                if left > 0 and left > found.get(name, {}).get("seconds", 0):
                    found[name] = {"username": name, "seconds": left, "blocked": blocked}
        return sorted(found.values(), key=lambda w: -w["seconds"])

    def success(self, ip: str, username: str, scope: str = "") -> None:
        with self._lock:
            self._fails.pop(self._keys(ip, username, scope)[-1], None)
