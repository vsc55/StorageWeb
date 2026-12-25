"""Peticiones HTTP salientes: el ÚNICO sitio por el que StorageWeb habla con un servicio de internet (los proveedores
de ``storageweb/providers`` y los canales de aviso). Sin dependencias.

* **Nunca siguen redirecciones**: un cuerpo, una firma o un token no acaban en otra dirección (llega su código).
* Esperan como mucho :data:`TIMEOUT` y leen como mucho ``max_bytes`` (un documento mayor es un fallo, no uno cortado).
* Usan el TLS de :mod:`storageweb.tls` (``verify=False``: un servidor interno con certificado propio, lo elige el
  administrador) y el proxy del sistema (``HTTPS_PROXY``, como cualquier programa).
* Un fallo es :class:`HTTPFailure`, con un motivo que no lleva la dirección entera (puede llevar un token: la de
  Telegram lo lleva en la ruta), solo su servidor.

Tres formas de pedir, según lo que necesite quien pregunta:

* :func:`fetch` — la respuesta tal cual (:class:`Response`: código, cabeceras, cuerpo); solo lanza si no hubo respuesta.
* :func:`request` — el cuerpo, o :class:`HTTPFailure` también con un error HTTP (los canales de aviso, Telegram).
* :func:`fetch_json` — para las fuentes de datos (OSV.dev, PyPI, npm…): nunca lanza; ``{"ok": True, "data": …}`` o
  ``{"ok": False, "error": not_found|http|unreachable|too_large|not_json}``.

Todas pasan por :data:`transport`: las pruebas lo sustituyen (``tests/helpers.fake_http``) y ninguna sale a internet.
"""
from __future__ import annotations

import http.client
import json as jsonlib
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from . import __version__
from .tls import NoRedirect, client_context

TIMEOUT = 15.0
# Lo más que se lee de una respuesta: el documento de PyPI de un proyecto lleva TODAS sus versiones y ficheros (el de
# cryptography pasa de 3 MB)
MAX_BODY = 16 << 20


class HTTPFailure(Exception):
    """No se pudo: el texto es el motivo (código y lo que dijo el servidor, o por qué no se llegó), sin secretos."""


