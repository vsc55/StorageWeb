"""PyPI: la versión más nueva de un paquete de Python que se podría instalar aquí, y la página de cada versión. Todo
lo de hablar con PyPI está aquí (su dirección, su formato); las peticiones pasan por :mod:`storageweb.httpclient`.

«Más nueva» es la más nueva **instalable**: final (ni previa ni de desarrollo), no retirada (*yanked*), para este
Python (``requires_python``) y que cumple lo que piden los demás paquetes instalados (``rules``, de
``core/advisories.constraints``). Si la última publicada no lo es, se dice cuál es y por qué (``blocked``). De cada una,
cuándo se publicó (``latest_at``: su primer archivo subido) y, con ``min_days``, la más nueva instalable que ya lleva
al menos ese tiempo publicada (``mature``, si no es la misma).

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


def _released(files: list) -> str:
    """Cuándo se publicó una versión: la fecha (ISO, UTC) de su primer archivo subido; «» si no se sabe."""
    dates = sorted(str(f.get("upload_time_iso_8601") or "") for f in files
                   if isinstance(f, dict) and f.get("upload_time_iso_8601"))
    return dates[0] if dates else ""


def _installable(releases: dict, rules: list[tuple[str, str]]) -> list[tuple[tuple, str, str]]:
    """Las versiones de ``releases`` que se podrían instalar (final, no retirada, para este Python y que cumplen todas
    las ``rules``, ``[(especificador, quién lo pide)]``), de la más nueva a la más vieja: ``(clave, versión, publicada)``."""
    out = []
    for version, files in (releases or {}).items():
        if not files or versions.is_prerelease(version):
            continue
        usable = [f for f in files if isinstance(f, dict) and not f.get("yanked")]
        if not usable or not _python_ok(usable):
            continue
        if not all(versions.satisfies(version, spec) for spec, _by in rules):
            continue
        k = versions.key(version)
        if k is not None:
            out.append((k, version, _released(usable)))
    return sorted(out, reverse=True)


def newest(name: str, rules: list[tuple[str, str]] | None = None, timeout: float = httpclient.TIMEOUT,
           min_days: int = 0) -> dict:
    """``{"ok": True, "latest": la más nueva instalable, "latest_at": cuándo se publicó}`` y, si la última publicada no
    lo es, ``published_version`` (cuál) y ``blocked`` (``[{"by", "spec"}]``: lo que piden otros paquetes, o ``Python`` y lo que
    exige). Con ``min_days``, si la más nueva lleva menos días publicada, ``mature``/``mature_at``: la más nueva
    instalable que ya los lleva."""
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
    found = _installable(releases, rules)
    latest = found[0][1] if found else published
    out = {"ok": True, "latest": latest, "latest_at": found[0][2] if found else _released(releases.get(published) or [])}
    out.update(versions.mature([(v, at) for _k, v, at in found], min_days))
    if published and latest != published and (versions.key(published) or ()) > (versions.key(latest) or ()):
        blocked = [{"by": by, "spec": spec} for spec, by in rules if not versions.satisfies(published, spec)]
        files = [f for f in releases.get(published) or [] if isinstance(f, dict)]
        if files and not _python_ok(files):
            blocked.append({"by": "Python", "spec": str(files[0].get("requires_python") or "")})
        out.update(published_version=published, blocked=blocked)
    return out
