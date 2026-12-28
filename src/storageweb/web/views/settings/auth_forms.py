"""Página «Inicio de sesión»: una tarjeta por método (``providers.AuthMethod``), sin saber cuáles hay.

Cada método se pinta con ``admin/settings/auth/<método>.html`` (o, si no tiene, con
``_generic.html``, que muestra los campos de su configuración) y su formulario se lee con:

- el lector que registre su módulo web con :func:`form_parser` (Entra ID: ``entraid.py``), o
- el genérico, que sale de sus valores por defecto: casillas para los booleanos, listas separadas por
  comas, números y textos (``<método>_<campo>`` en el formulario; un secreto vacío se conserva).

:func:`page_context` añade variables para su tarjeta (estado de la comprobación, caducidad…).
"""
from __future__ import annotations

from collections.abc import Callable

from flask import g, request, session

from .... import providers, uids
from ....core.mfa import webauthn
from ....core import groups as group_core
from ....core import credentials as saved_credentials, mfa, people
from ....i18n import _, _l
from ....settings.errors import ConfigError
from ....providers import AuthMethod
from ....settings.defaults import MFA_POLICIES
from ...context import get_db, runtime, settings
from ...guards import audit_event
from .common import action_done, checked, form_int, save_partial, split_list, to_page

_PARSERS: dict[str, Callable[[AuthMethod], dict]] = {}
_FAMILY_PARSERS: dict[str, Callable[[dict], dict]] = {}
_ITEM_PARSERS: dict[str, Callable[[dict], dict]] = {}
_CONTEXTS: dict[str, Callable[[dict], dict]] = {}


def form_parser(key: str):
    """Registra ``fn(method) -> dict`` como lector del apartado ``auth.<key>`` del formulario."""
    def decorate(fn):
        _PARSERS[key] = fn
        return fn
    return decorate


def family_parser(key: str):
    """Registra ``fn(cfg) -> dict`` como lector del apartado ``auth.<key>`` de una familia de métodos (OAuth2 / OIDC:
    la lista entera de sus proveedores, cada uno con los campos de su pestaña)."""
    def decorate(fn):
        _FAMILY_PARSERS[key] = fn
        return fn
    return decorate


def item_parser(template: str):
    """Registra ``fn(elemento) -> elemento`` como lector de la pestaña de los proveedores de una familia que se pintan
    con ``template`` (``oidc_entraid``: un Entra ID de la lista de proveedores OAuth2 / OIDC)."""
    def decorate(fn):
        _ITEM_PARSERS[template] = fn
        return fn
    return decorate


def item_parser_for(template: str) -> Callable[[dict], dict] | None:
    return _ITEM_PARSERS.get(template)


def page_context(key: str):
    """Registra ``fn(cfg) -> dict`` con variables para la tarjeta del método."""
    def decorate(fn):
        _CONTEXTS[key] = fn
        return fn
    return decorate


def existing_role(role: str, field: str) -> str:
    """Desde la web, solo roles que existen (los de serie o uno propio de Acceso → Roles). En config.json basta la
    forma de una clave: allí no se pueden mirar (si no existe, al entrar cuenta como Usuario)."""
    from ....core import roles  # noqa: PLC0415
    if not roles.exists(get_db(), role):
        raise ConfigError(_("Invalid role: %(role)s", role=role), field)
    return role


def last_seen(key: str) -> dict | None:
    """Lo que mandó el proveedor ``key`` en su último inicio de sesión (``login_state.last_login_attributes``). La primera vez en
    la petición se leen los de todos los métodos con proveedor de una vez: la página tiene una pestaña por cada uno."""
    from ....core.accounts import login_state  # noqa: PLC0415
    from ...context import get_db  # noqa: PLC0415
    if "login_seen" not in g:
        g.login_seen = login_state.login_attributes_of(get_db(), [m.key for m in providers.methods() if m.sso])
    return g.login_seen.get(key)


def seen_context(key: str, uses: dict) -> dict:
    """Para la pestaña *Diagnóstico* de un proveedor: lo que mandó en el último inicio de sesión (``seen``: ``{at, username,
    values}``, :func:`last_seen`) y para qué se usa cada cosa (``uses``: ``{nombre: username | email | name | groups |
    roles}``; ``uses`` dice de qué claim o atributo sale cada una)."""
    seen = last_seen(key)
    by_name = {name: use for use, name in uses.items() if name}
    return {"seen": seen, "uses": {name: by_name.get(name, "") for name in ((seen or {}).get("values") or {})}}


