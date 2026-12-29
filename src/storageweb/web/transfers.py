"""Las descargas que envía el servidor por su cuenta: su vigilancia, sin ocupar un hilo por cada una.

Waitress sabe mandar un archivo del disco desde su bucle principal (``wsgi.file_wrapper``) y dejar libre enseguida el
hilo que atendió la petición: así, muchas descargas lentas no dejan sin contestar a los demás. A cambio nadie recorre el
archivo trozo a trozo, y quién puede seguir descargando lo repasa un solo hilo para todas, cada :data:`CHECK_SECONDS`.
Lo que sí ocupa un hilo mientras se envía (un ZIP, un archivo de una ubicación remota) lo vigila
``downloads.guarded``.
"""
from __future__ import annotations

import io
import logging
import threading
import time
import weakref

from flask import copy_current_request_context, current_app, g

CHECK_SECONDS = 30.0   # cada cuánto se vuelve a comprobar, mientras se envía, que una descarga puede seguir
_IDENTITY = ("user", "session_id", "api_token")   # de quién es la descarga: con lo que se audita su corte

_lock = threading.Lock()
_watched: weakref.WeakSet[WatchedFile] = weakref.WeakSet()
_watcher: threading.Thread | None = None


class DownloadCut(OSError):
    """La descarga no puede seguir: al leer el siguiente trozo, Waitress cierra la conexión."""


logging.getLogger("waitress").addFilter(     # un corte ya queda en la auditoría: no es un fallo con su traza
    lambda record: not (record.exc_info and isinstance(record.exc_info[1], DownloadCut)))


class WatchedFile:
    """Un archivo abierto que se está enviando: se lee como cualquier otro hasta que se corta (:meth:`review`)."""

    def __init__(self, file, guard):
        self._file, self._guard, self._logger = file, guard, current_app.logger
        self._cut = False
        identity = {name: g.get(name) for name in _IDENTITY}

        def review() -> str:
            for name, value in identity.items():
                setattr(g, name, value)
            reason = guard()
            if reason:
                guard.cut(reason)
            return reason

        # Se repasa cuando la petición ya terminó, en otro hilo: con una copia de su contexto y su propia conexión
        self._review = copy_current_request_context(review)
        self.seek, self.tell = file.seek, file.tell

    def seekable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        if self._cut:
            raise DownloadCut("the download was cut")
        data = self._file.read(size)
        if size > 0 and not data:      # encogió mientras se enviaba: Waitress esperaría sin fin lo que falta
            raise DownloadCut("the file is shorter than announced")
        return data

    def close(self) -> None:
        self._file.close()
        with _lock:
            _watched.discard(self)

    def review(self) -> None:
        """Vuelve a mirar si puede seguir; si no, la corta y lo apunta. Si no se puede saber, también se corta."""
        if self._cut or self._file.closed:
            return
        try:
            self._cut = bool(self._review())
        except Exception:       # ante la duda no se sigue enviando
            self._logger.exception("Could not check a download in progress: cut")
            self._cut = True


def watch(file: io.BufferedReader, guard) -> WatchedFile:
    """``file``, vigilado con ``guard`` (``guards.TransferGuard``) mientras dure su envío."""
    global _watcher
    watched = WatchedFile(file, guard)
    with _lock:
        _watched.add(watched)
        if _watcher is None:
            _watcher = threading.Thread(target=_watch_loop, name="storageweb-downloads", daemon=True)
            _watcher.start()
    return watched


def watched_count() -> int:
    """Cuántas descargas se están enviando así (*Mantenimiento → En segundo plano*)."""
    with _lock:
        return len(_watched)


def review_all() -> None:
    """Un repaso de todas las que hay en marcha."""
    with _lock:
        current = list(_watched)
    for watched in current:
        watched.review()


def _watch_loop() -> None:
    """El hilo que las repasa: empieza con la primera y termina cuando no queda ninguna."""
    global _watcher
    while True:
        time.sleep(CHECK_SECONDS)
        with _lock:
            if not _watched:
                _watcher = None
                return
        review_all()
