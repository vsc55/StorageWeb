"""El propio proceso, para ``/metrics``: lo que casi cualquier programa publica con los nombres de Prometheus
(``process_*``): la CPU que lleva gastada, la memoria que ocupa ahora, cuándo arrancó y los archivos que tiene
abiertos; y cuántos hilos tiene StorageWeb (los de Python). Sin dependencias: lo que da el sistema en cada uno —
Linux, ``/proc/self``; Windows, ``GetProcessMemoryInfo``; macOS, solo el máximo que llegó a ocupar—. Lo que un
sistema no sabe decir no se publica (nunca un 0 inventado)."""
from __future__ import annotations

import os
import sys
import threading
import time

from ... import metrics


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


def max_resident_bytes() -> int | None:
    """Lo más que llegó a ocupar (macOS y otros Unix, donde no se sabe lo de ahora), o None."""
    try:
        import resource  # noqa: PLC0415 (no existe en Windows)
    except ImportError:
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak if sys.platform == "darwin" else peak * 1024)     # macOS en bytes; Linux en KB


def open_fds() -> int | None:
    """Los descriptores abiertos (solo Linux), o None."""
    try:
        return len(os.listdir("/proc/self/fd")) if sys.platform.startswith("linux") else None
    except OSError:
        return None


def _windows_working_set() -> int | None:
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


def families() -> list[metrics.Family]:
    """Las del proceso que este sistema sabe decir."""
    F = metrics.Family
    out = [F("process_cpu_seconds_total", "counter", "Total user and system CPU time spent in seconds.",
             [({}, round(time.process_time(), 3))]),
           F("process_start_time_seconds", "gauge", "Start time of the process since unix epoch in seconds.",
             [({}, metrics.START_TIME)]),
           F("storageweb_threads", "gauge", "Python threads of the StorageWeb process.",
             [({}, threading.active_count())])]
    rss = resident_bytes()
    if rss is not None:
        out.append(F("process_resident_memory_bytes", "gauge", "Resident memory size in bytes.", [({}, rss)]))
    else:
        peak = max_resident_bytes()
        if peak is not None:
            out.append(F("process_max_resident_memory_bytes", "gauge", "Maximum resident memory size in bytes.",
                         [({}, peak)]))
    fds = open_fds()
    if fds is not None:
        out.append(F("process_open_fds", "gauge", "Number of open file descriptors.", [({}, fds)]))
    return out
