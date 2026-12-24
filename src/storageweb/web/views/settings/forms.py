"""Una página por sección de ajustes, con su formulario (se aplica al guardar) y restablecer campos."""
from __future__ import annotations

import json

from flask import abort, flash, g, jsonify, redirect, render_template, request, url_for

from ....core import branding, links, maintenance, passwords, people, sessions, storage, tokens
from ....core.audit.details import parent_target, split_target
from ....core.storage import HOME
from ....core.permissions import PERMISSION_LABELS, ROLE_LABELS
from ....i18n import LOCALES, _, _l, format_size, locale_display_name
from ....providers import local
from ....settings import PERMISSIONS, ROLES, ConfigError, fields, get_path, mask_secrets, runtime_view
from ....settings import store as settings_store
from ... import nav
from ...context import boot_config, external_url, get_db, invalidate_settings, maintenance_state, person_name, runtime, settings
from ...forms import next_url, page_of, per_page, query_arg, remembered
from ...guards import admin_required, audit_event, wants_json
from ..links import listing_context as link_listing
from . import access_forms, auth_forms, bp, security_forms, system_forms
from .common import network_context, save_partial, to_section


SECTIONS = ("general", "appearance", "storage", "quotas", "security_status", "vulnerabilities", "integrity", "auth", "passwords",
            "security",
            "clients", "vscode",
            "sessions", "network",
            "links", "files", "search", "trash", "preview", "audit", "backups", "maintenance", "monitoring",
            "notifications", "system")
SECTION_LABELS = {name: nav.PAGES[name].label for name in SECTIONS}
SECTION_DESCRIPTIONS = {
    "integrity": _l("What changed outside StorageWeb and the check that each file is still what it was (its "
                    "fingerprint): it is blocked until an administrator releases it."),
    "general": _l("Name of the application, default language and time zone."),
    "appearance": _l("How the web looks and what each person starts with: theme, logo and color, tables and "
                     "lists, the file browser, folders and the page of the share links."),
    "storage": _l("Where personal folders live and how they are created."),
    "quotas": _l("How much each personal folder can hold and whether what does not fit is blocked; the usage is "
                 "measured again by a maintenance task."),
    "links": _l("Links to share a file or a folder with people without an account, and drop boxes to receive "
                  "files. Who can create them is the permission «Share with links» of the role."),
    "files": _l("How the server treats files: the largest one, what does not exist for anyone, unfinished uploads "
                "and keeping open pages up to date."),
    "search": _l("How the Search page searches: at the moment, walking the folders, or in an index of the database "
                 "(much faster); its limits, what is read inside the files and the state of the index."),
    "audit": _l("Who did what and when: the log, a summary of what happens, how long it is kept and sending it to a "
                "SIEM."),
    "monitoring": _l("Metrics for Prometheus: what is published, who reads them and how to connect it."),
    "notifications": _l("Notices by email, Microsoft Teams, Telegram or a webhook when something needs attention, "
                        "and the personal ones each person gets by email or Telegram about their own things."),
    "auth": _l("How users sign in. Several methods can be enabled at the same time."),
    "security": _l("Who tries to get in by force: what happened in the last hours, the blocked addresses, the ones "
                   "that are never blocked and when an address or an account is blocked."),
    "passwords": _l("What a new password of a local account must have and which ones are rejected: common ones, "
                    "forbidden words and passwords from known data breaches."),
    "security_status": _l("Security at a glance: key figures, a review of what is right and what to review (with "
                          "where to change it) and the latest security events."),
    "vulnerabilities": _l("Known vulnerabilities and new versions of the installed libraries (Python and JavaScript), "
                          "checked with the button or automatically."),
    "clients": _l("How programs get in: API tokens, the administration API, WebDAV and what other applications "
                  "need (rclone, Cyberduck, WinSCP…). VS Code has its own page."),
    "vscode": _l("What the server sets in the Visual Studio Code extension of whoever synchronizes with it, for "
                 "those folders: it wins over what each person has; a policy of their organization wins over it."),
    "trash": _l("What is deleted goes to the trash of its folder and can be restored. How long it is kept, how much it "
               "can hold and whether it counts for the quota. Who sees it is the permission «See the trash» of the role."),
    "preview": _l("Which files open in the browser without downloading them, how large they can be and whether "
                  "Markdown diagrams are drawn."),
    "backups": _l("The backups (create, restore, download), how many are kept and the copy outside the server; "
                  "how often they are made by themselves, in Maintenance."),
    "maintenance": _l("The scheduled tasks (cleanups, checks, measures): when each one ran, what it found and its "
                      "history, run them now and how often each one runs; and the database."),
    "sessions": _l("Who is signed in now and which API tokens exist. Closing a session signs that browser out on its "
                   "next request."),
    "network": _l("Public address, reverse proxy and HTTPS. The proxy and the certificate are configured outside "
                  "StorageWeb; here you can check that everything matches."),
    "system": _l("This installation (version, server, database, folders and components) with a report to download, "
                 "the startup settings and where each value comes from: default, web, config.json or environment."),
}


