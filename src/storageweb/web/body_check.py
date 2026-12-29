"""Que Waitress pregunte antes de recibir un cuerpo grande (``web/receiving.py`` dice qué se pregunta).

Waitress recibe el cuerpo entero y después llama a la aplicación. Aquí se cambian tres de sus clases, por los sitios que
él mismo deja cambiar, para que tras las cabeceras de un cuerpo grande la conexión se quede quieta, un hilo de trabajo
pase la comprobación por la aplicación, y según lo que diga se siga recibiendo o se conteste ya. El hilo de red no
espera nunca: deja la pregunta en la cola y recoge la respuesta cuando llega.

Depende de partes de Waitress que no son públicas (:data:`NEEDED`). Si una versión nueva las cambia, :func:`install`
no toca nada, lo avisa, y StorageWeb funciona igual que sin esto: el cuerpo se recibe y se comprueba después.
"""
from __future__ import annotations

import io
import logging
import tempfile
import time

from waitress import buffers, channel, parser, receiver, server, task, trigger, utilities

from . import receiving

NO_MORE_WRITES = 1           # SHUT_WR de shutdown(), igual en Windows y en Linux: aquí no se abre ninguna conexión
LINGER_SECONDS = 10          # tras decir que no, cuánto se lee y se tira lo que aún llega, para que lea la respuesta
_log = logging.getLogger(__name__)

# De qué depende, por clase. Si falta algo, no se usa
NEEDED = {
    channel.HTTPChannel: ("parser_class", "task_class", "received", "readable", "send_continue", "del_channel",
                          "request", "sent_continue", "will_close", "total_outbufs_len"),
    parser.HTTPRequestParser: ("parse_header", "received", "close", "completed", "error", "expect_continue", "chunked",
                               "content_length", "body_rcv", "body_bytes_received"),
    task.WSGITask: ("execute", "finish", "get_environment", "write", "close_on_finish", "content_length", "complete"),
    buffers.OverflowableBuffer: ("_set_large_buffer", "buf", "overflowed"),
    buffers.TempfileBasedBuffer: ("newfile",),
    server.TcpWSGIServer: ("channel_class", "add_task"),
    trigger.trigger: ("pull_trigger",),
    receiver.FixedStreamReceiver: ("received",),
    receiver.ChunkedReceiver: ("received",),
    utilities.RequestEntityTooLarge: ("to_response",),
}


class _File(buffers.TempfileBasedBuffer):
    def __init__(self, folder, from_buffer=None):
        self.folder = folder
        super().__init__(from_buffer)

    def newfile(self):
        return tempfile.TemporaryFile("w+b", dir=self.folder)


class _Buffer(buffers.OverflowableBuffer):
    """Lo recibido: en la memoria mientras es poco y después en la carpeta de las subidas de StorageWeb, no en la
    temporal del sistema."""

    def __init__(self, overflow, folder):
        super().__init__(overflow)
        self.folder = folder

    def _set_large_buffer(self):
        before = self.buf
        self.buf = _File(self.folder, before)
        if before is not None:
            before.close()
        self.overflowed = True


class _Request(parser.HTTPRequestParser):
    """Una petición que sabe si hay que preguntar antes de seguir recibiéndola."""

    folder = None
    check = None                 # su comprobación, desde que se pregunta
    asking = False               # hay que preguntar (o se está preguntando)
    wants_continue = False       # esperaba un «100 Continue», que solo se manda si se acepta
    refusal = None               # la respuesta, si no se acepta

    def parse_header(self, header_plus):
        super().parse_header(header_plus)
        if self.body_rcv is None:
            return
        self.body_rcv.buf = _Buffer(self.adj.inbuf_overflow, self.folder)
        # Sin decir cuánto ocupa (a trozos) se pregunta cuando pasa de poco; si espera el permiso para mandar, ya
        if self.content_length > receiving.UNCHECKED_BYTES or (self.chunked and self.expect_continue):
            self.asking = True
            self.wants_continue, self.expect_continue = self.expect_continue, False

    def received(self, data):
        used = super().received(data)
        size, check = self.body_bytes_received, self.check
        if check is None:
            if self.chunked and not self.completed and size > receiving.UNCHECKED_BYTES:
                self.asking = True
        elif check.accepted:
            check.received = size
            if size > check.allowed and not self.error:
                self.error = utilities.RequestEntityTooLarge(f"exceeds {check.allowed} bytes")
                self.completed = True
        return used

    def close(self):
        super().close()
        if self.check is not None:
            self.check.close()


