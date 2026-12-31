"""Un puerto en el que esperan conexiones varios procesos (``supervisor.py``).

En Linux basta con repartirlo: si otro se lleva la conexión, aceptar contesta que no hay ninguna. En Windows no: aunque
el puerto esté en modo «sin espera», entre que un proceso ve la conexión y la acepta se la puede llevar otro, y entonces
se queda parado ahí, sin atender nada más, hasta que llegue la siguiente. Por eso allí solo acepta quien tiene el
turno: un *mutex* del sistema, que se suelta solo si su dueño muere."""
from __future__ import annotations

import errno
import select
import socket
import sys

WAIT_OBJECT_0, WAIT_ABANDONED = 0x0, 0x80        # el turno estaba libre, o lo tenía uno que ha muerto


class Turn:
    """El turno para aceptar, el mismo en todos los procesos que lo abren con ese nombre. Se toma y se devuelve en el
    mismo hilo."""

    def __init__(self, name: str):
        import ctypes
        from ctypes import wintypes

        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        self._kernel.CreateMutexW.restype = wintypes.HANDLE
        self._kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
        self._handle = self._kernel.CreateMutexW(None, False, f"Local\\storageweb-{name}")
        if not self._handle:
            raise ctypes.WinError(ctypes.get_last_error())

    def take(self) -> bool:
        """``False`` si ahora mismo lo tiene otro. No espera."""
        return self._kernel.WaitForSingleObject(self._handle, 0) in (WAIT_OBJECT_0, WAIT_ABANDONED)

    def give_back(self) -> None:
        self._kernel.ReleaseMutex(self._handle)


class SharedSocket(socket.socket):
    """``shared``, que pasa a ser este, aceptando solo con el turno."""

    def __init__(self, shared: socket.socket, turn: Turn):
        super().__init__(shared.family, shared.type, shared.proto, shared.detach())
        self._turn = turn

    __slots__ = ("_turn",)

    def accept(self):
        """Como el de siempre, sin esperar nunca: si no hay ninguna conexión o acepta otro, lo mismo que cuando no
        hay."""
        if not self._turn.take():
            raise BlockingIOError(errno.EWOULDBLOCK, "Another process is accepting")
        try:
            if not select.select([self], [], [], 0)[0]:
                raise BlockingIOError(errno.EWOULDBLOCK, "Another process took it")
            return super().accept()
        finally:
            self._turn.give_back()


def to_accept(sockets: list[socket.socket], name: str) -> list[socket.socket]:
    """Los puertos compartidos, listos para que este proceso acepte en ellos. ``name``: el mismo en todos."""
    if sys.platform != "win32":
        return sockets
    turn = Turn(name)
    return [SharedSocket(each, turn) for each in sockets]
