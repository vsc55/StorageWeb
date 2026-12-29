"""Copias de seguridad de la base de datos y la configuración.

Una copia es un ``.tar.gz`` con:

    manifest.json    formato, versión de StorageWeb, versión del esquema y fecha
    storageweb.db    copia consistente de SQLite (API de backup en línea: válida con el servicio arrancado)
    storageweb-finder.db    lo mismo, del índice de Buscar: se puede rehacer, pero no las huellas de Integridad
    config.json      el fichero de configuración, si se puede leer
    secret_key       la clave de sesiones generada, si existe
    encryption.key      la clave con la que están cifrados los secretos de los ajustes (``settings.secretbox``)

Al lado de cada copia, ``<copia>.tar.gz.json`` (:func:`info`): su manifiesto y lo que ocupa cada fichero de dentro, para
enseñarla sin abrirla (abrir entera una de 100 MB tarda casi un segundo). Lo de dentro manda: si falta o no es de ese
fichero (otro tamaño o fecha), se vuelve a sacar de la copia y se guarda. No en la base de datos: restaurar una copia la
devuelve a como estaba entonces, sin las copias hechas después, que siguen en la carpeta. Ahí va también lo que se apunta
de ella (:func:`mark`: si está protegida, desde cuándo no se puede restaurar).

El nombre dice de qué clase es (:func:`class_of`): ``storageweb-backup-<fecha>`` la automática, ``…-manual-<fecha>`` la hecha
a mano, ``…-before-restore-<fecha>`` la de antes de restaurar y ``…-uploaded-<fecha>`` la que se sube. Cuáles se quedan y
cuáles se eliminan solas: ``retention.py``.

Los archivos de los usuarios (homes y carpetas compartidas) NO se incluyen: pueden ocupar mucho
y se copian mejor con herramientas incrementales (rsync, borg, restic, snapshots del sistema de
ficheros). Ver docs/administracion/sistema/copias.md.
"""
from __future__ import annotations

import gzip
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import zlib
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ... import __version__, versions
from ...db import available_migrations, connect, init_db, schema_version
from ...db.connection import finder_path, integrity_ok
from ...fsutil import atomic_write
from ...i18n import _
from ...settings import secretbox
from ...settings.errors import UserError
from .. import one_time
from ...clock import file_stamp, iso_from_ts, now_iso, utcnow

_log = logging.getLogger(__name__)

FORMAT = 1
PREFIX = "storageweb-backup-"
# En el nombre de una copia, de qué clase es (sin nada, automática): :func:`class_of`
MANUAL_LABEL = "manual"
SAFETY_LABEL = "before-restore"
UPLOAD_LABEL = "uploaded"
CLASS_OF_LABEL = {"": "auto", MANUAL_LABEL: "manual", SAFETY_LABEL: "safety"}
SUFFIX = ".tar.gz"
INFO_SUFFIX = ".json"     # el fichero de al lado de cada copia (:func:`info`)
NAME_RE = re.compile(rf"{PREFIX}(?:(.+)-)?(\d{{8}}-\d{{6}})(?:-(\d+))?{re.escape(SUFFIX)}")     # etiqueta, fecha y, si coincide, número
DB_FILE = "storageweb.db"                    # los nombres dentro de la copia, se llame como se llame la de aquí
FINDER_FILE = "storageweb-finder.db"
_MEMBERS = {"manifest.json", DB_FILE, FINDER_FILE, "config.json", "secret_key", secretbox.KEY_FILE}


def is_backup_name(name: str) -> bool:
    """Si ``name`` tiene la forma del nombre de una copia (``storageweb-backup-….tar.gz``)."""
    return name.startswith(PREFIX) and name.endswith(SUFFIX)


def class_of(name: str) -> str:
    """De qué clase es una copia, por su nombre: ``auto``, ``manual``, ``safety`` (la de antes de restaurar) o ``uploaded``
    (también cualquier otra que no haya hecho StorageWeb)."""
    found = NAME_RE.fullmatch(name)
    return CLASS_OF_LABEL.get(found[1] or "", "uploaded") if found else "uploaded"


def stamp_of(name: str) -> tuple[datetime | None, int]:
    """Cuándo se hizo una copia, por su nombre (``None`` si no lo dice), y su número entre las del mismo segundo."""
    found = NAME_RE.fullmatch(name)
    try:
        at = datetime.fromisoformat(found[2].replace("-", "T") + "+00:00") if found else None
    except ValueError:
        at = None
    return at, int(found[3] or 0) if found else 0