class _Refusal(task.WSGITask):
    """Da la respuesta de la comprobación, sin llamar a la aplicación."""

    def execute(self):
        self.status, headers, content = self.request.refusal
        self.complete = True
        self.response_headers.extend((k, v) for k, v in headers if k.lower() not in ("content-length", "connection"))
        self.response_headers.append(("Connection", "close"))
        self.content_length = len(content)
        self.write(b"" if self.request.command == "HEAD" else content)

    def finish(self):
        super().finish()
        self.close_on_finish = False     # la cierra el canal, cuando el cliente ha podido leer la respuesta


def _task_for(owner, request) -> task.WSGITask:
    return (task.WSGITask if request.refusal is None else _Refusal)(owner, request)


class _Question:
    """La comprobación de una petición, en la cola de los hilos de trabajo."""

    def __init__(self, owner, request):
        self.owner, self.request = owner, request

    def service(self):
        refusal = None
        try:
            environ = dict(task.WSGITask(self.owner, self.request).get_environment())
            environ["wsgi.input"] = io.BytesIO()
            refusal = receiving.ask(self.owner.server.application, environ, self.request.check)
        except Exception:  # noqa: BLE001 (sin saberlo se recibe, y decide la petición de verdad)
            _log.exception("Could not check a request before receiving its body")
            self.request.check.allowed = self.owner.adj.max_request_body_size
            self.request.check.accepted = True
        self.owner.server.trigger.pull_trigger(lambda: self.owner.answered(self.request, refusal))

    def cancel(self):
        self.owner.cancel()


class _Channel(channel.HTTPChannel):
    """Una conexión que, tras las cabeceras de un cuerpo grande, no lee más hasta saber si se acepta."""

    task_class = staticmethod(_task_for)
    waiting = False              # se está preguntando: no se lee
    draining_until = None        # se dijo que no: hasta cuándo se tira lo que aún llega
    refused = False

    def readable(self):
        if self.waiting:
            return False
        if self.refused and not (self.requests or self.total_outbufs_len or self.will_close):
            self._drain()
        return super().readable()

    def _drain(self):
        """Tras una respuesta sin haber leído el cuerpo no se cierra de golpe: el sistema tiraría también la respuesta y
        el cliente vería una conexión cortada."""
        now = time.monotonic()
        if self.draining_until is None:
            self.draining_until = now + LINGER_SECONDS
            try:
                self.socket.shutdown(NO_MORE_WRITES)
            except OSError:
                self.will_close = True
        elif now > self.draining_until:
            self.will_close = True

    def received(self, data):
        if self.refused:
            return True
        done = super().received(data)
        with self.requests_lock:
            request = self.request
            if request is None or not request.asking or self.waiting:
                return done
            self.waiting = True
            request.check = self.server.receiving.check()
        self.server.add_task(_Question(self, request))
        return done

    def answered(self, request, refusal):
        """(Hilo de red) Lo que dijo la comprobación: seguir recibiendo o contestar."""
        self.waiting = False
        if not self.connected or self.request is not request:      # se fue mientras tanto
            request.close()
            return
        self.last_activity = time.time()
        with self.requests_lock:
            request.asking = False
            if refusal is None:
                if request.wants_continue:
                    request.expect_continue = True
                    if not self.requests:         # si hay otra respuesta antes, lo manda Waitress al acabarla
                        self.send_continue()
                return
            request.refusal, request.completed = refusal, True
            self.refused, self.request = True, None
            self.requests.append(request)
            if len(self.requests) == 1:
                self.server.add_task(self)

    def del_channel(self, map=None):
        super().del_channel(map)
        if self.request is not None and not self.waiting:      # a medio recibir: suelta su archivo y su sitio
            self.request.close()


def supported() -> list[str]:
    """Lo que falta en esta versión de Waitress para poder usarlo; vacío, si está todo."""
    return [f"{cls.__name__}.{name}" for cls, names in NEEDED.items() for name in names if not hasattr(cls, name)]


def install(web_server, app) -> bool:
    """Pone la comprobación en ``web_server`` (el de ``create_server``, sin arrancar). ``False`` si no se puede."""
    missing = supported()
    if missing:
        _log.warning("This version of Waitress cannot check uploads before receiving them (missing: %s): they are "
                     "checked after receiving them", ", ".join(missing))
        return False
    found = receiving.receiving_of(app)
    request_class = type("_Request", (_Request,), {"folder": found.folder})
    channel_class = type("_Channel", (_Channel,), {"parser_class": request_class})
    sockets = getattr(web_server, "map", None)       # con varias direcciones, un servidor por cada una
    for one in [s for s in sockets.values() if isinstance(s, server.BaseWSGIServer)] if sockets else [web_server]:
        one.receiving, one.channel_class = found, channel_class
    return True
