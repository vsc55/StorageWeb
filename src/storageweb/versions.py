"""Versiones y especificadores de PEP 440, lo justo para saber «la más nueva compatible» de un paquete instalado
(*Seguridad → Vulnerabilidades*, ``core/advisories``): ``packaging`` no es dependencia de StorageWeb.

- :func:`key`: una versión comparable (época, número, previa, posterior, de desarrollo), o ``None`` si no se lee.
- :func:`satisfies`: si una versión cumple un especificador (``>=2.1,<3.0.0``, ``==1.4.*``, ``~=2.2``, ``!=1.5``).
- :func:`marker_applies`: si un marcador de entorno aplica aquí (``python_version >= "3.10"``, ``sys_platform ==
  "win32"``…). Lo que no sabe leer (paréntesis, variables raras) cuenta como que aplica: mejor una restricción de
  más que recomendar algo que no se puede instalar.
- :func:`days_since` y :func:`mature`: cuántos días lleva publicada una versión y, si la más nueva es demasiado
  reciente, la más nueva que ya lleva publicada el mínimo (la que se recomienda; PyPI y npm usan la misma regla).

Solo biblioteca estándar.
"""
from __future__ import annotations

import os
import platform
import re
import sys
from datetime import datetime, timedelta, timezone

_VERSION_RE = re.compile(
    r"^\s*v?(?:(?P<epoch>\d+)!)?(?P<release>\d+(?:\.\d+)*)"
    r"(?:[-_.]?(?P<pre_l>a|b|c|rc|alpha|beta|pre|preview)[-_.]?(?P<pre_n>\d*))?"
    r"(?:-(?P<post_n1>\d+)|[-_.]?(?:post|rev|r)[-_.]?(?P<post_n2>\d*))?"
    r"(?:[-_.]?dev[-_.]?(?P<dev_n>\d*))?(?:\+[a-z0-9]+(?:[-_.][a-z0-9]+)*)?\s*$", re.I)
_PRE_RANK = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "c": 2, "rc": 2, "pre": 2, "preview": 2}
_INF = float("inf")
_CLAUSE_RE = re.compile(r"^\s*(~=|===|==|!=|<=|>=|<|>)\s*([^\s,]+)\s*$")


_CANON_RE = re.compile(r"[-_.]+")


def canonical(name: str) -> str:
    """Un nombre de paquete como los compara PEP 503: minúsculas y cada tramo de ``-_.`` un guion (también como lo
    sirve PyPI sin redirigir)."""
    return _CANON_RE.sub("-", str(name or "").strip()).lower()


def _parts(value: str):
    m = _VERSION_RE.match(str(value or ""))
    if not m:
        return None
    release = tuple(int(p) for p in m.group("release").split("."))
    pre = (_PRE_RANK[m.group("pre_l").lower()], int(m.group("pre_n") or 0)) if m.group("pre_l") else None
    post_raw = m.group("post_n1") if m.group("post_n1") is not None else m.group("post_n2")
    post = int(post_raw or 0) if post_raw is not None else None
    dev = int(m.group("dev_n") or 0) if m.group("dev_n") is not None else None
    return int(m.group("epoch") or 0), release, pre, post, dev


def key(value: str) -> tuple | None:
    """Una versión comparable como manda PEP 440 (las ``.dev`` antes que las previas, estas antes que la final y la
    final antes que las ``.post``); ``None`` si no se lee."""
    parts = _parts(value)
    if parts is None:
        return None
    epoch, release, pre, post, dev = parts
    trimmed = release
    while len(trimmed) > 1 and trimmed[-1] == 0:
        trimmed = trimmed[:-1]
    if pre is None and post is None and dev is not None:
        pre_key = (-_INF, 0)
    elif pre is None:
        pre_key = (_INF, 0)
    else:
        pre_key = pre
    return (epoch, trimmed, pre_key, -_INF if post is None else post, _INF if dev is None else dev)


def is_prerelease(value: str) -> bool:
    parts = _parts(value)
    return bool(parts) and (parts[2] is not None or parts[4] is not None)


def _release(value: str) -> tuple[int, ...]:
    parts = _parts(value)
    return parts[1] if parts else ()


def _prefix_match(version: str, prefix: str) -> bool:
    """``==1.4.*``: la versión empieza por ``1.4`` (con ceros a la derecha si hace falta)."""
    want = tuple(int(p) for p in prefix.split(".") if p.isdigit())
    have = _release(version)
    have = have + (0,) * max(0, len(want) - len(have))
    return have[:len(want)] == want


