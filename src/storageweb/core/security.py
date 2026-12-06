"""Utilidades de seguridad independientes del framework web."""
from __future__ import annotations

import math
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

from ..i18n import _

UPLOAD_TMP_PREFIX = ".sw-upload-"
# La papelera de cada carpeta de StorageWeb (core/trash/): nunca se lista ni se puede abrir, crear ni renombrar
# (storage.is_hidden la trata como oculta para todos)
TRASH_DIR = ".sw-trash"
IS_WINDOWS = os.name == "nt"


def internal_name(name: str) -> bool:
    """Un nombre que usa StorageWeb para sí: una subida a medias (``.sw-upload-…``) o la papelera (``.sw-trash``).
    No sale en ningún listado y no se puede usar. Sin mirar mayúsculas: en Windows y SMB «.SW-TRASH» o
    «.SW-UPLOAD-x.part» abren los de verdad."""
    folded = name.casefold()
    return folded.startswith(UPLOAD_TMP_PREFIX) or folded == TRASH_DIR

_INVALID_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                 *(f"LPT{i}" for i in range(1, 10))}


class PathError(Exception):
    """Ruta fuera de la raíz permitida o no válida."""


# Lo que Windows trata como especial en un nombre (como os.path.isreserved de Python 3.13): un nombre que acaba en
# punto o espacio (Windows los quita: «secreto.md.» abre «secreto.md»), «:» (flujos de NTFS: «secreto.md::$DATA»
# abre el contenido), comodines y los dispositivos (CON, NUL…, también con extensión: «con.txt»)
_WIN_SPECIAL_CHARS = re.compile(r'[\x00-\x1f:*?"<>|]')
_WIN_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
                *(f"{port}{n}" for port in ("COM", "LPT") for n in (*"0123456789", "\u00b9", "\u00b2", "\u00b3"))}
_SHORT_NAME = re.compile(r"~\d")


def windows_reserved(name: str) -> bool:
    """``True`` si ``name`` (un nombre, sin barras) no es lo que parece en Windows: abriría otro archivo, un flujo
    de NTFS o un dispositivo. Esas rutas se rechazan en el disco de un servidor Windows y en SMB, porque se saltarían
    los «ocultos para todos» (``storage.hidden``) o dejarían colgada la petición (``CON``)."""
    if not name or name in (".", ".."):
        return False
    if name[-1] in ". " or _WIN_SPECIAL_CHARS.search(name):
        return True
    return name.split(".")[0].rstrip(" ").upper() in _WIN_DEVICES


# Un nombre corto 8.3 como los que genera Windows: hasta 6 caracteres, «~», un número y hasta 3 de extensión
_SHORT_SHAPE = re.compile(r"^[^.~]{1,6}~\d{1,6}(\.[^.]{1,3})?$")


def check_short_names(parts) -> None:
    """:class:`PathError` si algún trozo parece un nombre corto 8.3 (``SW-TRA~1``, ``INFORM~1.PDF``). En un servidor
    Windows remoto (SMB, ``windows_server``) abriría el nombre largo sin que lo vean ``storage.hidden`` ni la
    papelera, y no se puede comprobar como en el disco local (:func:`resolve_inside`): se rechaza. Un archivo que de
    verdad se llame así no se puede abrir desde StorageWeb en esos almacenamientos."""
    for part in parts:
        if _SHORT_SHAPE.match(part):
            raise PathError(part)


def check_windows_parts(parts) -> None:
    """:class:`PathError` si algún trozo de la ruta es un nombre especial de Windows (:func:`windows_reserved`)."""
    for part in parts:
        if windows_reserved(part):
            raise PathError(part)


def safe_filename(name: str) -> str:
    """Sanea un nombre de archivo/carpeta conservando acentos y espacios."""
    name = unicodedata.normalize("NFC", name or "")
    name = name.replace("\\", "/").split("/")[-1]
    name = _INVALID_CHARS.sub("_", name).strip().rstrip(". ")
    if name in ("", ".", "..") or internal_name(name):
        raise ValueError(_("Invalid file name"))
    if IS_WINDOWS and name.split(".")[0].upper() in _WIN_RESERVED:
        raise ValueError(_("Reserved name on Windows"))
    if len(name.encode("utf-8")) > 255:
        stem, dot, ext = name.rpartition(".")
        if not dot or len(ext) > 16:
            stem, ext = name, ""
        budget = 255 - len(ext.encode("utf-8")) - (1 if ext else 0)
        stem = stem.encode("utf-8")[:budget].decode("utf-8", "ignore")
        name = f"{stem}.{ext}" if ext else stem
    return name


def safe_username_for_path(username: str) -> str:
    """Nombre de usuario apto para usarse como nombre de carpeta."""
    cleaned = re.sub(r"[^A-Za-z0-9._@-]", "_", unicodedata.normalize("NFC", username.lower()))
    cleaned = cleaned.strip(".")
    if not cleaned:
        raise ValueError(_("Invalid user name for a folder"))
    return cleaned


def resolve_inside(base: Path, sub: str) -> Path:
    """Devuelve base/sub garantizando que no escapa de base (incluidos symlinks)."""
    base = base.resolve()
    parts = [p for p in sub.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise PathError(sub)
    if IS_WINDOWS:
        check_windows_parts(parts)
    target = base.joinpath(*parts).resolve() if parts else base
    if target != base and base not in target.parents:
        raise PathError(sub)
    if IS_WINDOWS and any(_SHORT_NAME.search(p) for p in parts) and target != base:
        # Un nombre corto de 8.3 («SECRET~1.MD») abre el largo («secreto.md») sin que lo vea storage.hidden: solo
        # vale si es el nombre de verdad
        real = target.relative_to(base).parts
        if [p.casefold() for p in real] != [p.casefold() for p in parts]:
            raise PathError(sub)
    return target


def resolve_entry(base: Path, sub: str) -> Path:
    """Como resolve_inside pero sin seguir el symlink del último elemento (borrar/renombrar)."""
    parts = [p for p in sub.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or parts[-1] == "..":
        raise PathError(sub)
    if IS_WINDOWS:
        check_windows_parts(parts)
    entry = resolve_inside(base, "/".join(parts[:-1])) / parts[-1]
    if not (entry.exists() or entry.is_symlink()):
        raise PathError(sub)
    return entry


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
