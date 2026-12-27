"""Las vulnerabilidades conocidas (OSV.dev: una consulta en lote y el detalle de cada aviso, con los alias juntos),
cuánto lleva publicada una versión nueva (``ripeness``), la comprobación entera (``check``) y el aviso del Resumen.
"""
from __future__ import annotations

import functools

from ... import versions
from ...clock import now_iso
from ...i18n import _, _l, format_day, ngettext
from ...providers import osv
from ...providers.osv import RATINGS
from ..alerts import alert, source
from ..diagnostics import ECOSYSTEM_KINDS
from .common import ECOSYSTEMS, MAX_DETAILS, RESULT_KEY, TIMEOUT, _pool, project_url
from .versions import compare, constraints, latest_version


def vulnerabilities(rows: list[dict], timeout: float = TIMEOUT) -> dict:
    """Los avisos conocidos de cada ``(ecosistema, nombre, versión)`` instalada, en UNA petición a OSV.dev (lo que no
    está instalado no es vulnerable)."""
    return osv.query([(r["ecosystem"], r["name"], r["installed"]) for r in rows if r.get("installed")], timeout)


def collapse_aliases(ids, details: dict) -> dict:
    """``{identificador: el que lo representa}``: una vulnerabilidad, una entrada (un GHSA, un PYSEC y un CVE del
    mismo fallo contados aparte dirían tres veces más de lo que hay). Gana el que publicó gravedad y, a igualdad,
    el primero por orden, para que la elección no dependa de qué hilo contestó antes."""
    known = {str(i) for i in ids if i}
    parent = {i: i for i in known}

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for vid in sorted(known):
        for alias in (details.get(vid) or {}).get("aliases") or []:
            if alias in known:
                a, b = find(vid), find(str(alias))
                if a != b:
                    parent[max(a, b)] = min(a, b)
    groups: dict = {}
    for vid in known:
        groups.setdefault(find(vid), []).append(vid)
    out = {}
    for members in groups.values():
        members.sort(key=lambda v: (0 if (details.get(v) or {}).get("severity_published") else 1, v))
        for member in members:
            out[member] = members[0]
    return out


def _grade(detail) -> dict:
    got = detail or {}
    if not got.get("ok"):
        return {"severity": "", "score": None, "severity_published": False, "summary": ""}
    return {"severity": str(got.get("severity") or ""), "score": got.get("score"),
            "severity_published": bool(got.get("severity_published")), "summary": str(got.get("summary") or "")}


BARS_SHOWN = 14      # las rayas de la barra de madurez como mucho: con un plazo más largo, cada una son varios días