def made_at(name: str, mtime: float | None) -> str:
    """Cuándo se hizo una copia (ISO), la fecha que se enseña y con la que se decide si se guarda: la de su nombre, que no
    cambia al moverla o traerla de fuera; si no la dice, la del fichero
    (``mtime``; vacía si tampoco se sabe)."""
    at = stamp_of(name)[0]
    return at.isoformat(timespec="seconds") if at else iso_from_ts(mtime) if mtime else ""


class BackupError(UserError):
    pass


def _sqlite_copy(src_path: str, dst_path: Path, clean: Callable[[sqlite3.Connection], None] | None = None) -> int:
    """Copia consistente con la API de backup de SQLite. ``clean``: lo que se quita de ella. Devuelve la versión del
    esquema."""
    src = sqlite3.connect(src_path, timeout=30)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
        if clean is not None:
            clean(dst)
        if not integrity_ok(dst):
            raise BackupError(_("The database copy fails PRAGMA integrity_check"))
        return schema_version(dst)
    finally:
        dst.close()
        src.close()


def _finder_copy(db_path: str, dst_path: Path) -> bool:
    """La copia del índice de Buscar. Sin él, o con él dañado, la de seguridad se hace igual: se vuelve a llenar."""
    path = finder_path(db_path)
    if not Path(path).exists():
        return False
    try:
        _sqlite_copy(path, dst_path)
    except (sqlite3.Error, BackupError) as exc:
        _log.warning("The backup goes without the search index: %s", exc)
        return False
    return True


def create(cfg: dict, output_dir: Path, label: str = "", progress=None) -> Path:
    """Crea una copia en ``output_dir``. ``label`` va en el nombre (``storageweb-backup-<label>-<fecha>``) y dice de qué
    clase es (:func:`class_of`). ``progress(texto)``, si se da, se llama al empezar cada paso (la tarea lo enseña en su
    modal: ``Run.plan`` de la copia automática)."""
    say = progress or (lambda _text: None)
    if not Path(cfg["database"]).exists():
        raise BackupError(_("The database %(path)s does not exist", path=cfg["database"]))
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = file_stamp()
    base = f"{PREFIX}{label}-{stamp}" if label else f"{PREFIX}{stamp}"
    # Si ya hay otra del mismo segundo, el número siguiente al más alto: el orden lo dice el nombre (:func:`stamp_of`)
    taken = [stamp_of(p.name)[1] for p in output_dir.glob(f"{base}*{SUFFIX}")]
    final = output_dir / f"{base}{f'-{max(taken) + 1}' if taken else ''}{SUFFIX}"

    with tempfile.TemporaryDirectory(dir=output_dir, prefix=".backup-") as tmp:
        tmp_dir = Path(tmp)
        db_copy = tmp_dir / DB_FILE
        extra: list[tuple[Path, str]] = []
        say(_("Copying the database"))
        # El índice, antes: si va por detrás, vuelve a ver un cambio; por delante, faltaría su caso de Integridad
        if _finder_copy(cfg["database"], tmp_dir / FINDER_FILE):
            extra.append((tmp_dir / FINDER_FILE, FINDER_FILE))
        version = _sqlite_copy(cfg["database"], db_copy, one_time.leave_out)
        say(_("Adding config.json and the keys"))
        included = [DB_FILE]
        config_path = Path(cfg.get("_config_path", ""))
        if config_path.is_file() and os.access(config_path, os.R_OK):
            extra.append((config_path, "config.json"))
        key_file = Path(cfg["data_dir"]) / "secret_key"
        if key_file.is_file():
            extra.append((key_file, "secret_key"))
        # La clave de cifrado: del fichero o, si viene del entorno, la que se usa (sin ella, la copia no
        # sirve para restaurar los secretos en otro servidor)
        secrets_text = os.environ.get(secretbox.ENV, "").strip()
        secrets_file = secretbox.key_path(cfg["data_dir"])
        if not secrets_text and secrets_file.is_file():
            secrets_text = secrets_file.read_text(encoding="utf-8").strip()
        if secrets_text:
            key_copy = tmp_dir / secretbox.KEY_FILE
            key_copy.write_text(secrets_text, encoding="utf-8")
            extra.append((key_copy, secretbox.KEY_FILE))
        included += [name for _, name in extra]
        manifest = {"format": FORMAT, "storageweb_version": __version__, "schema_version": version,
                    "created_at": now_iso(),
                    "files": included,
                    # Lo que ocupa cada fichero, para enseñarlo sin descomprimir la copia (Sistema → Copias de seguridad)
                    "sizes": {DB_FILE: db_copy.stat().st_size,
                              **{name: path.stat().st_size for path, name in extra}}}

        say(_("Compressing the backup"))
        partial = tmp_dir / "backup.tar.gz"
        with tarfile.open(partial, "w:gz") as tar:
            data = json.dumps(manifest, indent=2).encode("utf-8")
            info = tarfile.TarInfo("manifest.json")
            info.size = len(data)
            info.mtime = int(utcnow().timestamp())
            tar.addfile(info, io.BytesIO(data))
            tar.add(db_copy, arcname=DB_FILE)
            for path, name in extra:
                tar.add(path, arcname=name)
        os.chmod(partial, 0o600)  # contiene hashes de contraseñas y secretos
        os.replace(partial, final)
    write_info(final, manifest)
    return final


