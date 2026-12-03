"""PyPI: la versión más nueva de un paquete de Python que se podría instalar aquí, y la página de cada versión. Todo
lo de hablar con PyPI está aquí (su dirección, su formato); las peticiones pasan por :mod:`storageweb.httpclient`.

«Más nueva» es la más nueva **instalable**: final (ni previa ni de desarrollo), no retirada (*yanked*), para este
Python (``requires_python``) y que cumple lo que piden los demás paquetes instalados (``rules``, de
``core/advisories.constraints``). Si la última publicada no lo es, se dice cuál es y por qué (``blocked``).

Nunca lanza: un fallo es ``{"ok": False, "error": …}`` (los de :func:`storageweb.httpclient.fetch_json`, más
``bad_name``)."""
from __future__ import annotations

import re
import sys

from ... import httpclient, versions

# Solo por HTTPS; el nombre, normalizado (PEP 503): PyPI lo sirve así sin redirigir (y las redirecciones no se siguen)
JSON_URL = "https://pypi.org/pypi/{name}/json"
PAGE_URL = "https://pypi.org/project/{name}/{version}/"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def project_page(name: str, version: str) -> str:
    """La página de esa versión en PyPI (sus novedades y sus enlaces). Se compone aquí: nunca un enlace que venga en
    la respuesta."""
    return PAGE_URL.format(name=name, version=version) if NAME_RE.match(str(name or "")) and version else ""


def _python_ok(files: list) -> bool:
    """Si alguno de los archivos de una versión se puede instalar con este Python (``requires_python``)."""
    here = "%d.%d.%d" % sys.version_info[:3]
    return any(versions.satisfies(here, str(f.get("requires_python") or "")) for f in files)


def _installable(releases: dict, rules: list[tuple[str, str]]) -> str:
    """La versión más nueva de ``releases`` que se podría instalar: final, no retirada, para este Python y que cumple
    todas las ``rules`` (``[(especificador, quién lo pide)]``)."""
    best, best_key = "", None
    for version, files in (releases or {}).items():
        if not files or versions.is_prerelease(version):
            continue
        usable = [f for f in files if isinstance(f, dict) and not f.get("yanked")]
        if not usable or not _python_ok(usable):
            continue
        if not all(versions.satisfies(version, spec) for spec, _by in rules):
            continue
        k = versions.key(version)
        if k is not None and (best_key is None or k > best_key):
            best, best_key = version, k
    return best


def newest(name: str, rules: list[tuple[str, str]] | None = None, timeout: float = httpclient.TIMEOUT) -> dict:
    """``{"ok": True, "latest": la más nueva instalable}`` y, si la última publicada no lo es, ``newest`` (cuál) y
    ``blocked`` (``[{"by", "spec"}]``: lo que piden otros paquetes, o ``Python`` y lo que exige)."""
    if not NAME_RE.match(str(name or "")):
        return {"ok": False, "error": "bad_name"}
    got = httpclient.fetch_json(JSON_URL.format(name=versions.canonical(name)), timeout=timeout)
    if not got["ok"]:
        return got
    data = got.get("data") if isinstance(got.get("data"), dict) else {}
    published = str((data.get("info") or {}).get("version") or "")
    releases = data.get("releases") or {}
    if not releases:
        return {"ok": True, "latest": published}
    rules = list(rules or [])
    latest = _installable(releases, rules) or published
    out = {"ok": True, "latest": latest}
    if published and latest != published and (versions.key(published) or ()) > (versions.key(latest) or ()):
        blocked = [{"by": by, "spec": spec} for spec, by in rules if not versions.satisfies(published, spec)]
        files = [f for f in releases.get(published) or [] if isinstance(f, dict)]
        if files and not _python_ok(files):
            blocked.append({"by": "Python", "spec": str(files[0].get("requires_python") or "")})
        out.update(newest=published, blocked=blocked)
    return out
