"""Servir con varios procesos (ADR 0030): este los arranca, los vigila y los para, y no atiende ninguna petición.

- **Una sola puerta.** Aquí se abre el puerto y todos esperan conexiones en él: una la acepta el que esté libre, y
  mientras se cambia un proceso los demás siguen.
- **Arrancar.** Primero uno solo, que pone la base de datos al día y crea lo que falte; cuando ya atiende, los demás.
- **Vigilar.** Si uno muere, se devuelve lo que tenía (``core/processes.leave``) y se arranca otro en su lugar.
- **Parar.** La orden llega a todos por su tubería, y cada uno acaba lo que tiene en marcha. Pasado el plazo se cortan.
  Si es este el que muere, la tubería se cierra y ellos paran solos: no queda ninguno suelto.

Lo usan ``serve`` y el servicio de Windows, que tiene la misma forma con uno solo (``service_host.Runner``)."""
from __future__ import annotations

import logging
import logging.handlers
import multiprocessing
import signal
import threading
import time
import uuid
from dataclasses import dataclass
from multiprocessing import connection as waiting
from pathlib import Path

from ..core import processes
from ..databases import file_beside
from ..db import shared
from ..settings import ConfigError, load_config
from . import server as web_server
from .shared_socket import to_accept

log = logging.getLogger("storageweb.supervisor")

LOOK_SECONDS = 0.5                   # cada cuánto se mira si hay que parar o arrancar otro
KILL_AFTER_SECONDS = 2.5             # lo que se espera después del plazo de parada antes de cortarlos
FIRST_AGAIN_SECONDS, LAST_AGAIN_SECONDS = 1.0, 30.0       # entre un intento y otro, si se cae nada más arrancar
SETTLED_SECONDS = 60                 # con esto en marcha, la próxima caída se cuenta desde cero
STOP, CUT = "stop", "cut"            # lo que se les pide por la tubería
READY, REFUSED = "ready", "refused"  # lo que contestan: ya atiende (y quién es), o la configuración no vale
SPAWN = multiprocessing.get_context("spawn")      # copiar uno que ya tiene hilos no es seguro; así es igual en Windows


@dataclass
class _Place:
    """El sitio de un proceso, que ocupa otro si se cae."""

    number: int
    process: object = None
    pipe: object = None
    process_id: str = ""             # el de ``core/processes.ID``; vacío hasta que atiende
    started_mono: float = 0.0
    again_mono: float | None = None  # cuándo se arranca otro
    again_seconds: float = FIRST_AGAIN_SECONDS


