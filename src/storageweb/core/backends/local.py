"""Almacenamiento en el disco del servidor (también lo montado en él: NFS, SMB/CIFS, rclone…)."""
from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path

from ...fsutil import sync_file, sync_folder
from . import leftovers
from ..safe_paths import UPLOAD_TMP_PREFIX, PathError, resolve_entry, resolve_inside
from .base import Backend, Entry, clean_rel, join_rel, name_of, parent_rel


def _is_link(item: os.DirEntry) -> bool:
    """Un enlace simbólico o un *junction* de Windows (creados fuera de StorageWeb)."""
    return item.is_symlink() or item.is_junction()


class LocalBackend(Backend):
    """Una carpeta del disco del servidor. ``base``: la raíz, de la que nada puede salir: ni con ``..`` ni por un
    enlace simbólico, que se sigue solo si acaba dentro."""

    type = "local"

    def __init__(self, base: Path, staging: Path):
        super().__init__(staging)
        self.base = Path(base)

    def describe(self) -> str:
        return str(self.base)

    def _path(self, rel: str) -> Path:
        return resolve_inside(self.base, clean_rel(rel))  # sigue symlinks pero sin salir de la raíz

    def place_key(self, rel: str) -> str:
        path = os.path.normcase(self._path(rel))
        return f"{self.type}|{path.replace(os.sep, '/').rstrip('/')}"

    def place_inside(self, key: str, inner: str) -> str:
        return f"{key}/{os.path.normcase(inner).replace(os.sep, '/')}".rstrip("/")

    def local_path(self, rel: str) -> Path | None:
        return self._path(rel)

    def stat(self, rel: str) -> Entry | None:
        path = self._path(rel)
        try:
            st = path.stat()
        except (FileNotFoundError, NotADirectoryError):
            return None
        return Entry(path.name, path.is_dir(), 0 if path.is_dir() else st.st_size, st.st_mtime)

    def listdir_ids(self, rel: str) -> list[Entry]:
        return self.listdir(rel, with_ids=True)

    def listdir(self, rel: str, with_ids: bool = False) -> list[Entry]:
        """Lo que hay en la carpeta, sin lo que se está subiendo, los enlaces que salen de la raíz ni lo que no se
        puede consultar. ``with_ids``: que traiga siempre el identificador del archivo, aunque cueste una llamada más
        (Windows)."""
        return [entry for entry, _is_link in self._scan(self._path(rel), rel, with_ids)]

    def each(self, rel: str) -> Iterator[Entry]:
        return (entry for entry, _is_link in self._scan(self._path(rel), rel))

    def walk(self, rel: str, keep: Callable[[str, Entry], bool]) -> Iterator[tuple[str, Entry]]:
        """``(ruta, Entry)`` de lo que hay en la carpeta y en las de dentro, siempre en el mismo orden; lo que ``keep``
        no quiere, fuera con todo lo suyo. Solo se resuelven la carpeta pedida y los enlaces: una subcarpeta que no es
        un enlace, leída de una que está dentro de la raíz, también lo está, y resolver cada una es lo que más tarda."""
        pending = [(self._path(rel), clean_rel(rel))]
        while pending:
            folder, folder_rel = pending.pop()
            for entry, is_link in sorted(self._scan(folder, folder_rel), key=lambda found: found[0].name):
                child_rel = join_rel(folder_rel, entry.name)
                if not keep(child_rel, entry):
                    continue
                yield child_rel, entry
                if entry.is_dir:
                    pending.append((self._path(child_rel) if is_link else folder / entry.name, child_rel))

    def _scan(self, folder: Path, rel: str, with_ids: bool = False) -> Iterator[tuple[Entry, bool]]:
        """Lo de ``folder`` (``rel``, ya resuelta) que se puede enseñar, y si cada cosa es un enlace."""
        with os.scandir(folder) as it:
            for item in it:
                if item.name.startswith(UPLOAD_TMP_PREFIX):
                    continue
                is_link = _is_link(item)
                if is_link and self._leads_outside(item, rel):
                    continue
                try:
                    is_dir = item.is_dir()
                    st = item.stat()
                except OSError:
                    continue
                # El inodo (en Windows, el índice del archivo en NTFS): sigue igual al mover o renombrar dentro del
                # mismo disco. Al listar solo lo da POSIX; en Windows cuesta una llamada más, solo con ``with_ids``
                inode = st.st_ino or (item.inode() if with_ids else 0)
                yield Entry(item.name, is_dir, 0 if is_dir else st.st_size, st.st_mtime,
                            storage_id=f"{st.st_dev}:{inode}" if inode else ""), is_link

    def _leads_outside(self, item: os.DirEntry, rel: str) -> bool:
        """Un enlace que lleva fuera de la raíz: no se lista. No se podría abrir (:func:`resolve_inside`), y una carpeta
        que no se puede leer cortaba a medias el ZIP de la carpeta que la contiene."""
        try:
            self._path(join_rel(rel, item.name))
        except (PathError, OSError):
            return True
        return False

    def open(self, rel: str):
        path = self._path(rel)
        if not path.is_file():
            raise FileNotFoundError(rel)
        st = path.stat()
        return open(path, "rb"), st.st_size, st.st_mtime

    def mkdir(self, rel: str) -> None:
        path = self._path(rel)
        path.mkdir()
        sync_folder(path.parent)

    def _move(self, rel: str, new_rel: str, entry: Entry) -> None:
        src = resolve_entry(self.base, rel)  # el último elemento puede ser un symlink: se mueve el enlace
        dst = resolve_inside(self.base, parent_rel(new_rel)) / name_of(new_rel)
        src.rename(dst)
        sync_folder(dst.parent)
        if src.parent != dst.parent:
            sync_folder(src.parent)

    def _replace(self, rel: str, new_rel: str) -> None:
        src, dst = resolve_entry(self.base, rel), self._path(new_rel)
        os.replace(src, dst)
        sync_folder(dst.parent)
        if src.parent != dst.parent:
            sync_folder(src.parent)

    def delete(self, rel: str) -> None:
        entry = resolve_entry(self.base, clean_rel(rel))
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()

    def store(self, local: Path, rel: str) -> None:
        target = self._path(rel)
        sync_file(local)                    # primero lo de dentro y después el nombre: un corte no deja uno vacío
        os.replace(local, target)           # misma carpeta (ver staging_dir): renombrado atómico
        sync_folder(target.parent)

    def staging_dir(self, dir_rel: str) -> Path:
        # Las partes se reciben junto al destino: al terminar, un renombrado atómico en el mismo disco
        folder = self._path(dir_rel)
        leftovers.note(self.staging, folder)
        return folder

    def free_space(self, dir_rel: str) -> int | None:
        try:
            return shutil.disk_usage(self._path(dir_rel)).free
        except OSError:
            return None

    def space(self, dir_rel: str = "") -> dict | None:
        try:
            usage = shutil.disk_usage(self._path(dir_rel))
        except OSError:
            return None
        return {"total": usage.total, "free": usage.free}

    def root_exists(self) -> bool:
        return self.base.exists()

    def ensure_root(self, is_home: bool = False) -> None:
        self.base.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.base, 0o750 if is_home else 0o770)
        except OSError:
            pass

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"LocalBackend({self.base})"
