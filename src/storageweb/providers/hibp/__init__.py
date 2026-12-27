"""Have I Been Pwned (Pwned Passwords): ¿aparece una contraseña en filtraciones conocidas?
(``security.password_reject_breached``). Todo lo de hablar con el servicio está aquí; las peticiones pasan por
:mod:`storageweb.httpclient`.

**k-anonimato**: solo se envían los 5 primeros caracteres del SHA-1 de la contraseña; el servicio devuelve los
cientos de sufijos que empiezan así (con relleno, ``Add-Padding``, para que el tamaño de la respuesta tampoco diga
nada) y la comparación se hace aquí. Ni la contraseña ni su hash completo salen del servidor.

Si el servicio no contesta (sin salida a internet, caído), :func:`times_breached` dice «no se sabe» (``None``) y
quien pregunta acepta la contraseña: este control se suma a los demás y no puede impedir que alguien ponga la suya.
"""
from __future__ import annotations

import hashlib
import logging
import re

from ... import httpclient

RANGE_URL = "https://api.pwnedpasswords.com/range/{prefix}"
TIMEOUT = 5.0
MAX_BYTES = 4 << 20           # unos cientos de sufijos con relleno: muy por debajo
_PREFIX_RE = re.compile(r"^[0-9A-F]{5}$")
log = logging.getLogger(__name__)


def suffixes(prefix: str, timeout: float = TIMEOUT) -> dict:
    """Los sufijos de SHA-1 que empiezan por ``prefix`` (5 hexadecimales en mayúsculas), con cuántas veces aparece
    cada uno: ``{"ok": True, "text": "SUFIJO:veces" por línea}`` o ``{"ok": False, "error", "detail"}``."""
    if not _PREFIX_RE.match(str(prefix or "")):
        return {"ok": False, "error": "bad_prefix", "detail": ""}
    try:
        answer = httpclient.fetch(RANGE_URL.format(prefix=prefix), headers={"Add-Padding": "true"},
                                  timeout=timeout, max_bytes=MAX_BYTES)
    except httpclient.HTTPFailure as exc:
        return {"ok": False, "error": "unreachable", "detail": str(exc)}
    if not answer.ok:
        return {"ok": False, "error": "http", "detail": f"HTTP {answer.status}"}
    return {"ok": True, "text": answer.body.decode("ascii", errors="replace")}


def times_breached(password: str, timeout: float = TIMEOUT) -> int | None:
    """Cuántas veces aparece en filtraciones (0 = ninguna) o ``None`` si no se pudo consultar."""
    digest = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()  # noqa: S324 (lo pide la API)
    prefix, suffix = digest[:5], digest[5:]
    got = suffixes(prefix, timeout)
    if not got["ok"]:
        log.warning("Pwned Passwords does not answer (%s): the password is accepted without that check", got["detail"])
        return None
    for line in got["text"].splitlines():
        found, _sep, count = line.strip().partition(":")
        if found == suffix:
            try:
                return int(count)        # las de relleno llevan 0
            except ValueError:
                return None
    return 0
