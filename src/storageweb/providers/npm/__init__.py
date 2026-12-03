"""npm: la versión más nueva de un paquete de JavaScript (las bibliotecas que viajan copiadas con StorageWeb:
Mermaid, highlight.js, Scalar) y la página de cada versión. Todo lo de hablar con el registro de npm está aquí; las
peticiones pasan por :mod:`storageweb.httpclient`.

Nunca lanza: un fallo es ``{"ok": False, "error": …}`` (los de :func:`storageweb.httpclient.fetch_json`, más
``bad_name``)."""
from __future__ import annotations

import re
import urllib.parse

from ... import httpclient

LATEST_URL = "https://registry.npmjs.org/{name}/latest"
PAGE_URL = "https://www.npmjs.com/package/{name}/v/{version}"
# Con ámbito o sin él (``@scalar/api-reference``, ``mermaid``)
NAME_RE = re.compile(r"^(@[a-z0-9][a-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def project_page(name: str, version: str) -> str:
    """La página de esa versión en npm. Se compone aquí: nunca un enlace que venga en la respuesta."""
    return PAGE_URL.format(name=name, version=version) if NAME_RE.match(str(name or "")) and version else ""


def newest(name: str, rules=None, timeout: float = httpclient.TIMEOUT) -> dict:
    """``{"ok": True, "latest": la última publicada}`` (``rules``: no aplica a npm; la misma forma que PyPI)."""
    if not NAME_RE.match(str(name or "")):
        return {"ok": False, "error": "bad_name"}
    got = httpclient.fetch_json(LATEST_URL.format(name=urllib.parse.quote(name, safe="@")), timeout=timeout)
    if not got["ok"]:
        return got
    data = got.get("data") if isinstance(got.get("data"), dict) else {}
    return {"ok": True, "latest": str(data.get("version") or "")}
