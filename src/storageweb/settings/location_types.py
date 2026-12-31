"""Esquema de los tipos de ubicación de almacenamiento (S3, SMB…): qué opciones tiene cada uno.

Cada tipo lo declara su backend en ``core/backends/<tipo>.py`` (``schema = LocationSchema(...)``) y
``core.backends.discover()`` lo registra aquí. El cargador de ajustes, las páginas de la administración
y la referencia generada solo leen este registro: un tipo nuevo es un fichero nuevo, sin tocar código
general.

Este módulo solo describe datos y los valida; no importa nada de ``core`` (capas: settings es la base).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..i18n import _, _l
from .errors import ConfigError

# Clases de opción: cómo se valida y qué control muestra la web
# server_path: ruta en un servidor (SFTP, FTP): absoluta (/srv/datos) o relativa a la carpeta del usuario
# limit: un número de 1 a ``most``, o nada (0): lo que diga el ajuste general
OPTION_KINDS = ("text", "path", "server_path", "url", "secret", "bool", "port", "multiline", "limit")
MAX_SECONDS = 600
MAX_AT_ONCE = 100
MAX_CUT_AFTER = 50
MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class Option:
    """Una opción de un tipo de ubicación (el servidor, el bucket, la contraseña…): cómo se pide en la web y cómo se
    valida (:meth:`normalize`, según ``kind``)."""

    name: str
    label: object                 # etiqueta en la web (traducible)
    doc: str                      # descripción para la referencia generada (en español)
    kind: str = "text"            # ver OPTION_KINDS
    required: bool = False
    default: object = None        # None = vacío ("" o False según la clase)
    help: object = ""             # ayuda bajo el campo en la web
    placeholder: str = ""
    section: str = "place"        # place (dónde) | credentials | limits (lo común a todos: LIMITS)
    most: int = MAX_SECONDS       # limit: el mayor número que vale

    def __post_init__(self):
        if self.kind not in OPTION_KINDS:
            raise ValueError(f"Unknown option kind: {self.kind}")

    @property
    def empty(self):
        if self.default is not None:
            return self.default
        return {"bool": False, "limit": 0}.get(self.kind, "")

    @property
    def secret(self) -> bool:
        """Secretos: nunca se muestran; vacío al editar = se conserva. ``multiline`` (claves privadas) también."""
        return self.kind in ("secret", "multiline")

    def normalize(self, value, where: str):
        """Valor validado; :class:`ConfigError` con ``where`` (``Ubicación 'x'``) si no vale; en su formulario, el
        mismo mensaje sin él y con el nombre visible de la opción."""
        def wrong(text) -> ConfigError:         # ``text(campo)``: lo que le pasa
            return ConfigError(f"{where}: {text(self.name)}", "storage.locations", form_field=self.name,
                               form_message=text(f"«{self.label}»"))
        if value is None or value == "":
            value = self.empty
        if self.kind == "bool":
            return value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
        if self.kind == "port":
            try:
                port = int(value)
            except (TypeError, ValueError):
                port = 0
            if not 1 <= port <= 65535:
                raise wrong(lambda name: _("%(field)s must be a port number (1-65535)", field=name))
            return port
        if self.kind == "limit":
            try:
                number = int(value)
            except (TypeError, ValueError):
                number = -1
            if not 0 <= number <= self.most:
                raise wrong(lambda name: _("%(field)s must be a number from 1 to %(max)s, or empty", field=name,
                                           max=self.most))
            return number
        text = str(value).strip()
        if self.kind in ("path", "server_path"):
            parts = [p for p in text.replace("\\", "/").split("/") if p not in ("", ".")]
            absolute = self.kind == "server_path" and text.startswith(("/", "\\"))
            if ".." in parts or (parts and ":" in parts[0]):
                raise wrong(lambda name: _("%(field)s must be a relative path", field=name) if self.kind == "path" else
                            _("%(field)s cannot contain «..»", field=name))
            text = ("/" if absolute else "") + "/".join(parts)
        if self.kind == "url" and text and not text.startswith(("http://", "https://")):
            raise wrong(lambda name: _("%(field)s must start with https://", field=name))
        if self.required and not text:
            raise wrong(lambda name: _("%(field)s is required", field=name))
        return text


# Lo que lleva cualquier ubicación: cuánto se la espera y cuánto se le pide. Vacío (0), lo general:
# ``storage.remote_…``. Los intentos, solo en los tipos que repiten (``repeats``)
ATTEMPTS = "attempts"
LIMITS = (
    Option("connect_seconds", _l("Wait to connect (seconds)"),
           "Segundos que se espera a que el servidor acepte la conexión. Vacío (`0`) = "
           "`storage.remote_connect_seconds`.",
           kind="limit", section="limits", help=_l("Raise it for a distant server, or one that wakes up slowly.")),
    Option("query_seconds", _l("Wait when browsing (seconds)"),
           "Segundos sin recibir nada al ver una carpeta, mirar un archivo o crear una carpeta, mientras alguien "
           "espera. Vacío (`0`) = `storage.remote_query_seconds`.", kind="limit", section="limits",
           help=_l("Seconds without receiving anything when somebody opens a folder.")),
    Option("total_seconds", _l("Longest time for a query (seconds)"),
           "Segundos que puede durar entera una de esas consultas, aunque la ubicación vaya contestando. No vale para "
           "leer ni guardar archivos, ni en segundo plano. Vacío (`0`) = `storage.remote_total_seconds`.",
           kind="limit", section="limits",
           help=_l("Even if it keeps answering. Transfers and what runs in the background have no such limit.")),
    Option("read_seconds", _l("Wait when reading (seconds)"),
           "Segundos sin recibir nada al descargar o leer un archivo, y al consultar en segundo plano. Es del "
           "silencio, no del total: lo que avanza no se corta. Vacío (`0`) = `storage.remote_read_seconds`.",
           kind="limit", section="limits",
           help=_l("Seconds without receiving anything. A long download that moves on is not cut.")),
    Option("write_seconds", _l("Wait when saving (seconds)"),
           "Segundos sin que avance al guardar, mover o borrar: hay servidores que no dicen nada hasta que acaban. Es "
           "del silencio, no del total. Vacío (`0`) = `storage.remote_write_seconds`.", kind="limit", section="limits",
           help=_l("Also when moving and deleting: some servers say nothing until they finish.")),
    Option(ATTEMPTS, _l("Attempts per request"),
           "Cuántas veces se intenta cada petición que falla. A quien no contesta a una consulta o a una descarga no "
           "se le repite. Vacío (`0`) = `storage.remote_attempts`.", kind="limit", section="limits", most=MAX_ATTEMPTS,
           help=_l("1: a request that fails is not repeated.")),
    Option("at_once", _l("Operations at once"),
           "Cuántas cosas se le piden a la vez, entre todas las personas y lo que va en segundo plano. Vacío (`0`) = "
           "`storage.remote_at_once`.", kind="limit", section="limits", most=MAX_AT_ONCE,
           help=_l("Lower it for a server that takes few connections.")),
    Option("cut_after", _l("Failures before leaving it alone"),
           "Tras cuántas veces seguidas sin responder se la deja de preguntar un rato. Vacío (`0`) = "
           "`storage.remote_cut_after`.", kind="limit", section="limits", most=MAX_CUT_AFTER,
           help=_l("In a row. Then its folders fail at once, without holding anybody back.")),
    Option("cut_seconds", _l("How long it is left alone (seconds)"),
           "Segundos que se la deja sin preguntar. Después se prueba una vez y, si contesta, vuelve sola. Vacío (`0`) "
           "= `storage.remote_cut_seconds`.", kind="limit", section="limits",
           help=_l("Then it is tried once: if it answers, it comes back by itself.")),
)


@dataclass(frozen=True)
class LocationSchema:
    """Todo lo que el programa sabe de un tipo de ubicación sin conectarse: sus opciones, cómo se presenta en la
    administración y qué da su almacenamiento (el espacio, la marca de cambio, las huellas)."""

    type: str                     # valor de ``type`` en la configuración
    label: object                 # «S3 (Amazon, MinIO…)»
    short_label: str              # «S3»: botones, insignias
    doc: str                      # una línea para la referencia generada
    place_title: object           # título de la sección «dónde» del formulario («Bucket», «Recurso»)
    options: tuple[Option, ...]
    credentials_help: object = ""
    label_placeholder: object = ""
    name_placeholder: str = ""
    extra: str = ""               # dependencia opcional de pip (``storageweb[<extra>]``)
    # Ofrece «El servidor es Windows» (windows_server): rechazar los nombres especiales de Windows en las rutas
    windows_option: bool = False
    # Para la administración: el icono (un id de _icons.html) y para qué sirve, en una línea (la rejilla de tipos)
    icon: str = "folder"
    badge: str = ""               # la etiqueta del tipo en un cuadrado (lista y tarjetas): de serie, short_label
    description: object = ""
    # Qué dice del espacio (Backend.measure_space): "volume" = total y libre (SMB, SFTP con OpenSSH, WebDAV con
    # cuotas), "unlimited" = sin límite (S3, Azure), "" = nada (FTP: la ficha dice «este tipo no informa del espacio»)
    space: str = ""
    # Lo que da al listar, para el índice de Buscar (la ficha, «Lo que da», y Sistema → Buscador): la marca de cambio
    # ("etag" o "date": solo fecha y tamaño), un id que sobrevive a mover o renombrar y una huella propia del
    # contenido ("yes", "sometimes" o "no"); cada una con su explicación para este tipo
    change_token: str = "date"
    stable_id: str = "no"
    own_hash: str = "no"
    change_note: object = ""
    id_note: object = ""
    hash_note: object = ""
    # Las credenciales guardadas que acepta (settings/credentials.py: ``password``, ``ssh_key``…): elegida una, sus
    # campos sustituyen a las opciones del mismo nombre (usuario, contraseña, claves)
    credential_kinds: tuple[str, ...] = ()
    repeats: bool = False           # su biblioteca repite las peticiones que fallan (``storage.remote_attempts``)
    _by_name: dict = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        limits = (o for o in LIMITS if self.repeats or o.name != ATTEMPTS)
        object.__setattr__(self, "options", (*self.options, *limits))
        object.__setattr__(self, "_by_name", {o.name: o for o in self.options})

    @property
    def tag(self) -> str:
        """La etiqueta del tipo en su cuadrado (``badge``, o ``short_label``)."""
        return self.badge or self.short_label

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(o.name for o in self.options if o.secret)

    def sections(self) -> list[tuple[str, list[Option]]]:
        """Opciones agrupadas por sección, en el orden en que aparecen."""
        groups: dict[str, list[Option]] = {}
        for option in self.options:
            groups.setdefault(option.section, []).append(option)
        return list(groups.items())

    def blank(self) -> dict:
        return {"uid": "", "label": "", "type": self.type, **{o.name: o.empty for o in self.options}}

    def normalize(self, item: dict, uid: str, skip: tuple[str, ...] = ()) -> dict:
        """``skip``: opciones que pone otra cosa (los campos de la credencial elegida): vacías y sin exigirlas."""
        label = str(item.get("label") or uid).strip()
        where = _("Storage location %(name)s", name=repr(label))
        loc = {"uid": uid, "label": label, "type": self.type}
        for option in self.options:
            loc[option.name] = option.empty if option.name in skip else option.normalize(item.get(option.name), where)
        return loc


_SCHEMAS: dict[str, LocationSchema] = {}


def register(schema: LocationSchema) -> None:
    current = _SCHEMAS.get(schema.type)
    if current is not None and current is not schema:
        raise ValueError(f"Storage type {schema.type!r} registered twice")
    _SCHEMAS[schema.type] = schema


def get(type_key: str) -> LocationSchema | None:
    return _SCHEMAS.get(type_key)


def all_schemas() -> list[LocationSchema]:
    return list(_SCHEMAS.values())


def types() -> list[str]:
    return list(_SCHEMAS)