def list_backups(output_dir: Path) -> list[Path]:
    """Las copias, de la más antigua a la más reciente (:func:`made_at`)."""
    return sorted(output_dir.glob(f"{PREFIX}*{SUFFIX}"), key=lambda p: (made_at(p.name, p.stat().st_mtime), stamp_of(p.name)[1], p.name))


def list_missing(output_dir: Path) -> list[Path]:
    """Las copias que ya no están (borradas o movidas fuera de StorageWeb) pero de las que queda su fichero de al lado
    (:func:`info_path`), de la más antigua a la más reciente. Al borrarlas desde aquí se van los dos (:func:`remove`)."""
    found = (p.with_name(p.name[:-len(INFO_SUFFIX)]) for p in output_dir.glob(f"{PREFIX}*{SUFFIX}{INFO_SUFFIX}"))
    return sorted((p for p in found if not p.exists()), key=lambda p: (made_at(p.name, saved_info(p)["mtime"]), stamp_of(p.name)[1], p.name))


def info_path(archive: Path) -> Path:
    """El fichero de al lado de una copia (``<copia>.tar.gz.json``)."""
    return archive.with_name(archive.name + INFO_SUFFIX)


def _details(archive: Path, manifest: dict, sizes: dict | None = None) -> dict:
    """Lo que se guarda al lado de una copia: su manifiesto y lo que ocupa cada fichero (``sizes``; si no se da, lo que diga
    el manifiesto), con el tamaño y la fecha del fichero para saber luego si sigue siendo de él."""
    stat = archive.stat()
    sizes = manifest.get("sizes") if sizes is None else sizes
    return {"size": stat.st_size, "mtime": int(stat.st_mtime), "manifest": manifest,
            "sizes": sizes if isinstance(sizes, dict) else {}}