# Lo que lee cada página de su formulario (el dict parcial que guarda save_partial): los de cada zona en su módulo
PARSERS = {**access_forms.PARSERS, **security_forms.PARSERS, **system_forms.PARSERS, "auth": auth_forms.parse,
           "maintenance": lambda: _maintenance_schedule(), "notifications": lambda: _notifications()}


# Lo que hace una página después de guardarse, con los ajustes de antes y los de ahora (lo que no es un ajuste: la
# cuenta del correo se desconecta si cambia la aplicación con la que inició sesión)
AFTER_SAVE = {"notifications": lambda before, after: _notifications_saved(before, after),
              "appearance": lambda before, after: _appearance_saved(before, after)}
# Lo que se conserva de la dirección al volver tras guardar (Apariencia → Explorador: la persona elegida)
# Lo de la dirección que sigue al volver tras guardar (Mantenimiento: la pestaña abierta, la única que se pinta entera)
KEEP_ARGS = {"appearance": ("user_uid",), "vscode": ("group_uid", "setting"), "maintenance": ("mtab",)}


def _appearance_saved(before: dict, after: dict) -> None:
    from .browse import defaults_saved, save_person  # noqa: PLC0415 (importa este paquete)
    defaults_saved(before, after)
    save_person(before)


def _notifications_saved(before: dict, after: dict) -> None:
    from .notifications import after_save  # noqa: PLC0415 (importa este paquete)
    after_save(before, after)


def _notifications() -> dict:
    from .notifications import parse  # noqa: PLC0415 (importa este paquete)
    return parse()


def _maintenance_schedule() -> dict:
    """Mantenimiento: Programación (cada cuánto) y, de la pestaña Base de datos, Cuánto se guarda (ajustes de varias
    secciones, cada uno en la suya)."""
    from . import retention  # noqa: PLC0415 (importa este paquete)
    from .maintenance import parse_schedule  # noqa: PLC0415
    found = parse_schedule()
    for section, values in retention.parse().items():
        found.setdefault(section, {}).update(values)
    return found


def _share_rows(rows) -> list[dict]:
    """Los enlaces para la tabla de la administración: con su estado, sin el token (ni cifrado: un administrador no
    abre los enlaces de los demás desde aquí; los puede revocar)."""
    out, cfg = [], settings()
    for row in rows:
        parent_rel, _slash, name = (row["rel"] or "").rpartition("/")
        address = storage.address_of(cfg, row["root_key"])
        out.append({**{k: row[k] for k in row.keys() if k not in ("token_hash", "token_enc", "password_hash")},
                    "has_password": bool(row["password_hash"]), "state": links.state(row),
                    "name": name or row["rel"] or address, "parent_target": f"{address}:/{parent_rel}"})
    return out


