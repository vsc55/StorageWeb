"""Escribir ficheros de StorageWeb (claves, listas, imágenes, miniaturas) sin dejar nunca uno a medias ni con permisos de
más. Sin dependencias."""
from __future__ import annotations

import os
import threading
from pathlib import Path

MB = 1024 * 1024
COPY_BLOCK = 1 * MB          # lo que se lee (y se escribe) de una vez al copiar un archivo o calcular su huella

_durable = True              # ``durability``: esperar a que lo que se guarda esté en el disco (ADR 0027)


def configure(durability: str) -> None:
    """``full``: lo que se confirma aguanta un corte de luz. ``normal``: no se espera al disco; se gana velocidad y, en
    un corte, se puede perder lo último."""
    global _durable
    _durable = durability != "normal"


def durable() -> bool:
    return _durable


def sync_file(path: Path) -> None:
    """Espera a que el contenido de ``path`` esté en el disco, no solo en la memoria del sistema."""
    if not _durable:
        return
    with open(path, "rb+") as file:        # Windows solo deja con permiso de escritura
        os.fsync(file.fileno())


def sync_folder(path: Path) -> None:
    """Lo mismo con los nombres de una carpeta (lo que se acaba de crear, mover o renombrar en ella). En Windows no hace
    falta: NTFS los lleva en su diario. Un disco de red que no lo admite se deja como está."""
    if not _durable or os.name == "nt":
        return
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write(path: Path, data: bytes | str) -> None:
    """Escribe ``path`` entero de una vez: en un temporal de la misma carpeta (único por proceso e hilo) y luego
    ``os.replace``, así quien lo lea a la vez ve el anterior o el nuevo, nunca medio."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    if isinstance(data, str):
        tmp.write_text(data, encoding="utf-8")
    else:
        tmp.write_bytes(data)
    sync_file(tmp)
    os.replace(tmp, path)
    sync_folder(path.parent)


def write_private(path: Path, text: str, *, exclusive: bool = True) -> None:
    """Un fichero que solo puede leer el usuario del servicio (0600): una clave. ``exclusive``: solo si no existe
    (``FileExistsError`` si otro proceso lo acaba de crear); si no, lo sustituye de una vez."""
    path = Path(path)
    if exclusive:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        sync_file(path)
        sync_folder(path.parent)
        return
    tmp = path.with_name(f".{path.name}.nuevo")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    sync_file(tmp)
    os.replace(tmp, path)
    sync_folder(path.parent)