def item_defaults(base: dict, names, preset=None) -> dict:
    """Los valores de serie de los campos ``names`` de un proveedor de una lista (los de su tipo y su plantilla:
    ``base``), como los escribe su formulario (una lista, separada por espacios), para sus marcas de «cambiado»
    (``auth/_item_marks.html``). Con su plantilla (``preset``), el de su nombre es el de ella."""
    found = {n: " ".join(base[n]) if isinstance(base.get(n), list) else base.get(n) for n in names if n in base}
    if preset is not None:
        found["label"] = str(preset.label)
    return found


def role_mappings_from_form(key: str, field: str) -> dict:
    """``{grupo: rol}`` de las filas del mapeo de un método (``<key>_mapping_group`` / ``<key>_mapping_role``), solo con
    roles que existen."""
    f = request.form
    return {grp.strip(): existing_role(role, field)
            for grp, role in zip(f.getlist(f"{key}_mapping_group"), f.getlist(f"{key}_mapping_role"), strict=False)
            if grp.strip()}


def access_fields(key: str, base: str) -> dict:
    """Quién entra y con qué rol, de la pestaña de un proveedor (``<key>_…``; ``base`` = la ruta de sus ajustes, para
    los errores): los grupos permitidos, los roles por grupo (las filas de la tabla) y el rol de las cuentas nuevas
    (vacío o solo espacios = el general)."""
    f = request.form
    role = f.get(f"{key}_default_role", "").strip()
    return {"allowed_groups": split_list(f.get(f"{key}_allowed_groups", "")),
            "role_mappings": role_mappings_from_form(key, f"{base}.role_mappings"),
            "default_role": existing_role(role, f"{base}.default_role") if role else ""}


# --------------------------------------------------------------------------- las listas de proveedores (familias)

def pending_uid() -> str:
    """El uid del próximo proveedor de «Añadir SSO» (un UUID al azar, guardado en la sesión): sus direcciones (la de
    vuelta, su Entity ID) se registran en el proveedor antes de añadirlo, así que es el mismo hasta que un proveedor
    lo usa, aunque añadirlo falle y haya que repetirlo."""
    uid = session.get("sso_new_uid") or ""
    if not uids.is_uuid(uid) or any(m.key.endswith(f"-{uid}") for m in providers.methods()):
        uid = session["sso_new_uid"] = uids.new()
    return uid


def family_items(cfg: dict, family: str) -> list[dict]:
    """Los proveedores de la lista ``auth.<family>.providers`` de los ajustes efectivos (los secretos, descifrados)."""
    return [dict(i) for i in cfg["auth"][family]["providers"]]


def family_locked(family: str) -> bool:
    """La lista entera, fijada en config.json o el entorno (con algo que no es una lista: no valdría). Lo normal es
    que se fije campo a campo de cada proveedor (settings/items.py): eso lo dice :func:`item_locked`."""
    return f"auth.{family}.providers" in runtime().locked()


def item_locked(family: str, provider_uid: str) -> str | None:
    """Por qué no se puede quitar el proveedor ``provider_uid`` (algún campo suyo, fijado fuera de la web), o ``None``."""
    field = f"auth.{family}.providers.{provider_uid}"
    return runtime().lock_message(field) if runtime().lock_of(field) else None


def delete_provider(family: str, provider_uid: str, after: Callable[[str], None] | None = None):
    """La vista de quitar un proveedor de la lista de ``family``: no si ya no está, si algo suyo está fijado fuera de la
    web o si tiene cuentas o grupos (se quedarían sin forma de entrar ni nombre: se borran o se apaga, antes). La
    auditoría, ``provider_deleted``; ``after(key)``, lo que la familia olvida de él (su última prueba…)."""
    key = f"{family}-{provider_uid}"
    items = family_items(settings(), family)
    if not any(i["uid"] == provider_uid for i in items):
        return action_done("auth", "", _("That provider no longer exists."), ok=False)
    if family_locked(family) or item_locked(family, provider_uid):
        message = item_locked(family, provider_uid) or runtime().lock_message(f"auth.{family}.providers")
        return action_done("auth", f"p-{key}", message, ok=False)
    accounts = people.count_by_source(get_db()).get(key, 0)
    groups = len(group_core.list_all(get_db(), source=key))
    if accounts or groups:
        return action_done("auth", f"p-{key}", _("It cannot be deleted while it has accounts (%(accounts)s) or groups "
                                                 "(%(groups)s): delete them or turn it off instead.",
                                                 accounts=accounts, groups=groups), ok=False)
    _draft, error = save_partial(lambda: {"auth": {family: {"providers": [i for i in items if i["uid"] != provider_uid]}}})
    if error is not None:
        return action_done("auth", f"p-{key}", error.message, ok=False)
    audit_event("provider_deleted", key)
    if after is not None:
        after(key)
    return to_page("auth", "ways-title")


