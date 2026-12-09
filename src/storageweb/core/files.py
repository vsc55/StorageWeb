"""Operaciones sobre varios archivos: lo que acompaña a una ruta que cambia (favoritos, enlaces, recientes), recibir un
archivo subido, mover y copiar, descargar como ZIP y buscar por nombre. Las columnas del explorador son ``browse.py``.

Funcionan sobre cualquier almacenamiento (disco, S3, SMB…) a través de los backends de cada carpeta, y
respetan lo oculto para todos (``storage.hidden``). Los permisos los comprueba quien llama (la web).
"""
from __future__ import annotations

import time
import zipfile
from collections import deque
from typing import Iterator

from .. import patterns
from . import audit
from ..text import fold
from ..i18n import _, format_size
from . import backends, favorites, links, quota, recent, storage
from .security import PathError, safe_filename

CHUNK = 1024 * 1024


class FilesError(Exception):
    """Algo que no se puede hacer con un elemento concreto (el mensaje es para el usuario)."""


# --------------------------------------------------------------------------- lo que va por ruta

def path_moved(conn, user, src_root: str, rel: str, dst_root: str, new_rel: str) -> None:
    """Algo se movió o se renombró (web o WebDAV): los favoritos, los enlaces para compartir y «Recientes» que lo
    señalaban (también lo de dentro) lo siguen."""
    favorites.moved(conn, user, src_root, rel, dst_root, new_rel)
    links.moved(conn, user, src_root, rel, dst_root, new_rel)
    recent.moved(conn, user, src_root, rel, dst_root, new_rel)


def leave_shortcut(conn, cfg: dict, user, root: dict, rel: str, target: dict, target_rel: str) -> str | None:
    """En el sitio de ``rel`` (que se acaba de quitar), un acceso directo de Windows (``<nombre>.url``) que abre en
    StorageWeb la carpeta de ``target_rel`` con él elegido: «Quedarme con una» de los duplicados. Necesita la dirección
    pública (``network.public_url``) y poder subir ahí (y su cuota); si no, no se deja nada (``None``)."""
    from urllib.parse import quote, urlencode  # noqa: PLC0415
    from .permissions import effective_for_root, permissions_for  # noqa: PLC0415
    base = str(cfg.get("network", {}).get("public_url") or "").rstrip("/")
    if not base or "upload" not in effective_for_root(permissions_for(user, cfg), root):
        return None
    folder, name = backends.parent_rel(target_rel), backends.name_of(target_rel)
    url = f"{base}/f/{quote(target['name'])}/{quote(folder)}?{urlencode({'focus': name})}"
    body = ("[InternetShortcut]" + chr(13) + chr(10) + f"URL={url}" + chr(13) + chr(10)).encode()
    backend, dir_rel = root["backend"], backends.parent_rel(rel)
    new_rel = backend.unique_rel(dir_rel, safe_filename(backends.name_of(rel) + ".url"))
    if storage.is_hidden(cfg, new_rel, False):
        return None
    try:
        quota.check(root, cfg, len(body))
    except quota.QuotaExceeded:
        return None
    staging = backend.staging_file(dir_rel)
    try:
        staging.write_bytes(body)
        backend.store(staging, new_rel)
    finally:
        staging.unlink(missing_ok=True)
    quota.record(root, len(body))
    audit.log(conn, "upload", f"{root['name']}:/{new_rel}", username=user["username"], detail="shortcut")
    return new_rel


def path_deleted(conn, user, root: str, rel: str) -> None:
    """Algo se eliminó para siempre: fuera sus favoritos, sus enlaces para compartir y de «Recientes» (también lo de
    dentro)."""
    favorites.deleted(conn, user, root, rel)
    links.deleted(conn, user, root, rel)
    recent.deleted(conn, user, root, rel)


# --------------------------------------------------------------------------- recibir un archivo subido

class UploadRefused(FilesError):
    """Un archivo subido que no se guarda. ``reason``: ``name`` (nombre no válido u oculto), ``too_large``,
    ``quota`` o ``write`` (error al escribir: la excepción original va en ``__cause__``); ``name``: el nombre
    limpio (o el recibido, si no valía); ``size``: lo que ocupa (0 si no se llegó a saber)."""

    def __init__(self, message: str, reason: str, name: str, size: int = 0):
        super().__init__(message)
        self.message, self.reason, self.name, self.size = message, reason, name, size


