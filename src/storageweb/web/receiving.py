"""Lo que se sube, comprobado con las cabeceras: quién es, si puede y si cabe, antes de recibirlo.

El servidor web recibe el cuerpo entero antes de llamar a la aplicación. Para no guardar algo enorme de quien no puede
subirlo, a un cuerpo de más de :data:`UNCHECKED_BYTES` se le pasa antes una **comprobación**: la misma petición, sin el
cuerpo (``web/body_check.py``). Corre por los mismos hooks y por la misma vista que después, así que las reglas están en
un solo sitio: la vista lleva :func:`takes_files` y, donde ya lo ha mirado todo y va a leer, llama a :func:`before_body`.
Ahí se para la comprobación y se empieza a recibir. Si la vista responde antes (401, 403, 507…), esa es la respuesta y
no se recibe nada. Cuando llega el cuerpo, la petición de verdad lo comprueba todo otra vez.
"""
from __future__ import annotations

import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from flask import Flask, Request, Response, abort, current_app, g, request
from werkzeug.exceptions import HTTPException

from .. import metrics
from ..core import backends, claims, processes
from ..core.uploads import DISK_MARGIN, UploadError
from ..i18n import _
from .errors import ServerBusy

CHECK_KEY = "storageweb.body_check"         # en el entorno de la petición: es solo la comprobación
UNCHECKED_BYTES = 1024 * 1024               # hasta aquí se recibe sin preguntar: un formulario normal, un JSON
MAX_FORM_BYTES = 64 * 1024 * 1024           # lo que no es subir archivos: el editor de texto, con 20 MB, no llega
MEMORY_BYTES = 512 * 1024                   # un archivo de un formulario, en la memoria hasta aquí
RETRY_SECONDS = 30
CLAIM, CLAIM_SECONDS = "receiving", 5


class BodyCheck:
    """Lo que dice la comprobación de un cuerpo: si se recibe (``accepted``) y hasta cuánto (``allowed``)."""

    def __init__(self, receiving: Receiving):
        self._receiving = receiving
        self.accepted = False
        self.allowed = 0          # bytes que puede tener el cuerpo
        self.held = 0             # sitio apartado en el disco
        self.received = 0         # lo que ya ha llegado: ocupa disco, ya no hay que guardarle el sitio

    def close(self) -> None:
        """El cuerpo ya no está en el disco (o nunca llegó): deja libre su sitio."""
        self._receiving.release(self)