def _beside(archive: Path) -> dict:
    """Lo que dice el fichero de al lado de una copia, sea o no de ese fichero; vacío si no está o no se entiende."""
    try:
        data = json.loads(info_path(archive).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def marks(archive: Path) -> dict:
    """Lo apuntado de una copia (:func:`mark`), que no sale de ella."""
    found = _beside(archive).get("marks")
    return found if isinstance(found, dict) else {}


def mark(archive: Path, name: str, value) -> None:
    """Apunta algo de una copia en su fichero de al lado (``None``: lo quita) sin tocar lo demás. A la que no tenía
    metadatos no se los pone (:func:`rebuild_info`). :class:`OSError` si no se puede escribir."""
    stat = archive.stat()
    data = _beside(archive) or {"size": stat.st_size, "mtime": int(stat.st_mtime)}
    kept = {k: v for k, v in {**marks(archive), name: value}.items() if v is not None}
    data = {k: v for k, v in data.items() if k != "marks"} | ({"marks": kept} if kept else {})
    if kept or "manifest" in data or "damaged" in data:
        atomic_write(info_path(archive), json.dumps(data, ensure_ascii=False))
    else:
        info_path(archive).unlink(missing_ok=True)


def _with_marks(archive: Path, data: dict) -> dict:
    """``data``, con lo que ya hubiera apuntado de la copia."""
    kept = marks(archive)
    return {**data, "marks": kept} if kept else data


def write_info(archive: Path, manifest: dict, sizes: dict | None = None) -> None:
    """Guarda al lado de una copia sus metadatos (:func:`_details`). Sin poder escribirlo, no pasa nada: la página los
    saca de la copia y dice que no los tiene."""
    try:
        atomic_write(info_path(archive), json.dumps(_with_marks(archive, _details(archive, manifest, sizes)),
                                                    ensure_ascii=False))
    except OSError:
        pass


def info(archive: Path) -> dict:
    """Lo que se sabe de una copia sin abrirla (``manifest``, ``sizes``): de su fichero de al lado (``saved``) o, si falta
    o no es de ese fichero, del manifiesto de la copia (:func:`read_head`: solo su principio); no se vuelve a guardar solo:
    :func:`rebuild_info`. :class:`BackupError` si no es una copia o al leerla entera se vio que está dañada."""
    stat, data = archive.stat(), _beside(archive)
    if data.get("size") == stat.st_size and data.get("mtime") == int(stat.st_mtime):
        if data.get("damaged"):
            raise BackupError(_("The backup is cut short or damaged inside"))
        if isinstance(data.get("manifest"), dict) and isinstance(data.get("sizes"), dict):
            return {**data, "saved": True}
    return {**_details(archive, read_head(archive)), "saved": False}


def rebuild_info(archive: Path) -> None:
    """Vuelve a hacer los metadatos de una copia leyéndola entera (casi un segundo cada 100 MB): lo que ocupa cada fichero
    y si está completa. Si está cortada o dañada, lo deja apuntado al lado (la página la da por dañada) y
    :class:`BackupError`."""
    manifest = read_head(archive)
    try:
        with tarfile.open(archive, "r:gz") as tar:
            sizes = {member.name: member.size for member in tar if member.name != "manifest.json"}
            while tar.fileobj.read(1 << 20):          # hasta el final: ahí está la suma de comprobación
                pass
    except (EOFError, zlib.error, gzip.BadGzipFile, tarfile.TarError) as exc:
        stat = archive.stat()
        atomic_write(info_path(archive), json.dumps(_with_marks(
            archive, {"size": stat.st_size, "mtime": int(stat.st_mtime), "damaged": True})))
        raise BackupError(_("The backup is cut short or damaged inside")) from exc
    except OSError as exc:
        raise BackupError(_("The backup could not be read: %(error)s", error=exc)) from exc
    write_info(archive, manifest, sizes)
    if not info_path(archive).is_file():
        raise BackupError(_("The metadata could not be saved in the backups folder"))


def saved_info(archive: Path) -> dict:
    """Lo que dice el fichero de al lado de una copia que ya no está (:func:`list_missing`): ``manifest``, ``sizes``,
    ``size`` y ``mtime`` (la fecha que tenía; si no se puede leer, vacío y la del propio fichero de al lado)."""
    path = info_path(archive)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"manifest": dict(data["manifest"]), "sizes": dict(data["sizes"]), "size": int(data["size"]),
                "mtime": int(data["mtime"])}
    except (OSError, ValueError, TypeError, KeyError):
        return {"manifest": {}, "sizes": {}, "size": 0, "mtime": int(path.stat().st_mtime) if path.is_file() else 0}


def remove(archive: Path) -> None:
    """Borra una copia y su fichero de al lado (de una que ya no está, :func:`list_missing`, solo este)."""
    archive.unlink(missing_ok=True)
    info_path(archive).unlink(missing_ok=True)


def _open(archive: Path) -> tuple[tarfile.TarFile, dict]:
    """Abre una copia y devuelve ``(tar, manifiesto)``; el tar lo cierra quien llama. :class:`BackupError` si no es
    una copia o trae algo que no debe: un archivo de más, un enlace, una carpeta o un formato que no se conoce."""
    try:
        tar = tarfile.open(archive, "r:gz")
    except (OSError, tarfile.TarError) as exc:
        raise BackupError(_("Not a valid backup: %(error)s", error=exc)) from exc
    names = set(tar.getnames())
    unknown = names - _MEMBERS
    if unknown or "manifest.json" not in names or DB_FILE not in names:
        tar.close()
        raise BackupError(_("Unexpected content in the backup: %(names)s", names=sorted(unknown) or sorted(names)))
    for member in tar.getmembers():
        if not member.isfile():
            tar.close()
            raise BackupError(_("Entry not allowed in the backup: %(name)s", name=member.name))
    manifest = json.load(tar.extractfile("manifest.json"))
    if manifest.get("format") != FORMAT:
        tar.close()
        raise BackupError(_("Unsupported backup format: %(format)s", format=manifest.get("format")))
    return tar, manifest


