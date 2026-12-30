"""Las copias de seguridad de StorageWeb. Aquí, el servicio: dónde se guardan, la lista, hacer una (a mano, la
automática, la de la CLI) y lo que sigue (apuntarla y enviarla fuera del servidor), subir una, restaurar con el servicio
en marcha, la tarea de la copia automática y sus avisos del *Resumen*. Las piezas: ``archive`` (el archivo en sí: qué
lleva, crearlo, comprobarlo, restaurarlo), ``retention`` (cuáles se quedan y cuáles se eliminan solas) y ``offsite``
(enviarlas a una ubicación y traerlas de vuelta)."""
from __future__ import annotations

import logging
import os
import shutil
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from ...db.types import Connection
from .. import audit, maintenance, processes, sessions
from ... import workload
from . import archive, offsite, page, retention
from ...clock import file_stamp, now_iso, utcnow
from ...i18n import N_, _, _l, format_datetime, format_size, ngettext
from ..alerts import alert, source
from ..audit.details import detail_of


_log = logging.getLogger(__name__)


def backup_dir(cfg: dict) -> Path:
    """Carpeta de las copias (la misma que usa ``storageweb backup-create`` por defecto)."""
    return Path(cfg["data_dir"]) / "backups"


def list_backups(cfg: dict) -> list[dict]:
    result = []
    for path in reversed(archive.list_backups(backup_dir(cfg))):
        stat = path.stat()
        result.append({"name": path.name, "size": stat.st_size,
                       "created_at": archive.made_at(path.name, stat.st_mtime)})
    return result


def backup_path(cfg: dict, name: str) -> Path | None:
    """Ruta de una copia por su nombre (solo nombres de copias existentes: nada de rutas)."""
    if os.sep in name or "/" in name or name.startswith("."):
        return None
    path = backup_dir(cfg) / name
    return path if path in archive.list_backups(backup_dir(cfg)) else None


def list_missing(cfg: dict) -> list[dict]:
    """Las copias de las que solo quedan sus datos (:func:`archive.list_missing`), como :func:`list_backups`, la más nueva
    primero: lo que ocupaban, su fecha y ``missing``."""
    out = []
    for path in reversed(archive.list_missing(backup_dir(cfg))):
        data = archive.saved_info(path)
        out.append({"name": path.name, "size": data["size"], "created_at": archive.made_at(path.name, data["mtime"]), "missing": True})
    return out


def missing_path(cfg: dict, name: str) -> Path | None:
    """Como :func:`backup_path`, de una copia de las de :func:`list_missing`."""
    return next((p for p in archive.list_missing(backup_dir(cfg)) if p.name == name), None)


def create_backup(cfg: dict, *, by_hand: bool, progress=None) -> Path:
    """Hace una copia, automática o a mano (``by_hand``: la retención puede dejarlas aparte). ``progress(texto)``: cada paso."""
    return archive.create(cfg, backup_dir(cfg), label=archive.MANUAL_LABEL if by_hand else "", progress=progress)


def backup_made(conn: Connection, cfg: dict, path: Path, by: str, trigger: str, *, ip: str | None = None,
                rule: retention.Policy | None = None, send: bool = True) -> str | None:
    """Lo que sigue a hacer una copia (la automática, la de la web y la de ``storageweb backup-create``): eliminar de su
    carpeta las que ya no se guardan (``rule``, la política; sin ella, ninguna), apuntarla (``backup_created``; ``trigger``
    dice cuál: auto, web, api, cli) y, salvo ``send=False``, enviarla fuera del servidor si está configurado. ``cfg`` son
    los ajustes efectivos. Devuelve el error del envío o ``None``."""
    removed = retention.prune(path.parent, rule, cfg, made=path) if rule else []
    audit.log(conn, "backup_created", path.name, username=by, ip=ip,
              detail=detail_of(trigger=trigger, removed_count=len(removed) or None))
    return send_offsite(conn, cfg, path, by) if send else None


def send_offsite(conn: Connection, cfg: dict, path: Path, by: str) -> str | None:
    """Envía la copia ``path`` fuera del servidor, si está configurado (``maintenance.offsite_location``), y
    apunta el resultado (el aviso del *Resumen* y la página de copias lo leen). Devuelve el error o ``None``.
    ``cfg`` son los ajustes efectivos (necesita las ubicaciones)."""
    if not offsite.enabled(cfg):
        return None
    where = offsite.where(cfg)
    try:
        removed = offsite.send(cfg, path)
    except archive.BackupError as exc:
        _log.warning("Could not send the backup %s to %s: %s", path.name, where, exc)
        maintenance.put_state(conn, "backup_offsite", {"at": now_iso(), "ok": False, "name": path.name,
                                                "error": exc.message[:300]})
        audit.log(conn, "backup_offsite_failed", path.name, username=by,
                  detail=detail_of(to=where, error=exc.message[:300]))
        return exc.message
    maintenance.put_state(conn, "backup_offsite", {"at": now_iso(), "ok": True, "name": path.name, "error": ""})
    audit.log(conn, "backup_sent_offsite", path.name, username=by,
              detail=detail_of(to=where, removed_count=len(removed) or None))
    return None