def _clause(version: str, op: str, target: str) -> bool:
    if op == "===":
        return version.strip() == target.strip()
    if target.endswith(".*"):
        inside = _prefix_match(version, target[:-2])
        return inside if op == "==" else (not inside if op == "!=" else True)
    a, b = key(version), key(target)
    if a is None or b is None:
        return True                     # no se sabe leer: no se descarta por esto
    if op == "~=":
        release = _release(target)
        if len(release) < 2:
            return a >= b
        return a >= b and _prefix_match(version, ".".join(str(p) for p in release[:-1]))
    return {"==": a == b, "!=": a != b, "<=": a <= b, ">=": a >= b, "<": a < b, ">": a > b}[op]


def satisfies(version: str, spec: str) -> bool:
    """Si ``version`` cumple todas las cláusulas de ``spec`` (separadas por comas; vacío = cualquiera)."""
    for clause in (spec or "").replace("(", "").replace(")", "").split(","):
        if not clause.strip():
            continue
        m = _CLAUSE_RE.match(clause)
        if m and not _clause(version, m.group(1), m.group(2)):
            return False
    return True


# --------------------------------------------------------------------------- marcadores de entorno

def _environment() -> dict[str, str]:
    return {"python_version": "%d.%d" % sys.version_info[:2],
            "python_full_version": platform.python_version(), "sys_platform": sys.platform,
            "platform_system": platform.system(), "os_name": os.name, "platform_machine": platform.machine(),
            "implementation_name": sys.implementation.name, "platform_python_implementation": platform.python_implementation()}


_MARKER_RE = re.compile(r"""^\s*(?:(\w+)\s*(===|==|!=|<=|>=|~=|<|>|not\s+in|in)\s*(['"])(.*?)\3"""
                        r"""|(['"])(.*?)\5\s*(===|==|!=|<=|>=|~=|<|>|not\s+in|in)\s*(\w+))\s*$""")
_VERSION_VARS = {"python_version", "python_full_version"}


def _marker_clause(text: str, env: dict[str, str]) -> bool | None:
    m = _MARKER_RE.match(text)
    if not m:
        return None
    if m.group(1):
        var, op, value, left = m.group(1), m.group(2), m.group(4), False
    else:
        var, op, value, left = m.group(8), m.group(7), m.group(6), True
    if var not in env:
        return None
    have = env[var]
    op = " ".join(op.split())
    if op in ("in", "not in"):
        inside = (have in value) if not left else (value in have)
        return inside if op == "in" else not inside
    if var in _VERSION_VARS and op not in ("===",):
        return _clause(have, op, value) if not left else _clause(value, op, have)
    return {"==": have == value, "!=": have != value, "===": have == value}.get(op)


def marker_applies(marker: str, env: dict[str, str] | None = None) -> bool:
    """Si el marcador de entorno aplica aquí. ``extra == …`` no se mira (lo decide quien llama); lo que no se sabe
    leer cuenta como que aplica."""
    text = (marker or "").strip()
    if not text:
        return True
    if "(" in text or ")" in text:
        return True
    env = env or _environment()
    for alternative in re.split(r"\s+or\s+", text):
        verdicts = []
        for clause in re.split(r"\s+and\s+", alternative):
            if re.match(r"""^\s*extra\s*==""", clause):
                continue
            verdict = _marker_clause(clause, env)
            verdicts.append(True if verdict is None else verdict)
        if all(verdicts):
            return True
    return False


def days_since(published: str, now: datetime | None = None) -> int | None:
    """Días enteros desde ``published`` (ISO 8601, como la dan PyPI y npm: ``2026-11-04T09:12:30.5Z``); ``None`` si
    no se sabe leer."""
    text = str(published or "").strip()
    if not text:
        return None
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0, ((now or datetime.now(timezone.utc)) - when).days)


def settles_on(published: str, min_days: int) -> str:
    """El día (ISO, «2026-12-11») en que una versión publicada en ``published`` cumple ``min_days`` días; «» si no se
    sabe leer la fecha."""
    text = str(published or "").strip()
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None
    except ValueError:
        when = None
    if when is None:
        return ""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (when + timedelta(days=max(0, int(min_days)))).date().isoformat()


def mature(found: list[tuple[str, str]], min_days: int, now: datetime | None = None) -> dict:
    """De ``found`` (``[(versión, publicada)]``, de la más nueva a la más vieja): si la más nueva lleva menos de
    ``min_days`` días publicada, ``{"mature": la más nueva que ya los lleva, "mature_at": cuándo se publicó}``; si no
    hace falta (``min_days`` 0, o la más nueva ya es madura) o no hay ninguna, ``{}``. Una fecha que no se sabe no
    cuenta como madura."""
    if not min_days or not found:
        return {}
    first = days_since(found[0][1], now)
    if first is None or first >= min_days:
        return {}
    for version, published in found[1:]:
        days = days_since(published, now)
        if days is not None and days >= min_days:
            return {"mature": version, "mature_at": published}
    return {}