def read_head(archive: Path) -> dict:
    """El manifiesto de una copia leyendo solo su principio (es lo primero que lleva: :func:`create`), sin
    descomprimir el resto (una copia de 100 MB, 0,9 s entera): para enseñarla en una lista. No comprueba lo demás que
    lleva (eso, :func:`check_restorable`, al restaurar). :class:`BackupError` si no empieza como una copia."""
    try:
        with tarfile.open(archive, "r|gz") as tar:
            first = tar.next()
            if first is None or first.name != "manifest.json" or not first.isfile() or first.size > 1_000_000:
                raise BackupError(_("Not a valid backup: %(error)s", error="manifest.json"))
            manifest = json.load(tar.extractfile(first))
    except (OSError, tarfile.TarError, ValueError) as exc:
        raise BackupError(_("Not a valid backup: %(error)s", error=exc)) from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BackupError(_("Unsupported backup format: %(format)s",
                            format=manifest.get("format") if isinstance(manifest, dict) else "?"))
    return manifest


def check_version(manifest: dict) -> None:
    """Solo con su manifiesto: :class:`BackupError` si este servidor no conoce la versión de su base de datos."""
    _check_version(manifest)


def read_manifest(archive: Path) -> dict:
    tar, manifest = _open(archive)
    tar.close()
    return manifest


def _rekey(db_path: Path, tar: tarfile.TarFile, data_dir: str) -> None:
    """Los secretos de la base de datos restaurada estaban cifrados con la clave de la copia: se vuelven a cifrar
    con la de este servidor (si es la misma, no cambia nada; si este no tenía, se queda con la de la copia)."""
    backup_key = None
    if secretbox.KEY_FILE in tar.getnames():
        text = tar.extractfile(secretbox.KEY_FILE).read().decode("utf-8").strip()
        backup_key = secretbox.parse_key(text)
        if not os.environ.get(secretbox.ENV) and not secretbox.key_path(data_dir).exists():
            secretbox.write_key(data_dir, text)  # servidor nuevo: la clave de la copia
    current = secretbox.load_key(data_dir)
    conn = connect(str(db_path))
    try:
        secretbox.rekey(conn, backup_key, current)
    finally:
        conn.close()


def current_schema() -> int:
    """La versión del esquema de este servidor: la de su última migración (al arrancar se aplican todas), sin preguntar a la
    base de datos. A ella se lleva una copia al restaurarla."""
    return available_migrations()[-1][0]


def compatibility(manifest: dict) -> str:
    """Si este servidor conoce la base de datos de una copia (``ok``) o, si su esquema pasa del último de aquí, de qué lado
    queda: ``older`` o ``newer``. El número del esquema no lo dice (la cuenta de las migraciones puede haber vuelto a
    empezar): lo dice la versión de StorageWeb con que se hizo."""
    if manifest.get("schema_version", 0) <= current_schema():
        return "ok"
    made_with = versions.key(manifest.get("storageweb_version") or "")
    return "older" if made_with and made_with < versions.key(__version__) else "newer"


def _check_version(manifest: dict) -> None:
    found = compatibility(manifest)
    if found == "older":
        raise BackupError(_("The backup is from an earlier StorageWeb version (%(version)s) whose database is no longer "
                            "compatible with this one", version=manifest["storageweb_version"]))
    if found == "newer":
        raise BackupError(_("The backup is from a newer StorageWeb version: upgrade before restoring"))


def _extract_db(tar: tarfile.TarFile, path: Path, name: str = DB_FILE) -> None:
    """Saca la base de datos de la copia a ``path`` y comprueba que está sana (si no, :class:`BackupError`)."""
    with open(path, "wb") as fh:
        shutil.copyfileobj(tar.extractfile(name), fh)
    check = sqlite3.connect(path)
    try:
        if not integrity_ok(check):
            raise BackupError(_("The database in the backup is damaged"))
    finally:
        check.close()


def _extract_finder(tar: tarfile.TarFile, path: Path) -> bool:
    """Saca el índice de Buscar de la copia a ``path``. ``False`` si no lo lleva o está dañado: se sigue con el de aquí,
    que la tarea pone al día."""
    if FINDER_FILE not in tar.getnames():
        return False
    try:
        _extract_db(tar, path, FINDER_FILE)
    except (sqlite3.Error, BackupError) as exc:
        _log.warning("The search index of the backup is not restored: %s", exc)
        return False
    return True


