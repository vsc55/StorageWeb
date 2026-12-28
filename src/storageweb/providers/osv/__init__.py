"""OSV.dev: las vulnerabilidades conocidas de un paquete en una versión (CVE, avisos de GitHub, PYSEC…), su gravedad y
sus otros nombres. Todo lo de hablar con OSV.dev está aquí (sus direcciones, su formato, sus errores); la lógica de
la comprobación, en ``core/advisories``. Las peticiones pasan por :mod:`storageweb.httpclient`.

* :func:`query` — los avisos de muchas ``(ecosistema, nombre, versión)`` en UNA petición.
* :func:`details` — de un aviso: lo grave que es, de qué trata y sus alias (otro nombre del mismo fallo).
* :func:`advisory_url`, :func:`cve_of`, :func:`cve_url` — los enlaces, compuestos aquí y solo con identificadores que
  lo parecen (llegan de la red y acaban en una página).

Nunca lanzan: un fallo es ``{"ok": False, "error": …}`` (los de :func:`storageweb.httpclient.fetch_json`, más
``bad_id`` y ``length_mismatch``)."""
from __future__ import annotations

import re

from ... import httpclient
from .cvss import RATINGS, cvss_score, rating_of

__all__ = ["RATINGS", "advisory_url", "cve_of", "cve_url", "cvss_score", "details", "query", "rating_of"]

# Solo por HTTPS: estas respuestas deciden qué se actualiza, y una petición degradada la contesta otro
BATCH_URL = "https://api.osv.dev/v1/querybatch"
VULN_API = "https://api.osv.dev/v1/vulns/{advisory_id}"
VULN_PAGE = "https://osv.dev/vulnerability/{advisory_id}"
CVE_PAGE = "https://www.cve.org/CVERecord?id={cve}"

ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{2,63}$")
CVE_RE = re.compile(r"^CVE-\d{4}-\d{4,}$")
SUMMARY_CHARS = 300


def advisory_url(advisory_id: str) -> str:
    """Dónde se lee un aviso (osv.dev), o ``""`` si el identificador no lo parece."""
    return VULN_PAGE.format(advisory_id=advisory_id) if ID_RE.match(str(advisory_id or "")) else ""


def cve_of(*names) -> str:
    """El primer CVE entre los nombres de un aviso (el suyo y sus alias), o ``""``."""
    return next((str(n) for n in names if CVE_RE.match(str(n or ""))), "")


def cve_url(cve: str) -> str:
    """La ficha del CVE (cve.org), solo para un identificador con forma de CVE."""
    return CVE_PAGE.format(cve=cve) if CVE_RE.match(str(cve or "")) else ""


def query(packages: list[tuple[str, str, str]], timeout: float) -> dict:
    """Los avisos de cada ``(ecosistema, nombre, versión)``, en UNA petición: ``{"ok": True, "by_pin": {terna:
    [identificadores]}, "asked": n}``. Por la terna y no por el nombre: el mismo nombre puede estar en dos
    ecosistemas. OSV contesta en el orden preguntado; con otra longitud, emparejar sería nombrar el paquete
    equivocado (``length_mismatch``)."""
    pins = [tuple(p) for p in packages]
    if not pins:
        return {"ok": True, "by_pin": {}, "asked": 0}
    queries = [{"package": {"name": name, "ecosystem": ecosystem}, "version": version}
               for ecosystem, name, version in pins]
    got = httpclient.fetch_json(BATCH_URL, json={"queries": queries}, timeout=timeout)
    if not got["ok"]:
        return got
    results = (got["data"] or {}).get("results") if isinstance(got["data"], dict) else None
    if not isinstance(results, list) or len(results) != len(pins):
        return {"ok": False, "error": "length_mismatch" if isinstance(results, list) else "not_json"}
    by_pin = {}
    for pin, res in zip(pins, results, strict=True):
        ids = [str(v.get("id") or "") for v in ((res or {}).get("vulns") or []) if isinstance(v, dict)]
        by_pin[pin] = sorted(i for i in ids if ID_RE.match(i))   # llegan de la red y acaban en una URL
    return {"ok": True, "by_pin": by_pin, "asked": len(pins)}


def _published_rating(record: dict) -> str:
    """La gravedad que publicó la propia base de datos (los avisos de GitHub la llevan; los PYSEC, no)."""
    raw = str(((record or {}).get("database_specific") or {}).get("severity") or "").lower()
    return "moderate" if raw == "medium" else (raw if raw in RATINGS else "")


def details(advisory_id: str, timeout: float) -> dict:
    """Lo grave que es un aviso y de qué trata, de su propio registro: ``severity`` (la publicada o, sin ella, la de
    su vector CVSS 3.x), ``severity_published``, ``score``, ``vector``, ``summary`` y ``aliases``."""
    if not advisory_url(advisory_id):
        return {"ok": False, "error": "bad_id"}
    got = httpclient.fetch_json(VULN_API.format(advisory_id=advisory_id), timeout=timeout)
    if not got["ok"]:
        return got
    record = got["data"] if isinstance(got["data"], dict) else {}
    score, vector = None, ""
    for entry in record.get("severity") or []:
        value = cvss_score(entry.get("score")) if isinstance(entry, dict) else None
        if value is not None and (score is None or value > score):
            score, vector = value, str(entry.get("score") or "")
    published = _published_rating(record)
    return {"ok": True, "aliases": [str(a) for a in (record.get("aliases") or []) if a],
            "severity": published or rating_of(score), "severity_published": bool(published), "score": score,
            "vector": vector, "summary": str(record.get("summary") or "")[:SUMMARY_CHARS]}
