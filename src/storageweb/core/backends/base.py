"""Interfaz común de los almacenamientos y rutas relativas seguras.

Cada carpeta (personal o compartida) tiene un backend atado a su raíz. Todas las operaciones reciben
rutas **relativas a esa raíz**, en formato POSIX (``"informes/2026/enero.pdf"``; ``""`` es la raíz),
que pasan siempre por :func:`clean_rel`: nada de ``..``, rutas absolutas ni barras invertidas.
"""
from __future__ import annotations

import functools
import io
import posixpath
import re
import secrets
import shutil
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, BinaryIO, NamedTuple

from ... import changes
from ...i18n import _
from ...settings.location_types import LocationSchema
from . import waits
from .answers import from_library, no_answer
from .. import processes, slots
from ..safe_paths import IS_WINDOWS, UPLOAD_TMP_PREFIX, PathError, check_short_names, check_windows_parts, is_internal_name
from ...settings.defaults import DEFAULTS
from ...settings.errors import UserError
from ...text import CONTROL_CHARS

if TYPE_CHECKING:
    from .gate import Gate

# El disco de Windows no distingue mayúsculas (de serie): «A.txt» abre «a.txt»
CASELESS_DISK = IS_WINDOWS
READ_BYTES = 256 * 1024          # lo que se pide de una vez de un archivo remoto


def error_text(exc: Exception) -> str:
    """El motivo de un fallo al leer o escribir, para la persona: el mensaje del almacenamiento, el del sistema
    (``strerror``: «No space left on device») o, si no hay otro, el nombre del error."""
    if isinstance(exc, BackendError):
        return exc.message
    return getattr(exc, "strerror", None) or str(exc) or exc.__class__.__name__


def temp_name() -> str:
    """Nombre de un archivo temporal de subida (``.sw-upload-<azar>.part``): ``storage.hidden_patterns`` y las limpiezas lo
    reconocen por el prefijo."""
    return f"{UPLOAD_TMP_PREFIX}{secrets.token_hex(8)}.part"


# Dos escrituras a la vez en la misma ruta se pisarían: las dos verían el sitio libre (o la misma versión) y
# guardarían. También al mover: en Windows, dos renombrados del mismo archivo dan los dos por buenos. Con la ruta
# reservada, la segunda espera, vuelve a mirar y falla o elige otro nombre. Por ruta, no global: lo demás no espera.
# Con varios procesos se reserva además entre todos (``core/processes.py``)
CLAIM_SECONDS = 30.0                    # lo que se espera a quien está guardando en la misma ruta
_claim_guard = threading.Lock()
_claims: dict[str, list] = {}           # clave → [cerrojo, cuántos lo usan]


@contextmanager
def claim(key: str, wait: float | None = None):
    """Reserva ``key`` mientras dura el bloque. ``wait``: cuánto se espera si la tiene otro (de serie,
    :data:`CLAIM_SECONDS`; 0, nada). :class:`BusyError` si no se consigue. No se puede pedir dos veces la misma."""
    wait = CLAIM_SECONDS if wait is None else wait
    deadline = time.monotonic() + wait
    with _claim_guard:
        entry = _claims.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1
    try:
        held = entry[0].acquire(timeout=wait)
        try:
            if not held or not processes.claim_place(key, deadline):
                raise BusyError(_("Someone else is saving this file right now: try again in a moment."))
            try:
                yield
            finally:
                processes.release_place(key)
        finally:
            if held:
                entry[0].release()
    finally:
        with _claim_guard:
            entry[1] -= 1
            if not entry[1]:
                _claims.pop(key, None)


def claimed_inside(key: str) -> bool:
    """Si alguien está guardando ahora mismo algo dentro de ``key`` (:meth:`Backend.place_key`)."""
    if not processes.alone():
        return processes.claimed_inside(key)
    with _claim_guard:
        return any(other.startswith(key + "/") for other in _claims)


@dataclass
class Entry:
    name: str
    is_dir: bool
    size: int = 0
    mtime: float = 0.0  # marca de tiempo Unix
    # Lo que el almacenamiento da gratis al listar (el índice de Buscar: core/finder/index.py), vacío si no lo da:
    etag: str = ""       # marca de cambio (ETag de S3, Azure, WebDAV): cambia con cada escritura
    storage_id: str = ""    # id que sobrevive a mover o renombrar (inodo, File ID de SMB, «unique» de FTP, oc:fileid)
    hash: str = ""       # huella del contenido que da el propio servicio (``hash_kind``: md5, sha1, s3-etag)
    hash_kind: str = ""