# Acceso → Enlaces, pestaña Enlaces: el filtro de tipo (?lkind=, se recuerda) además del de estado
LINK_KINDS = {"all": _l("All kinds"), "download": _l("To download"), "upload": _l("Drop boxes"),
              "password": _l("With a password"), "soon": _l("Expire this week")}


# … y cómo se ven: un enlace por fila o un archivo por fila (?lview=, se recuerda)
LINK_VIEWS = {"links": _l("Links"), "files": _l("By file")}


def _link_kind_ok(row: dict, kind: str, soon: str) -> bool:
    return {"all": True, "download": row["mode"] == "download", "upload": row["mode"] == "upload",
            "password": row["has_password"],
            "soon": row["state"] == "ok" and bool(row["expires_at"]) and row["expires_at"] <= soon}[kind]


def _admin_links(every) -> tuple[list[dict], dict]:
    """Los enlaces de la pestaña Enlaces con la búsqueda (?q=: el archivo, la carpeta o quién lo compartió, sin
    acentos ni mayúsculas), el tipo (?lkind=), los de un solo archivo (?target_key=clave:/ruta y, en una carpeta personal,
    ?owner_uid=<uid de su dueño>: «home:/» es de cada uno) y
    lo de la lista por estado (link_listing); con la vista por archivo (?lview=files, se recuerda), también sus filas
    (``link_files``: core/links/page.by_file)."""
    from ....clock import iso, utcnow  # noqa: PLC0415
    from ....core.links import page as link_page  # noqa: PLC0415
    from ....text import fold  # noqa: PLC0415
    from datetime import timedelta  # noqa: PLC0415
    query = query_arg()
    kind = remembered("lkind", "admin_links_kind", list(LINK_KINDS), "all")
    one = (request.args.get("target_key") or "").strip()
    one_owner = (request.args.get("owner_uid") or "").strip()
    view = "links" if one else remembered("lview", "admin_links_view", list(LINK_VIEWS), "links")
    soon = iso(utcnow() + timedelta(days=7))
    q = fold(query)
    names = {}
    owners: dict = {}            # el uid de cada dueño: la ventana de sus enlaces (links.at) y su carpeta personal
    rows = []
    for r in _share_rows(every):
        if r["owner_id"] not in owners:
            person = people.get_by_id(get_db(), r["owner_id"]) if r["owner_id"] else None
            owners[r["owner_id"]] = person["uid"] if person else None
        r["owner_uid"] = owners[r["owner_id"]]
        r["home_owner_uid"] = r["owner_uid"] if r["root_key"] == HOME else None
        if not _link_kind_ok(r, kind, soon):
            continue
        if one and (f"{r['root_key']}:/{r['rel']}" != one or (r["home_owner_uid"] or "") != one_owner):
            continue
        if q:
            who = names.setdefault(r["owner_id"], person_name(r["owner"], id=r["owner_id"]))
            if q not in fold(f"{r['parent_target']} {r['name']} {r['owner']} {who}"):
                continue
        rows.append(r)
    listed, extra = link_listing(rows, "admin_links_show")
    files = link_page.by_file(listed, extra["link_activity"]) if view == "files" else []
    # Por páginas (?lpage=, ?lper=, se recuerda), ordenada entera en el servidor (?sort=&order=, tables.js)
    sorts = link_page.FILE_SORTS if view == "files" else link_page.LINK_SORTS
    sort = request.args.get("sort", "")
    sort = sort if sort in sorts else ""
    descending = request.args.get("order") == "desc"
    shown = link_page.sort_rows(files if view == "files" else listed, sorts, sort, descending,
                                name_of=lambda r: names.setdefault(r["owner_id"], person_name(r["owner"], id=r["owner_id"])),
                                activity=extra["link_activity"])
    size, sizes = per_page("admin_links_per_page", arg="lper")
    page, pages = page_of(len(shown), size, arg="lpage")
    pager = {"page": page, "pages": pages, "total": len(shown), "size": size, "sizes": sizes,
             "sort": sort, "order": "desc" if descending else "asc"}
    shown = shown[(page - 1) * size:page * size]
    if view == "files":
        files = shown
    else:
        listed = shown
    one_root_key, one_rel = split_target(one)
    one_name = one_rel.rpartition("/")[2]
    # «link_type»: «link_kind» es ya una macro de links/_filter.html, que la taparía en la plantilla
    return listed, {**extra, "link_query": query, "link_type": kind, "link_types": LINK_KINDS, "link_view": view,
                    "link_views": LINK_VIEWS, "link_files": files, "link_pager": pager, "link_target_key": one, "link_target_owner_uid": one_owner,
                    "link_file_name": one_name or one,
                    "link_file_parent": parent_target(f"{storage.address_of(settings(), one_root_key)}:/{one_rel}"),
                    "link_narrowed": bool(q or one or kind != "all")}


