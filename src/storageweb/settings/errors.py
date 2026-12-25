"""Los errores que ve una persona: con su texto y, si es de un campo del formulario, cuál (``form_field``, su
``name``), para enseñarlo junto a él.
"""
from __future__ import annotations

from contextlib import contextmanager


class UserError(Exception):
    """Algo que no se puede hacer, con un mensaje para la persona que lo intentó (``message``). La base de los
    errores de ``core`` (grupos, roles, enlaces, cuotas…), de los backends y de los métodos de inicio de sesión.
    ``form_field``: el ``name`` del campo del formulario donde está lo que no vale, si es de uno."""

    def __init__(self, message: str, form_field: str = ""):
        super().__init__(message)
        self.message = message
        self.form_field = form_field


class ConfigError(Exception):
    """Configuración no válida. ``field`` es la ruta del ajuste afectado (``storage.home_template``).

    Tiene dos textos: ``str(error)``, para quien escribe config.json o llama a la API (con el nombre técnico del
    ajuste y de qué carpeta o ubicación es), y ``message``, para quien está delante del formulario (el nombre visible
    del campo): ``form_message`` si se dio y, si no, el mismo con las rutas de los ajustes por su nombre.
    ``form_field``: el ``name`` del campo de un formulario que no es de ajustes (una carpeta, una ubicación…)."""

    def __init__(self, message: str = "", field: str | None = None, form_field: str = "", form_message: str = ""):
        super().__init__(message)
        self.field = field
        self.form_field = form_field
        self.form_message = form_message

    @property
    def message(self) -> str:
        from .fields import in_words  # noqa: PLC0415 (fields → auth_methods → errors)
        return self.form_message or in_words(str(self))


@contextmanager
def in_form(form_field: str = "", where: str = "", label: str = ""):
    """Los :class:`ConfigError` de dentro son del campo ``form_field`` de la ficha de algo (una carpeta compartida, una
    ubicación, una credencial). En ella sobra decir de cuál es (``where``: «Ubicación 'nas'», delante del mensaje) y
    el ajuste entero se llama como el campo (``label``)."""
    try:
        yield
    except ConfigError as exc:
        exc.form_field = exc.form_field or form_field
        if not exc.form_message:
            text = str(exc)
            if label and exc.field:
                text = text.replace(exc.field, f"«{label}»")
            if where and text.startswith(where + ": "):
                text = text[len(where) + 2:]
                text = text[:1].upper() + text[1:]
            exc.form_message = "" if text == str(exc) else text
        raise