class Limits(NamedTuple):
    """Cuánto se espera a una ubicación y cuánto se le pide (``settings.location_types.LIMITS``)."""
    connect_seconds: int
    query_seconds: int
    read_seconds: int
    write_seconds: int
    total_seconds: int
    attempts: int
    at_once: int
    cut_after: int
    cut_seconds: int


def limits_of(location: dict) -> Limits:
    """Los de ``location``, que ``backends.connectable`` completa con los generales; sin pasar por ahí, los de serie."""
    return Limits(*(int(location.get(name) or DEFAULTS["storage"][f"remote_{name}"]) for name in Limits._fields))


class Connecting:
    """Abrir la conexión de una ubicación, que comparten todos, de uno en uno. Quien esperaba a que otro la abriera se
    lleva también su fallo: si no responde, que cada uno lo intentara después sería esperar todos en fila."""

    def __init__(self):
        self._lock = threading.Lock()
        self._failed, self._error = 0, None

    @contextmanager
    def alone(self):
        failed = self._failed
        with self._lock:
            if self._failed != failed:
                raise self._error
            try:
                yield
            except Exception as exc:
                self._failed, self._error = self._failed + 1, exc
                raise


class Saved(NamedTuple):
    """Lo que había antes de guardar (``None`` si nada) y lo que ha quedado."""
    before: Entry | None
    after: Entry | None


class BackendError(UserError):
    """Fallo del almacenamiento (conexión, credenciales, permisos…), con un mensaje para el usuario. ``status``: con qué
    contesta la web."""

    status = 502


class UnreachableError(BackendError):
    """La ubicación no responde: no se puede conectar, o se corta. Pasa solo: 503 con ``Retry-After``. ``message`` es
    para quien usa la carpeta; ``detail``, lo que ha pasado, para quien administra."""

    status = 503

    def __init__(self, label: str, detail: str, retry_after: int = 30):
        super().__init__(_("The storage location %(name)s is not responding: try again in a few minutes.", name=label))
        self.detail, self.retry_after = detail, retry_after


class TooSlowError(UnreachableError):
    """La ubicación contesta, pero no ha acabado en el máximo de una consulta (``waits.py``): puede ser una carpeta
    enorme, así que no cuenta para dejar de preguntarle."""

    def __init__(self, label: str, detail: str):
        super().__init__(label, detail)
        self.message = _("The storage location %(name)s is taking too long to answer: try again in a few minutes.",
                         name=label)


class BusyError(BackendError):
    """Otro está guardando en la misma ruta y no ha terminado en :data:`CLAIM_SECONDS`."""

    status = 503


def certificate_error(exc: Exception) -> BackendError:
    """Certificado TLS que no se puede verificar (autofirmado, de otro nombre…), con la salida."""
    return BackendError(_("The certificate of the server could not be verified (%(error)s). If the server uses its "
                          "own certificate, turn off «Check the certificate».",
                          error=getattr(exc, "verify_message", "") or exc))


_DRIVE = re.compile(r"^[A-Za-z]:")