def receive(cfg: dict, root: dict, rel: str, filename: str, save, max_bytes: int = 0) -> tuple[str, int]:
    """Guarda en la carpeta ``rel`` de ``root`` un archivo subido en un formulario (el explorador, el buzón de un
    enlace): ``save(ruta)`` lo escribe en un temporal local; se comprueban el nombre (``storage.hidden``), el tamaño
    (``max_bytes``, 0 = sin límite) y la cuota, y se guarda **sin sobrescribir** (``nombre (1).ext``). Devuelve
    ``(ruta final, tamaño)``; :class:`UploadRefused` si no se guarda (el temporal se borra siempre). Quien llama
    apunta lo guardado (``quota.record``, auditoría)."""
    try:
        name = safe_filename(filename)
        storage.check_visible_name(cfg, backends.join_rel(rel, name))
    except ValueError as exc:
        raise UploadRefused(str(exc), "name", filename) from exc
    backend = root["backend"]
    tmp = backend.staging_file(rel)
    size = 0
    try:
        save(tmp)
        size = tmp.stat().st_size
        if max_bytes and size > max_bytes:
            raise UploadRefused(_("It is larger than %(size)s.", size=format_size(max_bytes)), "too_large", name, size)
        quota.check(root, cfg, size)
        final = backend.unique_rel(rel, name)
        backend.store(tmp, final)
    except UploadRefused:
        tmp.unlink(missing_ok=True)
        raise
    except quota.QuotaExceeded as exc:
        tmp.unlink(missing_ok=True)
        raise UploadRefused(exc.message, "quota", name, size) from exc
    except (OSError, backends.BackendError) as exc:
        tmp.unlink(missing_ok=True)
        raise UploadRefused(backends.error_text(exc), "write", name, size) from exc
    return final, size


# --------------------------------------------------------------------------- mover y copiar

CONFLICTS = ("fail", "replace", "keep", "skip")    # si ya hay algo con ese nombre en el destino


def transfer(cfg: dict, src_root: dict, rel: str, dst_root: dict, dst_dir: str, *, move: bool,
             on_conflict: str = "fail", replaced=None) -> str | None:
    """Mueve o copia ``rel`` (archivo o carpeta) dentro de la carpeta ``dst_dir`` de ``dst_root``, con el mismo
    nombre. Si ya hay algo con ese nombre (``on_conflict``): ``fail`` (de serie) = :class:`FilesError`; ``keep`` =
    conservar los dos, con otro nombre («informe (1).pdf»); ``skip`` = no hacer nada (``None``); ``replace`` = lo
    que había se quita antes con ``replaced(ruta)`` (a la papelera: lo hace quien llama) — nunca él mismo. Devuelve
    la ruta nueva."""
    rel = backends.clean_rel(rel)
    dst_dir = backends.clean_rel(dst_dir)
    if not rel:
        raise FilesError(_("A whole folder of StorageWeb cannot be moved or copied."))
    name = backends.name_of(rel)
    dst_rel = backends.join_rel(dst_dir, name)
    same = src_root["name"] == dst_root["name"]
    if storage.is_hidden(cfg, rel) or src_root["backend"].stat(rel) is None:
        raise FilesError(_("«%(name)s» no longer exists.", name=name))
    storage.check_visible_name(cfg, dst_rel)  # ValueError si el destino estaría oculto
    if same and move and backends.parent_rel(rel) == dst_dir:
        raise FilesError(_("«%(name)s» is already in that folder.", name=name))
    if same and (dst_dir == rel or dst_dir.startswith(rel + "/")):
        raise FilesError(_("«%(name)s» cannot be moved or copied into itself.", name=name))
    if not dst_root["backend"].is_dir(dst_dir):
        raise FilesError(_("The destination folder does not exist."))
    if dst_root["backend"].stat(dst_rel) is not None:
        itself = same and dst_rel == rel                # copiarlo en su misma carpeta: chocaría consigo mismo
        if on_conflict == "skip":
            return None
        if on_conflict == "keep" or (on_conflict == "replace" and itself):
            dst_rel = dst_root["backend"].unique_rel(dst_dir, name)
        elif on_conflict == "replace" and replaced is not None:
            replaced(dst_rel)
        else:
            raise FilesError(_("«%(name)s» already exists in the destination folder.", name=name))
    if move:
        storage.check_nothing_hidden_inside(cfg, src_root["backend"], rel)   # ValueError, como el destino oculto
    try:
        if move and same:
            src_root["backend"].move(rel, dst_rel)
        else:
            # Al copiar, lo oculto para todos se queda fuera (en otro sitio podría dejar de estarlo); al mover entre
            # carpetas se lleva todo (lo que depende de la ruta ya se ha descartado arriba)
            backends.copy_between(src_root["backend"], rel, dst_root["backend"], dst_rel,
                                  skip=None if move else patterns.of(cfg))
            if move:
                src_root["backend"].delete(rel)
    except FileExistsError as exc:
        raise FilesError(_("«%(name)s» already exists in the destination folder.", name=name)) from exc
    except (backends.BackendError, OSError) as exc:
        reason = exc.message if isinstance(exc, backends.BackendError) else (exc.strerror or str(exc))
        message = (_("Could not move «%(name)s»: %(error)s", name=name, error=reason) if move
                   else _("Could not copy «%(name)s»: %(error)s", name=name, error=reason))
        raise FilesError(message) from exc
    return dst_rel


