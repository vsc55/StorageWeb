"""Listas de palabras de internet: descargar una o varias por HTTPS (de serie, las de contraseñas comunes de SecLists,
``security.password_common_urls``; y ``tools/common_passwords.py``, la que viene con StorageWeb). Lo de hablar con el
servidor está aquí; las peticiones pasan por :mod:`storageweb.httpclient` (sin redirecciones: una dirección que
redirige se dice, con adónde, y se escribe la final). Qué se hace con las palabras es de quien las pide
(``core/passwords``).

Nunca lanza: ``{"ok": True, "files": [(dirección, bytes)]}`` o ``{"ok": False, "error", "url", "detail"}``
(``not_https``, ``unreachable``, ``http``, ``redirect``, ``too_large``)."""
from __future__ import annotations

from collections.abc import Callable

from ... import httpclient

MAX_BYTES = 64 << 20          # entre todas: la de SecLists con un millón son unos 8 MB
TIMEOUT = 60.0


def download(urls: list[str], max_bytes: int = MAX_BYTES, timeout: float = TIMEOUT,
             on_file: Callable[[int, str], None] | None = None) -> dict:
    """Descarga ``urls`` en orden, con ``max_bytes`` entre todas. Solo ``https://``; nada a medias: un fallo en
    cualquiera es el resultado entero. ``on_file(i, url)``: antes de cada una (el progreso de quien la pide)."""
    files, budget = [], max_bytes
    for index, url in enumerate(urls):
        if on_file is not None:
            on_file(index, url)
        if not str(url).lower().startswith("https://"):
            return {"ok": False, "error": "not_https", "url": url, "detail": ""}
        try:
            answer = httpclient.fetch(url, timeout=timeout, max_bytes=budget)
        except httpclient.ResponseTooLarge:
            return {"ok": False, "error": "too_large", "url": url, "detail": ""}
        except httpclient.HTTPFailure as exc:
            return {"ok": False, "error": "unreachable", "url": url, "detail": str(exc)}
        if 300 <= answer.status < 400:
            where = answer.headers.get("Location") or answer.headers.get("location") or ""
            return {"ok": False, "error": "redirect", "url": url,
                    "detail": f"HTTP {answer.status}" + (f" → {where}" if where else "")}
        if not answer.ok:
            return {"ok": False, "error": "http", "url": url, "detail": f"HTTP {answer.status}"}
        files.append((url, answer.body))
        budget -= len(answer.body)
    return {"ok": True, "files": files}
