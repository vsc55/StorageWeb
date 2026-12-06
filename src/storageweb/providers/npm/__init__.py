"""npm: la versión más nueva de un paquete de JavaScript (las bibliotecas que viajan copiadas con StorageWeb:
Mermaid, highlight.js, Scalar), cuándo se publicó y la página de cada versión. Todo lo de hablar con el registro de npm
está aquí; las peticiones pasan por :mod:`storageweb.httpclient`.

Se pide el documento entero del paquete (todas sus versiones con su fecha, ``time``; unos pocos MB, dentro de
``httpclient.MAX_BODY``): con ``min_days``, si la última es más reciente, se recomienda la más nueva que ya lleva ese
tiempo publicada (``mature``), sin previas ni desaconsejadas (``deprecated``).

Nunca lanza: un fallo es ``{"ok": False, "error": …}`` (los de :func:`storageweb.httpclient.fetch_json`, más
``bad_name``)."""
from __future__ import annotations

import re
import urllib.parse

from ... import httpclient, versions

DOC_URL = "https://registry.npmjs.org/{name}"
PAGE_URL = "https://www.npmjs.com/package/{name}/v/{version}"
# Con ámbito o sin él (``@scalar/api-reference``, ``mermaid``)
NAME_RE = re.compile(r"^(@[a-z0-9][a-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def project_page(name: str, version: str) -> str:
    """La página de esa versión en npm. Se compone aquí: nunca un enlace que venga en la respuesta."""
    return PAGE_URL.format(name=name, version=version) if NAME_RE.match(str(name or "")) and version else ""


def newest(name: str, rules=None, timeout: float = httpclient.TIMEOUT, min_days: int = 0) -> dict:
    """``{"ok": True, "latest": la última publicada, "latest_at": cuándo}`` y, con ``min_days``, ``mature``/
    ``mature_at`` si la última es más reciente (``rules``: no aplica a npm; la misma forma que PyPI)."""
    if not NAME_RE.match(str(name or "")):
        return {"ok": False, "error": "bad_name"}
    got = httpclient.fetch_json(DOC_URL.format(name=urllib.parse.quote(name, safe="@")), timeout=timeout)
    if not got["ok"]:
        return got
    data = got.get("data") if isinstance(got.get("data"), dict) else {}
    latest = str((data.get("dist-tags") or {}).get("latest") or "")
    times = data.get("time") if isinstance(data.get("time"), dict) else {}
    every = data.get("versions") if isinstance(data.get("versions"), dict) else {}
    out = {"ok": True, "latest": latest, "latest_at": str(times.get(latest) or "")}
    top = versions.key(latest)
    found = []
    for version, manifest in every.items():
        k = versions.key(version)
        if k is None or "-" in version or (top is not None and k > top):
            continue
        if isinstance(manifest, dict) and manifest.get("deprecated"):
            continue
        found.append((k, version, str(times.get(version) or "")))
    found.sort(reverse=True)
    out.update(versions.mature([(v, at) for _k, v, at in found], min_days))
    return out