class Receiving:
    """Los cuerpos que se están recibiendo: en qué carpeta y cuánto sitio tienen apartado entre todos. Si sirven varios
    procesos, el disco es el mismo: cuenta también lo que han apartado los demás."""

    def __init__(self, folder: Path, max_bytes: int):
        self.folder, self.max_bytes = folder, max_bytes
        self._lock = threading.Lock()
        self._checks: set[BodyCheck] = set()

    def check(self) -> BodyCheck:
        return BodyCheck(self)

    def accept(self, check: BodyCheck, size: int | None, copies: int = 1) -> None:
        """Aparta sitio para un cuerpo de ``size`` bytes (``None``: no lo dice) que ocupará ``copies`` veces eso.
        ``UploadError`` si no cabe en el disco (507) o si ahora mismo lo ocupan otros (503)."""
        with claims.hold(CLAIM, CLAIM_SECONDS):          # de uno en uno: mirar si cabe y apartarlo es un solo paso
            self._accept(check, size, copies, processes.others_in_use())
            processes.tell_in_use()

    def _accept(self, check: BodyCheck, size: int | None, copies: int, others: list[dict]) -> None:
        with self._lock:
            free = shutil.disk_usage(self.folder).free - DISK_MARGIN
            room = free - self._pending() - sum(other.get("receiving_pending", 0) for other in others)
            if size is None:       # sin decir cuánto: hasta la mitad de lo que queda, para no dejar sin sitio a los demás
                size = min(self.max_bytes, max(0, room) // 2 // copies)
            if size * copies > free or free <= 0:
                raise UploadError(_("Not enough space on the server for this file"), 507)
            if size * copies > room or size <= 0:
                metrics.inc("storageweb_no_room_total", kind="receiving")
                raise UploadError(_("The server is receiving too many files right now. Try again in a while."), 503)
            check.accepted, check.allowed, check.held = True, size, size * copies
            self._checks.add(check)

    def release(self, check: BodyCheck) -> None:
        with self._lock:
            self._checks.discard(check)

    def _pending(self) -> int:
        return sum(max(0, check.held - check.received) for check in self._checks)

    def pending(self) -> int:
        """Lo apartado que aún no ha llegado: ese disco todavía sale como libre."""
        with self._lock:
            return self._pending()

    def held(self) -> int:
        """Lo apartado en este proceso, en bytes."""
        with self._lock:
            return sum(check.held for check in self._checks)


class StorageWebRequest(Request):
    """La petición de Flask, con los archivos de los formularios en la carpeta de las subidas y no en la temporal del
    sistema."""

    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        return tempfile.SpooledTemporaryFile(max_size=MEMORY_BYTES, mode="rb+", dir=receiving_of(current_app).folder)


def init_receiving(app: Flask) -> None:
    folder = backends.staging_dir(app.config["SW"])
    folder.mkdir(parents=True, exist_ok=True)
    app.extensions["storageweb.receiving"] = Receiving(folder, app.config["MAX_CONTENT_LENGTH"])
    app.request_class = StorageWebRequest


def receiving_of(app: Flask) -> Receiving:
    return app.extensions["storageweb.receiving"]


def takes_files(*methods: str) -> Callable:
    """Marca una vista que recibe archivos con esos métodos. **Antes** de :func:`before_body` no puede cambiar nada: en
    la comprobación corre hasta ahí."""
    def mark(view: Callable) -> Callable:
        view.takes_files = frozenset(methods)
        return view
    return mark


def current_check() -> BodyCheck | None:
    """La comprobación, si esta petición es solo eso; si es la de verdad, ``None``."""
    return request.environ.get(CHECK_KEY)


def check_body() -> None:
    """(``before_request``) Un cuerpo grande para algo que no es subir archivos: solo de quien ha entrado y hasta
    :data:`MAX_FORM_BYTES`. En las vistas de :func:`takes_files` decide la propia vista."""
    if current_check() is None or request.routing_exception is not None:
        return
    view = current_app.view_functions[request.endpoint]
    if request.method in getattr(view, "takes_files", ()):
        return
    if g.user is None or (request.content_length or 0) > MAX_FORM_BYTES:
        abort(413)
    _accept(request.content_length or MAX_FORM_BYTES)


def before_body() -> None:
    """La vista ya lo ha comprobado todo y va a leer el cuerpo: si esta petición es solo la comprobación, acaba aquí y
    se empieza a recibir."""
    if current_check() is not None:
        size = request.content_length
        if size is not None and size > receiving_of(current_app).max_bytes:
            abort(413)
        _accept(size)


def _accept(size: int | None) -> None:
    # Un formulario ocupa el doble: Flask copia sus archivos aparte al leerlo
    copies = 2 if request.mimetype == "multipart/form-data" else 1
    try:
        receiving_of(current_app).accept(current_check(), size, copies)
    except UploadError as exc:
        if exc.status == ServerBusy.code:
            raise ServerBusy(exc.message, retry_after=RETRY_SECONDS) from exc
        abort(exc.status, description=exc.message)
    raise HTTPException(response=Response(status=204))


def ask(application: Callable, environ: dict, check: BodyCheck) -> tuple[str, list[tuple[str, str]], bytes] | None:
    """Pasa la comprobación por ``application`` (WSGI): ``None`` si se puede recibir el cuerpo; si no, la respuesta que
    hay que dar (estado, cabeceras y contenido)."""
    environ[CHECK_KEY] = check
    started: list = []
    result = application(environ, lambda status, headers, _exc=None: started.append((status, headers)))
    try:
        content = b"".join(result)
    finally:
        if hasattr(result, "close"):
            result.close()
    return None if check.accepted else (*started[-1], content)
