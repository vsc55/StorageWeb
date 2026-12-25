"""Lo que comparten las comprobaciones: de dónde se pregunta por cada ecosistema (``SOURCES``: PyPI, npm), los
límites (tiempo, conexiones a la vez), dónde se guarda el último resultado (``RESULT_KEY``), la página de cada
proyecto y preguntar a muchos a la vez (``_pool``).
"""
from __future__ import annotations

import concurrent.futures
import logging
from pathlib import Path
import re

from ...i18n import _l
from ...providers import npm, pypi
from ..alerts import source


_log = logging.getLogger(__name__)


# Las bibliotecas de JavaScript copiadas (tools/vendor.py): una ruta del paquete, no un import de la capa web
VENDOR_DIR = Path(__file__).resolve().parents[2] / "web" / "static" / "vendor"


# Quién dice la versión más nueva de cada ecosistema (el mismo ``newest``/``project_page`` en cada proveedor)
SOURCES = {"PyPI": pypi, "npm": npm}


ECOSYSTEMS = tuple(SOURCES)


TIMEOUT = 6.0


WORKERS = 8           # pocas conexiones a la vez: un proxy de empresa no tiene por qué ver un abanico


MAX_DETAILS = 60      # avisos distintos de los que se pide el detalle (más, y la columna no es lo primero)


# Por qué no contestó uno de los servicios (``httpclient.fetch_json`` y ``providers/osv``); ``failed``: la comprobación
# entera se rompió
ERROR_LABELS = {"unreachable": _l("the server could not connect to it"), "http": _l("it answered with an error"),
                "not_found": _l("it answered that the address does not exist"),
                "too_large": _l("its answer was too big"), "not_json": _l("its answer was not the expected one"),
                "length_mismatch": _l("its answer was not the expected one"), "failed": _l("The check failed")}


RESULT_KEY = "advisories_result"     # en state:maintenance: la última comprobación, para la página y el Resumen


_NUM_RE = re.compile(r"\d+")


def project_url(ecosystem: str, name: str, version: str) -> str:
    """La página de esa versión (sus novedades): la compone el proveedor de su ecosistema."""
    source = SOURCES.get(ecosystem)
    return source.project_page(name, version) if source and version else ""


def error_text(code: str) -> str:
    """Por qué no contestó un servicio (los códigos de ``httpclient.fetch_json`` y de ``providers/osv``), dicho para
    quien lo lee; uno desconocido, su código."""
    text = ERROR_LABELS.get(code)
    return str(text) if text else code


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


# El nombre de cada gravedad (``providers/osv.RATINGS`` y «none»), para las plantillas de Vulnerabilidades y Estado de
# la seguridad (``severity_names``)
SEVERITY_LABELS = {"critical": _l("critical"), "high": _l("high"), "moderate": _l("moderate"), "low": _l("low"),
                   "none": _l("none")}
