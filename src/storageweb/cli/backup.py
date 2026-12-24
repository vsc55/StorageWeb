"""Copias de seguridad: crear, listar y restaurar."""
from __future__ import annotations

import sys
from pathlib import Path

from ..db import connect
from ..core import audit
from ..core.audit.details import detail_of
from ..i18n import _, _l
from ..settings import ConfigError, load_config
from .common import _fail, command, effective


def _backup_dir(cfg, args) -> Path:
    return Path(args.folder) if args.folder else Path(cfg["data_dir"]) / "backups"


def _backup_create_args(p):
    p.add_argument("--folder", help=_("Destination folder (default <data_dir>/backups)"))
    p.add_argument("--keep", type=int, help=_("Keep only the N most recent backups in the folder"))
    p.add_argument("--no-offsite", action="store_true",
                   help=_("Do not send it outside the server even if maintenance.offsite_location is set"))


@command("backup-create", _l("Back up the database, config.json and secret_key"), _backup_create_args, order=140)
def cmd_backup_create(cfg, conn, args):
    from ..core import backups, maintenance
    from ..core.backups import archive

    try:
        path = archive.create(cfg, _backup_dir(cfg, args), keep=args.keep)
    except archive.BackupError as exc:
        _fail(_("Error: %(error)s", error=exc))
    print(path)
    # La ubicación puede estar elegida desde la web: con los ajustes efectivos, no solo config.json
    error = backups.backup_made(conn, effective(cfg, conn, args), path, "cli", "cli", send=not args.no_offsite)
    if error:
        _fail(_("The backup was made, but it could not be sent outside the server: %(error)s", error=error))


def _backup_list_args(p):
    p.add_argument("--folder", help=_("Backup folder (default <data_dir>/backups)"))


@command("backup-list", _l("List the backups in a folder"), _backup_list_args, order=141)
def cmd_backup_list(cfg, conn, args):
    from ..core.backups import archive

    for path in archive.list_backups(_backup_dir(cfg, args)):
        try:
            m = archive.read_manifest(path)
            print(_("%(path)s  %(date)s  v%(version)s  schema %(schema)s", path=path, date=m["created_at"],
                    version=m["storageweb_version"], schema=m["schema_version"]))
        except archive.BackupError as exc:
            print(_("%(path)s  (not valid: %(error)s)", path=path, error=exc))


def _backup_restore_args(p):
    p.add_argument("archive", help=_("storageweb-backup-*.tar.gz file"))
    p.add_argument("--force", action="store_true",
                   help=_("Replace the existing database (a copy .antes-de-restaurar-* is kept first)"))
    p.add_argument("--config-to", help=_("Write the config.json from the backup to this path"))


@command("backup-restore", _l("Restore a backup (with the service stopped)"), _backup_restore_args, needs_db=False, order=142)
def cmd_backup_restore(args) -> int:
    """Se ejecuta sin abrir antes la base de datos (podría no existir o estar dañada)."""
    from ..core.backups import archive

    try:
        cfg = load_config(args.config)
        manifest = archive.restore(cfg, Path(args.archive), force=args.force,
                                  config_to=Path(args.config_to) if args.config_to else None)
    except (ConfigError, archive.BackupError) as exc:
        print(_("Error: %(error)s", error=exc), file=sys.stderr)
        return 1
    conn = connect(cfg["database"])
    try:
        audit.log(conn, "backup_restored", args.archive, username="cli",
                  detail=detail_of(created_at=manifest["created_at"], version=manifest["storageweb_version"]))
    finally:
        conn.close()
    print(_("Restored the backup from %(date)s (StorageWeb %(version)s, schema %(old)s -> %(new)s).",
            date=manifest["created_at"], version=manifest["storageweb_version"],
            old=manifest["schema_version"], new=manifest["restored_schema_version"]))
    if args.config_to:
        print(_("config.json from the backup saved to %(path)s", path=args.config_to))
    return 0
