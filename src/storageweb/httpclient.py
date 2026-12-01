"""Peticiones HTTP salientes, sin dependencias: nunca siguen redirecciones, esperan como mucho :data:`TIMEOUT` y usan
el TLS de :mod:`storageweb.tls`. Las usan los canales de las notificaciones (Teams, el webhook) y el proveedor de
Telegram. Un fallo es :class:`HTTPFailure`, con un motivo que no lleva la dirección (puede llevar un token: la de
Telegram lo lleva en la ruta), solo su servidor.
"""
from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.request

from . import __version__
from .tls import NoRedirect, client_context

TIMEOUT = 15.0


class HTTPFailure(Exception):
    """No se pudo: el texto es el motivo (código y lo que dijo el servidor, o por qué no se llegó), sin secretos."""


def request(url: str, *, body: bytes | None = None, headers: dict | None = None, verify: bool = True,
            timeout: float = TIMEOUT) -> bytes:
    """GET (sin ``body``) o POST de JSON (con él) a ``url``; devuelve el cuerpo de la respuesta. Un error HTTP lleva
    lo que dijo el servidor (``description`` o ``error.message`` si es JSON, como las API de Telegram)."""
    if not url.lower().startswith(("https://", "http://")):
        raise HTTPFailure("the address must start with https://")
    base = {"User-Agent": f"StorageWeb/{__version__}"}
    if body is not None:
        base["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET",
                                 headers={**base, **(headers or {})})
    opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=client_context(verify)))
    try:
        with opener.open(req, timeout=timeout) as answer:
            return answer.read()
    except urllib.error.HTTPError as exc:
        detail = _detail(exc)
        raise HTTPFailure(f"HTTP {exc.code}" + (f": {detail}" if detail else "")) from exc
    except (urllib.error.URLError, OSError, ssl.SSLError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise HTTPFailure(f"{urllib.request.urlparse(url).hostname}: {reason}") from exc


def _detail(exc: urllib.error.HTTPError) -> str:
    text = exc.read(2000).decode("utf-8", "replace").strip()
    try:
        data = json.loads(text)
    except ValueError:
        return text[:300]
    if isinstance(data, dict):
        error = data.get("error")
        found = data.get("description") or (error.get("message") if isinstance(error, dict) else None)
        if found:
            return str(found)[:300]
    return text[:300]
