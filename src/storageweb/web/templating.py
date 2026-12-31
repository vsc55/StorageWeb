"""Plantillas: i18n de Jinja, filtros y las variables comunes a todas las páginas."""
from __future__ import annotations

import time
from pathlib import Path

from flask import Flask, g, request, url_for
from jinja2 import FileSystemBytecodeCache, pass_eval_context
from markupsafe import Markup

from .. import __version__, audit_levels, i18n, versions
from ..i18n import _l
from ..core import branding, diagnostics, people, permissions, roles, storage, tokens, trash
from ..core.permissions import is_admin
from .. import providers
from ..providers import local
from ..settings import env_name, location_types
from ..text import ua_summary
from . import guards, js_messages, nav
from .context import admin_alerts, boot_config, get_db, people_for, person, person_name, runtime, settings
from .guards import csrf_token
from .views.profile import THEME_ICONS, THEME_LABELS, THEMES, current_theme



AUDIT_LEVEL_LABELS = {"debug": _l("Debug"), "info": _l("Information"), "warning": _l("Warning"), "error": _l("Error"),
                      "critical": _l("Critical")}

SOFT_PAGES = "/home /files /f/ /recent /search /trash /view/ /edit/ /admin/ /profile /links/"


def _admin_nav(user) -> dict:
    """Zonas de la administración, página actual y avisos (solo para administradores)."""
    if not is_admin(user):
        return {"nav_zones": (), "nav_zone": None, "nav_page": None, "admin_alert_count": 0, "banner_alert": None}
    every = admin_alerts()
    found = [a for a in every if a["tone"] != "info"]
    cfg = settings()
    return {**nav.context(runtime().modified_paths(get_db(), cfg), runtime().locked(), runtime().defaults(), cfg),
            "admin_alert_count": len(found),
            # Cada aviso pone su punto en su página y en las que enseñan lo mismo (alerts.alert ``also``)
            "nav_alert_pages": {p for a in found for p in (a["page"], *a.get("also", ()))},
            # Informativos con punto (ámbar): algo que hacer en esa página, sin urgencia (alerts.alert ``mark``)
            "nav_mark_pages": {p for a in every if a["tone"] == "info" and a.get("mark")
                               for p in (a["page"], *a.get("also", ()))},
            # El secreto de Entra ID se avisa en todas las páginas (en el Resumen ya sale en la lista)
            "banner_alert": next((a for a in found if a["key"].startswith("secret_")), None)}


def _brand() -> dict:
    cfg = settings()
    color = cfg["branding"]["primary_color"]
    found = {kind: branding.image_path(cfg, kind) for kind in branding.IMAGES}
    # La versión va en las URL (se cachean una hora): cambia con el color y con cada imagen subida
    version = color + "".join(f"{p.name}{int(p.stat().st_mtime)}" for p in found.values() if p)
    return {"color": color, "logo": bool(found["logo"]), "login_image": bool(found["login_image"]),
            "link_image": bool(found["link_image"]),
            "login_art": branding.pick_login_art(cfg["branding"]["login_art"]),
            "version": version or "0"}


def _bytecode_cache(app: Flask) -> None:
    """Las plantillas compiladas, guardadas en ``<data_dir>/cache/templates``: compilarlas es lo caro de la primera vez
    que se pinta una página (la de Inicio de sesión, unas 85: ~2 s), y sin esto se repetía tras cada arranque —en
    desarrollo, cada vez que cambia un .py—. Jinja comprueba el texto de cada plantilla (una que cambió se vuelve a
    compilar) y su versión. Sin sitio donde escribir, se compilan en memoria como antes."""
    folder = Path(app.config["SW"]["data_dir"]) / "cache" / "templates"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    app.jinja_env.bytecode_cache = FileSystemBytecodeCache(str(folder))


@pass_eval_context
def _translate(eval_ctx, message: str, /, **values) -> str:
    """El ``_()`` de las plantillas, igual que el de Jinja (``newstyle``: el texto traducido es HTML y lo que se le
    pone, escapado) sin pasar por cuatro funciones ni copiar las variables del bucle en cada texto: una carpeta de 100
    archivos pide 500."""
    text = i18n.raw_gettext(message)
    if eval_ctx.autoescape:
        text = Markup(text)
    return text % values if values or "%" in text else text


