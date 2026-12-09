"""*Mi perfil* en la web: un módulo por parte, todas en el mismo blueprint ``profile`` (las rutas se registran al
importarlas): ``common`` (el blueprint, el tema, las secciones y pintar la página), ``account`` (datos, tema,
contraseña, sesiones y tokens), ``activity`` (Mi actividad), ``notifications`` (los avisos de cada persona y su
Telegram) y ``passwords`` (el medidor y el generador de contraseñas nuevas, de todos los formularios)."""
from __future__ import annotations

from . import account, activity, notifications, passwords  # noqa: F401  (registran sus rutas)
from .common import THEME_ICONS, THEME_LABELS, THEMES, bp, current_theme, normalize_theme

__all__ = ["THEME_ICONS", "THEME_LABELS", "THEMES", "bp", "current_theme", "normalize_theme"]