def _display(draft: dict | None) -> dict:
    """Lo que se muestra tras un error: los ajustes efectivos con lo que escribió el admin encima."""
    if not draft:
        return settings()
    return {**settings(), **draft}


# --------------------------------------------------------------------------- páginas

def _context(section: str, cfg: dict) -> dict:
    # Lo que guarda StorageWeb no sale como «cambiado» ni con Restablecer; fijado en config.json o el entorno, sí
    defaults = runtime().defaults()
    # «modificado» y Restablecer solo donde es un cambio (fields.is_change); un secreto guardado, su *Borrar*
    origins = {field: source for field, source in runtime().origins(get_db(), cfg).items()
               if not (source == "web" and not fields.is_change(field, get_path(defaults, field))
                       and not fields.is_secret(field))}
    info = runtime().info(get_db())
    return {
        "section": section, "cfg": cfg, "SECTION_LABELS": SECTION_LABELS,
        "description": SECTION_DESCRIPTIONS.get(section, ""), "origins": origins,
        "is_locked": lambda field: bool(runtime().lock_of(field)), "is_secret": fields.is_secret,
        # «file»/«env» si está fijado (también un campo de un proveedor de una lista: auth.oidc.providers.<uid>.<campo>)
        "lock_source": lambda field: runtime().lock_of(field),
        "default_text": lambda field: fields.display(field, get_path(runtime().defaults(), field)),
        "form_default": lambda field: fields.form_value(field, get_path(runtime().defaults(), field)),
        "profile": runtime().profile,
        "info": info, "locales": [(code, locale_display_name(code)) for code in LOCALES],
        "server_tz": maintenance.server_tz_label(),
        "login_arts": list(branding.LOGIN_ART_LABELS.items()),
        "link_layouts": branding.LINK_LAYOUT_TEXTS,
        "unsaved_marks": branding.UNSAVED_MARK_TEXTS,
        "link_panels": branding.LINK_PANEL_TEXTS,
        "primary_colors": branding.PRIMARY_COLORS,
        "permissions": PERMISSIONS, "PERMISSION_LABELS": PERMISSION_LABELS,
        "ROLES": ROLES, "ROLE_LABELS": ROLE_LABELS,
        "metrics_token_set": bool(settings()["metrics"]["token"]),
        "metrics_url": external_url("metrics.metrics_page"),
    }


def _origin_rows(origins: dict) -> list[dict]:
    """Campos que no tienen su valor predeterminado (o que están bloqueados), con su origen, su página y, los
    guardados desde la web, quién y cuándo los cambió."""
    order = {"env": 0, "file": 1, "web": 2}
    changes = runtime().changes(get_db())
    return [{"field": field, "label": fields.label(field), "origin": origin,
             "value": fields.display(field, get_path(settings(), field)),
             "changed": changes.get(field) if origin == "web" else None,
             "url": nav.PAGES[nav.page_for_path(field)].url() + "#f-" + field.replace(".", "-")}
            for field, origin in sorted(origins.items(), key=lambda item: (order[item[1]], item[0]))]


