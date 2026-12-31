"""Métricas para Prometheus: contadores en memoria y el formato de texto (0.0.4), sin dependencias. Lo mismo, para
otras herramientas, en OpenMetrics, JSON, XML, YAML, filas, CSV o el line protocol de InfluxDB (:func:`export`,
``/metrics?format=openmetrics|json|xml|yaml|rows|csv|influx``), todas o solo unas
(:func:`select`, ``?metric=``).

Cualquier capa puede contar algo con :func:`inc` (peticiones, eventos de la auditoría, bytes subidos y
descargados…); los valores que se calculan al leer (usuarios, espacio, ubicaciones…) los añade
``core.monitoring``. Los contadores empiezan en 0 al arrancar, como espera Prometheus. Cada proceso lleva los suyos
y, si son varios, se publica la suma (:func:`share`).
"""
from __future__ import annotations

import json
import math
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from .text import csv_text

START_TIME = time.time()

# Nombre → (tipo, ayuda) de los contadores que se van sumando
COUNTERS = {
    "storageweb_http_requests_total": "HTTP requests by endpoint, method and status code.",
    "storageweb_http_request_duration_seconds_sum": "Total time spent answering requests, by endpoint.",
    "storageweb_http_request_duration_seconds_count": "Requests answered, by endpoint (with the _sum: average time).",
    "storageweb_events_total": "Audit events by action (logins, failed logins, uploads, downloads, deletions…).",
    "storageweb_upload_bytes_total": "Bytes uploaded, by way (web, api, webdav).",
    "storageweb_download_bytes_total": "Bytes downloaded, by way (web, webdav).",
    "storageweb_quota_rejections_total": "Writes rejected because they did not fit in the quota.",
    "storageweb_location_cuts_total": "Times a storage location was left alone because it did not answer.",
    "storageweb_no_room_total": "Requests answered 503 because too much was already in progress, by kind.",
    "storageweb_db_wait_seconds_sum": "Total time spent waiting to write in the database, by file.",
    "storageweb_db_wait_seconds_count": "Writes in the database, by file (with the _sum: average wait).",
    "storageweb_audit_forward_errors_total": "Audit events that could not be forwarded to syslog or the file.",
    "storageweb_audit_forward_dropped_total": "Audit events not forwarded because the queue was full.",
}

type Counted = dict[tuple[str, tuple[tuple[str, str], ...]], float]          # (métrica, etiquetas) → lo contado

_lock = threading.Lock()
_values: Counted = {}
_sources: dict[str, Callable[[], list[Family]]] = {}
_everyone: Callable[[], Counted] | None = None       # con varios procesos, los de todos
_service_start: float | None = None                  # con varios procesos, cuándo arrancó el primero


def inc(name: str, value: float = 1, **labels) -> None:
    """Suma ``value`` al contador ``name`` con esas etiquetas. Nunca falla (las métricas no rompen nada)."""
    if not value:
        return
    key = (name, tuple(sorted((k, str(v)) for k, v in labels.items())))
    with _lock:
        _values[key] = _values.get(key, 0) + value


def share(everyone: Callable[[], Counted] | None, started: float | None = None) -> None:
    """Con varios procesos: ``everyone`` da lo contado por todos y ``started`` es cuándo arrancó el servicio. ``None``:
    vuelve a ser uno solo."""
    global _everyone, _service_start
    _everyone, _service_start = everyone, started


def service_start() -> float:
    """Cuándo arrancó StorageWeb, en segundos desde 1970. Si sirven varios, un proceso puede ser más nuevo."""
    return _service_start or START_TIME


def counted_here() -> Counted:
    """Lo que ha contado este proceso."""
    with _lock:
        return dict(_values)


def _counted() -> Counted:
    return counted_here() if _everyone is None else _everyone()


def total(name: str) -> float:
    """Lo que lleva sumado el contador ``name``, con todas sus etiquetas."""
    return sum(value for (each, _labels), value in _counted().items() if each == name)


def add_source(name: str, read: Callable[[], list[Family]]) -> None:
    """Métricas que calcula al leer una capa de más arriba (la web), que ``core.monitoring`` no puede llamar. Otra
    con el mismo ``name`` la sustituye."""
    _sources[name] = read


def from_sources() -> list[Family]:
    """Las de :func:`add_source`."""
    return [family for read in _sources.values() for family in read()]


def clear_cache() -> None:
    with _lock:
        _values.clear()


@dataclass
class Family:
    """Una métrica calculada al leer: ``samples`` = [(etiquetas, valor)]."""
    name: str
    kind: str          # gauge | counter
    help: str
    samples: list[tuple[dict, float]] = field(default_factory=list)


