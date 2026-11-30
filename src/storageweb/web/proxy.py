"""Detrás de un proxy inverso (``server.behind_proxy``): las cabeceras ``X-Forwarded-*``, solo del proxy.

``ProxyFix`` se fía de esas cabeceras venga quien venga. Si StorageWeb escucha en una dirección a la que se llega
sin pasar por el proxy (``0.0.0.0``, un puerto publicado en Docker), cualquiera podría mandar
``X-Forwarded-For: 127.0.0.1`` y pasar por el propio equipo: abrir ``/metrics``, no ser bloqueado nunca y esquivar el
límite de intentos por IP cambiándola en cada uno. Aquí solo se aplican si quien conecta es un proxy de confianza
(``server.trusted_proxies``); a los demás se les quitan.
"""
from __future__ import annotations

import ipaddress

from werkzeug.middleware.proxy_fix import ProxyFix

FORWARDED = ("HTTP_FORWARDED", "HTTP_X_FORWARDED_FOR", "HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST",
             "HTTP_X_FORWARDED_PORT", "HTTP_X_FORWARDED_PREFIX")


class TrustedProxyFix:
    """WSGI: ``ProxyFix`` con ``hops`` para lo que llega de una de las redes ``trusted``; sin cabeceras
    ``X-Forwarded-*`` para lo demás."""

    def __init__(self, app, hops: int, trusted: list[str]):
        self.app = app
        self.fixed = ProxyFix(app, x_for=hops, x_proto=hops, x_host=hops, x_port=hops, x_prefix=hops)
        self.trusted = [ipaddress.ip_network(net, strict=False) for net in trusted]

    def is_trusted(self, address: str | None) -> bool:
        try:
            ip = ipaddress.ip_address(str(address or "").split("%")[0])
        except ValueError:
            return False
        if ip.version == 6 and ip.ipv4_mapped:  # «::ffff:127.0.0.1» es 127.0.0.1
            ip = ip.ipv4_mapped
        return any(ip.version == net.version and ip in net for net in self.trusted)

    def __call__(self, environ, start_response):
        if self.is_trusted(environ.get("REMOTE_ADDR")):
            return self.fixed(environ, start_response)
        for key in FORWARDED:
            environ.pop(key, None)
        return self.app(environ, start_response)