def _render(section: str, cfg: dict, status: int = 200, error: ConfigError | None = None):
    ctx = _context(section, cfg)
    if section == "system":
        boot = boot_config()
        ctx.update(boot={"config_path": boot["_config_path"], "database": boot["database"], "host": boot["server"]["host"],
                         "port": boot["server"]["port"], "max_upload_mb": boot["server"]["max_upload_mb"],
                         "behind_proxy": boot["server"]["behind_proxy"],
                         "cookie_secure": boot["session"]["cookie_secure"]},
                   effective_json=json.dumps(mask_secrets(runtime_view(settings())), indent=2, ensure_ascii=False),
                   origin_rows=_origin_rows(ctx["origins"]), info=ctx["info"],
                   profiles=settings_store.profiles(get_db()))
        from . import system as system_info  # noqa: PLC0415 (system importa este paquete)
        ctx.update(system_info.context(ctx["origin_rows"]))
    if section == "network":
        ctx.update(network_context(cfg))
    if section == "links":
        every = links.all_links(get_db())                 # una lectura: la tabla, la banda y Ahora
        rows, extra = _admin_links(every)
        ctx.update(share_links=rows, **extra)
        from ....core import periods  # noqa: PLC0415
        from ....core.links import page as link_page  # noqa: PLC0415
        period = remembered("lperiod", "links_period", list(link_page.PERIODS), "7d")
        link_band, link_now = link_page.context(get_db(), cfg, period, every)
        ctx.update(link_band=link_band, link_now=link_now,
                   link_period_labels={k: periods.LABELS[k] for k in link_page.PERIODS}, period_labels=periods.LABELS,
                   link_series=link_page.SERIES_LABELS, link_icons=link_page.ICONS, link_event_labels=links.EVENT_LABELS)
    if section == "trash":
        from .trash_page import context as trash_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(trash_context(cfg))
    if section in ("storage", "quotas"):
        from .homes_page import context as homes_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(homes_context(section, cfg))
    if section == "preview":
        from .preview_page import context as preview_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(preview_context(cfg))
    if section == "passwords":
        # La lista de comunes y su tarea (Lista de contraseñas comunes): cada cuánto se descarga sola y la próxima
        from .maintenance import how_often, next_text  # noqa: PLC0415 (importa este paquete)
        task, eff = maintenance.find_task("password_list"), settings()
        scheduled = bool(task.hours(eff))
        from .passwords import tester_rows  # noqa: PLC0415 (importa este paquete)
        ctx.update(pw_band={"tone": "ok" if cfg["security"]["password_check"] else "warn"},
                   password_kinds=list(local.KIND_LABELS.items()),
                   password_list=passwords.status(boot_config()["data_dir"]),
                   password_rules=tester_rows("", "", local.rules(eff)),       # el probador: las reglas, esperando
                   password_list_task={"scheduled": scheduled, "runs": task.available(eff),
                                       "every": how_often(task, eff) if scheduled else "",
                                       "next": next_text(task, eff, maintenance_state().get(task.name)) if scheduled
                                       else ""})
    if section == "security_status":
        from .security_status import security_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(security_context(cfg))
    if section == "vulnerabilities":
        from .vulnerabilities import vulnerabilities_context  # noqa: PLC0415
        ctx.update(vulnerabilities_context())
    if section == "files":
        from .files import context as files_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(files_context(cfg))
    if section == "search":
        from .search import context as search_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(search_context(cfg))
    if section == "integrity":
        from .integrity import context as integrity_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(integrity_context(cfg))
    if section == "general":
        from .general import context as general_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(general_context(cfg))      # las muestras de sus tres tarjetas: idiomas, hora de la zona, próxima tarea
    if section == "appearance":
        from .browse import context as browse_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(browse_context())          # la tabla de lo de serie (lo escrito va en sus campos ocultos) y las personas
    if section == "security":
        from .ips import context as blocking_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(blocking_context(cfg))
    if section == "clients":
        from .apps import context as apps_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(apps_context(cfg))
    if section == "vscode":
        from .vscode import context as vscode_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(vscode_context(cfg))
    if section == "audit":
        from .audit import context as audit_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(audit_context(cfg))
    if section == "monitoring":
        from .monitoring_page import context as monitoring_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(monitoring_context(cfg))
    if section == "backups":
        from .backups_page import context as backups_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(backups_context(cfg))
    if section == "maintenance":
        from .maintenance import context as maintenance_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(maintenance_context(settings(), maintenance_state(), error.field if error else None))
    if section == "sessions":
        rows = sessions.list_all(get_db())
        ctx.update(sessions=rows, current_session_id=g.get("session_id"), all_tokens=tokens.list_all(get_db()),
                   session_users=len({r["user_id"] for r in rows}),
                   lifetime_hours=boot_config()["session"]["lifetime_hours"],
                   max_hours=boot_config()["session"]["max_hours"])
    if section == "auth":
        ctx.update(auth_forms.context(cfg), user_counts=people.count_by_source(get_db()))
        from .signin import context as signin_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(signin_context(cfg, ctx))
    if section == "notifications":
        from .notifications import context as notifications_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(notifications_context(cfg))
    return render_template(f"admin/settings/{section}.html", error=error,
                           error_field=error.field if error else None, **ctx), status


