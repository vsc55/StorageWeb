"""Sistema → Monitorización (la sección ``monitoring``): *Ahora* (solo datos: quién lee ``/metrics``, cuántas veces,
lo que tarda y lo que verá Prometheus; ``core/monitoring/reads``), *Acceso* (publicarlas, el token —generarlo aquí se
muestra una vez— y las redes, con «Probar desde…»), *Qué se publica* (cada métrica con lo que vale ahora;
``core/monitoring/catalog``) y *Conectar* (lo que hay que escribir según dónde esté y las reglas de alerta;
``core/monitoring/recipes``). Las acciones son rutas de aquí y ninguna recarga la página."""
from __future__ import annotations

import ipaddress
import secrets

from flask import Response, abort, g, request, session

from .... import metrics
from ....core import monitoring, periods
from ....core.monitoring import catalog, reads, recipes
from ....i18n import _, _l
from ....settings.errors import ConfigError
from ... import downloads, nav
from ...context import boot_config, external_url, get_db, invalidate_settings, runtime, settings
from ...forms import remembered
from ...guards import admin_required, audit_event
from . import bp
from .common import action_done, save_partial

TOKEN_PREFIX = "swm_"                   # los tokens generados aquí (se reconocen al verlos en un archivo)
NEW_TOKEN = "metrics_new_token"         # en la sesión: el recién generado, que se enseña una vez
TRIED = "metrics_tried"                 # en la sesión: el resultado de «Probar desde…», que se enseña una vez
WHO_CAN = {"token_or_networks": _l("With the token, or without it from the allowed networks"),
           "token": _l("Only with the token, from anywhere"),
           "networks": _l("Only from the allowed networks, without a token"),
           "local": _l("Only from this server: there is neither a token nor networks")}
# «Quién puede leerlas»: las tres formas, en este orden; la que vale ahora sale marcada (con token y redes, las dos).
# No se eligen: salen del token y las redes de abajo
WAYS = (("local", _l("Only this server"), _l("Neither a token nor networks. For a Prometheus on the same computer.")),
        ("token", _l("With a token"), _l("From anywhere, if it sends it.")),
        ("networks", _l("From some networks"), _l("Without a token, only from those addresses.")))
ON = {"local": {"local"}, "token": {"token"}, "networks": {"networks"}, "token_or_networks": {"token", "networks"}}
SILENT_MINUTES = reads.SILENT_MINUTES   # publicadas y sin lecturas desde hace más: la banda avisa


def context(cfg: dict) -> dict:
    """Lo de la página: la banda, *Ahora* del periodo elegido (``?period=``, recordado), lo que se publica (una sola
    vez: de ahí salen *Qué se publica* y las cifras de *Ahora*) y las recetas con la dirección de este servidor."""
    conn = get_db()
    effective = settings()
    period = remembered("period", "metrics_period", list(periods.PERIODS), "24h")
    now = reads.overview(conn, effective, period)
    published = monitoring.families(conn, effective, {**boot_config(), "maintenance": effective["maintenance"]})
    table = catalog.rows(published)
    glance = catalog.glance(published)
    for item in glance:
        page = nav.PAGES.get(item["page"]) if item["page"] else None
        item["url"] = page.url() if page else ""
    url = external_url("metrics.metrics_page")
    has_token = bool(effective["metrics"]["token"])
    deployments = [{"key": key, "label": recipes.DEPLOYMENT_LABELS[key], "hint": recipes.DEPLOYMENT_HINTS[key],
               "icon": recipes.DEPLOYMENT_ICONS[key], **recipes.scrape(key, url, boot_config()["server"]["port"], has_token)}
              for key in recipes.DEPLOYMENTS]
    on = ON[monitoring.who_can(effective)]
    ways = [{"key": key, "label": label, "hint": hint, "on": key in on, "n": n}
            for n, (key, label, hint) in enumerate(WAYS, 1)]
    return {"mt_now": now, "mt_band": _band(effective, now), "mt_ways": ways, "mt_token": _token(effective),
            "mt_tried": session.pop(TRIED, None), "mt_table": table, "mt_counts": catalog.counts(table),
            "mt_glance": glance, "mt_deployments": deployments, "mt_rules": recipes.rules(), "mt_panels": recipes.panels(url), "mt_endpoints": recipes.endpoints(url),
            "mt_endpoint_groups": recipes.endpoint_groups(url),
            "mt_infinity": recipes.INFINITY, "mt_token_env": recipes.TOKEN_ENV, "mt_labels": reads.ACCESS_LABELS,
            "mt_series": reads.SERIES, "mt_reasons": reads.REASONS, "mt_who_can": WHO_CAN[monitoring.who_can(effective)],
            "mt_new_token": session.pop(NEW_TOKEN, None), "mt_token_user": _token_user(now),
            "mt_client_ip": request.remote_addr or "", "period_labels": periods.PERIOD_LABELS}


def _band(cfg: dict, overview: dict) -> dict:
    """La banda: ``off`` (sin publicar), ``warn`` (publicadas, pero nadie las lee desde hace más de
    :data:`SILENT_MINUTES` minutos aunque antes sí) u ``ok``."""
    last = overview["last"]
    if not monitoring.enabled(cfg):
        return {"tone": "off", "state": "off", "last": last}
    if last is None:
        return {"tone": "info", "state": "never", "last": None}
    quiet = reads.silent(last)
    return {"tone": "warn" if quiet else "ok", "state": "quiet" if quiet else "read", "last": last}


