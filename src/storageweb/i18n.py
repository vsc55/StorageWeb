"""Internacionalización (gettext con Babel), independiente de Flask.

* Los textos fuente del código están en **inglés**; ``locale/<idioma>/LC_MESSAGES/messages.po``
  los traduce (de momento, ``es``).
* El idioma activo vive en una ``ContextVar``: la capa web lo fija en cada petición y la CLI a
  partir del entorno. Así ``core`` traduce sus mensajes sin depender de Flask. La zona horaria en la que se enseñan
  las fechas, igual (:func:`set_timezone`; sin fijar, como vienen: UTC).
* Los ``.po`` se compilan en memoria la primera vez que se usan (no hace falta versionar ``.mo``).
* Los mensajes de log no se traducen (se escriben en inglés).

Uso::

    from ..i18n import _, _l, ngettext
    raise AccountError(_("User %(name)s already exists", name=username))
    LABELS = {"admin": _l("Administrator")}          # se traduce al mostrarse
"""
from __future__ import annotations

import functools
import io
import re
import os
from contextvars import ContextVar, Token
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from babel import Locale
from babel.dates import format_date as _babel_format_date
from babel.dates import format_datetime as _babel_format_datetime
from babel.dates import format_skeleton as _babel_format_skeleton
from babel.dates import format_time as _babel_format_time
from babel.dates import format_timedelta as _babel_format_timedelta
from babel.dates import get_date_format, get_datetime_format, get_time_format
from babel.dates import parse_pattern as parse_date_pattern
from babel.lists import format_list as _babel_format_list
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po
from babel.numbers import parse_pattern
from babel.support import LazyProxy, NullTranslations, Translations

SOURCE_LOCALE = "en"
LOCALES = ("en", "es")
DEFAULT_LOCALE = "es"
LOCALE_NAMES = {"en": "English", "es": "Español"}
LOCALE_DIR = Path(__file__).with_name("locale")
DOMAIN = "messages"

_current: ContextVar[str] = ContextVar("storageweb_locale", default=DEFAULT_LOCALE)
_zone: ContextVar = ContextVar("storageweb_timezone", default=None)


# --------------------------------------------------------------------------- catálogos

@lru_cache(maxsize=None)
def translations(locale: str) -> NullTranslations:
    """Catálogo de un idioma. El idioma fuente (inglés) no necesita catálogo."""
    po_file = LOCALE_DIR / locale / "LC_MESSAGES" / f"{DOMAIN}.po"
    if locale == SOURCE_LOCALE or not po_file.exists():
        return NullTranslations()
    with open(po_file, "rb") as fh:
        catalog = read_po(fh, locale=locale)
    buf = io.BytesIO()
    write_mo(buf, catalog)  # las entradas "fuzzy" se ignoran
    buf.seek(0)
    return Translations(buf, domain=DOMAIN)


# --------------------------------------------------------------------------- idioma activo

def normalize(tag: str | None) -> str | None:
    """'es-ES', 'es_ES.UTF-8', 'EN' -> 'es' / 'en'; None si no es un idioma disponible."""
    if not tag:
        return None
    primary = tag.replace("-", "_").split(".")[0].split("@")[0].split("_")[0].strip().lower()
    return primary if primary in LOCALES else None


def get_locale() -> str:
    return _current.get()


def set_locale(locale: str | None) -> Token:
    return _current.set(normalize(locale) or DEFAULT_LOCALE)


def reset_locale(token: Token) -> None:
    _current.reset(token)


def set_timezone(zone) -> Token:
    """La zona horaria (``tzinfo``) en la que se enseñan las fechas: la de StorageWeb (``clock.zone_of``)."""
    return _zone.set(zone)


def reset_timezone(token: Token) -> None:
    _zone.reset(token)


def get_timezone():
    return _zone.get()


def _local(value: datetime) -> datetime:
    """Una fecha guardada (UTC; sin zona, también UTC) en la zona en la que se enseñan, si hay una fijada."""
    zone = _zone.get()
    if zone is None:
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(zone)


