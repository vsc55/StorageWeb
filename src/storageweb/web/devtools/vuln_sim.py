"""Vulnerabilidades conocidas (CVE) y versiones nuevas simuladas en varias bibliotecas (``/_dev/advisories``): en las
comprobaciones que se hagan mientras está encendido (envolviendo ``advisories.job.check``) y, al momento, en el
último resultado guardado (y quitarlas).
"""
from __future__ import annotations

from flask import jsonify, request

from .common import _adv_sim, _installed, bp


# Varias bibliotecas, de orígenes distintos (lo que pide StorageWeb, un extra, una dependencia de otra, una de
# JavaScript), cada una con una gravedad: para ver la página, el árbol, el diagrama, el Resumen y el modal con CVE
_SIM_PICKS = ("required", "optional", "other", "javascript", "other")


_SIM_GRADES = (("critical", 9.8), ("high", 8.1), ("moderate", 5.3), ("low", 3.1), ("high", 7.5))


SIM_NEWER = 4             # las bibliotecas con una versión nueva inventada (otras que las de las vulnerabilidades)


def _bumped(version: str) -> str:
    """La versión siguiente a ``version`` (su última parte numérica, uno más; lo de detrás, fuera): la «más nueva»
    inventada. ``2.9.0.post0`` → ``2.9.1``."""
    parts = str(version or "0").split(".")
    for i in range(len(parts) - 1, -1, -1):
        if parts[i].isdigit():
            return ".".join([*parts[:i], str(int(parts[i]) + 1)])
    return f"{version}.1"


def _pick(rows: list[dict], taken: list[dict]) -> list[dict]:
    """Una biblioteca de cada origen de ``_SIM_PICKS`` (una dependencia de otra, de las que alguien pide), sin repetir
    ninguna de ``taken``."""
    chosen: list[dict] = []
    for group in _SIM_PICKS:
        found = next((r for r in rows if r.get("group") == group and r not in chosen and r not in taken
                      and (group != "other" or r.get("required_by"))), None)
        if found is not None:
            chosen.append(found)
    return chosen


def _with_fake_vulns(result: dict) -> dict:
    """Una copia de un resultado de la comprobación con vulnerabilidades (``SIM-…``, con su CVE) y versiones nuevas
    inventadas, cada cosa en varias bibliotecas de orígenes distintos, y sus cifras rehechas (``advisories.totals``)."""
    from ...core import advisories  # noqa: PLC0415
    from ...providers import osv  # noqa: PLC0415
    rows = [dict(r, vulns=list(r.get("vulns") or [])) for r in result.get("rows") or []]
    chosen = _pick(rows, [])
    # Versiones nuevas en otras (con la página de esa versión, como las de verdad)
    for row in _pick(rows, chosen)[:SIM_NEWER]:
        row["latest"] = _bumped(row.get("installed"))
        row["state"] = "behind"
        row["url"] = advisories.project_url(row.get("ecosystem", ""), row.get("name", ""), row["latest"])
    for n, row in enumerate(chosen):
        severity, score = _SIM_GRADES[n % len(_SIM_GRADES)]
        cve = f"CVE-2026-9{n:04d}"
        row["vulns"].append({"id": f"SIM-2026-{n + 1:04d}", "url": "https://osv.dev/", "aliases": [cve],
                             "cve": cve, "cve_url": osv.cve_url(cve),
                             "severity": severity, "score": score, "severity_published": True,
                             "summary": "Vulnerabilidad simulada (herramientas de desarrollo)"})
        row["risk"] = osv.RATINGS.index(severity) * 1000 + len(row["vulns"])
    rows.sort(key=lambda r: (not r["vulns"], r.get("state") != "behind", str(r.get("name")).lower()))
    return {**result, "rows": rows, "vulns_ok": True, "vulns_error": "", **advisories.totals(rows)}


def _install_advisories_sim() -> None:
    """Con el simulador encendido, cada comprobación (el botón y la tarea) sale con las vulnerabilidades inventadas.
    Se envuelve donde se llama: la comprobación en marcha (``advisories.job``)."""
    from ...core.advisories import job as advisories_job  # noqa: PLC0415
    original = advisories_job.check

    def check(*args, **kwargs):
        result = original(*args, **kwargs)
        return _with_fake_vulns(result) if _adv_sim["on"] else result

    _installed.setdefault("patches", []).append((advisories_job, "check", original))
    advisories_job.check = check


@bp.post("/_dev/advisories")
def advisories_sim():
    """Vulnerabilidades simuladas: ``{"on": bool}`` en las comprobaciones siguientes; ``{"apply": true}`` las pone ya en
    el último resultado guardado (se guarda el real); ``{"apply": false}`` lo devuelve como era."""
    from ...core import advisories, maintenance  # noqa: PLC0415
    from ..context import get_db  # noqa: PLC0415
    body = request.get_json(silent=True) or {}
    if "on" in body:
        _adv_sim["on"] = bool(body["on"])
    if "apply" in body:
        conn = get_db()
        last = maintenance.state(conn).get(advisories.RESULT_KEY)
        if body["apply"] and last:
            if _adv_sim["saved"] is None:
                _adv_sim["saved"] = last
            maintenance.put_state(conn, advisories.RESULT_KEY, _with_fake_vulns(_adv_sim["saved"]))
        elif not body["apply"] and _adv_sim["saved"] is not None:
            maintenance.put_state(conn, advisories.RESULT_KEY, _adv_sim["saved"])
            _adv_sim["saved"] = None
        conn.commit()
    return jsonify(advisories={"on": _adv_sim["on"], "applied": _adv_sim["saved"] is not None})
