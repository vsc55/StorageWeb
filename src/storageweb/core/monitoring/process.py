"""El propio proceso, para ``/metrics``: lo que casi cualquier programa publica con los nombres de Prometheus
(``process_*``): la CPU que lleva gastada, la memoria que ocupa ahora, cuándo arrancó y los archivos que tiene
abiertos; y cuántos hilos tiene StorageWeb (los de Python). Sin dependencias: lo que da el sistema en cada uno —
Linux, ``/proc/self``; Windows, ``GetProcessMemoryInfo``—. Lo que un
sistema no sabe decir no se publica (nunca un 0 inventado). Si sirven varios procesos, sale cada uno, con su número en
la etiqueta ``process``."""
from __future__ import annotations

import os
import sys
import threading
import time

from ... import metrics
from .. import processes


def resident_bytes() -> int | None:
    """La memoria que ocupa el proceso ahora (RSS), o None si el sistema no lo dice."""
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/self/statm", encoding="ascii") as fh:
                return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        if sys.platform == "win32":
            return _windows_working_set()
    except (OSError, ValueError, AttributeError):
        return None
    return None


def open_fds() -> int | None:
    """Los descriptores abiertos (solo Linux), o None."""
    try:
        return len(os.listdir("/proc/self/fd")) if sys.platform.startswith("linux") else None
    except OSError:
        return None


def _windows_working_set() -> int | None:
    """La memoria que ocupa el proceso en Windows, en bytes, preguntada al sistema con ``ctypes``. ``None`` si no
    contesta."""
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return int(counters.WorkingSetSize)


_FAMILIES = (("process_cpu_seconds_total", "counter", "Total user and system CPU time spent in seconds."),
             ("process_start_time_seconds", "gauge", "Start time of the process since unix epoch in seconds."),
             ("storageweb_threads", "gauge", "Python threads of the StorageWeb process."),
             ("process_resident_memory_bytes", "gauge", "Resident memory size in bytes."),
             ("process_open_fds", "gauge", "Number of open file descriptors."))


def read() -> dict:
    """Las de este proceso que este sistema sabe decir, por su nombre, y su número (``number``)."""
    values = {"process_cpu_seconds_total": round(time.process_time(), 3),
              "process_start_time_seconds": metrics.START_TIME,
              "storageweb_threads": threading.active_count(), "process_resident_memory_bytes": resident_bytes(),
              "process_open_fds": open_fds()}
    return {"number": processes.number(), **{name: value for name, value in values.items() if value is not None}}


def families() -> list[metrics.Family]:
    """Las de todos los procesos que sirven."""
    everyone = sorted([read(), *(each["process"] for each in processes.others_in_use() if "process" in each)],
                      key=lambda one: one["number"])
    found = [metrics.Family(name, kind, text, [({} if processes.alone() else {"process": str(one["number"])}, one[name])
                                               for one in everyone if name in one]) for name, kind, text in _FAMILIES]
    return [family for family in found if family.samples]