class ResponseTooLarge(HTTPFailure):
    """La respuesta pasaba de ``max_bytes``: no se usa un documento cortado. ``status``: el código que traía (quien
    no necesita el cuerpo puede dar por buena una respuesta 2xx)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Response:
    """Lo que contestó el servidor (también un 4xx/5xx: quien pregunta decide qué hacer con él)."""
    status: int
    body: bytes = b""
    headers: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def json(self):
        """El cuerpo como JSON (``ValueError`` si no lo es)."""
        return jsonlib.loads(self.body.decode("utf-8", errors="replace"))

    def detail(self) -> str:
        """Lo que dijo el servidor de un error, en corto: ``description`` o ``error.message`` si es JSON (las API de
        Telegram o Microsoft), si no el principio del texto."""
        text = self.body[:2000].decode("utf-8", "replace").strip()
        try:
            data = jsonlib.loads(text)
        except ValueError:
            return text[:300]
        if isinstance(data, dict):
            error = data.get("error")
            found = data.get("description") or (error.get("message") if isinstance(error, dict) else None)
            if found:
                return str(found)[:300]
        return text[:300]


def _whole(answer, max_bytes: int) -> bytes:
    """El cuerpo, hasta ``max_bytes`` + 1. Si la conexión se cierra antes de lo que anunciaba ``Content-Length``,
    ``read(n)`` devuelve el trozo sin avisar: eso es :class:`http.client.IncompleteRead`, no una respuesta (una lista
    de palabras a medias, un JSON cortado)."""
    body = answer.read(max_bytes + 1)
    left = getattr(answer, "length", None)          # lo que faltaba por leer de lo anunciado (None: no lo dijo)
    if left and len(body) <= max_bytes:
        raise http.client.IncompleteRead(body, left)
    return body


def _urllib(method: str, url: str, headers: dict, data: bytes | None, timeout: float, verify: bool,
            max_bytes: int) -> Response:
    """El transporte de verdad (``urllib``): sin redirecciones, con el TLS de siempre y el proxy del sistema. Lee un
    byte más que ``max_bytes``: llegar a él se detecta en vez de devolver un documento cortado."""
    req = urllib.request.Request(url, data=data, method=method, headers=headers)  # noqa: S310 (la configurada)
    opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=client_context(verify)))
    try:
        try:
            with opener.open(req, timeout=timeout) as answer:
                return Response(answer.status, _whole(answer, max_bytes), dict(answer.headers))
        except urllib.error.HTTPError as exc:      # un error HTTP también es una respuesta (su cuerpo, entero)
            return Response(exc.code, _whole(exc, max_bytes) if exc.fp else b"", dict(exc.headers or {}))
    except (urllib.error.URLError, OSError, ssl.SSLError, http.client.HTTPException) as exc:
        # HTTPException: una respuesta cortada a medias (IncompleteRead) o que no es HTTP; tampoco hubo respuesta
        reason = getattr(exc, "reason", None) or exc or type(exc).__name__
        raise HTTPFailure(f"{urllib.parse.urlsplit(url).hostname}: {reason}") from exc


# El transporte: ``transport(method, url, headers, data, timeout, verify, max_bytes) -> Response`` (o HTTPFailure si
# no hubo respuesta). Las pruebas lo cambian; nada más lo toca
transport = _urllib


def fetch(url: str, *, method: str | None = None, body: bytes | None = None, json=None, form: dict | None = None,
          headers: dict | None = None, verify: bool = True, timeout: float = TIMEOUT,
          max_bytes: int = MAX_BODY) -> Response:
    """Una petición a ``url`` (``http(s)://``). ``json`` o ``form`` la hacen POST con ese cuerpo (o ``body``, ya
    hecho); ``method`` la cambia (``PATCH``, ``DELETE``…). Devuelve la respuesta, también un error HTTP; solo lanza
    :class:`HTTPFailure` si no hubo respuesta (sin red, sin nombre, tiempo agotado, TLS) o era mayor que ``max_bytes``."""
    if not url.lower().startswith(("https://", "http://")):
        raise HTTPFailure("the address must start with https://")
    base = {"User-Agent": f"StorageWeb/{__version__}"}
    if json is not None:
        body = jsonlib.dumps(json).encode("utf-8")
        base["Content-Type"] = "application/json; charset=utf-8"
    elif form is not None:
        body = urllib.parse.urlencode(form).encode("ascii")
        base["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        base["Content-Type"] = "application/json; charset=utf-8"
    answer = transport(method or ("POST" if body is not None else "GET"), url, {**base, **(headers or {})}, body,
                       timeout, verify, max_bytes)
    if len(answer.body) > max_bytes:
        raise ResponseTooLarge(f"{urllib.parse.urlsplit(url).hostname}: the answer is too large", status=answer.status)
    return answer


IGNORED_BYTES = 64 << 10      # lo que se lee de una respuesta que no se usa (la de enviar un aviso)


def request(url: str, *, body: bytes | None = None, headers: dict | None = None, verify: bool = True,
            timeout: float = TIMEOUT, answer_needed: bool = True) -> bytes:
    """GET (sin ``body``) o POST de JSON (con él) a ``url``; devuelve el cuerpo de la respuesta. Un error HTTP es
    :class:`HTTPFailure` con lo que dijo el servidor (:meth:`Response.detail`).

    Con ``answer_needed=False`` (enviar algo cuya respuesta no se usa: un aviso a Teams o a un webhook) solo se leen
    :data:`IGNORED_BYTES`, y un 2xx más grande vale igual: el destino ya lo aceptó (si no, se volvería a enviar)."""
    try:
        answer = fetch(url, body=body, headers=headers, verify=verify, timeout=timeout,
                       max_bytes=MAX_BODY if answer_needed else IGNORED_BYTES)
    except ResponseTooLarge as exc:
        if not answer_needed and exc.status is not None and 200 <= exc.status < 300:
            return b""
        raise
    if not answer.ok:
        detail = answer.detail()
        raise HTTPFailure(f"HTTP {answer.status}" + (f": {detail}" if detail else ""))
    return answer.body


def fetch_json(url: str, *, json=None, headers: dict | None = None, timeout: float = TIMEOUT,
               max_bytes: int = MAX_BODY) -> dict:
    """Para las fuentes de datos: GET (o POST de ``json``) que pide JSON y nunca lanza. ``{"ok": True, "data": …}``
    o ``{"ok": False, "error": …}`` (``not_found``, ``http`` con ``status``, ``unreachable`` con ``detail``,
    ``too_large``, ``not_json``): quien pregunta decide qué decir de cada uno."""
    try:
        answer = fetch(url, json=json, headers={"Accept": "application/json", **(headers or {})}, timeout=timeout,
                       max_bytes=max_bytes)
    except ResponseTooLarge:
        return {"ok": False, "error": "too_large"}
    except HTTPFailure as exc:
        return {"ok": False, "error": "unreachable", "detail": str(exc)[:200]}
    if not answer.ok:
        return {"ok": False, "error": "not_found" if answer.status == 404 else "http", "status": answer.status}
    try:
        return {"ok": True, "data": answer.json()}
    except ValueError:
        return {"ok": False, "error": "not_json"}
