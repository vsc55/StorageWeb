"""Qué dice el mundo de las versiones instaladas: si hay una más nueva y si la instalada tiene vulnerabilidades
conocidas (CVE, avisos de GitHub, PYSEC). Basado en el de ServiceSentry (mismo autor).

Lo único de *Sistema → Información* que sale a internet, así que:

* **Nunca lo hace sin que se pida.** Ni al arrancar ni al abrir la página: un servidor en una red aislada que llama
  a pypi.org porque alguien abrió una página es un fallo. Se hace al pulsar un botón o con la tarea de
  mantenimiento ``dependency_check`` (de serie, una vez al día; ``maintenance.schedule``, «Nunca» = solo a mano); las
  dos cosas se auditan.
* **No puede costar nada.** Tiempos de espera cortos, pocas conexiones a la vez, y todo fallo es una frase en la
  página, nunca una excepción; también los parciales: un paquete que PyPI no contesta es una celda desconocida.
* **La lista la hace el servidor** (lo instalado y las bibliotecas de JavaScript copiadas), nunca la petición: si el
  navegador pudiera nombrar los paquetes, StorageWeb preguntaría a un servicio externo lo que otro quisiera.

**Dos fuentes**, cada una su proveedor (``storageweb/providers``: lo de hablar con ellas, sus direcciones y su
formato, está allí; aquí, la comprobación). OSV.dev (``providers/osv``) contesta las vulnerabilidades de todo en UNA
petición (y luego una por aviso distinto, para saber lo grave que es); la versión más nueva es una petición pequeña
por paquete a PyPI o a npm (``providers/pypi``, ``providers/npm``), en un grupo pequeño. Por eso la mitad de las
vulnerabilidades sigue funcionando donde pypi.org está bloqueado.

Las gravedades no son opinión de StorageWeb: la publicada por la base de datos o, si solo hay un vector CVSS 3.x, la
puntuación base que define su especificación.
"""
from __future__ import annotations

import concurrent.futures
import logging
import re
import threading
from pathlib import Path

import functools
from importlib import metadata

from ... import __version__, changes, versions
from ...db import connect
from ...providers import npm, osv, pypi
from ...providers.osv import RATINGS
from .. import audit
from ...i18n import N_, _, format_day, ngettext, _l
from .. import diagnostics, maintenance
from ..alerts import alert, source
from ..diagnostics import KINDS
from ...clock import now_iso

_log = logging.getLogger(__name__)
# Las bibliotecas de JavaScript copiadas (tools/vendor.py): una ruta del paquete, no un import de la capa web
VENDOR_DIR = Path(__file__).resolve().parents[2] / "web" / "static" / "vendor"

# Quién dice la versión más nueva de cada ecosistema (el mismo ``newest``/``project_page`` en cada proveedor)
SOURCES = {"PyPI": pypi, "npm": npm}
ECOSYSTEMS = tuple(SOURCES)

TIMEOUT = 6.0
WORKERS = 8           # pocas conexiones a la vez: un proxy de empresa no tiene por qué ver un abanico
MAX_DETAILS = 60      # avisos distintos de los que se pide el detalle (más, y la columna no es lo primero)
STATE_KEY = "advisories"     # en maintenance_state: la última comprobación, para la página y el Resumen

_NUM_RE = re.compile(r"\d+")


def project_url(ecosystem: str, name: str, version: str) -> str:
    """La página de esa versión (sus novedades): la compone el proveedor de su ecosistema."""
    source = SOURCES.get(ecosystem)
    return source.project_page(name, version) if source and version else ""


def _pool(fn, items, timeout: float, on_each=None) -> dict:
    """``{item: fn(item)}`` en paralelo y acotado; un fallo es un valor, nunca una excepción hacia arriba.
    ``on_each(hechos)`` tras cada uno (la barra de progreso)."""
    out: dict = {}
    if not items:
        return out
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(fn, item, timeout): item for item in items}
        for fut in concurrent.futures.as_completed(futures):
            try:
                out[futures[fut]] = fut.result()
            except Exception as exc:  # noqa: BLE001
                out[futures[fut]] = {"ok": False, "error": "unreachable", "detail": str(exc)[:200]}
            if on_each is not None:
                on_each(len(out))
    return out