def conflicts(cfg: dict, src_root: dict, items: list[str], dst_root: dict, dst_dir: str) -> list[dict]:
    """Lo de ``items`` que ya tiene uno con su nombre en ``dst_dir`` (antes de copiar o mover, para preguntar qué
    hacer): ``{item, name, is_dir, itself, size, mtime, dst_is_dir, dst_size, dst_mtime}`` (``itself``: copiarlo en
    su misma carpeta, chocaría consigo mismo). Lo que ya no existe o no vale se deja: la tarea lo dirá."""
    out = []
    dst_dir = backends.clean_rel(dst_dir)
    for raw in items:
        try:
            rel = backends.clean_rel(raw)
        except PathError:
            continue
        name = backends.name_of(rel)
        dst_rel = backends.join_rel(dst_dir, name)
        if not rel or storage.is_hidden(cfg, dst_rel):
            continue
        try:
            there, here = dst_root["backend"].stat(dst_rel), src_root["backend"].stat(rel)
        except (backends.BackendError, PathError, OSError):
            continue
        if there is None or here is None:
            continue
        out.append({"item": rel, "name": name, "is_dir": here.is_dir, "size": here.size, "mtime": here.mtime,
                    "itself": src_root["name"] == dst_root["name"] and dst_rel == rel,
                    "dst_is_dir": there.is_dir, "dst_size": there.size, "dst_mtime": there.mtime})
    return out


