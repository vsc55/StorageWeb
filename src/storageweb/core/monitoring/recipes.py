"""*Conectar*: lo que hay que escribir en Prometheus (o Grafana Alloy) para leer ``/metrics``, con la
dirección de este servidor, según dónde esté (en otra máquina, en esta, en el mismo Docker Compose, con Alloy), y unas
reglas de alerta con lo mismo que avisa el Resumen; o, sin Prometheus, la fuente de datos de Grafana con el plugin
Infinity (``/metrics?format=rows``: solo los valores de ahora) y las direcciones de unos paneles. Solo texto: el token
nunca va dentro (se lee de un archivo o de una variable de entorno)."""
from __future__ import annotations

from urllib.parse import urlsplit

from ...i18n import _, _l

DEPLOYMENTS = ("remote", "local", "compose", "alloy", "grafana")
DEPLOYMENT_LABELS = {"remote": _l("On another computer"), "local": _l("On this server"),
                "compose": _l("In Docker Compose"), "alloy": _l("Grafana Alloy"), "grafana": _l("Grafana, without Prometheus")}
DEPLOYMENT_HINTS = {"remote": _l("reads through the network"), "local": _l("reads from 127.0.0.1"),
               "compose": _l("next to StorageWeb, through its network"), "alloy": _l("or any agent that reads Prometheus"),
               "grafana": _l("with the Infinity plugin: only the values of now")}
DEPLOYMENT_ICONS = {"remote": "globe", "local": "server", "compose": "package", "alloy": "trend", "grafana": "panels"}
TOKEN_FILE = {"alloy": "/etc/alloy/storageweb.token"}
DEFAULT_TOKEN_FILE = "/etc/prometheus/storageweb.token"
FILES = {"alloy": "storageweb.alloy", "grafana": "storageweb-datasource.yaml"}
INFINITY = "yesoreyeram-infinity-datasource"     # el plugin de Grafana que lee JSON de una dirección
TOKEN_ENV = "STORAGEWEB_METRICS_TOKEN"           # la variable de entorno de Grafana con el token
# Los paneles de ejemplo de Grafana: su nombre y qué métricas pide (?metric=); vacío = todas
PANELS = ((_l("Everything that is published, as a table"), ""),
          (_l("Open sessions and API tokens"), "storageweb_sessions,storageweb_api_tokens"),
          (_l("Alerts of the Overview, by tone"), "storageweb_alerts"),
          (_l("Storage locations answering"), "storageweb_location_up"),
          (_l("How each maintenance task went"), "storageweb_maintenance_task_status"),
          (_l("Space of the shared folders"), "storageweb_share_*"),
          (_l("The trash of each folder"), "storageweb_trash_*"),
          (_l("Memory and CPU of the process"), "process_*"))
DEFAULT_FILE = "storageweb.yml"
RULES_FILE = "storageweb-rules.yml"


def _target(url: str, deployment: str, port: int) -> tuple[str, str, str]:
    """(esquema, máquina[:puerto], ruta de /metrics) para leerlas desde ``deployment``."""
    parts = urlsplit(url)
    path = parts.path or "/metrics"
    if deployment == "local":
        return "http", f"127.0.0.1:{port}", path
    if deployment == "compose":
        return "http", f"storageweb:{port}", path
    return parts.scheme or "http", parts.netloc, path