def _overwrite(source_path: Path, target_path: Path) -> None:
    """El contenido de una base de datos, en lugar del de otra que se está usando (la API de copia de SQLite)."""
    source = sqlite3.connect(source_path)
    try:
        target = sqlite3.connect(target_path, timeout=60)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


def _replace(source_path: Path, target_path: Path) -> None:
    """El archivo de una base de datos, en lugar del de otra que nadie usa: su WAL no debe aplicarse al nuevo."""
    for suffix in ("-wal", "-shm"):
        Path(f"{target_path}{suffix}").unlink(missing_ok=True)
    os.replace(source_path, target_path)


def _finish(db_path: Path, tar: tarfile.TarFile, cfg: dict, manifest: dict) -> dict:
    """Lo común al final de restaurar: las migraciones pendientes, los secretos cifrados con la clave de este
    servidor, nada de lo de un solo uso (``core/one_time.py``) y la versión del esquema que queda
    (``restored_schema_version`` en el manifiesto, que se devuelve)."""
    init_db(str(db_path))
    _rekey(db_path, tar, cfg["data_dir"])
    conn = connect(str(db_path))
    try:
        one_time.void(conn)
        manifest["restored_schema_version"] = schema_version(conn)
    finally:
        conn.close()
    return manifest


def check_restorable(archive: Path) -> dict:
    """El manifiesto de una copia que se puede restaurar aquí; :class:`BackupError` si no (formato, contenido o
    una base de datos que esta versión no conoce)."""
    tar, manifest = _open(archive)
    tar.close()
    _check_version(manifest)
    return manifest


def restore_online(cfg: dict, archive: Path) -> dict:
    """Restaura la base de datos de una copia **con el servicio en marcha**, con la API de copia de SQLite sobre
    la base de datos en uso (otras conexiones esperan; nunca ven un fichero a medias). Después aplica las
    migraciones pendientes. No toca ``config.json`` ni la ``secret_key``. El llamante pone el servicio en
    mantenimiento y hace antes una copia de lo actual (``core.backups.restore_backup``)."""
    db_path = Path(cfg["database"])
    tar, manifest = _open(archive)
    with tar:
        _check_version(manifest)
        with tempfile.TemporaryDirectory(dir=db_path.parent, prefix=".restore-") as tmp:
            source_path, finder_copy = Path(tmp) / DB_FILE, Path(tmp) / FINDER_FILE
            _extract_db(tar, source_path)
            with_finder = _extract_finder(tar, finder_copy)
            _overwrite(source_path, db_path)
            if with_finder:
                _overwrite(finder_copy, Path(finder_path(str(db_path))))
        return _finish(db_path, tar, cfg, manifest)


def restore(cfg: dict, archive: Path, *, force: bool = False, config_to: Path | None = None) -> dict:
    """Restaura la base de datos (y la secret_key) de una copia. El servicio debe estar parado.

    Si ya existe una base de datos se exige ``force`` y se guarda antes una copia
    ``<bd>.before-restore-<fecha>``. Tras restaurar se aplican las migraciones pendientes.
    """
    tar, manifest = _open(archive)
    with tar:
        _check_version(manifest)

        db_path = Path(cfg["database"])
        finder = Path(finder_path(str(db_path)))
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path.exists():
            if not force:
                raise BackupError(_("%(path)s already exists; use --force to replace it", path=db_path))
            stamp = file_stamp()
            shutil.copy2(db_path, db_path.with_name(f"{db_path.name}.before-restore-{stamp}"))

        tmp_db = db_path.with_name(f".{db_path.name}.restaurando")
        _extract_db(tar, tmp_db)
        _replace(tmp_db, db_path)
        tmp_finder = finder.with_name(f".{finder.name}.restaurando")
        if _extract_finder(tar, tmp_finder):
            _replace(tmp_finder, finder)
        else:
            tmp_finder.unlink(missing_ok=True)

        if "secret_key" in tar.getnames() and not cfg.get("secret_key"):
            key_file = Path(cfg["data_dir"]) / "secret_key"
            key_file.parent.mkdir(parents=True, exist_ok=True)
            key_file.write_bytes(tar.extractfile("secret_key").read())
            os.chmod(key_file, 0o600)

        if config_to is not None:
            if "config.json" not in tar.getnames():
                raise BackupError(_("The backup does not include config.json"))
            config_to.write_bytes(tar.extractfile("config.json").read())

        return _finish(db_path, tar, cfg, manifest)
