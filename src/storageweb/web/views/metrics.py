"""``/metrics``: métricas para Prometheus (``metrics.enabled``).

Acceso con el token (``Authorization: Bearer <metrics.token>``), desde las redes de ``metrics.allowed_networks``
o, si no hay ninguno de los dos, solo desde el propio servidor. Desactivadas responde 404 (como si no existiera).
Cada lectura, también las rechazadas, se apunta (``core/monitoring/reads``: nunca el token). ``?format=json``
, ``xml`` o ``rows`` (una fila por muestra: el plugin Infinity de Grafana): lo mismo para otras herramientas
(Prometheus solo entiende el de serie); ``?metric=nombre[,otro|prefijo*]``: solo esas.
No usa la sesión ni los tokens de API (``guards.load_current_user`` se salta esta ruta). También cuenta aquí
cada petición (``storageweb_http_requests_total`` y el tiempo de respuesta por ruta).
"""
from __future__ import annotations

import time

from flask import Blueprint, Response, abort, current_app, g, request

from ... import metrics
from ...core import blocking, monitoring
from ...core.monitoring import reads
from ..context import boot_config, get_db, settings
from ..guards import client_ip
from ..receiving import current_check

bp = Blueprint("metrics", __name__)
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


@bp.route("/metrics")
def metrics_page():
    """Las métricas, para Prometheus o en otro formato (``format``). Apagadas, ``404``: no se dice que existen. Un
    token malo cuenta para bloquear la IP. Cada lectura, también la rechazada, sale en *Monitorización → Ahora*."""
    cfg = settings()
    if not monitoring.enabled(cfg):
        abort(404)
    header = request.headers.get("Authorization", "")
    bearer = header[7:].strip() if header[:7].lower() == "bearer " else None
    started, ip, user_agent = time.perf_counter(), client_ip(), request.headers.get("User-Agent", "")
    access_method = monitoring.access(cfg, ip, bearer)
    if access_method is None:
        if bearer:  # un token equivocado cuenta para el bloqueo de IPs, como los de la API
            blocking.record_offense(get_db(), cfg, ip, "token_invalid")
        reads.note(get_db(), cfg, ip, "refused", monitoring.refusal(bearer), time.perf_counter() - started, 0, user_agent)
        return Response("403 Forbidden\n", 403, mimetype="text/plain")
    fmt = format_of(request.args.get("format"))
    if fmt is None:
        return unknown_format()
    body, content_type = monitoring.export(get_db(), cfg, {**boot_config(), "maintenance": cfg["maintenance"]}, fmt,
                                           wanted())
    # Cada lectura, sumada por hora (Sistema → Monitorización → Ahora): cuándo, desde dónde, cómo entró, lo que tardó
    reads.note(get_db(), cfg, ip, access_method, "", time.perf_counter() - started, len(body.encode()), user_agent)
    return Response(body, 200, headers={"Content-Type": content_type, "Cache-Control": "no-store"})


def format_of(asked: str | None) -> str | None:
    """El formato pedido con ``?format=`` (sin él, el de Prometheus), o None si no es uno de ``metrics.FORMATS``."""
    fmt = (asked or metrics.DEFAULT_FORMAT).strip().lower()
    return fmt if fmt in metrics.FORMATS else None


def wanted() -> tuple[str, ...]:
    """Las métricas pedidas con ``?metric=`` (varias, separadas por comas o repitiendo el parámetro; ``nombre*`` = las
    que empiezan así). Sin él, todas."""
    return tuple(name for value in request.args.getlist("metric") for name in value.split(",") if name.strip())


def unknown_format() -> Response:
    return Response(f"400 Bad Request: format = {', '.join(metrics.FORMATS)}\n", 400, mimetype="text/plain")


# --------------------------------------------------------------------------- recuento de peticiones

def start_timer() -> None:
    g.sw_started = time.perf_counter()


def note_request(response):
    """Cuenta la petición para ``/metrics``: cuántas y lo que tardan, por ruta. En desarrollo, también lo dice en la
    cabecera ``Server-Timing``."""
    check = current_check()
    if check is not None and check.accepted:
        return response          # aún no es la petición: solo se ha mirado si se recibe su cuerpo
    started = g.pop("sw_started", None)
    if started is not None and current_app.debug:
        # En desarrollo, lo que tardó el servidor también en las herramientas del navegador (pestaña Red → Tiempos)
        response.headers["Server-Timing"] = f"app;dur={(time.perf_counter() - started) * 1000:.1f};desc=StorageWeb"
    endpoint = request.endpoint or "unknown"
    metrics.inc("storageweb_http_requests_total", endpoint=endpoint, method=request.method,
                code=response.status_code)
    if started is not None:
        metrics.inc("storageweb_http_request_duration_seconds_sum", time.perf_counter() - started, endpoint=endpoint)
        metrics.inc("storageweb_http_request_duration_seconds_count", endpoint=endpoint)
    return response
