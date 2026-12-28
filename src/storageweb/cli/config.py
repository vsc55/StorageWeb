"""Comandos de base de datos, configuración y auditoría."""
from __future__ import annotations

from .. import providers
from ..core import groups as group_core, locations, people, storage
from ..core import audit
from ..core.audit.details import detail_of
from ..i18n import _, _l
from ..settings import read_config_file
from ..settings.unknown import unknown_settings
from .common import command


@command("db-init", _l("Create the database or apply pending migrations"), order=20)
def cmd_db_init(cfg, conn, args):
    print(_("Database ready: %(path)s", path=cfg["database"]))


def _audit_list_args(p):
    from ..audit_levels import LEVELS
    p.add_argument("--limit", type=int, default=50, help=_("Maximum number of entries"))
    p.add_argument("--username", help=_("Filter by user"))
    p.add_argument("--level", choices=LEVELS, help=_("Only from this level up"))


@command("audit-list", _l("Show the audit log"), _audit_list_args, order=100)
def cmd_audit_list(cfg, conn, args):
    username, user_uid = people.filter_of(conn, name=args.username)   # una cuenta: también lo de antes de renombrarse
    for r in audit.recent(conn, args.limit, username=username, user_uid=user_uid, min_level=args.level):
        print(f"{r['at']}  {r['level']:<8} {r['username'] or '-':<25} {r['action']:<16} {r['target'] or '':<40} "
              f"{r['ip'] or ''} {r['detail'] or ''}")


@command("config-check", _l("Validate the configuration and warn if there is no administrator"), order=110)
def cmd_config_check(cfg, conn, args):
    """``config-check``: enseña la configuración de arranque y avisa de los ajustes que no existen y de que no haya
    administrador. Lee ``config.json`` y el entorno: lo que se haya guardado desde la web no sale aquí."""
    rows = [
        (_("Config"), cfg["_config_path"]),
        (_("Database"), cfg["database"]),
        (_("Homes"), locations.where(cfg, cfg["storage"]["home_location"], storage.home_template_of(cfg))),
        (_("Language"), cfg["default_locale"]),
        (_("Public address"), cfg["network"]["public_url"] or _("(host of each request)")),
        (_("Proxy"), _("yes, %(hops)s hop(s)", hops=cfg["network"]["proxy_hops"]) if cfg["server"]["behind_proxy"]
         else _("no")),
        (_("Sign-in"), " ".join(f"{m.key}={m.enabled(cfg)}" for m in providers.methods())),
    ]
    for loc in cfg["storage"]["locations"]:
        rows.append((_("Location"), f"{loc['label']:<15} {locations.describe(loc)}  {loc['uid']}"))
    for s in cfg["storage"]["shares"]:
        exists = locations.local_exists(s["location_uid"], s["path"])
        state = _("remote") if exists is None else _("OK") if exists else _("MISSING")
        users = ["*" if u == "*" else (people.get_by_uid(conn, u) or {"username": u})["username"] for u in s["users"]]
        rows.append((_("Share"), f"{s['address']:<15} {locations.where(cfg, s['location_uid'], s['path'])} [{state}] "
                                 f"ro={s['read_only']} "
                                 f"users={users} groups={group_core.names_of(conn, s['groups'])}  {s['uid']}"))
    width = max(len(label) for label, _value in rows) + 2
    for label, value in rows:
        print(f"{label + ':':<{width}}{value}")
    for name, similar in unknown_settings(read_config_file(cfg["_config_path"])[0]):
        print(_("WARNING: %(name)s is not a setting and does nothing; did you mean %(similar)s?", name=name, similar=similar)
              if similar else _("WARNING: %(name)s is not a setting and does nothing.", name=name))
    if people.count_admins(conn) == 0:
        print(_("WARNING: there is no administrator. Create one with: user-create <user> --role admin"))
    print(_("Valid configuration."))


@command("settings-reset", _l("Discard the settings saved from the web and go back to the default values"), order=120)
def cmd_settings_reset(cfg, conn, args):
    """Vía de rescate si unos ajustes web dejan a todos sin poder entrar."""
    from ..settings import store

    store.put_doc(conn, cfg["settings_profile"], {}, "cli")
    audit.log(conn, "settings_reset", username="cli", detail=detail_of(profile=cfg["settings_profile"]))
    print(_("Web settings of the profile %(profile)s discarded: the default values apply again, except what "
            "config.json and the environment set (the service notices on the next request).",
            profile=cfg["settings_profile"]))
