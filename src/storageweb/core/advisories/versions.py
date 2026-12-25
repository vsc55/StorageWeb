"""La versión más nueva de cada biblioteca que se puede instalar: la que cumple lo que piden los demás paquetes
instalados y este Python (``constraints``, ``required_by``), sin previas ni retiradas.
"""
from __future__ import annotations

from importlib import metadata

from ... import versions
from .. import diagnostics
from ..alerts import source
from .common import SOURCES, TIMEOUT, _NUM_RE


def loose_version_key(value: str) -> tuple | None:
    """Una versión comparable (PEP 440, ``storageweb/versions``) o, si no se lee así, sus números; ``None`` si no
    se puede leer (lo honrado es «no se sabe»)."""
    found = versions.key(value)
    if found is not None:
        return (0, found)
    parts = _NUM_RE.findall(str(value or ""))
    return (1, tuple(int(p) for p in parts[:4])) if parts else None


def compare(installed: str, latest: str) -> str:
    """``behind`` / ``current`` / ``unknown``."""
    a, b = loose_version_key(installed), loose_version_key(latest)
    if a is None or b is None or a[0] != b[0]:
        return "unknown"
    return "behind" if b > a else "current"


def _requirements():
    """Lo que pide cada paquete instalado, ``(nombre canónico, especificador, quién lo pide)``. Los marcadores de
    entorno se evalúan (``versions.marker_applies``); los de un *extra* solo cuentan los de StorageWeb (los extras de
    otros paquetes no se sabe si están instalados). Sin poder leer lo instalado, nada."""
    own = diagnostics.canonical("storageweb")
    try:
        dists = list(metadata.distributions())
    except Exception:  # noqa: BLE001
        return
    for dist in dists:
        try:
            by = str((dist.metadata or {}).get("Name") or "")
            requires = dist.requires or []
        except Exception:  # noqa: BLE001
            continue
        for line in requires:
            match = diagnostics.REQUIREMENT_RE.match(line)
            if not match:
                continue
            name, spec, marker = match.group(1), match.group(2).strip().strip("()").strip(), match.group(3) or ""
            if "extra" in marker and diagnostics.canonical(by) != own:
                continue
            if not versions.marker_applies(marker):
                continue
            yield diagnostics.canonical(name), spec, by


def constraints() -> dict[str, list[tuple[str, str]]]:
    """Lo que piden de cada paquete los instalados: ``{nombre canónico: [(especificador, quién lo pide)]}`` (solo lo
    que pide una versión concreta)."""
    out: dict[str, list[tuple[str, str]]] = {}
    for name, spec, by in _requirements():
        if spec:
            out.setdefault(name, []).append((spec, by))
    return out


def required_by() -> dict[str, list[str]]:
    """Quién pide cada paquete instalado (con versión o sin ella): ``{nombre canónico: [nombres]}``, sin repetir y
    por orden alfabético. Lo que no está aquí, no lo pide nadie (se instaló a mano o lo dejó otra cosa)."""
    out: dict[str, set[str]] = {}
    for name, _spec, by in _requirements():
        if by and diagnostics.canonical(by) != name:
            out.setdefault(name, set()).add(by)
    return {name: sorted(names, key=str.lower) for name, names in out.items()}


def latest_version(pin: tuple[str, str], timeout: float = TIMEOUT,
                   wanted: dict[str, list[tuple[str, str]]] | None = None, min_days: int = 0) -> dict:
    """La versión más nueva de ``(ecosistema, nombre)`` que se podría instalar aquí (``latest``, publicada en
    ``latest_at``) y, si la última publicada no lo es, cuál es (``published_version``) y por qué (``blocked``); con ``min_days``,
    si la más nueva es más reciente, la más nueva que ya lleva ese tiempo publicada (``mature``). La pregunta el
    proveedor de su ecosistema; ``wanted``: :func:`constraints` (lo que piden los instalados; en npm no hay)."""
    ecosystem, name = pin
    source = SOURCES.get(ecosystem)
    if source is None:
        return {"ok": False, "error": "bad_name"}
    return source.newest(name, (wanted or {}).get(diagnostics.canonical(name), []), timeout, min_days=min_days)
