"""Las cabeceras de seguridad de cada respuesta: la CSP (con los orígenes de los métodos de inicio de sesión), el
marco solo para el cierre de sesión de un proveedor (``FRAMED_BY_PROVIDER``) y el estilo que evita el destello.
"""
from __future__ import annotations

import base64
import hashlib

from flask import g, request

from ... import providers
from .common import REASON_HEADER


# Páginas que el proveedor SSO carga en un marco invisible (cierre de sesión de canal frontal)
FRAMED_BY_PROVIDER = {"auth.sso_frontchannel_logout"}


# La página, oculta hasta que está lista: con los estilos y con sus scripts ya ejecutados (static/js/ready.js, el
# último de base.html, pone ``sw-ready``). Sin esto se ve un momento el HTML sin estilos (Firefox) o sin montar (todas
# las pestañas seguidas, la barra de guardar…). Sin JavaScript se enseña igualmente a los 2 s. Es el único estilo en
# línea que deja la CSP, por su huella (base.html, en el <head>).
# (Con opacity, no visibility: oculta, un campo sí puede coger el foco al cargar: autofocus, el editor.)
NO_FLASH_STYLE = "html:not(.sw-ready){opacity:0;animation:sw-shown 0s 2s forwards}@keyframes sw-shown{to{opacity:1}}"


NO_FLASH_HASH = "'sha256-" + base64.b64encode(hashlib.sha256(NO_FLASH_STYLE.encode()).digest()).decode() + "'"


def set_security_headers(response):
    """Añade a cada respuesta las cabeceras de seguridad. Las que ya puso la vista se respetan."""
    if g.get("deny_reason") and response.status_code >= 400:
        response.headers[REASON_HEADER] = g.deny_reason
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    # Los orígenes de los métodos de inicio de sesión (Microsoft, …): adonde lleva su formulario y quién enmarca su
    # cierre de sesión (cada proveedor declara los suyos: AuthMethod.origins)
    outside = " ".join(providers.origins())
    if request.endpoint in FRAMED_BY_PROVIDER:
        ancestors = outside or "'none'"
        response.headers.setdefault("Content-Security-Policy", f"default-src 'none'; frame-ancestors {ancestors}")
        return response
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault(
        "Content-Security-Policy",
        f"default-src 'self'; img-src 'self' data:; style-src 'self' {NO_FLASH_HASH}; script-src 'self'; "
        f"frame-ancestors 'none'; form-action 'self'{' ' + outside if outside else ''}; base-uri 'self'",
    )
    if request.is_secure:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response