def ripeness(row: dict, min_days: int, now=None) -> dict:
    """Si la versión más nueva de una fila ya se puede poner, con el plazo ``min_days`` (el de la comprobación). Se
    calcula al enseñarla: los días pasan aunque no se compruebe otra vez.

    ``ripe``: ``ready`` (lista para actualizar: la más nueva ya cumple el plazo, o hay una madura más nueva que la
    instalada, ``mature``), ``wait`` (la más nueva es más reciente y no hay otra) o «» (no hay versión más nueva).
    ``to``/``to_url``/``days``: la versión que se pondría, su página y cuántos días lleva publicada. Si la más nueva
    aún espera: ``later`` (cuál, si no es ``to``), ``ready_on`` (el día en que cumple el plazo, ISO; ``ready_on_text``,
    para enseñarlo) y ``maturity`` (``{"of", "full"}``: la barra de madurez)."""
    out = {"ripe": "", "to": "", "to_url": "", "days": None, "later_version": "", "ready_on": "", "ready_on_text": "",
           "maturity": None}
    if row.get("state") != "behind" or not row.get("latest"):
        return out
    latest, published = str(row["latest"]), str(row.get("latest_at") or "")
    days = versions.days_since(published, now)
    if not min_days or days is None or days >= min_days:
        return {**out, "ripe": "ready", "to": latest, "to_url": str(row.get("url") or ""), "days": days}
    ready_on = versions.settles_on(published, min_days)
    of = min(int(min_days), BARS_SHOWN)
    per = -(-int(min_days) // of)                                     # días por raya (hacia arriba)
    waiting = {"ready_on": ready_on, "ready_on_text": format_day(ready_on) if ready_on else "",
               "maturity": {"of": of, "full": min(of, days // per)}}
    if row.get("mature"):
        return {**out, **waiting, "ripe": "ready", "to": str(row["mature"]), "to_url": str(row.get("mature_url") or ""),
                "days": versions.days_since(str(row.get("mature_at") or ""), now), "later_version": latest}
    return {**out, **waiting, "ripe": "wait", "to": latest, "to_url": str(row.get("url") or ""), "days": days}


def with_ripeness(result: dict | None, now=None) -> dict | None:
    """El resultado guardado con :func:`ripeness` en cada fila (con el plazo con el que se comprobó)."""
    if not result:
        return result
    min_days = int(result.get("min_days") or 0)
    return {**result, "rows": [{**row, **ripeness(row, min_days, now)} for row in result.get("rows") or []]}


def _mature(row: dict, got: dict, installed: str) -> dict:
    """La versión madura que se recomienda en vez de la más nueva (``mature``, ``mature_at``, ``mature_url``), solo si
    es más nueva que la instalada; si no, vacía."""
    mature = str(got.get("mature") or "") if got.get("ok") else ""
    if not mature or (installed and compare(installed, mature) != "behind"):
        return {"mature": "", "mature_at": "", "mature_url": ""}
    return {"mature": mature, "mature_at": str(got.get("mature_at") or ""),
            "mature_url": project_url(row["ecosystem"], row["name"], mature)}


def check(rows: list[dict], timeout: float = TIMEOUT, progress=None, min_days: int = 0) -> dict:
    """Las dos preguntas para cada fila ``{name, installed, ecosystem, group}``: la versión más nueva y los avisos,
    con su gravedad. Devuelve lo que se guarda y enseña (``at``, ``rows``, totales y si OSV contestó).

    ``progress(fase, hechos, total)`` dice por dónde va: ``versions`` (una petición por paquete), ``vulnerabilities``
    (la consulta a OSV.dev, una) y ``details`` (una por aviso distinto, que solo se sabe cuántos son al final).
    ``min_days`` (``vulnerabilities.min_days``): una versión más reciente se enseña como tal y se recomienda la más nueva
    que ya lleva ese tiempo publicada (``mature``), si es más nueva que la instalada."""
    report = progress or (lambda phase, done, total: None)
    rows = [r for r in rows if r.get("name") and r.get("ecosystem") in ECOSYSTEMS]
    pins = sorted({(r["ecosystem"], r["name"]) for r in rows})
    report("versions", 0, len(pins))
    wanted = constraints()            # lo que piden los instalados: «más nueva» = la más nueva que se puede instalar
    latest = _pool(functools.partial(latest_version, wanted=wanted, min_days=min_days), pins, timeout,
                   on_each=lambda n: report("versions", n, len(pins)))
    report("vulnerabilities", 0, 1)
    vulns = vulnerabilities(rows, timeout)
    by_pin = vulns.get("by_pin") or {} if vulns.get("ok") else {}
    every_id = sorted({i for ids in by_pin.values() for i in ids})
    wanted = every_id[:MAX_DETAILS]
    report("details", 0, len(wanted))
    details = _pool(osv.details, wanted, timeout, on_each=lambda n: report("details", n, len(wanted)))
    under = collapse_aliases(every_id, details)
    also: dict = {}
    for vid, keeper in under.items():
        if vid != keeper:
            also.setdefault(keeper, []).append(vid)
    out_rows = []
    for row in rows:
        installed = str(row.get("installed") or "")
        got = latest.get((row["ecosystem"], row["name"])) or {}
        latest_found = str(got.get("latest") or "") if got.get("ok") else ""
        kept = sorted({under.get(i, i) for i in by_pin.get((row["ecosystem"], row["name"], installed)) or []})
        found = []
        for i in kept:
            # Su CVE (si lo tiene: él mismo, uno de los avisos que se juntaron con él o uno de sus alias)
            cve = osv.cve_of(i, *(also.get(i) or []), *((details.get(i) or {}).get("aliases") or []))
            found.append({"id": i, "url": osv.advisory_url(i), "aliases": sorted(also.get(i) or []), "cve": cve,
                          "cve_url": osv.cve_url(cve), **_grade(details.get(i))})
        found.sort(key=lambda v: (-RATINGS.index(v["severity"]) if v["severity"] in RATINGS else 1, v["id"]))
        worst_rank = max((RATINGS.index(v["severity"]) for v in found if v["severity"] in RATINGS), default=0)
        out_rows.append({"name": row["name"], "ecosystem": row["ecosystem"], "group": row.get("group", ""),
                         # Su origen: lo que activa (un extra) o quién la pide (otra biblioteca)
                         "feature": str(row.get("feature") or ""), "required_by": list(row.get("required_by") or []),
                         "kind": ECOSYSTEM_KINDS.get(row["ecosystem"], row["ecosystem"]),
                         "installed": installed, "latest": latest_found,
                         # La última publicada, si no se puede instalar aquí, y quién lo impide
                         "published_version": str(got.get("published_version") or "") if got.get("ok") else "",
                         "blocked": got.get("blocked") or [] if got.get("ok") else [],
                         "state": compare(installed, latest_found) if latest_found else "unknown",
                         # Cuándo se publicó la más nueva y, si es más reciente que el plazo, la madura que se
                         # recomienda (solo si es más nueva que la instalada)
                         "latest_at": str(got.get("latest_at") or "") if got.get("ok") else "",
                         **_mature(row, got, installed),
                         "url": project_url(row["ecosystem"], row["name"], latest_found) if latest_found else "",
                         "error": "" if got.get("ok") else str(got.get("error") or ""), "vulns": found,
                         # Para ordenar la columna: la peor gravedad pesa más que el número de avisos
                         "risk": worst_rank * 1000 + len(found)})
    out_rows.sort(key=_row_order)
    return {"at": now_iso(), "rows": out_rows, "min_days": int(min_days or 0),
            "vulns_ok": bool(vulns.get("ok")), "vulns_error": "" if vulns.get("ok") else str(vulns.get("error") or ""),
            **totals(out_rows)}


def _row_order(row: dict) -> tuple:
    """Los vulnerables primero; luego los atrasados; luego por nombre."""
    return (not row["vulns"], row["state"] != "behind", row["name"].lower())


def asked_at(result: dict) -> str:
    """Cuándo contestó OSV por última vez, que es de cuándo son las vulnerabilidades de ``result``: la hora de la propia
    comprobación o, si en ella no contestó, la que dejó :func:`keep_known`. ``""`` si no ha contestado nunca."""
    return str((result.get("at") if result.get("vulns_ok") else result.get("vulns_at")) or "")


def keep_known(result: dict, previous: dict | None) -> dict:
    """``result`` con las vulnerabilidades que ya se conocían (las de ``previous``, el último resultado guardado) si esta
    vez OSV no contestó: que no se haya podido preguntar no quiere decir que ya no las haya. ``vulns_ok`` sigue diciendo
    que no contestó, y ``vulns_at``, de cuándo son. Solo las de la misma versión instalada: de otra no se sabe nada."""
    if result.get("vulns_ok") or not previous:
        return result
    known = {(r.get("ecosystem"), r.get("name"), r.get("installed")): r for r in previous.get("rows") or []}
    rows = []
    for row in result["rows"]:
        before = known.get((row["ecosystem"], row["name"], row["installed"])) or {}
        rows.append({**row, "vulns": before.get("vulns") or [], "risk": before.get("risk") or 0})
    rows.sort(key=_row_order)
    return {**result, "rows": rows, "vulns_at": asked_at(previous), **totals(rows)}


def totals(rows: list[dict]) -> dict:
    """Las cifras de un resultado a partir de sus filas: ``checked_count``, ``behind``, ``vuln_total`` (avisos DISTINTOS: el
    mismo en dos filas es uno), ``vulnerable_count`` y ``worst`` (la peor gravedad). También para el simulador de las
    herramientas de desarrollo (web/devtools/), que inventa avisos en un resultado guardado."""
    severities = [v["severity"] for r in rows for v in r.get("vulns") or []]
    return {"checked_count": len(rows), "behind": sum(1 for r in rows if r.get("state") == "behind"),
            "unknown": sum(1 for r in rows if r.get("state") == "unknown" and not r.get("vulns")),
            "vuln_total": len({v["id"] for r in rows for v in r.get("vulns") or []}),
            "vulnerable_count": sum(1 for r in rows if r.get("vulns")),
            "worst": max(severities, key=lambda s: RATINGS.index(s) if s in RATINGS else -1) if severities else ""}


@source("advisories", order=45)
def _vulnerable_packages(ctx):
    """Si la última comprobación encontró vulnerabilidades, se dice en el Resumen hasta la siguiente. Si no, y hay
    bibliotecas por actualizar (listas, o con una versión nueva que aún espera al plazo), un aviso informativo con punto
    (naranja) en el menú: algo pendiente en Vulnerabilidades, sin urgencia."""
    last = (ctx.maint_state or {}).get(RESULT_KEY) or {}
    total = int(last.get("vuln_total") or 0)
    if not total:
        rows = (with_ripeness(last) or {}).get("rows") or [] if last else []
        ready = sum(1 for r in rows if r.get("ripe") == "ready")
        waiting = [r for r in rows if r.get("ripe") == "wait"]
        if ready:
            return [alert("info", "ready_to_update",
                          ngettext("%(num)s library ready to update", "%(num)s libraries ready to update", ready),
                          _("Their newer version has been out for the waiting period: it can be updated."),
                          "vulnerabilities", _("See the libraries"), "advisories", mark=True)]
        if waiting:
            soonest = min(waiting, key=lambda r: str(r.get("ready_on") or "9999"))   # la que antes estará lista
            return [alert("info", "waiting_to_update",
                          ngettext("%(num)s library with a newer version waiting", "%(num)s libraries with a newer version waiting",
                                   len(waiting)),
                          _("Its newer version is still too recent; the next one will be ready on %(day)s.",
                            day=soonest.get("ready_on_text") or "—"),
                          "vulnerabilities", _("See the libraries"), "advisories", mark=True)]
        return []
    when = asked_at(last)[:10]
    tone = "bad" if last.get("worst") in ("high", "critical") else "warn"
    return [alert(tone, "vulnerable_packages",
                  ngettext("%(num)s known vulnerability in the installed libraries",
                           "%(num)s known vulnerabilities in the installed libraries", total),
                  _("Found in the check of %(date)s. Update those libraries and check again.", date=when),
                  "vulnerabilities", _("See the libraries"), "advisories")]


# Los grupos de la tabla de Vulnerabilidades, en su orden, con su título
STATE_GROUPS = (("vulns", _l("With vulnerabilities")), ("ready", _l("Ready to update")), ("wait", _l("Waiting")),
                ("unknown", _l("Newest version not known")), ("ok", _l("Up to date")))


def by_state(rows: list[dict]) -> dict:
    """Las filas de una comprobación como las enseña la página: ``groups`` (los de :data:`STATE_GROUPS`, en orden:
    con vulnerabilidades; y de las demás, las listas para actualizar, las que esperan al plazo, las que no se sabe su
    versión nueva y las que están al día, cada una ``(clave, título, filas)``) y ``counts`` (las cifras de la banda:
    con versión nueva, listas, esperando —con o sin vulnerabilidades—, sin saber y con vulnerabilidades)."""
    clean = [r for r in rows if not r.get("vulns")]
    found = {"vulns": [r for r in rows if r.get("vulns")],
             "ready": [r for r in clean if r.get("ripe") == "ready"],
             "wait": [r for r in clean if r.get("ripe") == "wait"],
             "unknown": [r for r in clean if r.get("state") == "unknown"],
             "ok": [r for r in clean if r.get("state") == "current"]}
    counts = {"behind": sum(1 for r in rows if r.get("state") == "behind"),
              "ready": sum(1 for r in rows if r.get("ripe") == "ready"),
              "wait": sum(1 for r in rows if r.get("ripe") == "wait"),
              "unknown": len(found["unknown"]), "vulnerable": len(found["vulns"])}
    return {"groups": [(key, label, found[key]) for key, label in STATE_GROUPS], "counts": counts}
