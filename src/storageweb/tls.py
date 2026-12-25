"""Conexiones de StorageWeb como cliente (syslog por TLS, FTPS, WebDAV, Entra ID, las notificaciones): un sitio para
decidir cómo se comprueba el certificado y para no seguir redirecciones. Sin dependencias."""
from __future__ import annotations

import os
import ssl
import threading
import time
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Para ``urllib.request.build_opener``: una redirección no se sigue (llega como ``HTTPError`` con su código). Así
    nunca se reenvía un cuerpo, una firma o un token a otra dirección, y se puede mirar adónde llevaba."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: PLR0913 (firma de urllib)
        return None


# Hacer un contexto carga los certificados del sistema: en Windows, unos 200 ms y sin poder hacerse a la vez en
# varios hilos (la consulta de versiones de *Vulnerabilidades* pasó de 4 s a 16 s). Se guarda y se reusa (un
# ``SSLContext`` se puede usar en varias conexiones y en varios hilos); se rehace pasado este tiempo, para ver los
# cambios del almacén del sistema (una CA quitada deja de valer como mucho en este tiempo, para las conexiones nuevas),
# o si cambia el fichero de la CA propia. Corto a propósito: rehacerlo cada 5 minutos no se nota.
CONTEXT_CACHE_SECONDS = 300
_contexts: dict[tuple, tuple[float, ssl.SSLContext]] = {}
_contexts_lock = threading.Lock()


def client_context(verify: bool = True, cafile: str | None = None) -> ssl.SSLContext:
    """El contexto de siempre (``ssl.create_default_context``) con ``cafile`` como CA propia; con ``verify=False``
    acepta cualquier certificado (servidores internos con uno autofirmado: lo elige el administrador).

    Es compartido (:data:`CONTEXT_CACHE_SECONDS`): quien lo recibe no lo cambia."""
    try:
        stamp = os.stat(cafile).st_mtime_ns if cafile else None
    except OSError:
        stamp = None                    # que lo diga create_default_context, con su error de siempre
    key = (bool(verify), cafile or None, stamp)
    now = time.monotonic()
    with _contexts_lock:
        found = _contexts.get(key)
        if found and now - found[0] < CONTEXT_CACHE_SECONDS:
            return found[1]
        context = ssl.create_default_context(cafile=cafile or None)
        if not verify:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        for old in [k for k in _contexts if k[:2] == key[:2]]:
            del _contexts[old]          # el de un fichero de CA que ya cambió
        _contexts[key] = (now, context)
        return context
