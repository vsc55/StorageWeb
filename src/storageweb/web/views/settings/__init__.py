"""Ajustes desde la web (solo rol admin): un blueprint, un módulo por tema.

* ``forms``    — una página por sección con su formulario (se aplica al guardar), restablecer campos
* ``branding`` — subir y quitar el logo
* ``browse``   — Apariencia → Explorador: quién tiene su propio explorador y devolverle lo de serie
* ``blocking`` — Seguridad → Bloqueos: lo de Ahora, bloquear, permitir y quitar direcciones
* ``sessions`` — cerrar sesiones y revocar tokens de API (de cualquier usuario)
* ``backups``  — Copias de seguridad: sus pestañas y la lista; crear, enviar, subir y restaurar, en ``backups_actions``
* ``homes``    — Carpetas personales y Cuotas: lo que enseñan además de sus ajustes
* ``entraid``  — Entra ID: probar la conexión, asistente y registro con código de dispositivo
* ``entraid_saml`` — un SAML de Entra ID: registrar, renovar, reparar y probar su aplicación
* ``device_flow`` — los inicios de sesión con Microsoft por código de dispositivo (Entra ID y el correo), en un modal
* ``security_status`` — Estado de la seguridad: tablero, lista de comprobación y vulnerabilidades
* ``passwords`` — la lista de contraseñas comunes: descargarla, subir una o volver a la de serie
* ``notifications`` — Notificaciones: probar un canal (la página y su formulario, en ``forms``)
* ``about``    — Información: versión, proceso, máquina, base de datos, carpetas, componentes y su informe
* ``vulnerabilities`` — Vulnerabilidades: el último resultado, sus vistas y la comprobación en segundo plano
* ``monitoring`` — Monitorización: sus pestañas, el token, «Probar desde…» y los archivos para Prometheus
* ``common``   — guardar un cambio parcial, leer el formulario, diagnóstico de red de la petición

Cada sección guarda solo sus campos: se combinan sobre los ajustes efectivos y ``RuntimeSettings.save``
guarda la diferencia con los valores predeterminados. Cada campo sabe de dónde sale su valor
(``origins``: web, config.json o entorno); los de la web se restablecen uno a uno y los de config.json
o del entorno están bloqueados.
"""
from __future__ import annotations

from flask import Blueprint

bp = Blueprint("settings", __name__, url_prefix="/admin/settings")

from . import about, apps, audit, backups, backups_actions, blocking, signin, branding, browse, entraid, entraid_saml, field_info, files, forms, homes, integrity, maintenance, monitoring, notifications, notifications_m365, notifications_telegram, ldap, oidc, passwords, preview, saml, search, security_status, sessions, trash, vscode, vulnerabilities  # noqa: E402,F401,E501  (registran sus rutas)
from .common import save_partial  # noqa: E402,F401


@bp.app_context_processor
def _device_flow_modal():
    """``device_flow()`` en las plantillas: el inicio de sesión con Microsoft en marcha (su modal), o ``None``."""
    from . import device_flow  # noqa: PLC0415
    return {"device_flow": device_flow.modal}