class Supervisor:
    """``count`` procesos con la configuración de ``config_path``. ``records``: dónde dejar lo que escriben en el
    registro, si no es en la consola."""

    def __init__(self, config_path: str | None, count: int, host: str | None = None, port: int | None = None,
                 records: list[logging.Handler] | None = None):
        self.config_path, self.count, self.host, self.port = config_path, count, host, port
        self.stop_seconds = 0.0
        self.effective_port = 0
        self._started = time.time()
        self._service = uuid.uuid4().hex                 # el nombre de este arranque
        self._places = [_Place(n + 1) for n in range(count)]
        self._sockets: list = []
        self._stop_mono: float | None = None             # hasta cuándo se espera a que paren
        self._lock = threading.Lock()                    # entre quien los arranca y quien manda parar
        self._records = SPAWN.Queue() if records else None
        self._writer = logging.handlers.QueueListener(self._records, *records) if records else None

    def start(self) -> bool:
        """Arranca todos y vuelve cuando atienden. ``False`` si antes se pidió parar. :class:`ConfigError` si la
        configuración no vale."""
        cfg = load_config(self.config_path)
        self.stop_seconds = cfg["server"]["stop_seconds"]
        Path(file_beside(cfg["database"])).parent.mkdir(parents=True, exist_ok=True)
        shared.create(cfg["database"])
        processes.configure(self.count, "supervisor", cfg["database"])       # solo para quitar a los que mueren
        self._sockets = web_server.listen(cfg["server"], self.host, self.port)
        self.effective_port = self._sockets[0].getsockname()[1]
        if self._writer is not None:
            self._writer.start()
        first, others = self._places[0], self._places[1:]
        try:
            for places in ([first], others):
                for place in places:
                    self._launch(place)
                while not self._stopping() and not all(place.process_id for place in places):
                    self._listen()
                    if any(not place.process.is_alive() and not place.process_id for place in places):
                        raise RuntimeError("A StorageWeb process stopped before it could serve")
        except BaseException:
            self.stop(0)
            self.run()
            raise
        if self._stopping():
            self.run()
            return False
        log.info("StorageWeb listening on http://%s:%s with %s processes (config: %s)",
                 self.host or cfg["server"]["host"], self.effective_port, self.count, cfg["_config_path"])
        return True

    def run(self) -> None:
        """Los vigila hasta que se pide parar y han acabado todos."""
        while not self._stopping() or any(place.process is not None for place in self._places):
            self._listen()
            for place in self._places:
                self._look_after(place)
            if self._stopping() and time.monotonic() > self._stop_mono + KILL_AFTER_SECONDS:
                self._kill()
        processes.configure(1)
        if self._writer is not None:
            self._writer.stop()

    def stop(self, seconds: float | None = None) -> None:
        """Pide que paren todos, desde cualquier hilo: nadie más entra y cada uno tiene ``seconds`` (sin él,
        ``server.stop_seconds``) para acabar."""
        seconds = self.stop_seconds if seconds is None else seconds
        with self._lock:
            if self._stop_mono is None:
                self._stop_mono = time.monotonic() + seconds
            for each in self._sockets:
                each.close()
            self._tell((STOP, seconds))

    def cut(self) -> None:
        """Que corten ya lo que tengan en marcha."""
        with self._lock:
            self._stop_mono = time.monotonic()
            self._tell((CUT, 0))

    # ------------------------------------------------------------------

    def _stopping(self) -> bool:
        return self._stop_mono is not None

    def _tell(self, order: tuple) -> None:
        for place in self._places:
            if place.process is not None:
                try:
                    place.pipe.send(order)
                except OSError:                          # acaba de morir: se verá al mirar
                    pass

    def _launch(self, place: _Place) -> None:
        with self._lock:
            if self._stopping():
                return
            ours, theirs = SPAWN.Pipe()
            told = _Told(self.config_path, self.count, place.number, self._service, self._started)
            place.process = SPAWN.Process(target=_serve, args=(told, self._sockets, theirs, self._records),
                                          name=f"storageweb-{place.number}")
            place.pipe, place.process_id, place.again_mono = ours, "", None
            place.started_mono = time.monotonic()
            place.process.start()
            theirs.close()                               # su lado es solo suyo: si muere, aquí se nota

    def _listen(self) -> None:
        """Espera a que alguno diga algo o muera, como mucho :data:`LOOK_SECONDS`."""
        there = [place for place in self._places if place.process is not None]
        if not there:
            time.sleep(LOOK_SECONDS)
            return
        ready = waiting.wait([place.process.sentinel for place in there]
                             + [place.pipe for place in there if place.pipe is not None], LOOK_SECONDS)
        for place in there:
            if place.pipe not in ready:
                continue
            try:
                what, value = place.pipe.recv()
            except (EOFError, OSError):                  # ha muerto, o está acabando
                place.pipe.close()
                place.pipe = None
                continue
            if what == REFUSED:
                raise ConfigError(value)
            place.process_id = value

    def _look_after(self, place: _Place) -> None:
        if place.process is None:
            if place.again_mono is not None and time.monotonic() >= place.again_mono and not self._stopping():
                self._launch(place)
            return
        if place.process.is_alive():
            return
        place.process.join()
        code, place.process = place.process.exitcode, None
        if place.pipe is not None:
            place.pipe.close()
        if place.process_id:
            processes.surely(lambda gone=place.process_id: processes.leave(gone))
        if self._stopping():
            return
        lived = time.monotonic() - place.started_mono
        place.again_seconds = FIRST_AGAIN_SECONDS if lived > SETTLED_SECONDS else place.again_seconds
        log.error("The StorageWeb process %s stopped (code %s): another one starts in %.0f s", place.number, code,
                  place.again_seconds)
        place.again_mono = time.monotonic() + place.again_seconds
        place.again_seconds = min(place.again_seconds * 2, LAST_AGAIN_SECONDS)

    def _kill(self) -> None:
        for place in self._places:
            if place.process is not None and place.process.is_alive():
                log.warning("The StorageWeb process %s did not stop in time", place.number)
                place.process.kill()


def run_until_stopped(supervisor: Supervisor) -> None:
    """Hasta que llega una señal de parada; con una segunda, corta ya."""
    def ask(_signum, _frame) -> None:
        # En su hilo: aquí se ha podido interrumpir a quien tiene el cerrojo
        again = supervisor._stopping()
        threading.Thread(target=supervisor.cut if again else supervisor.stop, name="storageweb-stop").start()

    web_server.on_stop_signals(ask)
    if supervisor.start():
        supervisor.run()


# --------------------------------------------------------------------------- cada proceso

@dataclass(frozen=True)
class _Told:
    """Lo que tiene que saber un proceso al arrancar."""

    config_path: str | None
    count: int
    number: int
    service: str                     # el mismo en todos los de este arranque
    started: float


def _serve(told: _Told, sockets: list, pipe, records) -> None:
    """Un proceso de los que atienden, de principio a fin."""
    # Las señales llegan a todo el grupo (systemd, Ctrl+C); lo que vale es lo que dice quien los arranca
    web_server.on_stop_signals(signal.SIG_IGN)
    if records is not None:
        handler = logging.handlers.QueueHandler(records)
        handler.setFormatter(logging.Formatter("%(message)s"))       # la fecha y lo demás los pone quien lo escribe
        logging.basicConfig(level=logging.INFO, handlers=[handler])
    try:
        served = web_server.Served(told.config_path, to_accept(sockets, told.service), lambda database: processes.configure(
            told.count, told.service, database, told.started, told.number))
    except ConfigError as exc:
        pipe.send((REFUSED, str(exc)))
        return
    threading.Thread(target=_obey, args=(pipe, served), name="storageweb-orders", daemon=True).start()
    pipe.send((READY, processes.ID))
    served.run()


def _obey(pipe, served) -> None:
    """Hace lo que se le pide por la tubería. Si se cierra, quien lo arrancó ya no está: para también."""
    while True:
        try:
            order, seconds = pipe.recv()
        except (EOFError, OSError):
            served.stop(None)
            return
        if order == CUT:
            served.cut()
        else:
            threading.Thread(target=served.stop, args=(seconds,), name="storageweb-stop", daemon=True).start()
