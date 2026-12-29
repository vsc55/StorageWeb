"""El XML con el que la unidad de red contesta a ``PROPFIND``: las propiedades de una carpeta y de cada cosa de dentro.

Una carpeta puede tener cien mil archivos, así que se escribe según se lista, sin guardar ni la lista ni el XML entero:

- lo que es igual para todos se prepara una vez (:class:`EntryXml`) y de cada archivo solo se rellena lo suyo;
- lo que pasa de :data:`MEMORY_BYTES` va a un archivo temporal, que Waitress manda como una descarga: el hilo queda
  libre aunque quien lo pide lo lea despacio;
- no se empieza a enviar hasta tenerlo entero. Si algo falla a mitad se contesta con un error: a quien sincroniza, una
  lista a medias le parecería que se ha borrado el resto;
- a partir de :data:`BIG_ENTRIES`, pide sitio (``core/slots.py``): es todo procesador, y unas cuantas a la vez
  dejarían a los demás esperando. Lo pide antes de empezar si la última vez ya era grande (:data:`_big`). Contar antes
  lo que hay no vale: en Windows cuesta segundos si se está listando otra.
"""
from __future__ import annotations

import functools
import mimetypes
import posixpath
import re
import tempfile
import threading
import urllib.parse
from collections.abc import Callable, Hashable, Iterable
from datetime import datetime, timezone
from itertools import batched
from xml.sax.saxutils import escape, quoteattr, unescape

from flask import Response, current_app, g, send_file

from ..core import slots
from .downloads import etag
from .errors import ServerBusy
from .receiving import receiving_of

CONTENT_TYPE = "application/xml; charset=utf-8"
SW_NAMESPACE = "urn:storageweb"
MEMORY_BYTES = 1024 * 1024
BIG_ENTRIES = 5000               # desde cuántas cosas es una carpeta grande
WAIT_SECONDS = 5         # lo que espera su sitio una grande
RETRY_SECONDS = 5
_BATCH = 200                     # cuántas se escriben de una vez
_MOST_KNOWN = 1000
_big: dict[Hashable, None] = {}  # las carpetas que eran grandes la última vez que se listaron; las recientes, al final
_big_lock = threading.Lock()
_PREFIXES = {"DAV:": "", SW_NAMESPACE: "sw:"}     # espacio de nombres -> cómo empiezan sus claves en las propiedades

Wanted = list[tuple[str, str]] | None             # las propiedades pedidas: (espacio de nombres, nombre); None = todas


def props_of(name: str, is_dir: bool, size: int = 0, mtime: float = 0.0, entry=None) -> dict[str, str]:
    """Las propiedades de siempre de algo, en XML."""
    modified, created = _dates(int(mtime or 0))
    props = {"displayname": escape(name), "resourcetype": "<d:collection/>" if is_dir else "",
             "getlastmodified": modified, "creationdate": created}
    if not is_dir:
        props.update(getcontentlength=str(size), getetag=f'"{etag(entry)}"' if entry else "",
                     getcontenttype=_type_of(name))
    return props


_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@functools.lru_cache(maxsize=1024)
def _dates(seconds: int) -> tuple[str, str]:
    """La fecha como la pide cada propiedad: la de HTTP y la de ISO 8601. A mano: con ``email.utils`` y ``isoformat``
    cuesta el triple, y son dos por archivo."""
    at = datetime.fromtimestamp(seconds, timezone.utc)
    clock = f"{at.hour:02}:{at.minute:02}:{at.second:02}"
    return (f"{_DAYS[at.weekday()]}, {at.day:02} {_MONTHS[at.month - 1]} {at.year:04} {clock} GMT",
            f"{at.year:04}-{at.month:02}-{at.day:02}T{clock}Z")


def _type_of(name: str) -> str:
    """El tipo de un archivo por su nombre."""
    ext = posixpath.splitext(name)[1].lower()
    if ext in mimetypes.encodings_map or ext in mimetypes.suffix_map:       # .tar.gz, .tgz: cuenta también lo de antes
        return mimetypes.guess_file_type(name)[0] or "application/octet-stream"
    return _type_of_ext(ext)


@functools.lru_cache(maxsize=1024)
def _type_of_ext(ext: str) -> str:
    return mimetypes.guess_file_type("x" + ext)[0] or "application/octet-stream"


def prop_xml(key: str, value: str) -> str:
    """Una propiedad: las de WebDAV van sin prefijo (``displayname``) y las propias, con el suyo (``sw:root-key``)."""
    name = key if ":" in key else f"d:{key}"
    return f"<{name}>{value}</{name}>" if value else f"<{name}/>"


def full_name(namespace: str, local: str) -> str:
    """El nombre de una propiedad con su espacio de nombres, como lo escribe ElementTree."""
    return f"{{{namespace}}}{local}" if namespace else local


def empty_prop(name: str) -> str:
    """Una propiedad sin valor (``name``: :func:`full_name`), para decir de cuál se habla."""
    namespace, _sep, local = name.rpartition("}")
    return f'<x:{escape(local)} xmlns:x={quoteattr(namespace[1:])}/>' if namespace else f"<{escape(local)}/>"


