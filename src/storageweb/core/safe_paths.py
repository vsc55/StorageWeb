"""Rutas y nombres seguros, independientes del framework web: los nombres internos de StorageWeb (subidas a medias,
la papelera), lo que Windows no acepta en un nombre, limpiar un nombre de archivo y resolver una ruta dentro de una
carpeta sin salir de ella (ni por un enlace). El límite de intentos de inicio de sesión es ``core/throttle.py``."""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

from ..i18n import _
from ..settings.errors import UserError

UPLOAD_TMP_PREFIX = ".sw-upload-"
# La papelera de cada carpeta de StorageWeb (core/trash/): nunca se lista ni se puede abrir, crear ni renombrar
# (storage.is_hidden la trata como oculta para todos)
TRASH_DIR = ".sw-trash"
IS_WINDOWS = os.name == "nt"


def is_internal_name(name: str) -> bool:
    """Un nombre que usa StorageWeb para sí: una subida a medias (``.sw-upload-…``) o la papelera (``.sw-trash``).
    No sale en ningún listado y no se puede usar. Sin mirar mayúsculas: en Windows y SMB «.SW-TRASH» o
    «.SW-UPLOAD-x.part» abren los de verdad."""
    folded = name.casefold()
    return folded.startswith(UPLOAD_TMP_PREFIX) or folded == TRASH_DIR

_INVALID_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                 *(f"LPT{i}" for i in range(1, 10))}


class PathError(Exception):
    """Ruta fuera de la raíz permitida o no válida."""


class NameNotAllowed(UserError):
    """Un nombre de archivo o de carpeta que no se puede usar: no vale, lo reserva Windows o está oculto para todos."""


# Lo que Windows trata como especial en un nombre (como os.path.isreserved de Python 3.13): un nombre que acaba en
# punto o espacio (Windows los quita: «secreto.md.» abre «secreto.md»), «:» (flujos de NTFS: «secreto.md::$DATA»
# abre el contenido), comodines y los dispositivos (CON, NUL…, también con extensión: «con.txt»)
_WIN_SPECIAL_CHARS = re.compile(r'[\x00-\x1f:*?"<>|]')
_WIN_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
                *(f"{port}{n}" for port in ("COM", "LPT") for n in (*"0123456789", "\u00b9", "\u00b2", "\u00b3"))}
_SHORT_NAME = re.compile(r"~\d")


def windows_reserved(name: str) -> bool:
    """``True`` si ``name`` (un nombre, sin barras) no es lo que parece en Windows: abriría otro archivo, un flujo
    de NTFS o un dispositivo. Esas rutas se rechazan en el disco de un servidor Windows y en SMB, porque se saltarían
    los «ocultos para todos» (``storage.hidden_patterns``) o dejarían colgada la petición (``CON``)."""
    if not name or name in (".", ".."):
        return False
    if name[-1] in ". " or _WIN_SPECIAL_CHARS.search(name):
        return True
    return name.split(".")[0].rstrip(" ").upper() in _WIN_DEVICES


# Un nombre corto 8.3 como los que genera Windows: hasta 6 caracteres, «~», un número y hasta 3 de extensión
_SHORT_SHAPE = re.compile(r"^[^.~]{1,6}~\d{1,6}(\.[^.]{1,3})?$")


def check_short_names(parts) -> None:
    """:class:`PathError` si algún trozo parece un nombre corto 8.3 (``SW-TRA~1``, ``INFORM~1.PDF``). En un servidor
    Windows remoto (SMB, ``windows_server``) abriría el nombre largo sin que lo vean ``storage.hidden_patterns`` ni la
    papelera, y no se puede comprobar como en el disco local (:func:`resolve_inside`): se rechaza. Un archivo que de
    verdad se llame así no se puede abrir desde StorageWeb en esos almacenamientos."""
    for part in parts:
        if _SHORT_SHAPE.match(part):
            raise PathError(part)


def check_windows_parts(parts) -> None:
    """:class:`PathError` si algún trozo de la ruta es un nombre especial de Windows (:func:`windows_reserved`)."""
    for part in parts:
        if windows_reserved(part):
            raise PathError(part)


def safe_filename(name: str) -> str:
    """Sanea un nombre de archivo/carpeta conservando acentos y espacios;
    :class:`NameNotAllowed` si no queda ninguno."""
    name = unicodedata.normalize("NFC", name or "")
    name = name.replace("\\", "/").split("/")[-1]
    name = _INVALID_CHARS.sub("_", name).strip().rstrip(". ")
    if name in ("", ".", "..") or is_internal_name(name):
        raise NameNotAllowed(_("Invalid file name"))
    if IS_WINDOWS and name.split(".")[0].upper() in _WIN_RESERVED:
        raise NameNotAllowed(_("Reserved name on Windows"))
    if len(name.encode("utf-8")) > 255:
        stem, dot, ext = name.rpartition(".")
        if not dot or len(ext) > 16:
            stem, ext = name, ""
        budget = 255 - len(ext.encode("utf-8")) - (1 if ext else 0)
        stem = stem.encode("utf-8")[:budget].decode("utf-8", "ignore")
        name = f"{stem}.{ext}" if ext else stem
    return name


def safe_username_for_path(username: str) -> str:
    """Nombre de usuario apto para usarse como nombre de carpeta; :class:`NameNotAllowed` si no queda ninguno."""
    cleaned = re.sub(r"[^A-Za-z0-9._@-]", "_", unicodedata.normalize("NFC", username.lower()))
    cleaned = cleaned.strip(".")
    if not cleaned:
        raise NameNotAllowed(_("Invalid user name for a folder"))
    return cleaned


def resolve_inside(base: Path, rel: str) -> Path:
    """Devuelve base/rel garantizando que no escapa de base (incluidos symlinks)."""
    base = base.resolve()
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise PathError(rel)
    if IS_WINDOWS:
        check_windows_parts(parts)
    target = base.joinpath(*parts).resolve() if parts else base
    if target != base and base not in target.parents:
        raise PathError(rel)
    if IS_WINDOWS and any(_SHORT_NAME.search(p) for p in parts) and target != base:
        # Un nombre corto de 8.3 («SECRET~1.MD») abre el largo («secreto.md») sin que lo vea storage.hidden_patterns: solo
        # vale si es el nombre de verdad
        real = target.relative_to(base).parts
        if [p.casefold() for p in real] != [p.casefold() for p in parts]:
            raise PathError(rel)
    return target


def resolve_entry(base: Path, rel: str) -> Path:
    """Como resolve_inside pero sin seguir el symlink del último elemento (borrar/renombrar)."""
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or parts[-1] == "..":
        raise PathError(rel)
    if IS_WINDOWS:
        check_windows_parts(parts)
    entry = resolve_inside(base, "/".join(parts[:-1])) / parts[-1]
    if not (entry.exists() or entry.is_symlink()):
        raise PathError(rel)
    return entry
