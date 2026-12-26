"""Línea de comandos de StorageWeb: servidor y administración.

    storageweb serve [--dev] [--host H] [--port P]   arranca el servidor
    storageweb user-create admin --role admin           crea un usuario
    storageweb --help                                lista todos los comandos

En el servidor ejecútala con el usuario del servicio: ``sudo storageweb-admin <comando>``.
El idioma de los mensajes sale de STORAGEWEB_LANG, LC_ALL, LC_MESSAGES o LANG (es | en).

Un módulo por grupo de comandos (``server``, ``users``, ``config``, ``security``, ``backup``…). Cada
uno declara los suyos con ``common.command``: añadir un comando no toca este fichero.
"""
from __future__ import annotations

import argparse

from .. import audit_levels, i18n, registry, siem
from ..db import connect
from ..db.connection import acting_as
from ..i18n import _
from ..settings import ConfigError, load_config
from ..settings.runtime import prepare_database
from .common import Command, COMMANDS, config_error, effective

def commands() -> list[Command]:
    registry.import_submodules(__name__)  # cada módulo registra sus comandos al importarse
    return sorted(COMMANDS.values(), key=lambda c: (c.order, c.name))


def build_parser() -> argparse.ArgumentParser:
    """Los textos de ayuda se traducen al construir el parser (idioma activo en ese momento)."""
    parser = argparse.ArgumentParser(prog="storageweb", description=_("StorageWeb: server and administration"))
    parser.add_argument("--config", metavar=_("PATH"),
                        help=_("Path to config.json (default $STORAGEWEB_CONFIG, then /etc/storageweb/config.json)"))
    sub = parser.add_subparsers(dest="cmd", required=True)
    for cmd in commands():
        p = sub.add_parser(cmd.name, help=str(cmd.help))
        if cmd.arguments:
            cmd.arguments(p)
    return parser


def main(argv: list[str] | None = None) -> int:
    token = i18n.set_locale(i18n.from_environment())
    try:
        return _main(argv)
    finally:
        i18n.reset_locale(token)


def _main(argv: list[str] | None) -> int:
    args = build_parser().parse_args(argv)
    cmd = COMMANDS[args.cmd]
    if args.cmd in SERVERS:
        return cmd.run(args)                   # cada petición, a nombre de su persona (no «cli»)
    with acting_as(None, "cli"):               # lo que cambie la orden, a nombre de la línea de órdenes (autoría)
        return _run(cmd, args)


SERVERS = ("serve", "service")              # arrancan el servidor (o el servicio de Windows): no son «cli»


def _run(cmd, args) -> int:
    if not cmd.needs_db:
        return cmd.run(args)
    try:
        cfg = load_config(args.config)
        prepare_database(cfg)
    except ConfigError as exc:
        return config_error(exc)
    conn = connect(cfg["database"])
    _forward_audit(cfg, conn, args)
    try:
        cmd.run(cfg, conn, args)
    finally:
        conn.close()
        siem.FORWARDER.flush()     # que salga lo que la orden haya auditado antes de terminar
    return 0


def _forward_audit(cfg, conn, args) -> None:
    """La auditoría de la CLI (``username = cli``) también va al SIEM, con los ajustes guardados desde la web."""
    try:
        full = effective(cfg, conn, args)
        audit_cfg = full["audit"]
        siem.configure(audit_cfg)
        audit_levels.configure(audit_cfg["min_level"])
        from ..core import notifications
        notifications.configure(full)     # lo que pase aquí se apunta en la cola; lo envía el servicio
    except Exception:  # noqa: BLE001 (la orden se hace igual)
        pass
