"""Lo que comparten las operaciones sobre archivos: el error de un elemento concreto (su mensaje es para la persona).
"""
from __future__ import annotations

from ...settings.errors import UserError


class FilesError(UserError):
    """Algo que no se puede hacer con un elemento concreto (el mensaje es para el usuario)."""