# --------------------------------------------------------------------------- restaurar con el servicio en marcha

_restoring = threading.Lock()
RESTORING = threading.Event()   # lo hace este proceso
WAIT_SECONDS = 30.0             # lo que se espera a que acabe lo que está en marcha antes de restaurar


def restoring() -> bool:
    """Si se está restaurando una copia, en este proceso o en otro: la web responde 503 «en mantenimiento»."""
    return RESTORING.is_set() or processes.restoring_elsewhere()


def add_backup(cfg: dict, upload: Path, filename: str) -> Path:
    """Guarda una copia subida desde la web (de este u otro servidor) junto a las demás, si es válida. La que faltaba
    vuelve a su sitio con su nombre; cualquier otra entra como subida, que no se elimina sola."""
    manifest = archive.check_restorable(upload)
    name = Path(filename or "").name
    if missing_path(cfg, name) is None:
        name = f"{archive.PREFIX}{archive.UPLOAD_LABEL}-{file_stamp()}{archive.SUFFIX}"
    target = backup_dir(cfg) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    n = 1
    while target.exists():
        target = backup_dir(cfg) / name.replace(archive.SUFFIX, f"-{n}{archive.SUFFIX}")
        n += 1
    shutil.copyfile(upload, target)
    os.chmod(target, 0o600)  # contiene hashes de contraseñas y secretos
    archive.write_info(target, manifest)     # su fichero de al lado (manifiesto y lo que ocupa), para la página
    return target


def restore_backup(conn_factory: Callable[[], Connection], cfg: dict, name: str, *, by: str,
                   ip: str | None = None) -> dict:
    """Restaura la copia ``name`` con el servicio en marcha:

    1. pone el servicio en mantenimiento (:func:`restoring`: el resto de peticiones reciben 503);
    2. cancela las tareas en segundo plano y espera a que acabe lo que está en marcha, aquí (``workload.paused``) y en
       los demás procesos (``processes.wait_for_others``): si no acaba en :data:`WAIT_SECONDS`, no restaura;
    3. hace antes una copia de lo actual (queda en la lista para volver atrás: ``backup_safety_keep_days``);
    4. sustituye la base de datos (``archive.restore_online``) y aplica las migraciones;
    5. cierra todas las sesiones (las de la copia no deben revivir) y anota la restauración en la auditoría.

    ``conn_factory`` abre una conexión nueva (la de la petición puede quedar vieja). Devuelve el manifiesto
    con ``safety`` (el nombre de la copia previa). :class:`archive.BackupError` si no se puede.
    """
    path = backup_path(cfg, name)
    if path is None:
        raise archive.BackupError(_("The backup %(name)s does not exist.", name=name))
    archive.check_restorable(path)
    if not _restoring.acquire(blocking=False):
        raise archive.BackupError(_("Another restore is already in progress."))
    RESTORING.set()
    try:
        with processes.only_one_restores() as mine:
            if not mine:
                raise archive.BackupError(_("Another restore is already in progress."))
            with workload.paused(WAIT_SECONDS):
                processes.wait_for_others(WAIT_SECONDS)
                return _replace_database(conn_factory, cfg, path, by, ip)
    except workload.StillRunningError as exc:
        _log.warning("The backup %s was not restored: still running: %s", name, exc)
        raise archive.BackupError(_("Something is still running on the server (a task, an upload…), and it cannot be "
                                    "restored meanwhile. Wait for it to finish and try again.")) from exc
    finally:
        RESTORING.clear()
        _restoring.release()


def _replace_database(conn_factory: Callable[[], Connection], cfg: dict, path: Path, by: str, ip: str | None) -> dict:
    """Los pasos 3 a 5 de :func:`restore_backup`, con todo lo demás parado."""
    named = archive.create(cfg, backup_dir(cfg), label=archive.SAFETY_LABEL)
    manifest = archive.restore_online(cfg, path)
    conn = conn_factory()
    try:
        closed = sessions.delete_all(conn)  # las de la copia no deben revivir
        audit.log(conn, "backup_restored", path.name, username=by, ip=ip,
                  detail=detail_of(schema_from=manifest.get("schema_version"), safety=named.name,
                                   schema_to=manifest.get("restored_schema_version"), sessions_closed=closed))
    finally:
        conn.close()
    manifest["safety"] = named.name
    return manifest


