"""Qué ha cambiado, para que las páginas abiertas se pongan al día solas (el explorador, *Recientes*, la papelera).

Un contador en la memoria del proceso (con varios, el de todos lo lleva ``core/processes.py``): cada cambio sube un
número de secuencia y lo apunta en lo que ha cambiado
(una carpeta, la papelera, los recientes de una persona). Lo suben:

* los backends (``core/backends/base.py``) al escribir: crear una carpeta, guardar un archivo, borrar, mover o
  copiar —venga de la web, de WebDAV (la extensión de VS Code), de la API o de un trabajo—, en la carpeta donde pasa
  y en el elemento mismo;
* los repositorios de la papelera y de *Recientes*, al cambiar sus filas, y el de la auditoría, al guardar una;
* :func:`scan`, para lo que se cambia **fuera** de StorageWeb (en el disco, directamente): compara de vez en cuando
  los nombres, tamaños y fechas de una carpeta de disco local con los de la vez anterior.

Lo que se vigila tiene un identificador opaco (:func:`watch_id`: un resumen de la clave), que es lo que lleva la
página: así no enseña rutas del servidor. La versión (:func:`version`) lleva delante el arranque del proceso: tras
reiniciar, la de la página no coincide y se pone al día una vez. Solo biblioteca estándar: lo usan ``db`` y ``core``.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
import time

BOOT = secrets.token_hex(4)        # este arranque: las versiones de antes no valen

_lock = threading.Lock()
_seq = 0
_last: dict[str, int] = {}         # identificador → número del último cambio
_shared = False                    # hay varios procesos: lo que cambia aquí se lo cuenta a los demás core/processes.py
_untold: set[str] = set()          # … y esto, todavía no
_scans: dict[str, tuple[float, str]] = {}     # identificador → (cuándo se miró, firma de lo que había)
MAX_TRACKED = 50_000               # identificadores que se recuerdan (los más viejos se olvidan: una vuelta de más)

TRASH = "trash"                    # la papelera (cualquier cambio de sus filas)
RECENT = "recent"                  # los recientes de todos (mover o borrar algo los toca a todos)
AUDIT = "audit"                    # la auditoría (cada entrada que se guarda; purgarla también deja una)
INTEGRITY = "integrity"            # los casos de Seguridad → Integridad (uno nuevo, puesto al día, cerrado o movido)
LAYOUTS = "layouts"                # el explorador de alguien (sus columnas, anchos, panel): la lista de la administración
BROWSE_DEFAULTS = "browse-defaults"  # lo de serie del explorador (Sistema → Apariencia → Explorador): lo ve todo el que no lo cambió
ADVISORIES = "advisories"          # Seguridad → Vulnerabilidades: un resultado nuevo (el botón o la tarea programada)
BLOCKING = "blocking"              # Seguridad → Bloqueos: un intento fallido, un bloqueo o un cambio en las listas
SESSIONS = "sessions"              # Personas → Sesiones y tokens: una sesión que se abre o se cierra (usarla, no)
APPS = "apps"                      # Seguridad → API y WebDAV: lo que hace un programa, un token nuevo o revocado
MAINTENANCE = "maintenance"        # lo que anotan las tareas y las pruebas (state:maintenance): los avisos del Resumen salen de ahí
SECURITY = "security"              # Seguridad → Estado de la seguridad: un suceso de aviso o más, ajustes, tokens, 2 pasos


HOME = "home"                      # la carpeta personal (core/storage.HOME: los backends importan este módulo)


def around(root_key: str, rel: str, user_id=None) -> str:
    """Lo que la web sabe de lo que hay en la carpeta ``rel`` de la raíz ``root_key`` (su clave) sin ser sus archivos:
    enlaces y favoritos (las columnas del explorador). Con ``user_id``, lo de esa persona: sus favoritos y todo lo de
    su carpeta personal (la raíz «home» es la de cada uno)."""
    return f"around|{root_key}|{user_id or ''}|{rel}"


def item_around(root_key: str, rel: str, user_id=None) -> None:
    """Han cambiado los enlaces o los favoritos de ``rel``: su carpeta (con ``user_id``, solo para esa persona)."""
    bump(around(root_key, rel.rsplit("/", 1)[0] if "/" in rel else "", user_id))


def recent_of(user_id) -> str:
    """Los recientes de una persona."""
    return f"recent:{user_id}"


def layout_of(user_id) -> str:
    """El explorador de una persona (sus columnas, su orden, sus anchos y su panel): lo cambió ella o la administración."""
    return f"layout:{user_id}"


def activity_of(user_uid: str) -> str:
    """La «Mi actividad» de una persona, por el uid de su cuenta (lo que hizo, lo que se hizo sobre su cuenta, lo de sus
    enlaces): no cambia aunque se renombre."""
    return f"activity:{user_uid}"


def watch_id(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def folder_key(backend, rel: str) -> str:
    """Una carpeta, como la distingue su almacenamiento (la misma desde cualquier raíz o persona que llegue a ella)."""
    return f"folder|{backend.type}|{backend.describe()}|{backend.path_key(rel)}"


def bump(*keys: str) -> None:
    """Algo ha cambiado en ``keys``."""
    global _seq
    with _lock:
        _seq += 1
        for key in keys:
            _last[watch_id(key)] = _seq
            if _shared:
                _untold.add(watch_id(key))
        if len(_last) > MAX_TRACKED:            # olvidar los más viejos: quien los mire se pondrá al día una vez
            for ident, _n in sorted(_last.items(), key=lambda item: item[1])[: len(_last) - MAX_TRACKED]:
                del _last[ident]


def share(on: bool) -> None:
    """Si hay que apuntar lo que cambia para contárselo a otros procesos (:func:`untold`)."""
    global _shared
    with _lock:
        _shared = on
        _untold.clear()


def untold() -> list[str]:
    """Lo que ha cambiado aquí y los demás procesos no saben aún. Al contarlo, :func:`told`."""
    with _lock:
        return sorted(_untold)


def told(ids: list[str]) -> None:
    with _lock:
        _untold.difference_update(ids)


_on_touch: list = []                 # quién más quiere saber de cada escritura (el índice de Buscar)


def on_touch(fn) -> None:
    """``fn(backend, rel)`` tras cada escritura de un almacenamiento (rápido y sin lanzar: va en la escritura)."""
    if fn not in _on_touch:
        _on_touch.append(fn)


def touched(backend, rel: str) -> None:
    """Un backend ha escrito ``rel``: cambian su carpeta y él mismo (si es una carpeta abierta en alguna página)."""
    from .core.backends.base import parent_rel      # noqa: PLC0415 (los backends importan este módulo)
    try:
        bump(folder_key(backend, parent_rel(rel)), folder_key(backend, rel))
        for fn in _on_touch:
            fn(backend, rel)
    except Exception:  # noqa: BLE001 (avisar de un cambio nunca rompe la escritura)
        pass


def version(ids) -> str:
    """La versión de lo que mira una página: el último cambio de cualquiera de sus identificadores."""
    with _lock:
        latest = max((_last.get(ident, 0) for ident in ids), default=0)
    return f"{BOOT}-{latest}"


def scan(backend, rel: str, every: float, ignore=None) -> None:
    """Lo cambiado **fuera** de StorageWeb: si hace más de ``every`` segundos que no se mira esta carpeta (de disco
    local: recorrer una remota cada poco sale caro), compara sus nombres, tamaños y fechas con los de la vez
    anterior y, si cambiaron, cuenta como un cambio. ``ignore(name)``: lo que no cuenta (las subidas a medias, la
    papelera)."""
    if every <= 0 or backend.local_path(rel) is None:
        return
    key = folder_key(backend, rel)
    ident = watch_id(key)
    now = time.monotonic()
    with _lock:
        seen = _scans.get(ident)
        if seen is not None and now - seen[0] < every:
            return
        _scans[ident] = (now, seen[1] if seen else "")      # ya se está mirando: los demás no repiten
    try:
        entries = backend.listdir(rel)
    except Exception:  # noqa: BLE001 (una carpeta que ya no está: lo dirá la página al ponerse al día)
        entries = None
    digest = hashlib.sha256()
    for entry in sorted(entries or [], key=lambda e: e.name):
        if ignore is not None and ignore(entry.name):
            continue
        digest.update(f"{entry.name}\0{entry.is_dir}\0{entry.size}\0{entry.mtime}\n".encode("utf-8", "replace"))
    signature = digest.hexdigest() if entries is not None else "-"
    with _lock:
        if len(_scans) > MAX_TRACKED:
            _scans.clear()
        _scans[ident] = (now, signature)
    if seen is not None and seen[1] and seen[1] != signature:
        bump(key)


def inspect(ids) -> dict:
    """Para el panel DEV: de cada identificador, el número de su último cambio y hace cuántos segundos se miró por
    fuera (``None``: nunca; ``-1``: se mirará en la próxima pregunta), y el último número de todos."""
    now = time.monotonic()

    def scanned(ident):
        if ident not in _scans:
            return None
        ago = now - _scans[ident][0]
        return round(ago, 1) if ago != float("inf") else -1
    with _lock:
        found = {ident: {"seq": _last.get(ident), "scanned_ago": scanned(ident)} for ident in ids}
        return {"boot": BOOT, "seq": _seq, "tracked": len(_last), "ids": found}


def bump_ids(ids) -> None:
    """Para el panel DEV: como si hubiera cambiado lo que miran estos identificadores."""
    global _seq
    with _lock:
        _seq += 1
        for ident in ids:
            _last[ident] = _seq
            if _shared:
                _untold.add(ident)


def rescan(ids) -> None:
    """Para el panel DEV: que la próxima pregunta mire ya por fuera (sin esperar a ``storage.live_scan_seconds``)."""
    with _lock:
        for ident in ids:
            if ident in _scans:
                _scans[ident] = (float("-inf"), _scans[ident][1])


def clear_cache() -> None:
    """Para los tests: empezar de cero."""
    global _seq
    with _lock:
        _seq = 0
        _last.clear()
        _untold.clear()
        _scans.clear()