def response_xml(href: str, props: dict[str, str], wanted: Wanted, noted: dict[str, str] | None = None) -> str:
    """Lo que se contesta de una cosa: las propiedades que tiene de las pedidas y, aparte, las que no. ``noted``: las
    que le puso un programa (``core/files/properties.py``), con su nombre entero y ya en XML."""
    noted = noted or {}
    if wanted is None:
        found = "".join(prop_xml(k, v) for k, v in props.items()) + "".join(noted.values())
        missing = ""
    else:
        asked = [(ns, local, _PREFIXES[ns] + local if ns in _PREFIXES else None) for ns, local in wanted]
        found = "".join(prop_xml(key, props[key]) for _ns, _local, key in asked if key in props)
        others = [full_name(ns, local) for ns, local, key in asked if key not in props]
        found += "".join(noted[name] for name in others if name in noted)
        missing = "".join(empty_prop(name) for name in others if name not in noted)
    out = f"<d:response><d:href>{escape(href)}</d:href>"
    out += f"<d:propstat><d:prop>{found}</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>"
    if missing:
        out += f"<d:propstat><d:prop>{missing}</d:prop><d:status>HTTP/1.1 404 Not Found</d:status></d:propstat>"
    return out + "</d:response>"


class EntryXml:
    """Escribe lo que se contesta de cada cosa de dentro de una carpeta, como :func:`response_xml` pero con lo que no
    cambia ya escrito.

    ``root_href``: la dirección de su carpeta raíz, con la barra; ``folder_props``: lo que llevan además las
    subcarpetas; ``own_props(ruta)``: lo que cambia de una a otra y no sale de su ``Entry`` (los bloqueos), con
    las claves ``own_keys``."""

    def __init__(self, root_href: str, wanted: Wanted, folder_props: dict[str, str],
                 own_props: Callable[[str], dict[str, str]], own_keys: Iterable[str]):
        self._root_href, self._own_props = escape(root_href), own_props
        self._wanted, self._folder_props = wanted, folder_props
        self._file = _template(False, wanted, {}, own_keys)
        self._folder = _template(True, wanted, folder_props, own_keys)

    def __call__(self, rel: str, entry, noted: dict[str, str] | None = None) -> str:
        """Lo de ``entry``, que está en ``rel`` (desde la raíz). ``noted``: como en :func:`response_xml`."""
        values = props_of(entry.name, entry.is_dir, entry.size, entry.mtime, entry)
        own = self._own_props(rel)
        if noted:                        # cada cosa tiene las suyas: aquí no vale lo ya escrito
            href = f"{unescape(self._root_href)}{urllib.parse.quote(rel)}{'/' if entry.is_dir else ''}"
            props = {**values, **(self._folder_props if entry.is_dir else {}), **own}
            return response_xml(href, props, self._wanted, noted)
        for key, value in own.items():
            values[key] = prop_xml(key, value)
        values["href"] = f"{self._root_href}{urllib.parse.quote(rel)}{'/' if entry.is_dir else ''}"
        return (self._folder if entry.is_dir else self._file) % values


def _template(is_dir: bool, wanted: Wanted, more: dict[str, str], own_keys: Iterable[str]) -> str:
    """Lo que se contesta de una cosa cualquiera, con un hueco (``%(clave)s``) donde va lo suyo."""
    def hole(key: str) -> str:
        return f"\0{key}\0"
    own = {key: hole(key) for key in own_keys}
    sample = props_of("", is_dir)
    props = {**{key: hole(key) for key in sample}, "resourcetype": sample["resourcetype"], **more, **own}
    text = response_xml(hole("href"), props, wanted).replace("%", "%%")
    for key, value in own.items():              # sin valor se escriben de otra forma: el hueco es la propiedad entera
        text = text.replace(prop_xml(key, value), value)
    return re.sub("\0([a-z]+)\0", r"%(\1)s", text)


def _remember(folder: Hashable, big: bool) -> None:
    with _big_lock:
        _big.pop(folder, None)
        if big and folder is not None:
            _big[folder] = None
            if len(_big) > _MOST_KNOWN:
                del _big[next(iter(_big))]


def multistatus(responses: Iterable[str], big: bool = False, folder: Hashable = None) -> Response:
    """La respuesta (207) con ``responses`` (:func:`response_xml`, :class:`EntryXml`), que se van pidiendo mientras se
    escribe: lo que falle al listar sale de aquí. 503 si es una carpeta grande y ya se están listando demasiadas:
    con ``big``, o si ``folder`` (cuál es) lo era la última vez, antes de empezar; si no, en cuanto se ve que lo es."""
    out = tempfile.SpooledTemporaryFile(max_size=MEMORY_BYTES, dir=receiving_of(current_app).folder)
    slot = None
    try:
        if big or folder in _big:
            slot = _take_place()
        out.write('<?xml version="1.0" encoding="utf-8"?>\n'
                  f'<d:multistatus xmlns:d="DAV:" xmlns:sw="{SW_NAMESPACE}">'.encode())
        number = 0
        for number, batch in enumerate(batched(responses, _BATCH, strict=False)):
            if number * _BATCH == BIG_ENTRIES:
                _remember(folder, True)
                slot = slot or _take_place()
            out.write("".join(batch).encode())
        out.write(b"</d:multistatus>")
        if number * _BATCH < BIG_ENTRIES and folder in _big:
            _remember(folder, False)
    except BaseException:
        out.close()
        raise
    finally:
        if slot is not None:
            slot.release()
    size = out.tell()
    out.seek(0)
    if size <= MEMORY_BYTES:
        with out:
            return Response(out.read(), 207, content_type=CONTENT_TYPE)
    rv = send_file(out, mimetype=CONTENT_TYPE, conditional=False)
    rv.status_code, rv.content_length = 207, size
    del rv.headers["Cache-Control"]                   # como la que va en la memoria
    return rv


def _take_place() -> slots.Slot:
    try:
        return slots.LISTINGS.take(f"user {g.user['id']}", wait=WAIT_SECONDS)
    except slots.NoSlotError as exc:
        raise ServerBusy(exc.message, retry_after=RETRY_SECONDS) from exc