def _token(cfg: dict) -> dict | None:
    """El token guardado, para verlo sin enseñarlo: su principio y su final (``mask``) y quién y cuándo lo guardó
    desde la web (``updated_at``, ``updated_by``, ``updated_by_id``; sin ellos si viene de config.json o del entorno)."""
    token = cfg["metrics"]["token"]
    if not token:
        return None
    stamp = runtime().field_stamp(get_db(), "metrics.token")
    head = token[:4] if token.startswith(TOKEN_PREFIX) else ""
    return {"mask": f"{head}{'•' * 20}{token[-4:]}", "updated_at": stamp["updated_at"] if stamp else None,
            "updated_by": stamp["updated_by"] if stamp else None, "updated_by_id": stamp["updated_by_id"] if stamp else None}


def _token_user(overview: dict) -> dict | None:
    """Quién usa el token: la dirección más reciente que entró con él."""
    with_token = [w for w in overview["who"] if reads.ACCESS_LABELS["token"] in w["access_methods"]]
    return with_token[0] if with_token else None


@bp.route("/monitoring/token", methods=["POST"])
@admin_required
def metrics_token_new():
    """Genera un token nuevo (el de antes deja de valer) y lo enseña una vez: queda en la sesión hasta que la página
    lo pinta (la parte ``#mon-token`` que renueva ``data-quiet-swap``)."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    _draft, error = save_partial(lambda: {"metrics": {"token": token}}, strict=True)
    if error:
        return action_done("monitoring", "f-metrics-token", str(error.message), False)
    session[NEW_TOKEN] = token
    audit_event("metrics_token_created")
    return action_done("monitoring", "f-metrics-token",
                       _("New token created: copy it now, it will not be shown again. The previous one no longer works."))


@bp.route("/monitoring/token/revoke", methods=["POST"])
@admin_required
def metrics_token_revoke():
    """Quita el token: desde entonces, solo las redes permitidas o, sin ellas, el propio servidor."""
    if not settings()["metrics"]["token"]:
        return action_done("monitoring", "f-metrics-token", _("There is no token."), False)
    try:
        runtime().reset_path(get_db(), "metrics.token", g.user["username"])
    except ConfigError as exc:
        return action_done("monitoring", "f-metrics-token", str(exc.message), False)
    invalidate_settings()
    audit_event("metrics_token_revoked")
    return action_done("monitoring", "f-metrics-token", _("Token revoked: it no longer works."))


@bp.route("/monitoring/test", methods=["POST"])
@admin_required
def metrics_test():
    """«Probar desde…»: si una dirección podría leerlas (con o sin el token), sin leerlas."""
    ip = request.form.get("ip", "").strip()
    cfg = settings()
    token = cfg["metrics"]["token"] if request.form.get("with_token") else None
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        return _tried(ip, token, False, _("«%(ip)s» is not an IP address.", ip=ip))
    if not monitoring.enabled(cfg):
        return _tried(ip, token, False, _("They are not published: /metrics answers 404 to everyone."))
    access_method = monitoring.access(cfg, ip, token)
    if access_method is None:
        return _tried(ip, token, False, _("It is not in any allowed network and does not send the token: it would get a 403."))
    return _tried(ip, token, True, _("It would get in %(how)s.", how=str(reads.ACCESS_LABELS[access_method]).lower()))


def _tried(ip: str, token: str | None, ok: bool, text: str):
    """El resultado de «Probar desde…», bajo el botón: queda en la sesión hasta que la página lo pinta (la parte
    ``#mon-try`` que renueva ``data-quiet-swap``); a un programa, también en el JSON."""
    session[TRIED] = {"ip": ip, "with_token": bool(token), "ok": ok, "text": text}
    return action_done("monitoring", "mon-try", "", ok, result=text)


@bp.route("/monitoring/preview")
@admin_required
def metrics_preview():
    """Lo que se publica, tal cual lo lee Prometheus (también apagadas: para verlo antes de publicarlas); con
    ``?format=`` (``metrics.FORMATS``), en ese formato; los de texto, para leerlos en el navegador."""
    from ..metrics import format_of, unknown_format, wanted  # noqa: PLC0415
    fmt = format_of(request.args.get("format"))
    if fmt is None:
        return unknown_format()
    cfg = settings()
    body, content_type = monitoring.export(get_db(), cfg, {**boot_config(), "maintenance": cfg["maintenance"]}, fmt,
                                           wanted())
    if fmt in (metrics.DEFAULT_FORMAT, "openmetrics", "yaml", "csv", "influx"):
        content_type = "text/plain; charset=utf-8"           # en el navegador, para leerlo (no para descargarlo)
    return Response(body, 200, headers={"Content-Type": content_type, "Cache-Control": "no-store"})


@bp.route("/monitoring/file/<file_key>")
@admin_required
def metrics_file(file_key: str):
    """Descarga uno de los archivos de *Conectar*: ``rules`` o el de un sitio (:data:`recipes.DEPLOYMENTS`)."""
    if file_key == "rules":
        found = recipes.rules()
    elif file_key in recipes.DEPLOYMENTS:
        found = recipes.scrape(file_key, external_url("metrics.metrics_page"), boot_config()["server"]["port"],
                               bool(settings()["metrics"]["token"]))
    else:
        abort(404)
    return downloads.attachment(found["text"], "text/plain", found["name"])
