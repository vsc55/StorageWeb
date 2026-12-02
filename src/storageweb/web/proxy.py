"""Detrás de un proxy inverso (``server.behind_proxy``): las cabeceras ``X-Forwarded-*``, solo del proxy.

``ProxyFix`` se fía de esas cabeceras venga quien venga. Si StorageWeb escucha en una dirección a la que se llega
sin pasar por el proxy (``0.0.0.0``, un puerto publicado en Docker), cualquiera podría mandar
``X-Forwarded-For: 127.0.0.1`` y pasar por el propio equipo: abrir ``/metrics``, no ser bloqueado nunca y esquivar el
límite de intentos por IP cambiándola en cada uno. Aquí solo se aplican si quien conecta es un proxy de confianza
(``network.trusted_proxies``); a los demás se les quitan. Los saltos y las redes se pueden cambiar desde la web
sin reiniciar: :meth:`TrustedProxyFix.configure` (lo llama ``web/background.apply_process_settings``).
"""
from __future__ import annotations

import ipaddress

from werkzeug.middleware.proxy_fix import ProxyFix

from ..core import network

FORWARDED = ("HTTP_FORWARDED", "HTTP_X_FORWARDED_FOR", "HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST",
             "HTTP_X_FORWARDED_PORT", "HTTP_X_FORWARDED_PREFIX")


class TrustedProxyFix:
    """WSGI: ``ProxyFix`` con ``hops`` para lo que llega de una de las redes ``trusted``; sin cabeceras
    ``X-Forwarded-*`` para lo demás."""

    def __init__(self, app, hops: int, trusted: list[str]):
        self.app = app
        self._key = None
        self.configure(hops, trusted)

    def configure(self, hops: int, trusted: list[str]) -> None:
        """Toma los saltos y las redes de confianza (barato si no cambiaron). Se cambia de una vez lo que usa cada
        petición: una que esté en marcha sigue con lo de antes."""
        key = (int(hops), tuple(trusted))
        if key == self._key:
            return
        fixed = ProxyFix(self.app, x_for=key[0], x_proto=key[0], x_host=key[0], x_port=key[0], x_prefix=key[0])
        networks = [ipaddress.ip_network(net, strict=False) for net in key[1]]
        self._state = (fixed, networks)
        self._key = key

    @property
    def trusted(self) -> list:
        return self._state[1]

    def is_trusted(self, address: str | None) -> bool:
        return network.trusted(address, self.trusted)

    def __call__(self, environ, start_response):
        fixed, networks = self._state
        if network.trusted(environ.get("REMOTE_ADDR"), networks):
            return fixed(environ, start_response)
        for key in FORWARDED:
            environ.pop(key, None)
        return self.app(environ, start_response)
