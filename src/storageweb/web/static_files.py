"""Los ficheros de ``static/`` con su versión en la dirección y guardados por el navegador.

``url_for("static", filename=…)`` añade ``?v=<versión>`` (de la fecha y el tamaño del fichero), y una petición con la
versión de ahora se sirve para guardarla un año sin volver a preguntar (``immutable``). Al cambiar el fichero cambia
su dirección, así que el navegador nunca se queda con uno viejo; una versión que ya no es la de ahora (una página
vieja) se sirve como antes, sin guardar. Sin esto, cada página volvía a pedir sus ~60 hojas de estilo y scripts.

En desarrollo (``app.debug``) la versión se vuelve a mirar (un ``stat``) si pasó más de un segundo; fuera, una vez por
fichero y proceso: los ficheros solo cambian al actualizar, que reinicia el servicio.
"""
from __future__ import annotations

import functools
import hashlib
import os
import time

from flask import Flask, has_request_context, request

YEAR_SECONDS = 365 * 24 * 3600

RECHECK_SECONDS = 1.0       # en desarrollo: cada cuánto se vuelve a mirar un fichero

_versions: dict[str, tuple[tuple[int, int], str, float]] = {}


def version(app: Flask, filename: str) -> str:
    """La versión de un fichero de ``static/`` («» si no existe): cambia cuando cambia el fichero."""
    cached = _versions.get(filename)
    now = time.monotonic()
    if cached is not None and (not app.debug or now - cached[2] < RECHECK_SECONDS):
        return cached[1]
    try:
        st = os.stat(os.path.join(app.static_folder or "", filename))
    except OSError:
        return ""
    key = (st.st_mtime_ns, st.st_size)
    value = cached[1] if cached is not None and cached[0] == key else \
        hashlib.sha256(f"{key[0]}-{key[1]}".encode()).hexdigest()[:10]
    _versions[filename] = (key, value, now)
    return value


def init_static(app: Flask) -> None:
    """Pone la versión en la dirección de cada archivo de ``static/`` y hace que el navegador lo guarde un año si la
    que pide es la de ahora."""
    @app.url_defaults
    def _versioned(endpoint: str, values: dict) -> None:
        if endpoint == "static" and "filename" in values and "v" not in values:
            current = version(app, values["filename"])
            if current:
                values["v"] = current

    @functools.lru_cache(maxsize=1024)
    def static_url(_prefix: str, filename: str, _version: str) -> str:
        return app.url_for("static", filename=filename)

    def url_for(endpoint: str, **values) -> str:
        """El ``url_for`` de las plantillas. Cada página lleva unas 70 direcciones de ``static/``: la de un fichero
        solo cambia con su versión y con la carpeta en la que esté StorageWeb (``script_root``)."""
        if endpoint == "static" and values.keys() == {"filename"} and has_request_context():
            return static_url(request.script_root, values["filename"], version(app, values["filename"]))
        return app.url_for(endpoint, **values)

    app.jinja_env.globals["url_for"] = url_for

    plain = app.get_send_file_max_age

    def max_age(filename: str | None) -> int | None:
        if filename and request.args.get("v") and request.args.get("v") == version(app, filename):
            return YEAR_SECONDS
        return plain(filename)

    app.get_send_file_max_age = max_age  # type: ignore[method-assign]

    @app.after_request
    def _immutable(response):
        if request.endpoint == "static" and response.cache_control.max_age == YEAR_SECONDS:
            response.cache_control.immutable = True     # ni al recargar se vuelve a preguntar
        return response
