"""Lógica de negocio: seguridad, almacenamiento, permisos y cuentas (sin dependencias de Flask).

Al importar el paquete se registran los tipos de ubicación de almacenamiento (``backends.discover``) y las
notificaciones empiezan a escuchar la auditoría (``notify``: cualquier evento puede ser un aviso).
"""
from __future__ import annotations
from . import backends  # noqa: F401  (registra S3, SMB… en settings.location_types)
from . import notifications  # noqa: F401  (escucha audit.log)
