"""Descargar como ZIP (ZIP64), en streaming y sin archivos temporales: lo que ya está comprimido se guarda tal cual.
"""
from __future__ import annotations

from collections import deque
import time
from typing import Iterator
import zipfile

from ... import patterns
from ...fsutil import COPY_BLOCK
from .. import backends, storage
from ..safe_paths import PathError




# Ya comprimidos: se guardan tal cual (comprimirlos otra vez solo gasta CPU)
_STORED = {"zip", "gz", "tgz", "bz2", "xz", "zst", "7z", "rar", "jpg", "jpeg", "png", "gif", "webp", "heic", "avif",
           "mp3", "mp4", "m4a", "m4v", "mov", "mkv", "avi", "webm", "ogg", "opus", "flac", "aac", "pdf", "docx",
           "xlsx", "pptx", "odt", "ods", "odp", "epub", "jar", "apk", "whl", "msi", "dmg", "iso"}


class _Pipe:
    """Destino del ZipFile que no admite seek: lo escrito se va sacando por trozos (streaming)."""

    def __init__(self):
        self.parts: deque[bytes] = deque()

    def write(self, data) -> int:
        if data:
            self.parts.append(bytes(data))
        return len(data)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out = b"".join(self.parts)
        self.parts.clear()
        return out


def _walk_files(cfg: dict, root: dict, rel: str, base: str):
    """(ruta en el almacenamiento, nombre dentro del ZIP, mtime) de cada archivo bajo ``rel``, como se ven en la
    web (sin lo oculto para todos ni, si la web los oculta, los que empiezan por punto)."""
    hidden = patterns.of(cfg)
    show_dot = cfg["storage"]["show_dotfiles"]
    entry = root["backend"].stat(rel) if rel else None  # la raíz de la carpeta de StorageWeb no tiene entrada
    if rel and entry is None:
        return
    if entry is not None and not entry.is_dir:
        yield rel, base, entry.mtime
        return
    yield None, base + "/", entry.mtime if entry else 0  # la carpeta, también vacía
    pending = [(rel, base)]
    while pending:
        dir_rel, dir_base = pending.pop()
        try:
            children = storage.list_directory(root, dir_rel, show_dot, hidden=hidden)
        except (PathError, OSError, backends.BackendError):
            continue  # una carpeta que ya no está o no se puede leer: el resto del ZIP sigue
        for child in children:
            arc = f"{dir_base}/{child['name']}"
            if child["is_dir"]:
                yield None, arc + "/", child["mtime"]
                pending.append((child["rel"], arc))
            else:
                yield child["rel"], arc, child["mtime"]


def zip_stream(cfg: dict, items: list[tuple[dict, str]]) -> Iterator[bytes]:
    """El ZIP de esos elementos (archivos o carpetas enteras), generado mientras se descarga: sin archivo
    temporal y sin límite de tamaño (ZIP64). ``items``: (carpeta de StorageWeb, ruta)."""
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", allowZip64=True) as zf:
        used: set[str] = set()
        for root, rel in items:
            base = backends.name_of(rel) or str(root.get("label") or root["address"])
            name, n = base, 1
            while name in used:  # dos elementos con el mismo nombre (de carpetas distintas)
                n += 1
                name = f"{base} ({n})"
            used.add(name)
            for src_rel, arc, mtime in _walk_files(cfg, root, rel, name):
                date = time.localtime(mtime or time.time())[:6]
                info = zipfile.ZipInfo(arc, date_time=date if date[0] >= 1980 else (1980, 1, 1, 0, 0, 0))
                if src_rel is None:
                    info.external_attr = 0o40755 << 16 | 0x10
                    zf.writestr(info, b"")
                else:
                    ext = arc.rsplit(".", 1)[-1].lower() if "." in arc else ""
                    info.compress_type = zipfile.ZIP_STORED if ext in _STORED else zipfile.ZIP_DEFLATED
                    info.external_attr = 0o644 << 16
                    src, _size, _mtime = root["backend"].open(src_rel)
                    try:
                        with zf.open(info, "w", force_zip64=True) as dst:
                            while True:
                                chunk = src.read(COPY_BLOCK)
                                if not chunk:
                                    break
                                dst.write(chunk)
                                if len(pipe.parts) > 4:
                                    yield pipe.take()
                    finally:
                        src.close()
                yield pipe.take()
    yield pipe.take()


def zip_name(items: list[tuple[dict, str]]) -> str:
    """«informe.zip» para un solo elemento; «StorageWeb-AAAAMMDD-HHMM.zip» para varios."""
    if len(items) == 1:
        root, rel = items[0]
        return f"{backends.name_of(rel) or root.get('label') or root['address']}.zip"
    return time.strftime("StorageWeb-%Y%m%d-%H%M.zip")
