"""Lo que comparten los módulos de las cuentas: el error que ve la persona (``AccountError``, con su código).
"""
from __future__ import annotations

import logging

from ...settings.errors import UserError


_log = logging.getLogger(__name__)


class AccountError(UserError):
    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code
