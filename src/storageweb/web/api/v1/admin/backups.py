"""API de administración: las copias de seguridad (*Sistema → Copias de seguridad*).

    GET    /api/v1/admin/backups                            las copias de seguridad del servidor
    POST   /api/v1/admin/backups                            hacer una ahora (y enviarla fuera, si está configurado)
    DELETE /api/v1/admin/backups/{name}                     eliminar una

Fuera de la API, a propósito: restaurar y descargar copias (llevan la clave de cifrado y sustituyen la base de
datos: se hacen mirando, en la web). Mismas funciones que ``web/views/settings/backups.py``, y misma auditoría.
"""
from __future__ import annotations

from flask import abort, g

from .....core import backends, backups
from .....core.backups import retention
from .....core.backups.archive import BackupError
from ....context import boot_config, get_db, settings
from ....guards import audit_event, client_ip
from .common import admin_bp


@admin_bp.route("/backups")
def backups_list():
    return {"backups": backups.list_backups(boot_config())}


@admin_bp.route("/backups", methods=["POST"])
def backups_create():
    """Una copia ahora (y fuera del servidor, si está configurado: ``offsite_error`` si falló el envío)."""
    try:
        path = backups.create_backup(boot_config(), by_hand=True)
    except (BackupError, OSError) as exc:
        abort(502, description=backends.error_text(exc))
    offsite_error = backups.backup_made(get_db(), settings(), path, g.user["username"], "api", ip=client_ip(),
                                         rule=retention.policy(settings()))
    return {"name": path.name, "size": path.stat().st_size,
            "offsite_error": str(offsite_error) if offsite_error else None}, 201


@admin_bp.route("/backups/<filename>", methods=["DELETE"])
def backups_delete(filename: str):
    path = backups.backup_path(boot_config(), filename)
    if path is None:
        abort(404)
    path.unlink()
    audit_event("backup_deleted", filename)
    return "", 204
