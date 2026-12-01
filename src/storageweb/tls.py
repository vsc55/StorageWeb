"""Conexiones de StorageWeb como cliente (syslog por TLS, FTPS, WebDAV, Entra ID, las notificaciones): un sitio para
decidir cómo se comprueba el certificado y para no seguir redirecciones. Sin dependencias."""
from __future__ import annotations

import ssl
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Para ``urllib.request.build_opener``: una redirección no se sigue (llega como ``HTTPError`` con su código). Así
    nunca se reenvía un cuerpo, una firma o un token a otra dirección, y se puede mirar adónde llevaba."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: PLR0913 (firma de urllib)
        return None


def client_context(verify: bool = True, cafile: str | None = None) -> ssl.SSLContext:
    """El contexto de siempre (``ssl.create_default_context``) con ``cafile`` como CA propia; con ``verify=False``
    acepta cualquier certificado (servidores internos con uno autofirmado: lo elige el administrador)."""
    context = ssl.create_default_context(cafile=cafile or None)
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context