# --------------------------------------------------------------------------- la copia automática y sus avisos

# De serie, nunca: dónde y cuántas se guardan es de *Copias de seguridad*; el timer de systemd puede hacerlas en su lugar
@maintenance.task("backup", minutes=0, order=30, icon="save", topic="records", details_page="backups",
                  label=_l("Automatic backup"), hand_label=_l("Backup"),
                  hint=_l("Makes a backup (and sends it outside the server if set up)."))
def _automatic_backup(conn: Connection, cfg: dict, run: maintenance.Run) -> None:
    """La tarea *Copia automática*: hace la copia, quita las que ya no se guardan y la envía fuera, si está puesto.
    Si falla, lo apunta en la auditoría y en el resultado de la tarea; que no se pueda enviar no estropea la copia
    hecha."""
    # Cada paso, en su modal (jobs.js los va marcando): copiar la base de datos, la configuración y las claves,
    # comprimir y, al acabar, eliminar las que ya no se guardan y, si se envían fuera, enviarla
    closing = _("Deleting the ones no longer kept")
    run.plan = [_("Copying the database"), _("Adding config.json and the keys"), _("Compressing the backup"), closing]
    if offsite.enabled(cfg):
        run.plan.append(_("Sending it outside the server"))
    run.total = len(run.plan)
    started = []

    def progress(text: str) -> None:
        run.step(text, done=1 if started else 0)
        started.append(text)

    try:
        path = create_backup(cfg, by_hand=run.by_hand, progress=progress)
    except Exception as exc:  # noqa: BLE001 (se registra y se reintenta en el siguiente intervalo)
        _log.exception("Automatic backup failed")
        audit.log(conn, "backup_failed", None, username=run.by, ip=run.ip, detail=detail_of(error=str(exc)[:200]))
        run.error = str(exc)[:200] or type(exc).__name__
        return
    run.step(closing, done=1)
    if offsite.enabled(cfg):
        run.step(_("Sending it outside the server"))
    error = backup_made(conn, cfg, path, run.by, "web" if run.by_hand else "auto", ip=run.ip, rule=retention.policy(cfg))
    run.done = run.total
    size = path.stat().st_size if path.exists() else 0
    run.note(N_("Backup %(name)s made (%(size)s)."), name=path.name, size=format_size(size))
    if error:
        run.figure("offsite_failed", 1, N_("Not sent outside the server: %(error)s"), "bad", error=error[:200])


@source("backups", order=30)
def _stale_backups(ctx):
    hours = maintenance.scheduled_hours(ctx.cfg, "backup")
    if not hours:
        return []
    backups = list_backups(ctx.boot)
    newest = backups[0]["created_at"] if backups else None
    limit = utcnow() - timedelta(hours=hours * 2 + 1)
    tried = ctx.maint_state.get("backup")  # sin copias y sin intento aún: recién instalado, no es un aviso
    if (newest is None and tried) or (newest is not None and datetime.fromisoformat(newest) < limit):
        return [alert("warn", "backup_stale", _("Automatic backups are not being made"),
                      _("The newest backup is from %(date)s.", date=format_datetime(newest)) if newest
                      else _("There is no backup yet."), "backups", _("See the backups"))]
    return []


@source("backups_unusable", order=30)
def _unusable_backups(ctx):
    """Hay copias, pero ninguna se puede restaurar aquí (de otra versión o dañadas): es como no tener ninguna."""
    backups = list_backups(ctx.boot)                      # la más nueva primero: casi siempre basta con mirar esa
    folder = backup_dir(ctx.boot)
    if not backups or any(not page.problem_of(folder / b["name"]) for b in backups):
        return []
    return [alert("warn", "backups_unusable", _("None of the backups can be restored here"),
                  _("They are from another version of StorageWeb or damaged: create a new one."), "backups",
                  _("See the backups"))]


@source("backups_missing", order=30)
def _missing_backups(ctx):
    """Copias que se han borrado o movido fuera de StorageWeb: queda su fichero de al lado, pero no la copia."""
    found = list_missing(ctx.boot)
    if not found:
        return []
    return [alert("warn", "backups_missing", ngettext("The file of %(num)s backup is missing", "The files of %(num)s backups are missing", len(found)),
                  _("They were deleted or moved outside StorageWeb: put them back or remove them from the list."), "backups",
                  _("See the backups"))]


@source("backup_offsite", order=31)
def _offsite_failed(ctx):
    last = ctx.maint_state.get("backup_offsite")
    if not offsite.enabled(ctx.cfg) or not isinstance(last, dict) or last.get("ok", True):
        return []
    return [alert("bad", "backup_offsite_failed", _("The last backup could not be sent outside the server"),
                  last.get("error") or "", "backups", _("See the backups"))]