def scrape(deployment: str, url: str, port: int, with_token: bool) -> dict:
    """El archivo de ``deployment`` (:data:`DEPLOYMENTS`): ``name`` (cómo se descarga), ``where`` (dónde va) y ``text``. ``url``:
    la dirección de /metrics de este servidor; ``port``: el suyo; ``with_token``: si hay token (si no, no lo envía)."""
    if deployment == "grafana":
        return _grafana(url, with_token)
    scheme, target, path = _target(url, deployment, port)
    token_file = TOKEN_FILE.get(deployment, DEFAULT_TOKEN_FILE)
    if deployment == "alloy":
        lines = ['prometheus.scrape "storageweb" {',
                 f'  targets      = [{{"__address__" = "{target}", "__scheme__" = "{scheme}"}}]',
                 f'  metrics_path = "{path}"']
        if with_token:
            lines.append(f'  bearer_token_file = "{token_file}"   // {_("only the token, nothing else")}')
        lines += ["  forward_to   = [prometheus.remote_write.default.receiver]", "}"]
        return {"name": FILES["alloy"], "where": _("in the configuration of Alloy"), "text": "\n".join(lines) + "\n"}
    lines = ["scrape_configs:", "  - job_name: storageweb", f"    scheme: {scheme}", f"    metrics_path: {path}"]
    if with_token:
        lines += ["    authorization:", f"      credentials_file: {token_file}   # {_('only the token, nothing else')}"]
    lines += ["    static_configs:", f'      - targets: ["{target}"]']
    where = (_("in prometheus.yml, inside the prometheus service") if deployment == "compose"
             else _("in prometheus.yml"))
    return {"name": FILES.get(deployment, DEFAULT_FILE), "where": where, "text": "\n".join(lines) + "\n"}


def _grafana(url: str, with_token: bool) -> dict:
    """La fuente de datos de Grafana (provisioning) con el plugin Infinity: puede leer de este servidor y, si hay
    token, lo envía en la cabecera, sacado de una variable de entorno de Grafana."""
    parts = urlsplit(url)
    host = f"{parts.scheme}://{parts.netloc}"
    lines = ["apiVersion: 1", "datasources:", "  - name: StorageWeb", f"    type: {INFINITY}", "    jsonData:",
             f'      allowedHosts: ["{host}"]']
    if with_token:
        lines += ["      httpHeaderName1: Authorization", "    secureJsonData:",
                  f'      httpHeaderValue1: "Bearer ${{{TOKEN_ENV}}}"   # {_("the token, from an environment variable of Grafana")}']
    return {"name": FILES["grafana"], "where": _("in the provisioning/datasources folder of Grafana"),
            "text": "\n".join(lines) + "\n"}


# Las direcciones de *Qué se publica*: cada formato de /metrics, para qué sirve y lo que se añade a la dirección
ENDPOINTS = (("prometheus", "", _l("The one Prometheus (and Grafana Alloy) reads: name{label=\"value\"} number")),
             ("openmetrics", "?format=openmetrics", _l("The standard version of the same text (OpenMetrics 1.0): newer Prometheus, Alloy, other agents")),
             ("json", "?format=json", _l("Each metric with its type, help and samples, for scripts and other tools")),
             ("xml", "?format=xml", _l("The same in XML: metric, sample and label elements")),
             ("yaml", "?format=yaml", _l("The same as JSON, in YAML: for reading it or for configuration tools")),
             ("rows", "?format=rows", _l("A flat row per sample (metric, value and a column per label): Grafana Infinity")),
             ("csv", "?format=csv", _l("The same rows as a table: Excel, LibreOffice, scripts")),
             ("influx", "?format=influx", _l("A line per sample with its time (InfluxDB line protocol): InfluxDB, Telegraf, VictoriaMetrics")))


# La pestaña *Direcciones*: los formatos agrupados por lo que los lee (clave, nombre, icono, una línea, formatos) y,
# de cada formato, con qué se usa
ENDPOINT_GROUPS = (
    ("prometheus", _l("Prometheus and compatible"), "trend",
     _l("Prometheus, Grafana Alloy, VictoriaMetrics, Datadog and Elastic agents: they read it every few seconds and keep "
        "the history."), ("prometheus", "openmetrics")),
    ("grafana", _l("Grafana, without Prometheus"), "panels",
     _l("With the Infinity plugin: only the values of now, a panel per address (the Connect tab has some)."), ("rows",)),
    ("series", _l("Time series databases"), "clock",
     _l("They store each read with its time: InfluxDB directly, or Telegraf reading this address."), ("influx",)),
    ("programs", _l("Programs and scripts"), "code",
     _l("Everything with its type, help and labels, to process it however you like."), ("json", "xml", "yaml")),
    ("sheets", _l("Spreadsheets"), "list",
     _l("A row per value, to open it as a table or keep a copy of how it was."), ("csv",)),
)
TOOLS = {"prometheus": "Prometheus · Grafana Alloy · VictoriaMetrics", "openmetrics": "Prometheus 2.x/3.x · Alloy · Datadog · Elastic",
         "rows": "Grafana Infinity", "influx": "InfluxDB · Telegraf · VictoriaMetrics", "json": "jq · Python · PowerShell",
         "xml": "PowerShell · XSLT", "yaml": "Ansible · yq", "csv": "Excel · LibreOffice"}