def transfer_item(conn, cfg: dict, user, src_root: dict, raw: str, dst_root: dict, dst_dir: str, *, move: bool,
                  ip: str | None = None, on_conflict: str = "fail", note_recent: bool = False) -> str | None:
    """Un elemento de «Mover a…» o «Copiar a…» (la web, y las tareas en segundo plano de ``core/jobs.py``): la cuota
    del destino, :func:`transfer`, los favoritos y enlaces que lo siguen, el uso de la cuota y la auditoría. Devuelve
    la ruta nueva (``None``: omitido porque ya había uno, ``on_conflict="skip"``); :class:`FilesError` (con el
    nombre) si ese no se puede. Con ``replace``, lo que había en el destino va a la papelera (``trash.discard``,
    también su auditoría). ``note_recent``: la copia entra en *Recientes* de quien la hizo (desde la web, no un
    programa con un token). Los permisos los comprueba quien llama (reemplazar pide además borrar en el destino)."""
    action = "move" if move else "copy"
    name = backends.name_of(str(raw or ""))
    try:
        rel = backends.clean_rel(raw)
    except PathError as exc:
        raise FilesError(_("Invalid path: %(path)s", path=raw)) from exc
    from . import integrity  # noqa: PLC0415 (integrity importa core)
    try:                                       # lo bloqueado por Integridad no se mueve ni se copia (ni lo de dentro)
        integrity.refuse(conn, cfg, user, src_root, rel, folder=True, attempt="move" if move else "copy", ip=ip)
    except integrity.Blocked as exc:
        raise FilesError(exc.message) from exc
    size = 0
    try:
        size = 0 if move and src_root["name"] == dst_root["name"] else quota.size_of(src_root["backend"], rel)
        quota.check(dst_root, cfg, size)  # mover dentro de la misma carpeta no ocupa más

        def replaced(old: str) -> None:
            from .trash import deleting  # noqa: PLC0415 (la papelera importa este módulo)
            deleting.discard(conn, cfg, dst_root, old, user)
            audit.log(conn, "delete", f"{dst_root['name']}:/{old}", username=user["username"], ip=ip,
                      detail=f"replaced:{action}")
        new_rel = transfer(cfg, src_root, rel, dst_root, dst_dir, move=move, on_conflict=on_conflict,
                           replaced=replaced)
        if new_rel is None:
            return None
    except quota.QuotaExceeded as exc:
        audit.log(conn, "quota_exceeded", f"{dst_root['name']}:/{backends.join_rel(dst_dir, name)}",
                  username=user["username"], ip=ip, detail=f"{action}:{size}")
        raise FilesError(f"{name}: {exc.message}") from exc
    except (PathError, FileNotFoundError) as exc:
        # Otra persona lo movió o lo borró entre mirarlo y moverlo (el disco lo dice con PathError)
        raise FilesError(_("«%(name)s» no longer exists.", name=name)) from exc
    except ValueError as exc:
        raise FilesError(str(exc)) from exc
    except backends.BackendError as exc:
        raise FilesError(f"{name}: {exc}") from exc
    if move:
        path_moved(conn, user, src_root["name"], rel, dst_root["name"], new_rel)
    if size:
        quota.record(dst_root, size)
        if move:
            quota.record(src_root, -size)
    if move:                               # «move»: donde estaba, y a dónde fue en el detalle
        audit.log(conn, "move", f"{src_root['name']}:/{rel}", username=user["username"], ip=ip,
                  detail=f"{dst_root['name']}:/{new_rel}")
    else:                                  # «copy»: el archivo nuevo, y de dónde viene en el detalle
        audit.log(conn, "copy", f"{dst_root['name']}:/{new_rel}", username=user["username"], ip=ip,
                  detail=f"{src_root['name']}:/{rel}")
        if note_recent and not dst_root["backend"].is_dir(new_rel):        # (una carpeta copiada, no)
            recent.note(conn, user, dst_root["name"], new_rel, "copy")
    return new_rel


# --------------------------------------------------------------------------- ZIP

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
    show_dot = cfg["storage"]["show_hidden"]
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
                yield None, arc + "/", child["ts"]
                pending.append((child["rel"], arc))
            else:
                yield child["rel"], arc, child["ts"]


def zip_stream(cfg: dict, items: list[tuple[dict, str]]) -> Iterator[bytes]:
    """El ZIP de esos elementos (archivos o carpetas enteras), generado mientras se descarga: sin archivo
    temporal y sin límite de tamaño (ZIP64). ``items``: (carpeta de StorageWeb, ruta)."""
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", allowZip64=True) as zf:
        used: set[str] = set()
        for root, rel in items:
            base = backends.name_of(rel) or str(root.get("label") or root["name"])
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
                                chunk = src.read(CHUNK)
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
        return f"{backends.name_of(rel) or root.get('label') or root['name']}.zip"
    return time.strftime("StorageWeb-%Y%m%d-%H%M.zip")


# --------------------------------------------------------------------------- buscar
# (la página Buscar y la API: storageweb.core.finder)

def filter_by_name(entries: list[dict], query: str) -> list[dict]:
    """Las entradas de un listado cuyo nombre contiene todas las palabras de ``query`` (como :func:`search`, sin
    distinguir mayúsculas ni tildes); el filtro del explorador en una carpeta que no se muestra entera."""
    words = [fold(w) for w in query.split() if w.strip()]
    if not words:
        return entries
    return [e for e in entries if all(w in fold(e["name"]) for w in words)]