def clean_rel(rel: str) -> str:
    """Ruta relativa normalizada (``a/b``), o :class:`PathError` si no es segura.

    Rechaza ``..`` (salir de la raíz), unidades de Windows (``C:…``) y caracteres de control (NUL, CR,
    LF…: en FTP serían comandos nuevos y en HTTP, cabeceras). Las barras invertidas cuentan como
    separadores y las barras iniciales se quitan: siempre queda una ruta relativa a la raíz.
    """
    text = str(rel or "")
    if CONTROL_CHARS.search(text):
        raise PathError(rel)
    parts = [p for p in text.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or (parts and _DRIVE.match(parts[0])):
        raise PathError(rel)
    return "/".join(parts)


def is_safe_name(name: str) -> bool:
    """Un único nombre (sin separadores, ``.``/``..`` ni caracteres de control): lo que puede devolver un listado."""
    return bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name \
        and not CONTROL_CHARS.search(name)


def join_rel(*parts: str) -> str:
    return clean_rel("/".join(p for p in parts if p))


def parent_rel(rel: str) -> str:
    return posixpath.dirname(clean_rel(rel))


def name_of(rel: str) -> str:
    return PurePosixPath(rel).name


class IterStream(io.RawIOBase):
    """Un iterable de bloques de bytes (descarga por trozos) visto como fichero que se lee."""

    def __init__(self, chunks: Iterable[bytes]):
        super().__init__()
        self._chunks = iter(chunks)
        self._buffer = b""

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        while not self._buffer:
            try:
                self._buffer = next(self._chunks)
            except StopIteration:
                return 0
        n = min(len(buffer), len(self._buffer))
        buffer[:n] = self._buffer[:n]
        self._buffer = self._buffer[n:]
        return n


class RangedReader(io.RawIOBase):
    """Fichero remoto con ``seek``: al leer, pide al servidor desde la posición actual (``Range``, ``REST``…).

    ``fetch(pos)`` abre la lectura desde ``pos`` y devuelve algo con ``read(n)`` (y ``close()`` si hace
    falta). Si se salta a otra posición se cierra y se vuelve a pedir: así funcionan las descargas
    reanudadas y el vídeo sin bajar el archivo entero.
    """

    def __init__(self, fetch: Callable[[int], object], size: int):
        super().__init__()
        self.fetch, self.size = fetch, size
        self.pos = 0
        self.body = None

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        new = {io.SEEK_SET: offset, io.SEEK_CUR: self.pos + offset, io.SEEK_END: self.size + offset}[whence]
        if new != self.pos:
            self._drop()
        self.pos = max(0, new)
        return self.pos

    def readinto(self, buffer) -> int:
        if self.pos >= self.size:
            return 0
        if self.body is None:
            self.body = self.fetch(self.pos)
        data = self.body.read(len(buffer))
        buffer[:len(data)] = data
        self.pos += len(data)
        return len(data)

    def _drop(self) -> None:
        if self.body is not None:
            try:
                close = getattr(self.body, "close", None)
                if close:
                    close()
            except Exception:  # noqa: BLE001 (cerrar una lectura a medias puede fallar; da igual)
                pass
            self.body = None

    def close(self) -> None:
        self._drop()
        super().close()


# Las escrituras de cada backend (las que implementa cada tipo) y dónde está la ruta que cambian: al acabar bien,
# avisan a storageweb/changes.py (las páginas abiertas de esa carpeta se ponen al día). Mover, en Backend.move
_WRITES = {"mkdir": 0, "delete": 0, "store": 1}


def _noticed(method, position: int):
    @functools.wraps(method)
    def write(self, *args, **kwargs):
        result = method(self, *args, **kwargs)
        if len(args) > position:
            changes.touched(self, args[position])
        return result
    write.noticed = True
    return write


def _names(dir_rel: str, name: str) -> Iterator[str]:
    """``informe.pdf``, ``informe (1).pdf``, ``informe (2).pdf``…"""
    yield join_rel(dir_rel, name)
    stem, suffix = PurePosixPath(name).stem, PurePosixPath(name).suffix
    for i in range(1, 10000):
        yield join_rel(dir_rel, f"{stem} ({i}){suffix}")


def must_be_free(entry: Entry | None) -> None:
    """Para :meth:`Backend.save`: que no sustituya nada."""
    if entry is not None:
        raise FileExistsError(entry.name)


class Backend:
    """Almacenamiento de una raíz. Las subclases implementan las operaciones básicas."""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        for name, position in _WRITES.items():
            method = cls.__dict__.get(name)
            if method is not None and not getattr(method, "noticed", False):
                setattr(cls, name, _noticed(method, position))

    type = ""
    # El servidor de la ubicación es Windows (opción windows_server): sus rutas no admiten los nombres especiales de
    # Windows («a.txt.», «a.txt::$DATA», «CON»…), que abrirían otro archivo o un dispositivo (backend_for lo pone)
    windows_names = False

    def __init__(self, staging: Path):
        self.staging = staging  # zona local para recibir las subidas por partes

    def _clean(self, rel: str) -> str:
        """``clean_rel`` y, si el servidor es Windows, sin nombres especiales de Windows."""
        cleaned = clean_rel(rel)
        if self.windows_names and cleaned:
            check_windows_parts(cleaned.split("/"))
            check_short_names(cleaned.split("/"))
        return cleaned

    # ------------------------------------------------------------------ a implementar
    def describe(self) -> str:
        raise NotImplementedError

    def stat(self, rel: str) -> Entry | None:
        """La entrada, o ``None`` si no existe."""
        raise NotImplementedError

    def listdir_ids(self, rel: str) -> list[Entry]:
        """Como :meth:`listdir`, con el ``storage_id`` aunque cueste algo más (el índice de Buscar; el disco de Windows
        no lo da al listar). De serie, lo mismo que :meth:`listdir`."""
        return self.listdir(rel)

    def listdir(self, rel: str) -> list[Entry]:
        raise NotImplementedError

    def each(self, rel: str) -> Iterable[Entry]:
        """Lo mismo que :meth:`listdir`, de uno en uno si el almacenamiento puede."""
        return self.listdir(rel)

    def open(self, rel: str) -> tuple[BinaryIO, int, float]:
        """Fichero para leer (con ``seek``), su tamaño y su fecha de modificación."""
        raise NotImplementedError

    def mkdir(self, rel: str) -> None:
        """Crea una carpeta. :class:`FileExistsError` si ya existe algo con ese nombre."""
        raise NotImplementedError

    def _move(self, rel: str, new_rel: str, entry: Entry) -> None:
        """Mueve ``rel`` a ``new_rel`` (ya comprobado: existe, el destino está libre y su carpeta existe)."""
        raise NotImplementedError

    def _replace(self, rel: str, new_rel: str) -> None:
        """Pone el archivo ``rel`` en ``new_rel``, en lugar del que haya (o donde no hay nada). Si falla, el que había
        sigue entero."""
        raise NotImplementedError

    def delete(self, rel: str) -> None:
        """Borra un archivo o una carpeta con todo su contenido."""
        raise NotImplementedError

    def store(self, local: Path, rel: str) -> None:
        """Guarda en ``rel`` un archivo local ya completo (y lo quita de la zona local). Si se corta a mitad, lo que
        había en ``rel`` sigue entero."""
        raise NotImplementedError

    def root_exists(self) -> bool:
        raise NotImplementedError

    def ensure_root(self, is_home: bool = False) -> None:
        """Crea la raíz si no existe (``create_home`` / ``create_shares``)."""
        raise NotImplementedError

    # ------------------------------------------------------------------ comunes
    def move(self, rel: str, new_rel: str) -> str:
        """Mueve o renombra dentro de la misma raíz y devuelve la ruta nueva.

        :class:`FileNotFoundError` si no existe el origen o la carpeta de destino,
        :class:`FileExistsError` si el destino ya existe y :class:`BackendError` si se intenta meter
        una carpeta dentro de sí misma.
        """
        if not clean_rel(rel):
            raise PathError(rel)            # la raíz no se mueve
        with self.claim(rel, new_rel):     # dos que mueven lo mismo, o al mismo sitio: uno detrás de otro
            rel, new_rel, entry = _check_transfer(self, rel, self, new_rel)
            self._move(rel, new_rel, entry)
            if self.stat(new_rel) is None:        # por si acaso: lo que no está en su destino no se movió
                raise FileNotFoundError(rel)
        changes.touched(self, rel)
        changes.touched(self, new_rel)
        return new_rel

    def replace(self, rel: str, new_rel: str) -> str:
        """Como :meth:`move`, con un archivo que sustituye a otro. En el destino siempre hay uno: o el de antes, o el
        nuevo."""
        rel, new_rel = clean_rel(rel), clean_rel(new_rel)
        with self.claim(rel, new_rel):
            if not self.is_file(rel):
                raise FileNotFoundError(rel)
            if self.is_dir(new_rel):
                raise FileExistsError(name_of(new_rel))
            self._replace(rel, new_rel)
        changes.touched(self, rel)
        changes.touched(self, new_rel)
        return new_rel

    def place_key(self, rel: str) -> str:
        """El sitio de verdad de ``rel`` (``tipo|ruta completa``, con ``/``): el mismo desde cualquier carpeta de
        StorageWeb que llegue a él (sin mayúsculas en Windows o SMB)."""
        return self.place_inside(f"{self.type}|{self.describe()}".replace("\\", "/").rstrip("/"), clean_rel(rel))

    def place_inside(self, key: str, inner: str) -> str:
        """El de ``inner``, dentro de la carpeta cuyo sitio es ``key``, sin mirar el almacenamiento: para un listado. Un
        enlace simbólico cuenta como lo que es, no como aquello a lo que lleva."""
        key = f"{key}/{inner}".rstrip("/")
        return key.casefold() if IS_WINDOWS or self.windows_names or self.type == "smb" else key

    @contextmanager
    def claim(self, *rels: str, wait: float | None = None):
        """Reserva estas rutas (:func:`claim`), siempre en el mismo orden: dos que piden las mismas no se bloquean."""
        with ExitStack() as held:
            for key in sorted({self.place_key(rel) for rel in rels}):
                held.enter_context(claim(key, wait))
            yield

    @contextmanager
    def claim_free(self, dir_rel: str, name: str):
        """Una ruta libre para ``name`` en la carpeta, reservada: ``informe (1).pdf`` si ya existe ``informe.pdf`` o si
        otro lo está guardando."""
        for candidate in _names(dir_rel, name):
            with ExitStack() as held:
                try:
                    held.enter_context(self.claim(candidate, wait=0))
                except BusyError:
                    continue
                if not self.exists(candidate):
                    yield candidate
                    return
        raise FileExistsError(name)

    def save(self, local: Path, rel: str, check: Callable[[Entry | None], None] | None = None) -> Saved:
        """Guarda un archivo local ya completo en esa ruta exacta y dice qué sustituye. ``check(lo que hay ahora)`` se
        llama con la ruta reservada, justo antes de guardar: si lanza algo, no se guarda. Ahí se repite lo que se miró
        antes de recibir el archivo (permisos, versión, cuota): pudo cambiar mientras tanto."""
        with self.claim(rel):
            before = self.stat(rel)
            if check is not None:
                check(before)
            self.store(local, rel)
            return Saved(before, self.stat(rel))

    def save_new(self, local: Path, dir_rel: str, name: str, check: Callable[[str], None] | None = None) -> str:
        """Guarda un archivo local ya completo en la carpeta, sin sustituir nada (:meth:`claim_free`). ``check(ruta)``
        se llama con ella reservada, justo antes de guardar: si lanza algo, no se guarda. Devuelve su ruta."""
        with self.claim_free(dir_rel, name) as rel:
            if check is not None:
                check(rel)
            self.store(local, rel)
            return rel

    def path_key(self, rel: str) -> str:
        """La ruta como la distingue el almacenamiento: sin mayúsculas donde «A.txt» y «a.txt» son el mismo archivo
        (el disco de Windows, SMB, un servidor Windows). Para saber si dos rutas son la misma cosa."""
        rel = clean_rel(rel)
        caseless = self.windows_names or self.type == "smb" or (self.type == "local" and CASELESS_DISK)
        return rel.casefold() if caseless else rel

    def same_or_inside(self, rel: str, other: str) -> bool:
        """``True`` si ``rel`` es ``other`` o está dentro de ``other`` (con :meth:`path_key`)."""
        key, base = self.path_key(rel), self.path_key(other)
        return key == base or key.startswith(base + "/")

    def rename(self, rel: str, new_name: str) -> str:
        """Renombra dentro de la misma carpeta y devuelve la ruta nueva."""
        if not is_safe_name(new_name):
            raise PathError(new_name)
        return self.move(rel, join_rel(parent_rel(rel), new_name))

    def copy(self, rel: str, new_rel: str) -> str:
        """Copia un archivo o una carpeta (con todo) dentro de la misma raíz."""
        copy_between(self, rel, self, new_rel)
        return clean_rel(new_rel)

    def check(self) -> None:
        """Comprueba la conexión y el acceso a la raíz; :class:`BackendError` si falla."""
        if not self.root_exists():
            raise BackendError(_("The folder does not exist on the server: %(where)s", where=self.describe()))
        self.listdir("")

    def local_path(self, rel: str) -> Path | None:
        """Ruta en disco si el almacenamiento es local (descargas con ``send_file``); si no, ``None``."""
        return None

    def is_dir(self, rel: str) -> bool:
        entry = self.stat(rel)
        return bool(entry and entry.is_dir)

    def is_file(self, rel: str) -> bool:
        entry = self.stat(rel)
        return bool(entry and not entry.is_dir)

    def exists(self, rel: str) -> bool:
        return self.stat(rel) is not None

    def unique_rel(self, dir_rel: str, name: str) -> str:
        """Ruta libre para ``name`` en la carpeta. Sin reservarla: para guardar un archivo, :meth:`save_new`; para
        mover o copiar, que fallan si alguien la ocupa antes."""
        for rel in _names(dir_rel, name):
            if not self.exists(rel):
                return rel
        raise FileExistsError(name)

    def staging_dir(self, dir_rel: str) -> Path:
        """Carpeta local donde se reciben las subidas por partes con destino ``dir_rel``."""
        self.staging.mkdir(parents=True, exist_ok=True)
        return self.staging

    def staging_file(self, dir_rel: str) -> Path:
        """Un archivo temporal nuevo (:func:`temp_name`) donde se prepara lo que se va a guardar en ``dir_rel`` antes
        de :meth:`store`; quien lo pide lo borra si algo falla."""
        return self.staging_dir(dir_rel) / temp_name()

    def beside(self, rel: str) -> str:
        """Una ruta en la misma carpeta que ``rel`` para algo que se prepara o se aparta un momento. No sale en ningún
        listado (:func:`temp_name`)."""
        return join_rel(parent_rel(clean_rel(rel)), temp_name())

    def free_space(self, dir_rel: str) -> int | None:
        """Espacio libre en el destino, si se sabe (en los remotos solo cuenta la zona local)."""
        return None

    # Para mostrarlo: el almacenamiento de objetos (S3, Azure) no tiene un tamaño fijo
    unlimited_space = False
    # Mover es copiar y borrar cada archivo (S3, Azure): mandar una carpeta grande a la papelera tarda (se avisa)
    slow_move = False

    def space(self, dir_rel: str = "") -> dict | None:
        """Espacio del almacenamiento para mostrarlo: ``{"total", "free"}`` en bytes, ``{"unlimited": True}``
        o ``None`` si no se sabe (por defecto, en los remotos)."""
        return {"unlimited": True} if self.unlimited_space else None

    def measure_space(self, dir_rel: str = "") -> dict | None:
        """Como :meth:`space`, pero preguntando al almacenamiento remoto si su protocolo lo permite: **se conecta**,
        así que solo lo usan «Probar» y la tarea diaria del espacio (nunca al listar ni al leer las métricas)."""
        return self.space(dir_rel)

    def staging_free(self) -> int | None:
        try:
            return shutil.disk_usage(self.staging_dir("")).free
        except OSError:
            return None


class UnavailableBackend(Backend):
    """Raíz cuyo almacenamiento no se puede usar (falta la biblioteca, ubicación borrada…).

    Cualquier operación lanza :class:`BackendError` con el motivo, así que el resto de carpetas siguen
    funcionando y esta muestra el error al abrirla.
    """

    type = "unavailable"

    def __init__(self, message: str, staging: Path):
        super().__init__(staging)
        self.message = message

    def describe(self) -> str:
        return self.message

    def _fail(self, *_args, **_kwargs):
        raise BackendError(self.message)

    stat = listdir = open = mkdir = rename = replace = delete = store = root_exists = ensure_root = check = _fail


class PausedBackend(UnavailableBackend):
    """Raíz de una ubicación en mantenimiento (core/locations/modes): no se conecta a nada y ``message`` dice por qué y
    hasta cuándo. La web y WebDAV contestan 503 ``location_maintenance`` (guards.require_available)."""

    paused = True


# Lo que un almacenamiento externo hace por la red, y cuánto se espera cada cosa (waits.py)
_REMOTE = {**dict.fromkeys(("stat", "listdir", "listdir_ids", "each", "mkdir", "ensure_root", "measure_space", "check"),
                           waits.QUERY),
           "open": waits.READ, **dict.fromkeys(("_move", "_replace", "delete", "store"), waits.WRITE)}
_LONG = ("open", "store")            # lo que dura lo que tarda un archivo


def _over_the_network(method):
    @functools.wraps(method)
    def ask(self, *args, **kwargs):
        with self.asking(_REMOTE[method.__name__], long=method.__name__ in _LONG):
            return method(self, *args, **kwargs)
    ask.over_the_network = True
    return ask


class _RemoteFile(io.RawIOBase):
    """Un archivo abierto en una ubicación: leerlo es seguir preguntándole (:meth:`RemoteBackend.asking`)."""

    def __init__(self, backend: RemoteBackend, inner):
        super().__init__()
        self._backend, self._inner = backend, inner
        self._held = backend.gate.keep() if backend.gate is not None else None

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._inner.tell()

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self._inner.seek(offset, whence)
        return self._inner.tell()

    def readinto(self, buffer) -> int:
        with self._backend.asking():
            data = self._inner.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def close(self) -> None:
        if not self.closed:
            try:
                self._inner.close()
            except Exception:  # noqa: BLE001 (sin conexión, ni cerrarlo se puede: ya se ha leído lo que hacía falta)
                pass
            if self._held is not None:
                self._backend.gate.give_back(self._held)
        super().close()


class RemoteBackend(Backend):
    """Backend de un tipo de ubicación externa (S3, SMB…).

    Cada subclase declara su :attr:`schema` (opciones, etiquetas, documentación) e implementa
    :meth:`connect`, :meth:`create` y :meth:`address`. ``core.backends.discover()`` la encuentra sola
    en ``core/backends/``: un tipo nuevo no toca código general.

    Todo lo que hace por la red (:data:`_REMOTE`) pasa por :meth:`asking`, también lo de una subclase.
    """

    schema: LocationSchema | None = None
    location_label = ""         # el nombre de su ubicación (backend_for lo pone)
    gate: Gate | None = None    # la puerta de su ubicación (gate.py); sin ella (probar algo sin guardar), sin límites
    limits: Limits | None = None        # los de su ubicación (backend_for los pone)
    forced = False              # se le pregunta aunque esté cortada: «Probar»

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        _through_asking(cls)

    @contextmanager
    def asking(self, kind: str = waits.READ, *, long: bool = False):
        """Mientras se le pregunta algo a la ubicación, con sitio en su puerta (``long``: lo que dura un archivo) y
        esperando lo que toca (``kind``: ``waits.py``). Si no contesta, siempre es :class:`UnreachableError`; un error
        de su biblioteca que nadie esperaba sale como :class:`BackendError` (:meth:`_fail`)."""
        through = self.gate.operation(long=long, forced=self.forced) if self.gate is not None else nullcontext()
        total = None
        if kind == waits.QUERY:
            if slots.here() is None:            # nadie espera la página
                kind = waits.READ
            elif self.limits is not None:
                total = self.limits.total_seconds
        with through, waits.waiting(kind, total), self._translating():
            yield

    @contextmanager
    def _translating(self):
        try:
            yield
        except UnreachableError:
            raise
        except Exception as exc:
            if isinstance(exc, (PathError, BusyError)):
                raise
            if no_answer(exc):
                if waits.is_over():
                    raise TooSlowError(self.location_label,
                                       _("It did not finish in the longest time for a query.")) from exc
                raise UnreachableError(self.location_label, self._fail(exc).message) from exc
            if from_library(exc):
                raise self._fail(exc) from exc
            raise

    def _fail(self, exc: Exception) -> BackendError:
        """El error de la biblioteca, como :class:`BackendError` con un mensaje para quien administra."""
        raise NotImplementedError

    def root_exists(self) -> bool:
        """Lo que se sabe desde hace nada no se vuelve a preguntar, ni ocupa sitio: se mira en cada petición."""
        where = self.describe()
        if self.gate is not None and not self.forced and self.gate.has_seen(where):
            return True
        found = self.stat("") is not None
        if found and self.gate is not None:
            self.gate.remember(where)
        return found

    def _send(self, local: Path, rel: str) -> None:
        """Escribe en ``rel``, que no existe, el contenido de un archivo local."""
        raise NotImplementedError

    def store(self, local: Path, rel: str) -> None:
        """Con otro nombre, y a su sitio cuando está entero. El almacenamiento de objetos (S3, Azure) no lo necesita:
        allí un archivo aparece de una vez."""
        temp = RemoteBackend.beside(self, rel)
        try:
            self._send(local, temp)
            self._replace(temp, rel)
        except BaseException:
            self._drop(temp)
            raise
        local.unlink(missing_ok=True)

    def _drop(self, rel: str) -> None:
        """Quita lo que se quedó a medias, si se puede: sin conexión, no se puede."""
        try:
            self.delete(rel)
        except (BackendError, PathError, OSError):
            pass

    def _swap(self, rel: str, new_rel: str, rename: Callable[[str, str], object]) -> None:
        """:meth:`_replace` donde renombrar no sustituye: aparta el de antes, y lo devuelve a su sitio si algo falla."""
        if not self.exists(new_rel):
            rename(rel, new_rel)
            return
        old = self.beside(new_rel)
        rename(new_rel, old)
        try:
            rename(rel, new_rel)
        except BaseException:
            rename(old, new_rel)
            raise
        self._drop(old)

    def _file_entry(self, rel: str) -> Entry:
        """El archivo ``rel`` para abrirlo; :class:`FileNotFoundError` si no existe o es una carpeta."""
        entry = self.stat(rel)
        if entry is None or entry.is_dir:
            raise FileNotFoundError(rel)
        return entry

    def _existing(self, rel: str) -> Entry:
        """Lo que hay en ``rel`` (para borrarlo); :class:`FileNotFoundError` si no existe."""
        entry = self.stat(rel)
        if entry is None:
            raise FileNotFoundError(rel)
        return entry

    @classmethod
    def connect(cls, location: dict):
        """Cliente de la biblioteca para la ubicación (se crea una vez por proceso y ubicación)."""
        raise NotImplementedError

    @classmethod
    def create(cls, client, location: dict, base: str, staging: Path) -> RemoteBackend:
        """Backend de una raíz: ``base`` es la ruta de la carpeta dentro de la ubicación."""
        raise NotImplementedError

    @classmethod
    def address(cls, location: dict, path: str = "") -> str:
        """Dirección legible de ``path`` dentro de la ubicación (``s3://…``, ``\\servidor\\…``)."""
        raise NotImplementedError

    @classmethod
    def missing_library(cls, library: str) -> BackendError:
        return BackendError(_("%(type)s needs the %(library)s library: pip install 'storageweb[%(extra)s]'.",
                              type=cls.schema.short_label, library=library, extra=cls.schema.extra))


def _through_asking(cls: type[RemoteBackend]) -> None:
    for name in _REMOTE:
        method = cls.__dict__.get(name)
        if method is not None and not getattr(method, "over_the_network", False):
            setattr(cls, name, _opened(method) if name == "open" else _over_the_network(method))


def _opened(method):
    ask = _over_the_network(method)

    @functools.wraps(method)
    def open_file(self, rel: str):
        fh, size, mtime = ask(self, rel)
        return io.BufferedReader(_RemoteFile(self, fh), READ_BYTES), size, mtime
    open_file.over_the_network = True
    return open_file


_through_asking(RemoteBackend)


def _check_transfer(src_backend: Backend, src_rel: str, dst_backend: Backend, dst_rel: str) -> tuple[str, str, Entry]:
    """Lo que comprueban mover y copiar: ``(origen, destino, Entry del origen)`` con las rutas limpias.
    :class:`PathError` sin destino, :class:`BackendError` si una carpeta va dentro de sí misma,
    :class:`FileNotFoundError` si falta el origen o la carpeta de destino y :class:`FileExistsError` si el
    destino ya existe."""
    src_rel, dst_rel = clean_rel(src_rel), clean_rel(dst_rel)
    if not dst_rel:
        raise PathError(dst_rel)
    if src_backend is dst_backend and (dst_rel == src_rel or dst_rel.startswith(src_rel + "/")):
        raise BackendError(_("A folder cannot be moved or copied inside itself."))
    entry = src_backend.stat(src_rel)
    if entry is None:
        raise FileNotFoundError(src_rel)
    if dst_backend.exists(dst_rel):
        raise FileExistsError(name_of(dst_rel))
    if not dst_backend.is_dir(parent_rel(dst_rel)):
        raise FileNotFoundError(parent_rel(dst_rel))
    return src_rel, dst_rel, entry


def read_at(backend: Backend, rel: str, start: int = 0, limit: int | None = None) -> bytes:
    """Hasta ``limit`` bytes (sin él, hasta el final) del archivo ``rel`` desde ``start``: del disco directamente y, de
    un almacenamiento remoto, leyendo hasta tenerlos (su lector puede dar menos de lo pedido en cada lectura)."""
    local = backend.local_path(rel)
    if local is not None:
        with open(local, "rb") as fh:
            fh.seek(start)
            return fh.read() if limit is None else fh.read(limit)
    fh, _size, _mtime = backend.open(rel)
    try:
        if start:
            fh.seek(start)
        if limit is None:
            return fh.read()
        data = bytearray()
        while len(data) < limit:
            piece = fh.read(limit - len(data))
            if not piece:
                break
            data += piece
        return bytes(data)
    finally:
        fh.close()


def download_to(backend: Backend, rel: str, path: Path) -> None:
    """Copia el archivo ``rel`` de ``backend`` a ``path`` (local), por trozos de 1 MB."""
    fh, _size, _mtime = backend.open(rel)
    with fh, open(path, "wb") as out:
        shutil.copyfileobj(fh, out, 1024 * 1024)


def remove_tree(rel: str, list_dir, remove_file, remove_dir) -> None:
    """Borra la carpeta ``rel`` con todo lo de dentro, desde lo más hondo (los almacenamientos que no borran una
    carpeta con contenido de una vez: SMB, SFTP, FTP). ``list_dir(rel)`` da sus ``Entry``; ``remove_file`` y
    ``remove_dir`` borran uno por su ruta."""
    for item in list_dir(rel):
        child = join_rel(rel, item.name)
        if item.is_dir:
            remove_tree(child, list_dir, remove_file, remove_dir)
        else:
            remove_file(child)
    remove_dir(rel)


def copy_over(src_backend: Backend, src_rel: str, dst_backend: Backend, dst_rel: str) -> None:
    """Copia un archivo encima de otro: el de antes sigue entero hasta que el nuevo está completo."""
    tmp = dst_backend.staging_file(parent_rel(dst_rel))
    try:
        download_to(src_backend, src_rel, tmp)
        dst_backend.save(tmp, dst_rel)
    finally:
        tmp.unlink(missing_ok=True)


def copy_between(src_backend: Backend, src_rel: str, dst_backend: Backend, dst_rel: str,
                 skip: Callable[[str, bool], bool] | None = None) -> None:
    """Copia de un backend a otro (o al mismo): un archivo, o una carpeta con todo su contenido.

    Los archivos pasan por la zona local del destino (``staging_dir``) y se guardan con ``store``, así
    que funciona entre cualquier par de almacenamientos (disco, S3, SFTP…). ``skip(ruta de origen, es carpeta)``:
    lo de dentro que no se copia (lo oculto para todos, ``patterns.of(cfg)``: en otro sitio podría dejar de estarlo).
    """
    src_rel, dst_rel, entry = _check_transfer(src_backend, src_rel, dst_backend, dst_rel)
    if entry.is_dir:
        dst_backend.mkdir(dst_rel)
        for child in src_backend.listdir(src_rel):
            child_rel = join_rel(src_rel, child.name)
            if is_safe_name(child.name) and not is_internal_name(child.name) and                     not (skip is not None and skip(child_rel, child.is_dir)):
                copy_between(src_backend, child_rel, dst_backend, join_rel(dst_rel, child.name), skip)
        return
    tmp = dst_backend.staging_file(parent_rel(dst_rel))
    try:
        download_to(src_backend, src_rel, tmp)
        dst_backend.save(tmp, dst_rel, check=must_be_free)
    finally:
        tmp.unlink(missing_ok=True)
