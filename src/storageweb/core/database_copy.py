"""Pasar la base de datos a otro sitio, aunque sea de otro motor (``storageweb db-copy``, ADR 0026).

El origen solo se lee. El destino tiene que estar sin usar, y se llena entero o no se llena. Al acabar se comparan las
filas de los dos: si algo no cuadra se dice, y el destino no se usa."""
from __future__ import annotations

import tempfile
from pathlib import Path

from ..databases import SQLITE, engine_of
from ..db import copies
from ..db.connection import NoDriverError, can_create, connect, finder_path, init_db, row_counts, schema_version, table_names
from ..db.types import DatabaseError
from ..i18n import _
from ..settings.errors import UserError
from . import audit
from .audit.details import detail_of


class CopyError(UserError):
    """No se puede copiar, o la copia no ha salido bien: por qué."""


def check(source: str, target: str) -> int:
    """Comprueba que ``source`` se puede copiar a ``target``, sin cambiar nada: cuántas filas son. :class:`CopyError`
    si no se puede."""
    if source == target:
        raise CopyError(_("The database is already there: %(path)s", path=target))
    try:
        _check_target(target)
        conn = connect(source)
        try:
            return sum(row_counts(conn, table_names(conn)).values())
        finally:
            conn.close()
    except NoDriverError as exc:
        raise CopyError(_("The library to connect to %(engine)s is missing: install %(package)s.", engine=exc.name,
                          package=exc.extra)) from exc
    except DatabaseError as exc:
        raise CopyError(_("The database %(path)s cannot be used: %(error)s", path=target, error=exc)) from exc


def _check_target(database: str) -> None:
    """Que en el destino se pueda escribir y no haya cuentas. Una copia que falla a medias no las deja, y se puede volver
    a intentar."""
    if engine_of(database) == SQLITE and not Path(database).exists():
        return
    conn = connect(database)
    try:
        if schema_version(conn) and row_counts(conn, ["users"])["users"]:
            raise CopyError(_("%(path)s already has accounts: the copy only goes to an empty database.", path=database))
        if not can_create(conn):
            raise CopyError(_("The account cannot create tables in %(path)s: it needs every permission on that database.",
                              path=database))
    finally:
        conn.close()


def run(source: str, target: str, data_dir: str) -> int:
    """Copia ``source`` a ``target`` y lo compara: cuántas filas han pasado. ``data_dir``: donde se hace la copia
    intermedia, que lleva todos los datos."""
    rows = check(source, target)
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data_dir, prefix=".copy-") as folder:
        middle = Path(folder) / "storageweb.db"
        try:
            copies.copy(source, middle)
            init_db(target)
            copies.overwrite(middle, target)
            if finder_path(source) != finder_path(target) and Path(finder_path(source)).exists():
                copies.overwrite(Path(finder_path(source)), finder_path(target))
            different = copies.different_tables(middle, target)
        except copies.DamagedDatabaseError as exc:
            raise CopyError(_("The database is damaged: restore a backup before copying it.")) from exc
        except DatabaseError as exc:
            raise CopyError(_("The copy could not be made: %(error)s", error=exc)) from exc
    if different:
        raise CopyError(_("The copy is not the same as the original (%(tables)s): do not use it.",
                          tables=", ".join(different)))
    conn = connect(target)
    try:
        audit.log(conn, "database_copied", None, username="cli", detail=detail_of(rows=rows))
    finally:
        conn.close()
    return rows
