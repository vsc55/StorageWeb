"""Los archivos a medio recibir que deja un servidor que se corta (``.sw-upload-….part``), en el disco del servidor.

Cada archivo se prepara en su carpeta de destino, para ponerlo en su sitio de una vez. Buscarlos después por todas las
carpetas sería recorrer el disco entero: se apunta en qué carpetas se ha preparado alguno (una vez cada una mientras el
servidor está en marcha) y se miran solo esas."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections.abc import Collection
from pathlib import Path

from ...fsutil import atomic_write
from ..safe_paths import UPLOAD_TMP_PREFIX

JOURNAL = "folders.jsonl"                # en <data_dir>/uploads: una ruta por línea
_NAME = re.compile(re.escape(UPLOAD_TMP_PREFIX) + r"([0-9a-f]{16}|[0-9a-f]{32})\.part")      # temp_name y las subidas

_log = logging.getLogger(__name__)
_lock = threading.Lock()
_noted: set[tuple[str, str]] = set()
_started_ts = time.time()                # lo que se toque desde ahora es de este servidor
ABANDONED_SECONDS = 3600                 # y lo de hace menos puede ser de otro que comparte la carpeta


def note(staging: Path, folder: Path) -> None:
    """En ``folder`` se va a preparar un archivo."""
    key = (str(staging), str(folder))
    with _lock:
        if key in _noted:
            return
        staging.mkdir(parents=True, exist_ok=True)
        with open(staging / JOURNAL, "a", encoding="utf-8") as file:
            file.write(json.dumps(str(folder)) + "\n")
        _noted.add(key)


def clean(staging: Path, keep: Collection[str]) -> int:
    """Borra los que dejó el servidor de antes, salvo los de las subidas que se pueden seguir (``keep``: sus
    identificadores). Devuelve cuántos."""
    folders = {str(staging), *_folders(staging)}
    pending, removed = set(), 0
    for folder in sorted(folders):
        gone, left = _clean_folder(folder, keep)
        removed += gone
        if left:
            pending.add(folder)
    with _lock:                           # lo que se apunte mientras tanto no se pierde
        mine = {folder for where, folder in _noted if where == str(staging)}
        lines = [json.dumps(folder) for folder in sorted((pending | mine) - {str(staging)})]
        if lines or (staging / JOURNAL).exists():
            atomic_write(staging / JOURNAL, "".join(f"{line}\n" for line in lines))
    if removed:
        _log.info("Unfinished files of an interrupted server removed: %s", removed)
    return removed


def _folders(staging: Path) -> set[str]:
    try:
        text = (staging / JOURNAL).read_text(encoding="utf-8")
    except OSError:
        return set()
    found = set()
    for line in text.splitlines():
        try:
            found.add(str(json.loads(line)))
        except ValueError:                # la última línea, si el corte la dejó a medias
            continue
    return found


def _clean_folder(folder: str, keep: Collection[str]) -> tuple[int, bool]:
    """Cuántos se borran de ``folder`` y si hay que volver a mirarla otro día."""
    removed, left = 0, False
    try:
        items = [item for item in os.scandir(folder) if _NAME.fullmatch(item.name)]
    except FileNotFoundError:
        return 0, False
    except OSError:                       # un disco que ahora no está
        return 0, True
    for item in items:
        try:
            if not item.is_file(follow_symlinks=False):
                continue
            recent = item.stat(follow_symlinks=False).st_mtime >= min(_started_ts, time.time() - ABANDONED_SECONDS)
            if recent or _NAME.fullmatch(item.name).group(1) in keep:
                left = True
                continue
            os.unlink(item.path)
            removed += 1
        except OSError:
            left = True
    return removed, left
