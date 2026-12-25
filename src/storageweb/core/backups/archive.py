"""Copias de seguridad de la base de datos y la configuración.

Una copia es un ``.tar.gz`` con:

    manifest.json    formato, versión de StorageWeb, versión del esquema y fecha
    storageweb.db    copia consistente de SQLite (API de backup en línea: válida con el servicio arrancado)
    config.json      el fichero de configuración, si se puede leer
    secret_key       la clave de sesiones generada, si existe
    encryption.key      la clave con la que están cifrados los secretos de los ajustes (``settings.secretbox``)

Al lado de cada copia, ``<copia>.tar.gz.json`` (:func:`info`): su manifiesto y lo que ocupa cada fichero de dentro, para
enseñarla sin abrirla (abrir entera una de 100 MB tarda casi un segundo). Lo de dentro manda: si falta o no es de ese
fichero (otro tamaño o fecha), se vuelve a sacar de la copia y se guarda. No en la base de datos: restaurar una copia la
devuelve a como estaba entonces, sin las copias hechas después, que siguen en la carpeta.

Los archivos de los usuarios (homes y carpetas compartidas) NO se incluyen: pueden ocupar mucho
y se copian mejor con herramientas incrementales (rsync, borg, restic, snapshots del sistema de
ficheros). Ver docs/administracion/sistema/copias.md.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
from pathlib import Path

from ... import __version__
from ...db import available_migrations, connect, init_db, schema_version
from ...db.connection import integrity_ok
from ...fsutil import atomic_write
from ...i18n import _
from ...settings import secretbox
from ...settings.errors import UserError
from ...clock import file_stamp, now_iso, utcnow

FORMAT = 1
PREFIX = "storageweb-backup-"
SAFETY_LABEL = "antes-de-restaurar"     # en el nombre de la copia que se hace antes de restaurar
SUFFIX = ".tar.gz"
INFO_SUFFIX = ".json"     # el fichero de al lado de cada copia (:func:`info`)
_OLD_KEY_FILE = "secrets.key"     # la clave de cifrado en las copias de un esquema anterior al 13
_MEMBERS = {"manifest.json", "storageweb.db", "config.json", "secret_key", secretbox.KEY_FILE, _OLD_KEY_FILE}


current_schema = schema_version      # la versión del esquema de la base de datos en uso (la página de copias)


def is_backup_name(name: str) -> bool:
    """Si ``name`` tiene la forma del nombre de una copia (``storageweb-backup-….tar.gz``)."""
    return name.startswith(PREFIX) and name.endswith(SUFFIX)


class BackupError(UserError):
    pass


def _sqlite_copy(src_path: str, dst_path: Path) -> int:
    """Copia consistente con la API de backup de SQLite. Devuelve la versión del esquema."""
    src = sqlite3.connect(src_path, timeout=30)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
        if not integrity_ok(dst):
            raise BackupError(_("The database copy fails PRAGMA integrity_check"))
        return schema_version(dst)
    finally:
        dst.close()
        src.close()


def create(cfg: dict, output_dir: Path, keep: int | None = None, label: str = "", progress=None) -> Path:
    """Crea una copia en ``output_dir`` y, si ``keep`` se indica, borra las más antiguas. ``label`` va en el
    nombre (``storageweb-backup-<label>-<fecha>``): esas no entran en la rotación. ``progress(texto)``, si se da, se
    llama al empezar cada paso (la tarea lo enseña en su modal: ``Run.plan`` de la copia automática)."""
    say = progress or (lambda _text: None)
    if not Path(cfg["database"]).exists():
        raise BackupError(_("The database %(path)s does not exist", path=cfg["database"]))
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = file_stamp()
    base = f"{PREFIX}{label}-{stamp}" if label else f"{PREFIX}{stamp}"
    final = output_dir / f"{base}{SUFFIX}"
    n = 1
    while final.exists():
        final = output_dir / f"{base}-{n}{SUFFIX}"
        n += 1

    with tempfile.TemporaryDirectory(dir=output_dir, prefix=".backup-") as tmp:
        tmp_dir = Path(tmp)
        db_copy = tmp_dir / "storageweb.db"
        say(_("Copying the database"))
        version = _sqlite_copy(cfg["database"], db_copy)
        say(_("Adding config.json and the keys"))
        included = ["storageweb.db"]
        extra: list[tuple[Path, str]] = []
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
                    "sizes": {"storageweb.db": db_copy.stat().st_size,
                              **{name: path.stat().st_size for path, name in extra}}}

        say(_("Compressing the backup"))
        partial = tmp_dir / "backup.tar.gz"
        with tarfile.open(partial, "w:gz") as tar:
            data = json.dumps(manifest, indent=2).encode("utf-8")
            info = tarfile.TarInfo("manifest.json")
            info.size = len(data)
            info.mtime = int(utcnow().timestamp())
            tar.addfile(info, io.BytesIO(data))
            tar.add(db_copy, arcname="storageweb.db")
            for path, name in extra:
                tar.add(path, arcname=name)
        os.chmod(partial, 0o600)  # contiene hashes de contraseñas y secretos
        os.replace(partial, final)
    write_info(final, manifest)

    if keep:
        say(_("Deleting the oldest backups"))
        prune(output_dir, keep)
    return final


def list_backups(output_dir: Path) -> list[Path]:
    """Las copias, de la más antigua a la más reciente (por fecha del fichero)."""
    return sorted(output_dir.glob(f"{PREFIX}*{SUFFIX}"), key=lambda p: (p.stat().st_mtime, p.name))


def in_rotation(name: str) -> bool:
    """Copia con fecha hecha por StorageWeb (``storageweb-backup-20261115-…``): las que entran en la rotación.
    Las de antes de restaurar y las subidas desde la web se quedan hasta que se borren a mano."""
    return name[len(PREFIX):len(PREFIX) + 1].isdigit()


def _dated(path: Path) -> bool:
    return in_rotation(path.name)


def prune(output_dir: Path, keep: int) -> list[Path]:
    """Conserva las ``keep`` copias con fecha más recientes y borra el resto. Devuelve las borradas."""
    backups = [p for p in list_backups(output_dir) if _dated(p)]  # de la más antigua a la más reciente
    removed = backups[:-keep] if keep > 0 else []
    for path in removed:
        remove(path)
    return removed


def info_path(archive: Path) -> Path:
    """El fichero de al lado de una copia (``<copia>.tar.gz.json``)."""
    return archive.with_name(archive.name + INFO_SUFFIX)


def write_info(archive: Path, manifest: dict, sizes: dict | None = None) -> dict:
    """Guarda al lado de una copia su manifiesto y lo que ocupa cada fichero (``sizes``; si no, los del manifiesto), con
    el tamaño y la fecha del fichero para saber luego si sigue siendo de él. Sin poder escribirlo, no pasa nada."""
    stat = archive.stat()
    data = {"size": stat.st_size, "mtime": int(stat.st_mtime), "manifest": manifest,
            "sizes": sizes if sizes is not None else (manifest.get("sizes") or {})}
    try:
        atomic_write(info_path(archive), json.dumps(data, ensure_ascii=False))
    except OSError:
        pass
    return data


def info(archive: Path) -> dict:
    """Lo que se sabe de una copia sin abrirla (``manifest``, ``sizes``): de su fichero de al lado o, si falta o no es
    de ese fichero, de la copia (su manifiesto, que va al principio; y lo que ocupa cada fichero, del manifiesto en las
    nuevas o abriéndola entera en las de antes, una vez), que se vuelve a guardar al lado. :class:`BackupError` si no
    es una copia."""
    stat = archive.stat()
    try:
        data = json.loads(info_path(archive).read_text(encoding="utf-8"))
        if (isinstance(data, dict) and data.get("size") == stat.st_size and data.get("mtime") == int(stat.st_mtime)
                and isinstance(data.get("manifest"), dict) and isinstance(data.get("sizes"), dict)):
            return data
    except (OSError, ValueError):
        pass
    manifest = read_head(archive)
    sizes = manifest.get("sizes") if isinstance(manifest.get("sizes"), dict) else peek(archive)["sizes"]
    return write_info(archive, manifest, sizes)


def remove(archive: Path) -> None:
    """Borra una copia y su fichero de al lado."""
    archive.unlink()
    info_path(archive).unlink(missing_ok=True)


def _open(archive: Path) -> tuple[tarfile.TarFile, dict]:
    try:
        tar = tarfile.open(archive, "r:gz")
    except (OSError, tarfile.TarError) as exc:
        raise BackupError(_("Not a valid backup: %(error)s", error=exc)) from exc
    names = set(tar.getnames())
    unknown = names - _MEMBERS
    if unknown or "manifest.json" not in names or "storageweb.db" not in names:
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
    """:class:`BackupError` si la copia es de una versión de la base de datos más nueva que la de este servidor."""
    _check_version(manifest)


def peek(archive: Path) -> dict:
    """El manifiesto de una copia y lo que ocupa cada fichero de dentro (``sizes``), sin comprobar si se puede
    restaurar aquí (eso es :func:`check_restorable`): para enseñarla. :class:`BackupError` si no es una copia."""
    tar, manifest = _open(archive)
    with tar:
        return {"manifest": manifest, "sizes": {m.name: m.size for m in tar.getmembers()}}


def read_manifest(archive: Path) -> dict:
    tar, manifest = _open(archive)
    tar.close()
    return manifest


def _rekey(db_path: Path, tar: tarfile.TarFile, data_dir: str) -> None:
    """Los secretos de la base de datos restaurada estaban cifrados con la clave de la copia: se vuelven a cifrar
    con la de este servidor (si es la misma, no cambia nada; si este no tenía, se queda con la de la copia)."""
    backup_key = None
    member = next((name for name in (secretbox.KEY_FILE, _OLD_KEY_FILE) if name in tar.getnames()), None)
    if member:
        text = tar.extractfile(member).read().decode("utf-8").strip()
        backup_key = secretbox.parse_key(text)
        if not os.environ.get(secretbox.ENV) and not secretbox.key_path(data_dir).exists():
            secretbox.write_key(data_dir, text)  # servidor nuevo: la clave de la copia
    current = secretbox.load_key(data_dir)
    conn = connect(str(db_path))
    try:
        secretbox.rekey(conn, backup_key, current)
    finally:
        conn.close()


def _check_version(manifest: dict) -> None:
    if manifest.get("schema_version", 0) > available_migrations()[-1][0]:
        raise BackupError(_("The backup is from a newer StorageWeb version: upgrade before restoring"))


def _extract_db(tar: tarfile.TarFile, path: Path) -> None:
    """Saca la base de datos de la copia a ``path`` y comprueba que está sana (si no, :class:`BackupError`)."""
    with open(path, "wb") as fh:
        shutil.copyfileobj(tar.extractfile("storageweb.db"), fh)
    check = sqlite3.connect(path)
    try:
        if not integrity_ok(check):
            raise BackupError(_("The database in the backup is damaged"))
    finally:
        check.close()


def _finish(db_path: Path, tar: tarfile.TarFile, cfg: dict, manifest: dict) -> dict:
    """Lo común al final de restaurar: las migraciones pendientes, los secretos cifrados con la clave de este
    servidor y la versión del esquema que queda (``restored_schema_version`` en el manifiesto, que se devuelve)."""
    init_db(str(db_path))
    _rekey(db_path, tar, cfg["data_dir"])
    conn = connect(str(db_path))
    try:
        manifest["restored_schema_version"] = schema_version(conn)
    finally:
        conn.close()
    return manifest


def check_restorable(archive: Path) -> dict:
    """El manifiesto de una copia que se puede restaurar aquí; :class:`BackupError` si no (formato, contenido o
    una versión de StorageWeb más nueva que esta)."""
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
            source_path = Path(tmp) / "storageweb.db"
            _extract_db(tar, source_path)
            source = sqlite3.connect(source_path)
            try:
                target = sqlite3.connect(db_path, timeout=60)
                try:
                    source.backup(target)
                finally:
                    target.close()
            finally:
                source.close()
        return _finish(db_path, tar, cfg, manifest)


def restore(cfg: dict, archive: Path, *, force: bool = False, config_to: Path | None = None) -> dict:
    """Restaura la base de datos (y la secret_key) de una copia. El servicio debe estar parado.

    Si ya existe una base de datos se exige ``force`` y se guarda antes una copia
    ``<bd>.antes-de-restaurar-<fecha>``. Tras restaurar se aplican las migraciones pendientes.
    """
    tar, manifest = _open(archive)
    with tar:
        _check_version(manifest)

        db_path = Path(cfg["database"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path.exists():
            if not force:
                raise BackupError(_("%(path)s already exists; use --force to replace it", path=db_path))
            stamp = file_stamp()
            shutil.copy2(db_path, db_path.with_name(f"{db_path.name}.antes-de-restaurar-{stamp}"))

        tmp_db = db_path.with_name(f".{db_path.name}.restaurando")
        _extract_db(tar, tmp_db)
        # Los ficheros WAL de la base de datos anterior no deben aplicarse a la restaurada
        for suffix in ("-wal", "-shm"):
            Path(f"{db_path}{suffix}").unlink(missing_ok=True)
        os.replace(tmp_db, db_path)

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