def generic_parser(method: AuthMethod) -> dict:
    """Lee los campos de primer nivel del método a partir del tipo de su valor por defecto. El mapeo de grupos a roles
    (``role_mappings``, como en Entra ID) sale de sus filas; ``default_role``, solo un rol que exista."""
    secrets = set(method.config.secrets)
    out = {}
    for name, default in method.config.defaults.items():
        field = f"{method.key}_{name}"
        if name == "role_mappings" and isinstance(default, dict):
            out[name] = role_mappings_from_form(method.key, f"auth.{method.key}.role_mappings")
            continue
        if name == "default_role" and request.form.get(field, "").strip():
            out[name] = existing_role(request.form.get(field, "").strip(), f"auth.{method.key}.default_role")
            continue
        if isinstance(default, bool):
            out[name] = checked(field)
        elif isinstance(default, list):
            out[name] = split_list(request.form.get(field, ""))
        elif isinstance(default, int):
            out[name] = form_int(field, f"auth.{method.key}.{name}", str(method.config.fields[name].label or name))
        elif isinstance(default, str):
            value = request.form.get(field, "").strip()
            if name in secrets and not value:
                continue  # secreto vacío: se conserva el guardado
            out[name] = value or default
        # los diccionarios y demás no se editan con el formulario genérico
    return out


def _shown(method: AuthMethod, cfg: dict) -> bool:
    """Si su tarjeta tiene campos: no la de un método que no puede funcionar aquí y no está activado."""
    return not (method.unavailable() and not method.enabled(cfg))


def parse() -> dict:
    cfg = settings()
    auth = {m.key: _PARSERS.get(m.key, generic_parser)(m) for m in providers.methods() if not m.family and _shown(m, cfg)}
    auth.update({key: fn(cfg) for key, fn in _FAMILY_PARSERS.items()})
    return {"auth": auth,
            # La política de la verificación en dos pasos va en esta página (es del inicio de sesión)
            "security": {"mfa_required": request.form.get("security_mfa_required", "off"), "passkeys_enabled": checked("security_passkeys_enabled"),
                         "passkey_login_enabled": checked("security_passkey_login_enabled"),
                         # Métodos de inicio de sesión: el orden, arrastrando las filas (admin/auth.js); vacío = el de serie
                         "login_order": split_list(request.form.get("security_login_order", ""))}}


MFA_POLICY_LABELS = dict(zip(MFA_POLICIES, (_l("Nobody: optional for everyone"), _l("Administrators"),
                                            _l("All accounts that sign in with a password")), strict=True))


def context(cfg: dict) -> dict:
    password_methods = [m.key for m in providers.methods() if m.password and not m.sso]
    with_password = [u for u in people.list_all(get_db(), enabled=True) if u["source"] in password_methods]
    enrolled = mfa.enrolled_ids(get_db())
    ctx: dict = {"mfa_policies": list(MFA_POLICY_LABELS.items()),
                 # Los ajustes de cada método (los de un proveedor de una familia, su elemento de la lista) y las
                 # familias, con su pestaña de dar de alta (auth/<familia>_add.html)
                 # Lo guardado de cada uno (``stored`` en los de una lista: sin lo que añade para usarlo)
                 "auth_sections": {m.key: getattr(m, "stored", m.section)(cfg) for m in providers.methods()},
                 "auth_families": providers.families(),
                 # Las credenciales guardadas de aplicación que puede elegir cada OIDC / Entra ID (las de su aplicación)
                 "app_credentials": {m.key: saved_credentials.offered(cfg, ("app_secret",),
                                                                      m.stored(cfg).get("client_id") or "")
                                     for m in providers.methods() if getattr(m, "family", "") == "oidc"},
                 "passkey_rp": webauthn.scope_from(cfg["network"].get("public_url", ""))[0],
                 "mfa_counts": {"total": len(with_password),
                                "enrolled": sum(1 for r in with_password if r["id"] in enrolled)}}
    for fn in _CONTEXTS.values():      # los de cada método y familia registrados
        ctx.update(fn(cfg))
    return ctx