@bp.route("", methods=["GET", "POST"])
@admin_required
def index():
    return redirect(url_for("settings.section", section="general"), code=303 if request.method == "POST" else 302)


@bp.route("/<section>", methods=["GET", "POST"])
@admin_required
def section(section: str):
    if section == "server_folders":        # la de antes: ahora, el disco del servidor en Sistema → Almacenamiento
        return redirect(url_for("locations.disk", ltab="allowed"))
    if section not in SECTIONS:
        abort(404)
    if request.method == "POST":
        if section not in PARSERS:
            abort(405)
        before = settings()
        draft, error = save_partial(PARSERS[section])
        if error:
            return _render(section, _display(draft), 400, error)
        if section in AFTER_SAVE:
            AFTER_SAVE[section](before, settings())
        audit_event("settings_updated", None, section)
        flash(_("Settings saved and applied."), "info")
        keep = {k: request.args[k] for k in KEEP_ARGS.get(section, ()) if request.args.get(k)}
        return redirect(url_for("settings.section", section=section, **keep))
    return _render(section, settings())


@bp.route("/reset", methods=["POST"])
@admin_required
def reset():
    runtime().reset(get_db(), g.user["username"])
    invalidate_settings()
    audit_event("settings_reset")
    flash(_("Web settings discarded: the default values apply again."), "info")
    return to_section("system")


@bp.route("/reset-field", methods=["POST"])
@admin_required
def reset_field():
    field = request.form.get("field", "")
    target = next_url(nav.PAGES[nav.page_for_path(field)].url())
    def done(message: str = "", ok: bool = True):
        # A admin/forms.js (data-quiet), JSON: el aviso y la parte del campo se renueva, sin recargar la página
        if wants_json():
            return jsonify(ok=ok, message=message)
        if message:
            flash(message, "info" if ok else "error")
        return redirect(target)
    if runtime().origins(get_db(), settings()).get(field) != "web" or fields.is_managed(field):
        return done()
    try:
        runtime().reset_path(get_db(), field, g.user["username"])
    except ConfigError as exc:
        return done(_("It cannot be reset: %(error)s", error=exc), False)
    invalidate_settings()
    audit_event("settings_field_reset", None, field)
    return done(_("«%(field)s» deleted.", field=fields.label(field)) if fields.is_secret(field) else
                _("«%(field)s» has its default value again.", field=fields.label(field)))