def from_environment(default: str = DEFAULT_LOCALE) -> str:
    """Idioma para la CLI: STORAGEWEB_LANG, LC_ALL, LC_MESSAGES o LANG."""
    for var in ("STORAGEWEB_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        locale = normalize(os.environ.get(var))
        if locale:
            return locale
    return default


# --------------------------------------------------------------------------- traducción

# En desarrollo (web/devtools/): a quién avisar de un texto que sale sin traducir
_missing = None
_pseudo: ContextVar[bool] = ContextVar("storageweb_pseudo", default=False)
# El pseudo-idioma (solo en desarrollo, «Ver como»): cada texto traducible sale cambiado y más largo, «[Ŝàvé ~~]».
# Lo que sale normal en la página no pasa por la traducción; lo que se corta o se sale, no cabe en otro idioma.
_PSEUDO = str.maketrans("aeiouAEIOUcnsyzCNSYZgGlL", "àéîõüÀÉÎÕÜçñšýžÇÑŠÝŽĝĜļĻ")
_KEEP = re.compile(r"%\([^)]*\)[sdfr]|%[sdfr%]|\{[^}]*\}|<[^>]*>|&[a-zA-Z#0-9]+;")


def set_pseudo(enabled: bool) -> Token:
    return _pseudo.set(enabled)


def reset_pseudo(token: Token) -> None:
    _pseudo.reset(token)


def pseudo(text: str) -> str:
    """El texto en pseudo-idioma: letras con tilde, entre corchetes y un tercio más largo. Los huecos («%(name)s»,
    «{0}»), las etiquetas y las entidades HTML se quedan como están."""
    if not text:
        return text
    parts, last = [], 0
    for match in _KEEP.finditer(text):
        parts.append(text[last:match.start()].translate(_PSEUDO))
        parts.append(match.group())
        last = match.end()
    parts.append(text[last:].translate(_PSEUDO))
    return "[" + "".join(parts) + " " + "~" * max(2, len(text) // 3) + "]"


def on_missing(fn) -> None:
    """``fn(texto)`` cuando se pide un texto que no está en el catálogo del idioma de ahora (no el inglés)."""
    global _missing
    _missing = fn


def is_steady() -> bool:
    """Si un texto da siempre la misma traducción y nadie mira los que faltan: lo traducido se puede guardar (el panel
    DEV cambia las dos cosas)."""
    return _missing is None and not _pseudo.get()


def _check(message: str, key=None) -> None:
    locale = get_locale()
    if locale == SOURCE_LOCALE:
        return
    catalog = getattr(translations(locale), "_catalog", None)
    if catalog is not None and (key if key is not None else message) not in catalog:
        _missing(message)


def gettext(message: str, **params) -> str:
    text = translations(get_locale()).gettext(message)
    if _missing is not None:
        _check(message)
    if _pseudo.get():
        text = pseudo(text)
    return text % params if params else text


def ngettext(singular: str, plural: str, num: int, **params) -> str:
    text = translations(get_locale()).ngettext(singular, plural, num)
    if _missing is not None:
        _check(singular, (singular, 0))
    if _pseudo.get():
        text = pseudo(text)
    return text % {"num": num, **params}


def lazy_gettext(message: str, **params) -> LazyProxy:
    """Traducción diferida, para constantes de módulo (etiquetas, nombres de roles…)."""
    return LazyProxy(gettext, message, enable_cache=False, **params)


def pgettext(context: str, message: str) -> str:
    """Como :func:`gettext`, para un texto que según dónde sale se traduce de otra forma (``context``: dónde). En el
    menú plegado, «Backups» es «Copias» y no «Copias de seguridad»."""
    text = translations(get_locale()).pgettext(context, message)
    if _missing is not None:
        _check(message, f"{context}\x04{message}")
    return pseudo(text) if _pseudo.get() else text


def _lp(context: str, message: str) -> LazyProxy:
    """:func:`pgettext` diferida, para constantes de módulo."""
    return LazyProxy(pgettext, context, message, enable_cache=False)


def raw_gettext(message: str) -> str:
    """Sin formatear: para Jinja (``newstyle``), que formatea y escapa los parámetros."""
    if _missing is not None:
        _check(message)
    text = translations(get_locale()).gettext(message)
    return pseudo(text) if _pseudo.get() else text


def raw_ngettext(singular: str, plural: str, num: int) -> str:
    if _missing is not None:
        _check(singular, (singular, 0))
    text = translations(get_locale()).ngettext(singular, plural, num)
    return pseudo(text) if _pseudo.get() else text


_ = gettext
_l = lazy_gettext


def N_(message: str) -> str:  # noqa: N802 (convención de gettext)
    """Marca un texto para extraerlo sin traducirlo todavía."""
    return message


# --------------------------------------------------------------------------- formatos

@functools.lru_cache(maxsize=64)
def _number_format(locale: str, pattern: str | None):
    """El idioma y el patrón de números, ya preparados (``format_decimal`` los vuelve a analizar en cada número: unas
    páginas dan formato a cientos)."""
    loc = Locale.parse(locale)
    return loc, (loc.decimal_formats.get(None) if pattern is None else parse_pattern(pattern))


def format_number(num: int | float) -> str:
    """Un número con los separadores del idioma activo: «1.240» en español, «1,240» en inglés."""
    loc, pattern = _number_format(get_locale(), None)
    return pattern.apply(num, loc)


def format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(size)} B"
            loc, pattern = _number_format(get_locale(), "#,##0.0")
            return f"{pattern.apply(size, loc)} {unit}"
        size /= 1024
    return f"{num_bytes} B"


def format_list(items: list[str]) -> str:
    """Varias cosas en una frase, como las junta el idioma activo («a, b y c»)."""
    return _babel_format_list(items, locale=get_locale())


@functools.lru_cache(maxsize=16)
def _datetime_format(locale: str, fmt: str):
    """El idioma, el orden de fecha y hora y sus dos patrones, ya preparados: Babel los busca otra vez en cada fecha, y
    una carpeta enseña cientos."""
    loc = Locale.parse(locale)
    return (loc, str(get_datetime_format(fmt, locale=loc)).replace("'", ""),
            parse_date_pattern(get_time_format(fmt, locale=loc)), parse_date_pattern(get_date_format(fmt, locale=loc)))


def format_datetime(value: datetime | str | None, fmt: str = "short") -> str:
    """Fecha y hora en el formato del idioma activo. Acepta ISO 8601 (como en la base de datos)."""
    if not value:
        return "—"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    value = _local(value)
    if fmt not in ("short", "medium"):          # los demás dicen la zona: la pone Babel
        return _babel_format_datetime(value, fmt, locale=get_locale())
    loc, order, time_pattern, date_pattern = _datetime_format(get_locale(), fmt)
    return order.replace("{0}", time_pattern.apply(value, loc)).replace("{1}", date_pattern.apply(value, loc))


def format_time(value: datetime | str, fmt: str = "short") -> str:
    """Solo la hora («21:14», «9:14 PM»), en el formato del idioma activo y en la zona en la que se enseñan. Acepta
    ISO 8601 (las fechas guardadas)."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return _babel_format_time(_local(value), fmt, locale=get_locale())


def datetime_input(value: datetime | str | None) -> str:
    """Para un ``<input type="datetime-local">``: «2026-12-03T18:00» en la zona horaria de StorageWeb (vacío si no hay)."""
    if not value:
        return ""
    try:
        value = datetime.fromisoformat(value) if isinstance(value, str) else value
    except ValueError:
        return ""
    return _local(value).strftime("%Y-%m-%dT%H:%M")


def format_date(value: datetime | str | None, fmt: str = "long") -> str:
    """Solo la fecha («28 de noviembre de 2026»), en el formato del idioma activo. Acepta ISO 8601 (también solo la
    fecha, «2026-11-28»)."""
    if not value:
        return "—"
    if isinstance(value, str):
        if len(value) <= 10:            # solo la fecha («2026-11-28»): es ese día, en cualquier zona
            try:
                return _babel_format_date(datetime.fromisoformat(value), fmt, locale=get_locale())
            except ValueError:
                return value
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, datetime):
        value = _local(value)
    return _babel_format_date(value, fmt, locale=get_locale())


def format_day(value: date | str | None) -> str:
    """Un día corto, sin año, en el formato del idioma activo: «11 dic», «Dec 11». ``value``: ISO, solo la fecha, o una fecha (de la
    hora, nada: ya en su zona)."""
    try:
        return _babel_format_skeleton("MMMd", datetime.fromisoformat(str(value or "")[:10]), locale=get_locale())
    except ValueError:
        return str(value or "")


def format_age(seconds: float) -> str:
    """Hace cuánto, en el idioma activo: «hace 5 minutos»."""
    return _babel_format_timedelta(timedelta(seconds=-max(seconds, 1)), add_direction=True, locale=get_locale())


def format_until(seconds: float) -> str:
    """Dentro de cuánto, en el idioma activo: «en 5 minutos»."""
    return _babel_format_timedelta(timedelta(seconds=max(seconds, 1)), add_direction=True, locale=get_locale())


def format_duration(seconds: float) -> str:
    """Cuánto tiempo, sin dirección, en el idioma activo: «3 días», «5 minutos»."""
    return _babel_format_timedelta(timedelta(seconds=max(seconds, 1)), locale=get_locale())


def duration_since(iso: str | None) -> str:
    """Cuánto hace de una fecha guardada (ISO, UTC), sin dirección: «2 horas» (para «hace %(time)s»); «» sin fecha o si
    no se entiende. El ahora es el de ``clock.utcnow`` (el reloj de pruebas de las herramientas de desarrollo)."""
    from .clock import parse_iso, utcnow  # noqa: PLC0415 (clock no importa i18n, pero así no depende del orden)
    when = parse_iso(iso)
    return "" if when is None else format_duration((utcnow() - when).total_seconds())


def duration_since_short(iso: str | None) -> str:
    """Como :func:`duration_since`, pero corto: «6 h», «3 min» (una cifra grande, como la de *Última copia*)."""
    from .clock import parse_iso, utcnow  # noqa: PLC0415
    when = parse_iso(iso)
    if when is None:
        return ""
    seconds = max((utcnow() - when).total_seconds(), 1)
    return _babel_format_timedelta(timedelta(seconds=seconds), format="short", locale=get_locale())


def duration_until(iso: str | None) -> str:
    """Cuánto falta para una fecha guardada (ISO, UTC), sin dirección: «7 días» (para «en %(time)s»); «» sin fecha, si
    no se entiende o si ya pasó."""
    from .clock import parse_iso, utcnow  # noqa: PLC0415
    when = parse_iso(iso)
    if when is None:
        return ""
    left = (when - utcnow()).total_seconds()
    return format_duration(left) if left > 0 else ""


def locale_display_name(locale: str) -> str:
    return LOCALE_NAMES.get(locale) or Locale.parse(locale).get_display_name(locale)
