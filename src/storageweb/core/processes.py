"""Varios procesos sirviendo lo mismo (ADR 0030): lo que cada uno tiene que ver de los demás.

Con uno solo (:func:`alone`), nada de esto se usa: los trabajos, las búsquedas y lo que ha cambiado están en su memoria.
Con varios, cada proceso da una vuelta cada :data:`TURN_SECONDS` (:func:`turn`) y pasa por un archivo propio, aparte de
la base de datos (``db/shared.py``):

- **Los trabajos y las búsquedas** (:func:`share_work`): escribe cómo van los suyos y mira si alguien ha pedido parar
  alguno. Los sigue llevando en su memoria el que los hace.
- **Lo que ha cambiado** (``changes.py``), para que se pongan al día las páginas que atienden los demás.
- **Lo que solo puede hacer uno a la vez** (``claims.py``): guardar en un sitio, cada tarea de mantenimiento.
- **Quién hace las tareas y envía las notificaciones** (:func:`has_turn`): uno, con un turno que caduca.
- La cuenta de las cuotas (``quota_ledger.py``) y lo que se escribe, para el índice (``finder/index.py``).
- **Las métricas**: lo que ha contado cada uno, que se suma, y lo que tiene ocupado (:func:`report_in_use`).
- **La restauración de una copia**: el que restaura lo dice y no empieza hasta que los demás han parado.

Quien los arranca, los vigila y los para es ``cli/supervisor.py``.

Lo que se pregunta puede tener el retraso de una vuelta."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field

from .. import changes, metrics, workload
from ..clock import iso_in
from ..db.repositories import processes as repo
from ..db.types import Connection
from ..db.shared import SharedFile

_log = logging.getLogger(__name__)

ID = uuid.uuid4().hex                # este proceso
TURN_SECONDS = 0.5
MARKS_KEPT_SECONDS = 86400           # una página abierta de antes se pone al día una vez de más
TIDY_SECONDS = 600
TURN_LASTS_SECONDS = 15.0            # sin renovarlo en este tiempo, el turno pasa a otro

_count = _number = 1
_shared: SharedFile | None = None
_service = ""                        # el arranque de todos: las versiones de antes no valen
_tidied_mono = 0.0
_turns: dict[str, float] = {}         # los turnos de este proceso, y cuándo se renovaron
_later: deque[Callable[[], None]] = deque()      # lo que falta por devolver (:func:`surely`)
_counted: metrics.Counted = {}       # lo último que se escribió de los contadores de este proceso
_in_use: Callable[[], dict] | None = None
_told_in_use = ""


def configure(count: int, service: str = "", db_path: str = "", started: float | None = None, number: int = 1) -> None:
    """Cuántos procesos sirven, un nombre de este arranque que sea el mismo en todos, su base de datos, cuándo arrancó
    el servicio y qué número tiene este (de 1 a ``count``; el que sustituye a uno que ha muerto lleva el suyo)."""
    global _count, _service, _shared, _number
    if _shared is not None:
        _shared.close()
    _count, _service, _shared = max(int(count), 1), service, SharedFile(db_path) if count > 1 else None
    _number = number
    changes.share(not alone())
    metrics.share(None if alone() else _counted_by_all, started)


def alone() -> bool:
    """Si este es el único que sirve."""
    return _count <= 1


def count() -> int:
    return _count


def number() -> int:
    """El de este proceso."""
    return _number


def open_shared() -> AbstractContextManager[Connection]:
    """Una conexión con el archivo que comparten, para usarla dentro de ``with``."""
    if _shared is None:
        raise RuntimeError("Con un solo proceso no hay nada que compartir")
    return _shared.open()


def join() -> None:
    """Este proceso empieza a servir."""
    with open_shared() as conn:
        repo.join(conn, ID, os.getpid())


def leave(process_id: str = ID) -> None:
    """Un proceso ha terminado: este, o uno que ha muerto. Lo que hacía desaparece con él."""
    with open_shared() as conn:
        repo.leave(conn, process_id)


# --- los trabajos y las búsquedas

@dataclass
class _Kind:
    """Una clase de trabajo compartido, y lo último que se escribió de cada uno."""

    mine: Callable[[], list]
    dump: Callable[[object], dict]
    stop: Callable[[object], None]
    drop: Callable[[object], None]
    found: Callable[[object, int], list[dict]] | None
    written: dict[str, tuple[str, int]] = field(default_factory=dict)       # id → (valor, cuántos resultados)


_kinds: dict[str, _Kind] = {}
_telling = threading.Lock()          # la vuelta, o quien acaba de empezar uno


def share_work(kind: str, *, mine: Callable[[], list], dump: Callable[[object], dict], stop: Callable[[object], None],
               drop: Callable[[object], None], found: Callable[[object, int], list[dict]] | None = None) -> None:
    """Lo de esta clase se comparte. ``mine``: los de este proceso (con ``id``, ``user_id`` y ``state``); ``dump``: lo
    que necesita otro para enseñarlo; ``stop``: pedirle que acabe; ``drop``: olvidarlo; ``found(uno, desde)``: lo
    encontrado a partir de ese número, si va dando resultados."""
    _kinds[kind] = _Kind(mine, dump, stop, drop, found)


def add_work(kind: str, one, most: int | None = None) -> bool:
    """Apunta uno nuevo. ``False`` si esa persona ya tiene ``most`` en marcha entre todos los procesos."""
    if alone():
        return True
    text = json.dumps(_kinds[kind].dump(one))
    with open_shared() as conn:
        return repo.add_work(conn, work_id=one.id, kind=kind, process_id=ID, user_id=one.user_id, value=text,
                             most=most)


def drop_work(work_id: str) -> None:
    if not alone():
        with open_shared() as conn:
            repo.delete_work(conn, work_id)


def others_work(kind: str, user_id: int | None = None) -> list[dict]:
    """Los de los demás procesos, como los dejó ``dump``."""
    if alone():
        return []
    with open_shared() as conn:
        return [json.loads(row["value"]) for row in repo.works(conn, kind, but=ID, user_id=user_id)]


def other_work(kind: str, work_id: str) -> dict | None:
    if alone():
        return None
    with open_shared() as conn:
        row = repo.work(conn, kind, work_id)
    return json.loads(row["value"]) if row is not None else None


def cancel_work(work_id: str) -> None:
    """Pide que acabe a quien lo está haciendo, que lo verá en su próxima vuelta."""
    with open_shared() as conn:
        repo.request_cancel(conn, work_id)


def results(work_id: str, after: int) -> list[dict]:
    """Lo que lleva encontrado una búsqueda de otro proceso."""
    with open_shared() as conn:
        return [json.loads(text) for text in repo.results(conn, work_id, after)]


def tell_work() -> None:
    """Escribe lo que ha cambiado en los de este proceso, y para o quita los que han pedido los demás."""
    if alone():
        return
    with _telling, open_shared() as conn:
        known = repo.state_of(conn, ID)
        for each in _kinds.values():
            _tell_kind(conn, each, known)


def _tell_kind(conn: Connection, each: _Kind, known: dict[str, bool]) -> None:
    rows, here = [], each.mine()
    for one in here:
        if one.id not in known:
            if one.id in each.written:           # alguien lo ha quitado de su lista desde otro proceso
                each.drop(one)
            continue
        if known[one.id]:
            each.stop(one)
        # En este orden: si acaba entre medias, se verá en la otra vuelta. Terminado y sin todos los resultados, no
        running, text = one.state == "running", json.dumps(each.dump(one))
        before, count = each.written.get(one.id, ("", 0))
        new = [json.dumps(item) for item in each.found(one, count)] if each.found else []
        if new or text != before:
            rows.append((one.id, text, running, count, new))
    if rows:
        repo.save_work(conn, rows)
        for work_id, text, _running, count, new in rows:
            each.written[work_id] = (text, count + len(new))
    ids = {one.id for one in here}
    for work_id in [i for i in each.written if i not in ids]:       # el que lo hacía ya no lo guarda
        del each.written[work_id]
        repo.delete_work(conn, work_id)


# --- lo que ha cambiado

def version(ids: list[str]) -> str:
    """La versión de lo que mira una página (``changes.version``), la misma la conteste quien la conteste."""
    if alone() or not ids:
        return changes.version(ids)
    with open_shared() as conn:
        return f"{_service}-{repo.latest_mark(conn, ids)}"


def tell_changes_soon() -> None:
    """Lo mismo que :func:`tell_changes`, al acabar una petición: así, quien hace un cambio no ve su página ponerse al
    día dos veces. Si ahora no se puede, será en la próxima vuelta."""
    if alone() or not changes.untold():
        return
    try:
        tell_changes()
    except Exception as exc:  # noqa: BLE001 (contar un cambio nunca rompe la respuesta)
        _log.info("The other processes will know of the changes of this request later: %s", exc)


def tell_changes() -> None:
    """Cuenta a los demás lo que ha cambiado aquí."""
    ids = [] if alone() else changes.untold()
    if ids:
        changes.told(ids)                # antes: si cambia otra vez mientras se apunta, se vuelve a contar
        with open_shared() as conn:
            repo.mark(conn, ids)


# --- las métricas

def report_in_use(read: Callable[[], dict]) -> None:
    """``read``: lo que este proceso tiene ocupado y lo que gasta (se guarda como JSON), que cuenta en cada vuelta."""
    global _in_use
    _in_use = read


def others_in_use() -> list[dict]:
    """Lo que tienen los demás procesos, como lo dejó :func:`report_in_use`."""
    if alone():
        return []
    with open_shared() as conn:
        return [json.loads(text) for text in repo.in_use(conn, ID)]


def tell_counters() -> None:
    """Escribe lo que ha cambiado en los contadores de este proceso."""
    now = {key: value for key, value in metrics.counted_here().items() if _counted.get(key) != value}
    if now:
        with open_shared() as conn:
            repo.save_counters(conn, ID, [(name, json.dumps(labels), value) for (name, labels), value in now.items()])
        _counted.update(now)


def _counted_by_all() -> metrics.Counted:
    """Primero se escriben los de aquí: así, lo que se lee ahora nunca es menos que lo que se leyó antes desde otro
    proceso, y Prometheus no lo toma por un reinicio."""
    tell_counters()
    with open_shared() as conn:
        return {(row["name"], tuple(map(tuple, json.loads(row["labels"])))): row["value"]
                for row in repo.counters(conn)}


def tell_in_use() -> None:
    """Cuenta a los demás lo que tiene ocupado este, sin esperar a la vuelta."""
    global _told_in_use
    text = json.dumps(_in_use()) if _in_use is not None and not alone() else ""
    if text and text != _told_in_use:
        with open_shared() as conn:
            repo.save_in_use(conn, ID, text)
        _told_in_use = text


# --- los turnos y lo que se enseña

def has_turn(name: str) -> bool:
    """Si este proceso es el que hace ``name``. Si nadie lo hace, o quien lo hacía lleva :data:`TURN_LASTS_SECONDS` sin
    renovarlo, pasa a hacerlo este. Se renueva solo, en cada vuelta."""
    if alone():
        return True
    now = time.monotonic()
    with open_shared() as conn:
        mine = repo.take_turn(conn, name, ID, now, now + TURN_LASTS_SECONDS)
    if mine:
        _turns[name] = now
    else:
        _turns.pop(name, None)
    return mine


def _keep_turns() -> None:
    for name, renewed in list(_turns.items()):
        if time.monotonic() - renewed > TURN_LASTS_SECONDS / 3:
            has_turn(name)


def show(name: str, value: dict) -> None:
    """Deja a la vista de los demás cómo va algo que hay una vez para todos (el programador, una comprobación)."""
    with open_shared() as conn:
        repo.save_value(conn, name, json.dumps(value))


def shown(name: str) -> dict:
    """Lo último que se dejó con :func:`show`, lo haya hecho quien lo haya hecho; vacío si nada."""
    with open_shared() as conn:
        text = repo.value(conn, name)
    return json.loads(text) if text else {}


# --- lo que se tiene apartado

def surely(action: Callable[[], None]) -> None:
    """Hace ``action`` (devolver algo que se tenía apartado). Si el archivo común no contesta ahora, se repite en cada
    vuelta hasta que se pueda: sin eso seguiría apartado hasta volver a arrancar."""
    try:
        action()
    except Exception as exc:                 # lo que se guardó ya está bien
        if alone():
            raise
        _log.warning("The shared file did not answer; it will be tried again: %s", exc)
        _later.append(action)


# --- restaurar una copia

_restoring_here = False              # este proceso es el que restaura
_held = _said = False                # restaura otro, y este ha parado; y ya lo ha dicho


def restoring_elsewhere() -> bool:
    """Si otro proceso está restaurando una copia: aquí no se atiende nada."""
    return _held


def _follow_restore(on_restored: Callable[[], None]) -> bool:
    """Para mientras otro restaura, y vuelve cuando acaba. ``True`` si está parado: la base de datos, ni tocarla."""
    global _held, _said
    if _restoring_here:
        return True
    with open_shared() as conn:
        elsewhere = repo.is_restoring(conn)
        if elsewhere and not _held:
            _held, _said = True, False
            workload.hold()
        if elsewhere:
            if not _said and not workload.writing():
                repo.pause(conn, ID, True)
                _said = True
            return True
        if _held:
            on_restored()                # lo que había en memoria es de la base de datos de antes
            repo.pause(conn, ID, False)
            _held = False
            workload.resume()
    return False


@contextmanager
def only_one_restores() -> Iterator[bool]:
    """Lo de dentro lo hace un solo proceso a la vez: ``False`` si ya lo hace otro."""
    global _restoring_here
    if alone():
        yield True
        return
    with open_shared() as conn:
        mine = _restoring_here = repo.start_restoring(conn, ID)
    try:
        yield mine
    finally:
        if mine:
            with open_shared() as conn:
                repo.end_restoring(conn, ID)
            _restoring_here = False


def wait_for_others(seconds: float) -> None:
    """Espera a que los demás procesos hayan parado. :class:`workload.StillRunningError` si alguno no lo hace a
    tiempo."""
    if alone():
        return
    deadline = time.monotonic() + seconds
    with open_shared() as conn:
        while repo.writing_count(conn, ID):
            if time.monotonic() >= deadline:
                raise workload.StillRunningError(["another process"])
            time.sleep(0.05)


# --- la vuelta

def turn(on_restored: Callable[[], None]) -> None:
    """Una vuelta de este proceso (``web/background.py``). ``on_restored``: vaciar lo que se guarda en memoria."""
    global _tidied_mono
    if _follow_restore(on_restored):
        return
    while _later:
        _later[0]()
        _later.popleft()
    _keep_turns()
    tell_work()
    tell_changes()
    tell_counters()
    tell_in_use()
    if time.monotonic() - _tidied_mono > TIDY_SECONDS:
        _tidied_mono = time.monotonic()
        with open_shared() as conn:
            repo.delete_marks(conn, iso_in(seconds=-MARKS_KEPT_SECONDS))


def clear_cache() -> None:
    """Como recién arrancado (los tests)."""
    global _held, _said, _told_in_use
    configure(1)
    _held = _said = False
    _told_in_use = ""
    _counted.clear()
    _later.clear()
    _turns.clear()
    for each in _kinds.values():
        each.written.clear()