# --------------------------------------------------------------------------- versión más nueva

def version_key(value: str) -> tuple | None:
    """Una versión comparable (PEP 440, ``storageweb/versions``) o, si no se lee así, sus números; ``None`` si no
    se puede leer (lo honrado es «no se sabe»)."""
    found = versions.key(value)
    if found is not None:
        return (0, found)
    parts = _NUM_RE.findall(str(value or ""))
    return (1, tuple(int(p) for p in parts[:4])) if parts else None


def compare(installed: str, latest: str) -> str:
    """``behind`` / ``current`` / ``unknown``."""
    a, b = version_key(installed), version_key(latest)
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
    ``latest_at``) y, si la última publicada no lo es, cuál es (``newest``) y por qué (``blocked``); con ``min_days``,
    si la más nueva es más reciente, la más nueva que ya lleva ese tiempo publicada (``mature``). La pregunta el
    proveedor de su ecosistema; ``wanted``: :func:`constraints` (lo que piden los instalados; en npm no hay)."""
    ecosystem, name = pin
    source = SOURCES.get(ecosystem)
    if source is None:
        return {"ok": False, "error": "bad_name"}
    return source.newest(name, (wanted or {}).get(diagnostics.canonical(name), []), timeout, min_days=min_days)


# --------------------------------------------------------------------------- vulnerabilidades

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
        members.sort(key=lambda v: (0 if (details.get(v) or {}).get("published") else 1, v))
        for member in members:
            out[member] = members[0]
    return out


def _grade(detail) -> dict:
    got = detail or {}
    if not got.get("ok"):
        return {"severity": "", "score": None, "published": False, "summary": ""}
    return {"severity": str(got.get("severity") or ""), "score": got.get("score"),
            "published": bool(got.get("published")), "summary": str(got.get("summary") or "")}


MAX_BARS = 14      # las rayas de la barra de madurez como mucho: con un plazo más largo, cada una son varios días


def ripeness(row: dict, min_days: int, now=None) -> dict:
    """Si la versión más nueva de una fila ya se puede poner, con el plazo ``min_days`` (el de la comprobación). Se
    calcula al enseñarla: los días pasan aunque no se compruebe otra vez.

    ``ripe``: ``ready`` (lista para actualizar: la más nueva ya cumple el plazo, o hay una madura más nueva que la
    instalada, ``mature``), ``wait`` (la más nueva es más reciente y no hay otra) o «» (no hay versión más nueva).
    ``to``/``to_url``/``days``: la versión que se pondría, su página y cuántos días lleva publicada. Si la más nueva
    aún espera: ``later`` (cuál, si no es ``to``), ``ready_on`` (el día en que cumple el plazo, ISO; ``ready_day``,
    para enseñarlo) y ``bars`` (``{"of", "full"}``: la barra de madurez)."""
    out = {"ripe": "", "to": "", "to_url": "", "days": None, "later": "", "ready_on": "", "ready_day": "",
           "bars": None}
    if row.get("state") != "behind" or not row.get("latest"):
        return out
    latest, published = str(row["latest"]), str(row.get("latest_at") or "")
    days = versions.days_since(published, now)
    if not min_days or days is None or days >= min_days:
        return {**out, "ripe": "ready", "to": latest, "to_url": str(row.get("url") or ""), "days": days}
    ready_on = versions.settles_on(published, min_days)
    of = min(int(min_days), MAX_BARS)
    per = -(-int(min_days) // of)                                     # días por raya (hacia arriba)
    waiting = {"ready_on": ready_on, "ready_day": format_day(ready_on) if ready_on else "",
               "bars": {"of": of, "full": min(of, days // per)}}
    if row.get("mature"):
        return {**out, **waiting, "ripe": "ready", "to": str(row["mature"]), "to_url": str(row.get("mature_url") or ""),
                "days": versions.days_since(str(row.get("mature_at") or ""), now), "later": latest}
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
    ``min_days`` (``advisories.min_days``): una versión más reciente se enseña como tal y se recomienda la más nueva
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
        newest = str(got.get("latest") or "") if got.get("ok") else ""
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
                         "kind": KINDS.get(row["ecosystem"], row["ecosystem"]),
                         "installed": installed, "latest": newest,
                         # La última publicada, si no se puede instalar aquí, y quién lo impide
                         "newest": str(got.get("newest") or "") if got.get("ok") else "",
                         "blocked": got.get("blocked") or [] if got.get("ok") else [],
                         "state": compare(installed, newest) if newest else "unknown",
                         # Cuándo se publicó la más nueva y, si es más reciente que el plazo, la madura que se
                         # recomienda (solo si es más nueva que la instalada)
                         "latest_at": str(got.get("latest_at") or "") if got.get("ok") else "",
                         **_mature(row, got, installed),
                         "url": project_url(row["ecosystem"], row["name"], newest) if newest else "",
                         "error": "" if got.get("ok") else str(got.get("error") or ""), "vulns": found,
                         # Para ordenar la columna: la peor gravedad pesa más que el número de avisos
                         "risk": worst_rank * 1000 + len(found)})
    # Los vulnerables primero; luego los atrasados; luego por nombre
    out_rows.sort(key=lambda r: (not r["vulns"], r["state"] != "behind", r["name"].lower()))
    return {"at": now_iso(), "rows": out_rows, "min_days": int(min_days or 0),
            "vulns_ok": bool(vulns.get("ok")), "vulns_error": "" if vulns.get("ok") else str(vulns.get("error") or ""),
            "vuln_asked": int(vulns.get("asked") or 0) if vulns.get("ok") else 0, **totals(out_rows)}


def totals(rows: list[dict]) -> dict:
    """Las cifras de un resultado a partir de sus filas: ``checked``, ``behind``, ``vuln_total`` (avisos DISTINTOS: el
    mismo en dos filas es uno), ``vuln_packages`` y ``worst`` (la peor gravedad). También para el simulador de las
    herramientas de desarrollo (web/devtools.py), que inventa avisos en un resultado guardado."""
    severities = [v["severity"] for r in rows for v in r.get("vulns") or []]
    return {"checked": len(rows), "behind": sum(1 for r in rows if r.get("state") == "behind"),
            "unknown": sum(1 for r in rows if r.get("state") == "unknown" and not r.get("vulns")),
            "vuln_total": len({v["id"] for r in rows for v in r.get("vulns") or []}),
            "vuln_packages": sum(1 for r in rows if r.get("vulns")),
            "worst": max(severities, key=lambda s: RATINGS.index(s) if s in RATINGS else -1) if severities else ""}


# --------------------------------------------------------------------------- aviso del Resumen

@source("advisories", order=45)
def _vulnerable_packages(ctx):
    """Si la última comprobación encontró vulnerabilidades, se dice en el Resumen hasta la siguiente. Si no, y hay
    bibliotecas por actualizar (listas, o con una versión nueva que aún espera al plazo), un aviso informativo con punto
    (naranja) en el menú: algo pendiente en Vulnerabilidades, sin urgencia."""
    last = (ctx.maint_state or {}).get(STATE_KEY) or {}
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
                            day=soonest.get("ready_day") or "—"),
                          "vulnerabilities", _("See the libraries"), "advisories", mark=True)]
        return []
    when = str(last.get("at") or "")[:10]
    level = "danger" if last.get("worst") in ("high", "critical") else "warn"
    return [alert(level, "vulnerable_packages",
                  ngettext("%(num)s known vulnerability in the installed libraries",
                           "%(num)s known vulnerabilities in the installed libraries", total),
                  _("Found in the check of %(date)s. Update those libraries and check again.", date=when),
                  "vulnerabilities", _("See the libraries"), "advisories")]


# --------------------------------------------------------------------------- qué se comprueba

def default_rows(vendor_dir: Path = VENDOR_DIR) -> list[dict]:
    """Lo que se comprueba, decidido aquí y nunca por quien lo pide: todo lo instalado en el entorno de Python (con su
    origen: ``required`` lo pide StorageWeb, ``optional`` un extra — ``feature``, lo que activa —, ``tools`` las
    herramientas para desarrollarlo y documentarlo, ``other`` otro paquete o nadie; ``required_by``, quién más la
    pide: las ramas de core/advisories/dependencies.py) y las bibliotecas de JavaScript copiadas (con su nombre en OSV)."""
    comp = diagnostics.components()
    group = {diagnostics.canonical(n): "tools" for n in comp.get("tools", [])}
    group.update({diagnostics.canonical(r["name"]): "required" for r in comp["required"]})
    group.update({diagnostics.canonical(r["name"]): "optional" for r in comp["optional"]})
    feature = {diagnostics.canonical(r["name"]): str(r.get("feature") or r.get("extra") or "") for r in comp["optional"]}
    own = diagnostics.canonical(diagnostics.DISTRIBUTION)
    by = {name: [n for n in names if diagnostics.canonical(n) != own] for name, names in required_by().items()}
    rows = []
    for p in diagnostics.installed_packages():
        key = diagnostics.canonical(p["name"])
        if key == diagnostics.DISTRIBUTION:
            continue
        kind = group.get(key, "other")
        rows.append({"name": p["name"], "installed": p["version"], "ecosystem": "PyPI", "group": kind,
                     "feature": feature.get(key, "") if kind == "optional" else "",
                     "required_by": by.get(key, [])})
    rows += [{"name": lib["advisories"], "installed": lib["version"], "ecosystem": "npm", "group": "javascript"}
             for lib in diagnostics.vendored(vendor_dir)]
    return rows


# --------------------------------------------------------------------------- la comprobación en marcha
#
# Tarda (decenas de peticiones a internet), así que va en un hilo y no ata una petición ni depende de que la página
# siga abierta. Una a la vez para todo el proceso (Waitress es un proceso): el botón y la tarea periódica comparten
# este estado, y la barra de progreso lo lee. Si el servicio se reinicia a medias, se pierde la comprobación, no el
# último resultado (que está en la base de datos).

_JOB_LOCK = threading.Lock()
_JOB: dict = {"running": False}
# Peso de cada fase en la barra: las versiones son casi todo; luego la consulta a OSV y el detalle de cada aviso
# Lo que se está haciendo, para la ventana de la tarea de mantenimiento (los mismos textos que admin/advisories.js)
_PHASES = {"versions": N_("Newest versions: %(done)s of %(total)s"),
           "vulnerabilities": N_("Asking the vulnerability database…"),
           "details": N_("Severity of each vulnerability: %(done)s of %(total)s")}
_WEIGHTS = {"versions": (0, 70), "vulnerabilities": (70, 10), "details": (80, 20)}
SUMMARY_NAMES = 20          # los nombres que lleva el resumen de una comprobación (con vulnerabilidades, con versión nueva)


def job_status() -> dict:
    """``running``, ``phase``, ``done``, ``total``, ``percent``, ``started``, ``by`` y, al acabar, ``finished`` y
    ``summary`` (las cifras, ``checked`` y los nombres de las que tienen vulnerabilidades o versión nueva)."""
    with _JOB_LOCK:
        job = dict(_JOB)
    base, span = _WEIGHTS.get(job.get("phase", ""), (0, 0))
    total = job.get("total") or 0
    job["percent"] = 100 if job.get("finished") and not job["running"] else int(
        base + (span * job.get("done", 0) / total if total else 0))
    return job


def try_start(by: str, total: int = 0) -> bool:
    """Reserva la comprobación para ``by``; ``False`` si ya hay una en marcha (no empieza otra)."""
    with _JOB_LOCK:
        if _JOB.get("running"):
            return False
        _JOB.clear()
        _JOB.update(running=True, phase="versions", done=0, total=total, by=by,
                    started=now_iso())
        return True


def run_job(rows: list[dict], database: str, username: str, ip: str | None = None, run=None,
            min_days: int = 0, history_days: int = 0) -> dict:
    """La comprobación reservada con :func:`try_start`: comprobar, guardar el resultado, auditarlo y apuntar que acabó
    pase lo que pase (un fallo no puede dejar el botón bloqueado para siempre). Devuelve el resumen. ``run``
    (``maintenance.Run``, la tarea de mantenimiento) va contando también. ``history_days``: lo que se guarda del
    historial (pestaña Estado, ``advisory_history``; 0 = nada)."""
    def progress(phase: str, done: int, total: int) -> None:
        with _JOB_LOCK:
            _JOB.update(phase=phase, done=done, total=total)
        if run is not None:
            run.total, run.done = total, done
            run.current = _(_PHASES[phase], done=done, total=total) if phase in _PHASES else phase

    summary: dict = {}
    try:
        result = check(rows, progress=progress, min_days=min_days)
        summary = {k: result.get(k, 0) for k in ("vuln_total", "vuln_packages", "behind", "unknown", "vulns_ok",
                                                 "vulns_error", "checked")}
        # Para el modal al acabar: cuáles (las primeras; el resto, en la página)
        summary["vulnerable"] = [r["name"] for r in result["rows"] if r.get("vulns")][:SUMMARY_NAMES]
        summary["newer"] = [r["name"] for r in result["rows"] if r.get("state") == "behind"][:SUMMARY_NAMES]
        conn = connect(database)
        try:
            maintenance.put_state(conn, STATE_KEY, result)
            from . import history as advisory_history  # noqa: PLC0415 (lee advisories: sin importarse en círculo)
            advisory_history.record(conn, result, history_days)
            changes.bump(changes.ADVISORIES)        # la página, si está abierta, se pone al día sola (live.js)
            audit.log(conn, "dependencies_checked", username=username, ip=ip,
                      detail=f"packages={result['checked']} vulnerable={result['vuln_packages']} "
                             f"advisories={result['vuln_total']} behind={result['behind']}"
                             + ("" if result["vulns_ok"] else f" error={result['vulns_error']}"))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        _log.exception("The dependency check failed")
        summary = {"vulns_ok": False, "vulns_error": "failed"}
    finally:
        with _JOB_LOCK:
            _JOB.update(running=False, finished=now_iso(),
                        summary=summary)
    return summary


@maintenance.task("dependency_check", minutes=1440, order=60, icon="shield", group="monitoring", details="vulnerabilities",
                  label=_l("Vulnerabilities"),
                  hint=_l("Checks the installed libraries against the known vulnerabilities."))
def _periodic_check(conn, cfg: dict, run) -> None:
    """La comprobación automática (cada día de serie; se cambia en Mantenimiento → Programación): la misma que el
    botón, como ``system`` (o
    quien la ejecuta a mano). Si ya hay una en marcha (alguien pulsó el botón), esta vez no se hace."""
    rows = default_rows()
    if not try_start(run.by, len(rows)):
        run.note(N_("A check was already running (from Security → Vulnerabilities): this one was skipped."))
        return
    summary = run_job(rows, cfg["database"], run.by, ip=run.ip, run=run,
                      min_days=int((cfg.get("advisories") or {}).get("min_days") or 0),
                      history_days=int((cfg.get("advisories") or {}).get("history_days") or 0))
    if not summary.get("vulns_ok"):
        run.error = str(summary.get("vulns_error") or "failed")[:200]
        return
    run.figure("packages", len(rows), N_("Libraries checked"))
    run.figure("vulnerable", summary["vuln_packages"], N_("Libraries with vulnerabilities"))
    run.figure("advisories", summary["vuln_total"], N_("Known vulnerabilities"), "bad")
    run.figure("behind", summary["behind"], N_("With a newer version"), "warn")
