"""Pasar la base de datos a otro sitio."""
from __future__ import annotations

import getpass
import sys

from ..databases import SQLITE, engine_of
from ..i18n import _, _l, ngettext
from ..settings import ConfigError, loader
from .common import _fail, command


def _db_copy_args(p):
    p.add_argument("target", help=_("Where to copy it: the path of a file, postgresql://user@server/database or "
                                     "mysql://user@server/database"))
    p.add_argument("--dry-run", action="store_true", help=_("Only check that it can be done, without copying anything"))
    p.add_argument("--password-stdin", action="store_true",
                   help=_("Read the password of the server from the standard input"))


@command("db-copy", _l("Copy the database to another place, also from SQLite to a server or back (with the service "
                       "stopped)"), _db_copy_args, order=21)
def cmd_db_copy(cfg, conn, args):
    """``db-copy``: copia la base de datos en uso a una vacía y comprueba que es igual. No cambia la configuración ni
    la base de datos de ahora."""
    from ..core import database_copy

    password = ""
    if engine_of(args.target) != SQLITE:
        password = (sys.stdin.readline().rstrip("\r\n") if args.password_stdin
                    else getpass.getpass(_("Password of the database server: ")))
    try:
        target = loader.place_of_database(args.target, password, cfg["data_dir"])
        rows = (database_copy.check(cfg["database"], target) if args.dry_run
                else database_copy.run(cfg["database"], target, cfg["data_dir"]))
    except (ConfigError, database_copy.CopyError) as exc:
        _fail(_("Error: %(error)s", error=exc))
    if args.dry_run:
        print(ngettext("It can be copied: %(num)s row. Nothing has been changed.",
                       "It can be copied: %(num)s rows. Nothing has been changed.", rows))
        return
    print(ngettext("Copied and checked: %(num)s row.", "Copied and checked: %(num)s rows.", rows))
    print(_("To use it, set «database» to %(path)s in config.json and start StorageWeb.", path=target))
    if password:
        print(_("The password goes in «database_password» or in the variable STORAGEWEB_DATABASE_PASSWORD."))