def init_templating(app: Flask) -> None:
    """Prepara Jinja: la traducción, los filtros y lo que tienen a mano todas las plantillas. Lo que depende de la
    petición (la persona, el idioma, el menú) va en ``inject_globals``."""
    _bytecode_cache(app)
    # i18n: {{ _("Text") }}, {{ _("Hi %(name)s", name=x) }}, {{ ngettext(...) }}
    app.jinja_env.add_extension("jinja2.ext.i18n")
    app.jinja_env.install_gettext_callables(i18n.raw_gettext, i18n.raw_ngettext, newstyle=True,
                                            pgettext=i18n.pgettext)
    app.jinja_env.globals["_"] = _translate
    app.jinja_env.filters["datetime"] = i18n.format_datetime
    app.jinja_env.filters["date"] = i18n.format_date
    app.jinja_env.filters["day"] = i18n.format_day          # el día, corto y sin año: «28 nov»
    app.jinja_env.filters["time"] = i18n.format_time        # solo la hora («21:14»)
    app.jinja_env.filters["filesize"] = i18n.format_size
    app.jinja_env.filters["number"] = i18n.format_number      # 12.345 (los miles, según el idioma)
    app.jinja_env.filters["duration"] = i18n.format_duration
    app.jinja_env.filters["ago"] = i18n.duration_since      # cuánto hace de una fecha guardada: «2 horas»
    app.jinja_env.filters["ago_short"] = i18n.duration_since_short   # lo mismo, corto: «2 h» (una cifra grande)
    app.jinja_env.filters["until"] = i18n.duration_until     # cuánto falta para una fecha guardada: «3 días» («» si pasó)
    app.jinja_env.filters["days_since"] = versions.days_since   # días enteros desde una fecha ISO (None si no se sabe)
    app.jinja_env.filters["datetime_input"] = i18n.datetime_input
    app.jinja_env.filters["ua_summary"] = ua_summary
    app.jinja_env.globals["env_name"] = env_name
    app.jinja_env.globals["no_flash_style"] = Markup(guards.NO_FLASH_STYLE)   # base.html: sin enseñarla a medias
    # Niveles de la auditoría (audit_levels): la lista y su nombre en el idioma de la página
    app.jinja_env.globals["audit_levels"] = audit_levels.LEVELS
    app.jinja_env.globals["level_label"] = lambda level: str(AUDIT_LEVEL_LABELS.get(level, level))
    app.jinja_env.globals["doc_url"] = nav.doc_url    # el de otra página de la documentación
    app.jinja_env.globals["help_url"] = nav.help_url  # el enlace «Ayuda» de cada página de la administración
    app.jinja_env.globals["location_type"] = location_types.get  # esquema de un tipo de ubicación (S3, SMB…)
    app.jinja_env.globals["source_family"] = lambda key: key.partition("-")[0]   # oidc-<uid> → oidc; local, pam: ellos
    app.jinja_env.globals["auth_method"] = providers.get  # método de inicio de sesión de un origen (local, entra…)
    # Quién es la persona de una fila guardada (core/people: su nombre visible de ahora; la cuenta, en su title), y
    # buscar las de toda una lista de una vez antes de pintarla
    app.jinja_env.globals["person"] = person
    app.jinja_env.globals["person_name"] = person_name      # solo su nombre, como texto
    app.jinja_env.filters["shown_name"] = people.shown_name   # el nombre con el que se enseña una cuenta
    app.jinja_env.globals["people_for"] = people_for
    # Las secciones de la web que se cambian sin recargarla (static/js/softnav.js): base.html, en .app-main y en la
    # barra lateral. Todas sus páginas tienen que poder ejecutar sus scripts otra vez (SW.pageOn, SW.onLeave). Fuera:
    # descargas, ZIP, JSON, la API, la entrada, /s/ (público) y lo que no es una página
    app.jinja_env.globals["soft_pages"] = SOFT_PAGES
    # Cuándo deja de valer un token: su fecha o, con la política security.api_token_max_days, antes
    app.jinja_env.globals["token_expiry"] = lambda t: tokens.expiry(t, settings()["security"]["api_token_max_days"])
    # Dónde empieza el selector de rutas (admin/path-picker.js) en el disco del servidor, y dónde viven las carpetas
    # personales: {"home": base de las carpetas personales, "home_location": su ubicación o "", "data": data_dir}
    app.jinja_env.globals["pick_start"] = lambda: {
        "home": str(diagnostics.home_base(settings()["storage"]["home_template"]) or ""),
        "home_location": settings()["storage"].get("home_location", ""),
        "data": boot_config()["data_dir"]}
    # La longitud mínima de una contraseña nueva (security.password_min_length), para el minlength de los formularios
    app.jinja_env.globals["password_min_length"] = lambda: settings()["security"]["password_min_length"]
    # Lo que se pide a una contraseña nueva, en una frase (el title de esos campos): «Al menos 12 caracteres, con…»
    # Los roles (core/roles.py): el nombre de uno (los propios, el suyo) y los de un desplegable (admin=False: sin
    # Administrador, para los grupos)
    app.jinja_env.globals["role_label"] = lambda key: permissions.role_label(settings(), key)
    # El alcance de un token de API, con su nombre («Leer y escribir»)
    app.jinja_env.globals["scope_label"] = lambda scope: str(tokens.SCOPE_LABELS.get(scope, scope))
    app.jinja_env.globals["role_choices"] = lambda admin=True: roles.choices(settings(), admin)
    app.jinja_env.globals["default_role"] = lambda: permissions.default_role(settings())
    # Adónde van «Abrir mis archivos» e «Ir a mis archivos»: la carpeta personal o, con las personales apagadas, la
    # última que se abrió (files.resume)
    app.jinja_env.globals["my_files_url"] = lambda: (
        url_for("files.browse", address=storage.HOME, path="") if storage.homes_enabled(settings())
        else url_for("files.resume"))
    # Los métodos de inicio de sesión registrados (las pestañas de Inicio de sesión, también fuera de su página)
    app.jinja_env.globals["auth_methods"] = providers.methods
    app.jinja_env.globals["password_rules_text"] = lambda: local.describe(local.rules(settings()))

    def dev_info() -> dict | None:
        """Solo en desarrollo (``serve --dev``, Flask en depuración): lo que sabe el servidor de esta página, para la
        consola del navegador (static/js/debug.js). En producción, nada: la versión no se enseña."""
        if not app.debug:
            return None
        import platform  # noqa: PLC0415
        from importlib.metadata import version  # noqa: PLC0415
        from .devtools import page_info  # noqa: PLC0415
        user = g.get("user")
        started = g.get("sw_started")
        return {"server": page_info(),
                "app_name": settings()["app_name"], "version": __version__, "python": platform.python_version(),
                "server_id": app.config.get("SW_SERVER_ID", ""),
                "flask": version("flask"), "method": request.method, "path": request.full_path.rstrip("?"),
                "endpoint": request.endpoint or "", "view_args": request.view_args or {},
                "locale": i18n.get_locale(), "theme": current_theme(), "profile": runtime().profile,
                "server_ms": round((time.perf_counter() - started) * 1000, 1) if started else None,
                "user": {"username": user["username"], "role": user["role"],
                         "permissions": sorted(permissions.permissions_for(user, settings()))} if user else None}

    app.jinja_env.globals["dev_info"] = dev_info

    @app.context_processor
    def inject_globals():
        user = g.get("user")
        return {"csrf_token": csrf_token, "app_name": settings()["app_name"], "current_user": user,
                "is_admin": is_admin(user), "app_version": __version__,
                "can_trash": user is not None and trash.can_see(settings(), user),
                "current_locale": i18n.get_locale(),
                "available_locales": [(code, i18n.locale_display_name(code)) for code in i18n.LOCALES],
                "current_theme": current_theme(),
                # Cómo marcan los formularios un campo cambiado sin guardar (css/admin/04-forms.css, admin/forms.js)
                "unsaved_mark": settings()["branding"].get("unsaved_mark") or "label",
                "available_themes": [(code, THEME_LABELS[code], THEME_ICONS[code]) for code in THEMES],
                "js_messages": js_messages.catalog_json,
                "brand": _brand(), **_admin_nav(user)}