def _escape(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _number(value: float) -> str:
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return "NaN" if math.isnan(value) else ("+Inf" if value > 0 else "-Inf")
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def _line(name: str, labels, value: float) -> str:
    items = labels.items() if isinstance(labels, dict) else labels
    text = ",".join(f'{k}="{_escape(v)}"' for k, v in items)
    return f"{name}{{{text}}} {_number(value)}" if text else f"{name} {_number(value)}"


def counters() -> list[Family]:
    """Los contadores sumados hasta ahora, como familias (los ``_sum``/``_count`` van con su resumen)."""
    families: dict[str, Family] = {}
    for (name, labels), value in sorted(_counted().items()):
        family = families.setdefault(name, Family(name, "counter", COUNTERS.get(name, name)))
        family.samples.append((dict(labels), value))
    return list(families.values())


def render(families: Iterable[Family]) -> str:
    """Formato de exposición de texto de Prometheus."""
    out: list[str] = []
    for family in families:
        base = family.name
        if base.endswith(("_sum", "_count")) and family.kind == "counter":
            # Las dos mitades de un resumen comparten nombre base y tipo «summary»
            stem = base.rsplit("_", 1)[0]
            if not any(line.startswith(f"# TYPE {stem} ") for line in out):
                out.append(f"# HELP {stem} {_escape(family.help)}")
                out.append(f"# TYPE {stem} summary")
        else:
            out.append(f"# HELP {base} {_escape(family.help)}")
            out.append(f"# TYPE {base} {family.kind}")
        out.extend(_line(base, labels, value) for labels, value in family.samples)
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- otros formatos

# Formato → su tipo de contenido. ``prometheus`` (el de serie) es el único que entiende Prometheus; los otros, lo mismo
# para otras herramientas
FORMATS = {"prometheus": "text/plain; version=0.0.4; charset=utf-8",
           "openmetrics": "application/openmetrics-text; version=1.0.0; charset=utf-8",
           "json": "application/json", "xml": "application/xml; charset=utf-8", "yaml": "application/yaml; charset=utf-8",
           "rows": "application/json", "csv": "text/csv; charset=utf-8", "influx": "text/plain; charset=utf-8"}
ROW_KEYS = ("metric", "value")          # las columnas fijas de ``rows``: una etiqueta que se llame así va como label_<nombre>
DEFAULT_FORMAT = "prometheus"


def grouped(families: Iterable[Family]) -> list[dict]:
    """Las familias como las ve Prometheus (las dos mitades de un resumen, ``_sum`` y ``_count``, una sola de tipo
    ``summary``): ``[{"name", "type", "help", "samples": [{"name", "labels", "value"}]}]``."""
    out: dict[str, dict] = {}
    for family in families:
        name, kind = family.name, family.kind
        if kind == "counter" and name.endswith(("_sum", "_count")):
            name, kind = name.rsplit("_", 1)[0], "summary"
        target = out.setdefault(name, {"name": name, "type": kind, "help": family.help, "samples": []})
        target["samples"] += [{"name": family.name, "labels": dict(labels), "value": value}
                              for labels, value in family.samples]
    return list(out.values())


def _json_value(value: float):
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return _number(value)                 # «NaN», «+Inf»: JSON no tiene números para ellos
    return int(value) if float(value).is_integer() else float(value)


def as_json(families: Iterable[Family]) -> str:
    """``{"families": [...]}`` (:func:`grouped`), cada valor un número (NaN e infinitos, como texto)."""
    found = grouped(families)
    for family in found:
        for sample in family["samples"]:
            sample["value"] = _json_value(sample["value"])
    return json.dumps({"families": found}, ensure_ascii=False, indent=1)


def as_xml(families: Iterable[Family]) -> str:
    """``<metrics><metric name type help><sample name value><label name value/></sample></metric></metrics>``."""
    root = ET.Element("metrics")
    for family in grouped(families):
        node = ET.SubElement(root, "metric", name=family["name"], type=family["type"], help=family["help"])
        for sample in family["samples"]:
            item = ET.SubElement(node, "sample", name=sample["name"], value=_number(sample["value"]))
            for key, value in sample["labels"].items():
                ET.SubElement(item, "label", name=str(key), value=str(value))
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def as_rows(families: Iterable[Family]) -> str:
    """Una fila por muestra, plana, para las herramientas que leen tablas (el plugin Infinity de Grafana): ``[{"metric",
    "value", <una columna por etiqueta>}]``. ``metric`` es el nombre de la muestra (las mitades de un resumen, con su
    ``_sum``/``_count``)."""
    return json.dumps(_flat(families), ensure_ascii=False, indent=1)


def _flat(families: Iterable[Family]) -> list[dict]:
    """Las filas de ``rows`` y ``csv``: una por muestra, ``metric``, ``value`` y una columna por etiqueta."""
    out = []
    for family in grouped(families):
        for sample in family["samples"]:
            row = {"metric": sample["name"], "value": _json_value(sample["value"])}
            for key, value in sample["labels"].items():
                row[f"label_{key}" if key in ROW_KEYS else key] = value
            out.append(row)
    return out


def as_csv(families: Iterable[Family]) -> str:
    """Las filas de ``rows`` en CSV (con BOM para Excel y sin fórmulas: ``text.csv_text``): ``metric``, ``value`` y
    una columna por cada etiqueta que aparezca (vacía en las muestras que no la llevan)."""
    rows = _flat(families)
    labels = sorted({key for row in rows for key in row} - set(ROW_KEYS))
    return csv_text([*ROW_KEYS, *labels], ([row.get(key, "") for key in (*ROW_KEYS, *labels)] for row in rows))


def _yaml_value(value) -> str:
    """Un valor de YAML: los números tal cual (NaN e infinitos, como YAML los escribe) y los textos entre comillas
    dobles con los escapes de JSON (que YAML lee igual)."""
    if isinstance(value, str):
        return {"NaN": ".nan", "+Inf": ".inf", "-Inf": "-.inf"}.get(value) or json.dumps(value, ensure_ascii=False)
    return json.dumps(value)


def as_yaml(families: Iterable[Family]) -> str:
    """Lo mismo que :func:`as_json` en YAML (sin dependencias: PyYAML solo está para el desarrollo)."""
    lines = ["families:"]
    for family in grouped(families):
        lines += [f"  - name: {_yaml_value(family['name'])}", f"    type: {_yaml_value(family['type'])}",
                  f"    help: {_yaml_value(family['help'])}"]
        if not family["samples"]:
            lines.append("    samples: []")
            continue
        lines.append("    samples:")
        for sample in family["samples"]:
            labels = ", ".join(f"{_yaml_value(str(k))}: {_yaml_value(str(v))}" for k, v in sample["labels"].items())
            lines += [f"      - name: {_yaml_value(sample['name'])}", f"        labels: {{{labels}}}",
                      f"        value: {_yaml_value(_json_value(sample['value']))}"]
    return "\n".join(lines) + "\n"


def as_openmetrics(families: Iterable[Family]) -> str:
    """OpenMetrics 1.0 (el formato de texto estándar, el que prefieren Prometheus y los agentes nuevos): como el de
    Prometheus, pero la familia de un contador se nombra sin ``_total`` (sus muestras, con él) y termina en ``# EOF``."""
    out: list[str] = []
    for family in grouped(families):
        name = family["name"]
        if family["type"] == "counter" and name.endswith("_total"):
            name = name[:-len("_total")]
        out.append(f"# TYPE {name} {family['type']}")
        out.append(f"# HELP {name} {_escape(family['help'])}")
        out.extend(_line(sample["name"], sample["labels"], sample["value"]) for sample in family["samples"])
    return "\n".join([*out, "# EOF"]) + "\n"


def _influx_escape(text: str, extra: str = "") -> str:
    """Lo que el line protocol de InfluxDB pide escapar con ``\\``: comas y espacios (y ``=`` en etiquetas)."""
    for char in "\\," + " " + extra:
        text = text.replace(char, "\\" + char)
    return text


def as_influx(families: Iterable[Family], now_ns: int | None = None) -> str:
    """El line protocol de InfluxDB (lo leen InfluxDB, Telegraf y VictoriaMetrics): una línea por muestra,
    ``nombre,etiqueta=valor value=número marca``, todas con la misma marca de tiempo (ahora, en nanosegundos). Las
    etiquetas vacías no van (el protocolo no las admite) y las muestras NaN o infinitas tampoco."""
    stamp = now_ns if now_ns is not None else time.time_ns()
    out = []
    for family in grouped(families):
        for sample in family["samples"]:
            value = float(sample["value"])
            if math.isnan(value) or math.isinf(value):
                continue
            tags = "".join(f",{_influx_escape(str(k), '=')}={_influx_escape(str(v), '=')}"
                           for k, v in sorted(sample["labels"].items()) if str(v) != "")
            out.append(f"{_influx_escape(sample['name'])}{tags} value={value!r} {stamp}")
    return "\n".join(out) + ("\n" if out else "")


def select(families: Iterable[Family], wanted: Iterable[str]) -> list[Family]:
    """Solo las familias pedidas: cada nombre entero (el de un resumen, sin ``_sum``/``_count``, trae las dos mitades)
    o, si acaba en ``*``, por cómo empieza. Sin ninguno, todas."""
    wanted = [w.strip() for w in wanted if w and w.strip()]
    if not wanted:
        return list(families)

    def hit(name: str) -> bool:
        base = name.rsplit("_", 1)[0] if name.endswith(("_sum", "_count")) else name
        return any(name.startswith(w[:-1]) if w.endswith("*") else w in (name, base) for w in wanted)
    return [family for family in families if hit(family.name)]


def export(families: Iterable[Family], fmt: str = DEFAULT_FORMAT, only: Iterable[str] = ()) -> tuple[str, str]:
    """``(cuerpo, tipo de contenido)`` en ``fmt`` (uno de :data:`FORMATS`; ValueError si no); ``only``: solo esas
    métricas (:func:`select`)."""
    if fmt not in FORMATS:
        raise ValueError(fmt)
    families = select(families, only)
    writers = {"openmetrics": as_openmetrics, "json": as_json, "xml": as_xml, "yaml": as_yaml, "rows": as_rows,
               "csv": as_csv, "influx": as_influx}
    return writers.get(fmt, render)(families), FORMATS[fmt]