def endpoint_groups(url: str) -> list[dict]:
    """*Direcciones*: cada grupo (``key``, ``label``, ``icon``, ``about``) con sus direcciones (:func:`endpoints`, más
    ``tools``)."""
    by_format = {e["format"]: {**e, "tools": TOOLS.get(e["format"], "")} for e in endpoints(url)}
    return [{"key": key, "label": label, "icon": icon, "about": about, "items": [by_format[f] for f in formats]}
            for key, label, icon, about, formats in ENDPOINT_GROUPS]


def endpoints(url: str) -> list[dict]:
    """Cada forma de pedir ``/metrics`` (``format``, ``content_type``, ``about``, ``url``) y ``example``: con
    ``?metric=``, solo unas."""
    from ... import metrics  # noqa: PLC0415
    return [{"format": fmt, "content_type": metrics.FORMATS[fmt].split(";")[0], "about": about, "url": url + query}
            for fmt, query, about in ENDPOINTS]


def panels(url: str) -> list[dict]:
    """Las direcciones de unos paneles de ejemplo (``label``, ``url``): ``/metrics?format=rows`` con las métricas de
    cada uno."""
    out = []
    for label, wanted in PANELS:
        out.append({"label": label, "url": f"{url}?format=rows" + (f"&metric={wanted}" if wanted else "")})
    return out


def _rules() -> list[tuple[str, str, str, str]]:
    """(nombre, expresión, cuánto tiempo, lo que dice) de cada regla."""
    return [
        ("StorageWebDown", 'up{job="storageweb"} == 0', "5m", _("StorageWeb does not answer")),
        ("StorageWebLocationDown", "storageweb_location_up == 0", "15m",
         _("The storage location {{ $labels.label }} does not answer")),
        ("StorageWebBackupOld", "time() - storageweb_backup_last_success_timestamp_seconds > 2 * 86400", "1h",
         _("The last backup is more than 2 days old")),
        ("StorageWebSevereAlert", 'storageweb_alerts{tone="bad"} > 0', "15m",
         _("The Overview of StorageWeb has a severe alert")),
        ("StorageWebTaskFailed", "storageweb_maintenance_task_failed == 1", "0m",
         _("The maintenance task {{ $labels.task }} failed")),
        ("StorageWebOffsiteFailed", "storageweb_backup_offsite_ok == 0", "0m",
         _("The last backup could not be sent outside the server")),
        ("StorageWebNotificationsFailing", "storageweb_notification_channel_ok == 0", "30m",
         _("The notifications by {{ $labels.channel }} are not arriving")),
        ("StorageWebServerErrors", 'sum(rate(storageweb_http_requests_total{code=~"5.."}[5m])) > 0.1', "10m",
         _("StorageWeb is answering with server errors")),
        ("StorageWebBusy", 'storageweb_waiting{kind="threads"} > 0', "5m",
         _("StorageWeb has no free thread: requests are waiting")),
        ("StorageWebFolderAlmostFull",
         "storageweb_share_used_bytes / (storageweb_share_quota_bytes > 0) > 0.9", "1h",
         _("The shared folder {{ $labels.address }} is almost full: over 90 percent of its quota")),
    ]


def rules() -> dict:
    """Las reglas de alerta (``name``, ``where``, ``text``, ``count``)."""
    lines = ["groups:", "  - name: storageweb", "    rules:"]
    found = _rules()
    for name, expr, wait, summary in found:
        text = summary.replace('"', "'")
        lines += [f"      - alert: {name}", f"        expr: {expr}", f"        for: {wait}",
                  f'        annotations: {{summary: "{text}"}}']
    return {"name": RULES_FILE, "where": _("next to prometheus.yml, listed in its rule_files"),
            "text": "\n".join(lines) + "\n", "count": len(found)}
