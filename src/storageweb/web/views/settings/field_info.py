"""La ⓘ de cada ajuste (la macro ``origin`` de ``admin/settings/_macros.html``): qué hace, su valor de ahora y el de
serie, de dónde sale, y cómo fijarlo fuera de la web —config.json, variable de entorno, Docker Compose— con el valor
de ahora ya puesto (``settings/snippets.py``). Un trozo de HTML que ``static/js/admin/field-info.js`` enseña en una
ventana junto al campo o en un panel a la derecha. Un secreto nunca vuelve: solo si está guardado."""
from __future__ import annotations

import os

from flask import abort, render_template, request
from markupsafe import Markup

from ....core.preview import markdown
from ....i18n import _
from ....settings import fields, items, snippets
from ....settings.env import env_name, setting_paths
from ....settings.layers import get_path
from ....settings.loader import mask_secrets
from ... import nav
from ...context import get_db, runtime, settings
from ...guards import admin_required
from . import bp

REFERENCE = nav.DOCS_URL + "referencia/configuracion/"
ENCRYPTED = "enc:v1:…"          # lo que se enseña de un secreto: cómo se escribe, cifrado
# Lo que tampoco se enseña nunca, aunque no sea un secreto de los ajustes web (no se cifra: solo va en config.json o
# en el entorno): la clave que firma las cookies de sesión y la contraseña de la base de datos
UNSHOWN = {"secret_key", "database_password"}


def _events_shape(value, default) -> dict:
    """Qué se avisa: cada aviso (la clave; ● si va distinto de su valor de serie) y los canales que puede llevar."""
    from ....core.notifications.channels import NOTIFY_CHANNELS  # noqa: PLC0415
    from ....core.notifications.events import ADMIN, CHANNEL_LABELS  # noqa: PLC0415
    value = value or {}
    keys = [{"value": e.key, "text": str(e.label), "help": str(e.hint or ""), "now": e.key in value,
             "default": False} for e in ADMIN]
    values = [{"value": c, "text": str(CHANNEL_LABELS[c]), "help": "", "now": False, "default": False} for c in NOTIFY_CHANNELS]
    return {"keys": keys, "values": values,
            "hint": _("Each notification takes a list of channels; only those that differ from the default are kept "
                      "(the default: every channel or none). ● = it has its own value now.")}


# Los ajustes que son un objeto: el formulario no dice qué claves y valores admiten; aquí, quien los conoce
SHAPES = {"notifications.events": _events_shape}


def _kind_text(field: str, value) -> str:
    if fields.is_secret(field):
        return _("Secret text: it is kept encrypted and never shown again")
    if field in UNSHOWN:
        return _("Secret text: it is never shown")
    return {"bool": _("On or off"), "number": _("A number"), "text": _("Text"),
            "list": _("A list (in the environment, as JSON)"),
            "object": _("A set of values (in the environment, as JSON)")}[snippets.kind(value)]


def _env_set(field: str) -> list[str]:
    """Las variables que lo fijan (los nombres cortos de Docker y el largo; sin distinguir mayúsculas, como
    ``settings.env.env_config``): hay que quitarlas todas para cambiarlo desde la web."""
    wanted = {name.upper() for name in (*snippets.aliases(field), env_name(field))}
    return sorted(name for name in os.environ if name.upper() in wanted) or [env_name(field)]


def _item_default(field: str, item: dict):
    """El valor de serie de un campo de un proveedor de una lista: el de su tipo y su plantilla."""
    from . import oidc as oidc_views, saml as saml_views  # noqa: PLC0415
    family, _key, name = fields.item_path(field)
    base = saml_views.base_of(item) if family == "saml" else oidc_views.base_of(item)
    return base.get(name)


@bp.route("/field-info")
@admin_required
def field_info():
    """La ⓘ de un ajuste (``field``): su valor de ahora, de dónde sale y cómo fijarlo fuera de la web. Los secretos
    salen siempre tapados."""
    field = request.args.get("field", "")
    info = fields.field(field)
    # Un ajuste, o un campo de un proveedor de una lista que exista (auth.oidc.providers.<uid>.<campo>)
    in_item = fields.item_path(field) if field.startswith("auth.") else None
    item = items.get(settings(), field.rsplit(".", 1)[0]) if in_item else None
    if info is None or (field not in setting_paths() and not isinstance(item, dict)):
        abort(404)
    # Los secretos, tapados en todo lo que sale de aquí: también los de dentro de un campo que no lo es (las opciones
    # secretas de cada ubicación de storage.locations)
    cfg = mask_secrets(settings(), ENCRYPTED)
    secret = fields.is_secret(field)
    if in_item:
        value = items.get(cfg, field)
        if secret and value:
            value = ENCRYPTED
        default = _item_default(field, item)
        origin = runtime().lock_of(field) or ("web" if value != default and not secret else None)
    else:
        value = get_path(cfg, field)
        default = get_path(runtime().defaults(), field)
        origin = runtime().lock_of(field) or runtime().origins(get_db(), settings()).get(field)
    hidden = secret or field in UNSHOWN
    # El secreto nunca: lo que hay que poner, cifrado (o, si no se cifra, solo dónde)
    shown = ENCRYPTED if secret else "********" if hidden else value
    tabs = {"config": snippets.config_json(field, shown), "env": snippets.env_line(field, shown),
            "docker": snippets.compose(field, shown)}
    order = ("env", "config", "docker") if origin == "env" else ("config", "env", "docker")
    page = nav.PAGES.get(fields.page_of(field))
    zone = nav.ZONE_OF.get(page.key) if page else None
    return render_template(
        "admin/settings/_field_info.html", field=field, label=fields.label(field),
        doc=Markup(markdown.render(info.doc).html), tip=str(info.tip) if info.tip else "",
        now=(_("saved") if value else _("empty")) if hidden else fields.display(field, value),
        default=fields.display(field, default) if default is not None else "",
        default_form="" if hidden or default is None else str(fields.form_value(field, default)),
        shape=SHAPES[field](value, default) if field in SHAPES else None,
        origin=origin, env_vars=_env_set(field) if origin == "env" else [], config_file=str(runtime().config_path),
        kind=_kind_text(field, value), where=f"{zone.label} → {page.label}" if page and zone else "",
        tabs=[(key, tabs[key]) for key in order], secret=secret, aliases=snippets.aliases(field),
        long_name=env_name(field), reference=REFERENCE)
