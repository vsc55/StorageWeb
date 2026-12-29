"""Las acciones de *Sistema → Copias de seguridad* (la página es ``backups.py``): crear, enviar fuera, traer, descargar,
subir, proteger, restaurar y borrar."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from flask import abort, flash, g, redirect, request, send_file, url_for

from .... import providers
from ....core import backends, backups, blocking, monitoring, quota
from ....core.backups import archive
from ....core.backups import offsite, retention
from ....core.backups.archive import BackupError
from ....core.permissions import ADMIN
from ....db import connect
from ....core import people
from ....core.audit.details import detail_of
from ....i18n import _, _l, ngettext
from ...context import boot_config, close_db, db_pool, get_db, invalidate_settings, settings
from ...forms import uploaded
from ...guards import admin_required, audit_event, clear_session, client_ip, start_session, to_login
from ... import search
from . import bp
from .backups import RESTORE_ANCHOR, RESTORE_WORD
from .common import action_done, to_page


@bp.route("/backups/create", methods=["POST"])
@admin_required
def backup_create():
    try:
        path = backups.create_backup(boot_config(), by_hand=True)
    except (BackupError, OSError) as exc:
        flash(_("The backup failed: %(error)s", error=exc), "error")
    else:
        flash(_("Backup %(name)s created.", name=path.name), "ok")
        _offsite_result(backups.backup_made(get_db(), settings(), path, g.user["username"], "web", ip=client_ip(),
                                            rule=retention.policy(settings())))
    return to_page("backups")


def _offsite_result(error: str | None) -> None:
    """Dice cómo fue el envío de la copia fuera del servidor (si está configurado)."""
    if error:
        flash(_("It could not be sent outside the server: %(error)s", error=error), "error")
    elif offsite.enabled(settings()):
        flash(_("Also sent to %(where)s.", where=offsite.where(settings())), "ok")


@bp.route("/backups/<filename>/offsite", methods=["POST"])
@admin_required
def backup_send(filename: str):
    """Envía otra vez una copia de este servidor a la ubicación externa (p. ej. tras un fallo)."""
    path = backups.backup_path(boot_config(), filename)
    if path is None or not offsite.enabled(settings()):
        abort(404)
    _offsite_result(backups.send_offsite(get_db(), settings(), path, g.user["username"]))
    return to_page("backups")


@bp.route("/backups/offsite/fetch", methods=["POST"])
@admin_required
def backup_fetch():
    """Trae una copia de la ubicación externa a este servidor, para restaurarla desde la lista."""
    if not offsite.enabled(settings()):
        abort(404)
    name = request.form.get("name", "")
    try:
        path = offsite.fetch(settings(), name, backups.backup_dir(boot_config()))
    except (BackupError, OSError) as exc:
        flash(_("The backup could not be brought: %(error)s", error=exc), "error")
        return redirect(url_for("settings.page", page_key="backups", remote=1) + "#offsite")
    audit_event("backup_fetched", path.name, detail_of(from_=offsite.where(settings())))
    flash(_("Backup %(name)s brought to this server. You can restore it from the list.", name=path.name), "ok")
    return to_page("backups")


@bp.route("/backups/<filename>")
@admin_required
def backup_download(filename: str):
    path = backups.backup_path(boot_config(), filename)
    if path is None:
        abort(404)
    audit_event("backup_downloaded", filename)
    return send_file(path, as_attachment=True, download_name=filename, mimetype="application/gzip")




@bp.route("/backups/upload", methods=["POST"])
@admin_required
def backup_upload():
    """Sube una copia (de este u otro servidor) a la lista, para poder restaurarla. También desde la ventana de una a la
    que le falta el archivo, sin recargar (``action_done``)."""
    item = uploaded("backup")
    if item is None:
        return action_done("backups", message=_("Choose a backup file (.tar.gz)."), ok=False)
    folder = backups.backup_dir(boot_config())
    folder.mkdir(parents=True, exist_ok=True)
    handle, tmp = tempfile.mkstemp(dir=folder, prefix=".upload-", suffix=".part")
    os.close(handle)
    try:
        item.save(tmp)
        path = backups.add_backup(boot_config(), Path(tmp), item.filename)
    except (BackupError, OSError) as exc:
        return action_done("backups", message=_("The file is not a valid backup: %(error)s", error=exc), ok=False)
    finally:
        Path(tmp).unlink(missing_ok=True)
    audit_event("backup_uploaded", path.name, detail_of(size=path.stat().st_size))
    return action_done("backups", message=_("Backup %(name)s uploaded. You can restore it from the list.", name=path.name))


def clear_caches() -> None:
    """Lo que el proceso guarda en memoria de la base de datos anterior (también el botón de vaciar las cachés del
    panel de desarrollo, web/devtools/)."""
    db_pool().clear()
    invalidate_settings()
    quota.clear_cache()
    blocking.invalidate()
    backends.clear_cache()
    monitoring.clear_cache()
    for method in providers.methods():  # p. ej. los nombres de grupos de Entra ID
        found = method.directory(method.section(settings()))
        if found is not None:
            found.clear_cache()


def _restore_tab(filename: str):
    """La pestaña *Restaurar* de la página con esa copia elegida."""
    return redirect(url_for("settings.page", page_key="backups", restore=filename) + "#" + RESTORE_ANCHOR)


@bp.route("/backups/<filename>/restore", methods=["GET", "POST"])
@admin_required
def backup_restore(filename: str):
    """Restaurar una copia con el servicio en marcha (con confirmación fuerte): ver ``backups.restore_backup``. Se
    elige y se confirma en la pestaña *Restaurar* de la página (``GET`` lleva allí con esa copia elegida)."""
    boot = boot_config()
    path = backups.backup_path(boot, filename)
    if path is None:
        abort(404)
    if request.method == "GET":
        return _restore_tab(filename)
    try:
        archive.check_restorable(path)
    except BackupError as exc:
        flash(_("This backup cannot be restored here: %(error)s", error=exc), "error")
        return _restore_tab(filename)
    typed = request.form.get("confirm", "").strip().upper()
    if typed not in {str(RESTORE_WORD).upper(), "RESTORE"}:
        flash(_("Type %(word)s to confirm.", word=RESTORE_WORD), "error")
        return _restore_tab(filename)
    me = dict(g.user)
    close_db()          # ninguna conexión se queda abierta mientras se sustituye la base de datos
    db_pool().clear()
    try:
        result = backups.restore_backup(lambda: connect(boot["database"]), boot, filename,
                                            by=me["username"], ip=client_ip())
    except BackupError as exc:
        flash(_("The backup could not be restored: %(error)s", error=exc), "error")
        return _restore_tab(filename)
    clear_caches()
    back = people.get_by_id(get_db(), me["id"])
    message = _("Backup %(name)s restored. The previous state was saved as %(safety)s, in case you need to "
                "go back. Everyone has to sign in again.", name=filename, safety=result["safety"])
    if back is not None and back["username"] == me["username"] and back["enabled"] and back["role"] == ADMIN:
        start_session(back)  # quien restaura sigue dentro si su cuenta está en la copia
        flash(message, "ok")
        return to_page("backups")
    clear_session()
    flash(message, "ok")
    return to_login()


def _chosen() -> list:
    """Las copias marcadas en la lista (``names``, solo nombres de copias que existen: nada de rutas)."""
    boot = boot_config()
    return [p for p in (backups.backup_path(boot, n) for n in dict.fromkeys(request.form.getlist("names"))) if p]


@bp.route("/backups/delete-many", methods=["POST"])
@admin_required
def backup_delete_many():
    """Eliminar las copias marcadas en *Copias* (cada una, con su fichero de al lado y su ``backup_deleted``)."""
    paths = _chosen()
    for path in paths:
        archive.remove(path)
        audit_event("backup_deleted", path.name)
    flash(ngettext("%(num)s backup deleted.", "%(num)s backups deleted.", len(paths)) if paths
          else _("Choose at least one backup."), "ok" if paths else "error")
    return to_page("backups")


@bp.route("/backups/send-many", methods=["POST"])
@admin_required
def backup_send_many():
    """Enviar fuera del servidor las copias marcadas en *Copias* (como «Enviar fuera» de cada una)."""
    if not offsite.enabled(settings()):
        abort(404)
    paths, failed = _chosen(), []
    for path in paths:
        error = backups.send_offsite(get_db(), settings(), path, g.user["username"])
        if error:
            failed.append(error)
    if failed:
        flash(_("It could not be sent outside the server: %(error)s", error=failed[0]), "error")
    elif paths:
        flash(ngettext("%(num)s backup sent to %(where)s.", "%(num)s backups sent to %(where)s.", len(paths),
                       where=offsite.where(settings())), "ok")
    else:
        flash(_("Choose at least one backup."), "error")
    return to_page("backups")


@bp.route("/backups/<filename>/delete", methods=["POST"])
@admin_required
def backup_delete(filename: str):
    """Eliminar una copia, con su fichero de al lado; de una que ya no está, solo este (quitarla de la lista)."""
    path = backups.backup_path(boot_config(), filename)
    missing = None if path else backups.missing_path(boot_config(), filename)
    if not (path or missing):
        abort(404)
    archive.remove(path or missing)
    audit_event("backup_deleted", filename, detail_of(reason="missing") if missing else None)
    flash(_("Backup %(name)s removed from the list.", name=filename) if missing
          else _("Backup %(name)s deleted.", name=filename), "ok")
    return to_page("backups")


@bp.route("/backups/<filename>/protect", methods=["POST"])
@admin_required
def backup_protect(filename: str):
    """Proteger una copia (``protected=1``: la retención no la elimina, ni aquí ni fuera) o dejar de protegerla."""
    path = backups.backup_path(boot_config(), filename)
    if path is None:
        abort(404)
    protected = request.form.get("protected") == "1"
    try:
        archive.mark(path, retention.PROTECTED, True if protected else None)
    except OSError as exc:
        return action_done("backups", message=_("It could not be noted in the backups folder: %(error)s", error=exc), ok=False)
    audit_event("backup_protected" if protected else "backup_unprotected", filename)
    return action_done("backups", message=_("Backup protected: it is not deleted by itself.") if protected
                       else _("Backup no longer protected: it follows the retention again."))


@bp.route("/backups/<filename>/rebuild-info", methods=["POST"])
@admin_required
def backup_rebuild_info(filename: str):
    """Regenerar los metadatos de una copia (su fichero de al lado) leyéndola entera, que de paso dice si está completa."""
    path = backups.backup_path(boot_config(), filename)
    if path is None:
        abort(404)
    try:
        archive.rebuild_info(path)
        audit_event("backup_info_rebuilt", filename, detail_of(result="ok"))
        flash(_("Metadata of %(name)s rebuilt: the backup is complete.", name=filename), "ok")
    except (BackupError, OSError) as exc:
        audit_event("backup_info_rebuilt", filename, detail_of(result="failed", error=backends.error_text(exc)))
        flash(_("The metadata of %(name)s could not be rebuilt: %(error)s", name=filename,
                error=backends.error_text(exc)), "error")
    return to_page("backups")


search.action("download", _l("Create a backup now"), "settings.page", {"page_key":"backups"}, "backups",
              "copia seguridad backup ahora", order=40)
search.action("upload", _l("Restore a backup"), "settings.page", {"page_key":"backups"}, "backups",
              "restaurar copia seguridad backup restore recuperar", order=41)
