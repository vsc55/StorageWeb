"""La familia «oidc»: proveedores OAuth2 / OpenID Connect (Google, Keycloak, authentik, Okta, Auth0, GitLab, Microsoft
Entra ID o cualquiera con descubrimiento). Varios a la vez: cada uno es un elemento de ``auth.oidc.providers`` y una
forma de entrar con su clave (``oidc-<uid>``), su botón, su pestaña y sus cuentas (``users.source``).

Una plantilla con ``kind`` (``presets.Preset.kind``: «entraid») hace un método de otra clase, registrada con
:func:`register_kind` por su proveedor (``providers/entraid``): sus valores de serie, su validación, su pestaña y sus
asistentes; los demás son el OIDC genérico de aquí."""
from __future__ import annotations

import copy
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from ...i18n import _, _l
from ...settings import checks
from ...settings.auth_methods import AuthConfig
from ...settings.defaults import ROLES
from ...settings.errors import ConfigError
from ...settings.fields import Field
from ..base import AuthDenied, AuthMethod, Identity, LoginButton, SSOError, seen_claims
from . import client, presets

PREFIX = "oidc-"
# Cada proveedor se identifica por un uid (UUID; lo crea la web al darlo de alta, en config.json o el entorno se
# escribe uno): su clave (oidc-<uid>), sus direcciones, el origen de sus cuentas. Nunca un nombre (el suyo es label)
UID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._@+-]{0,126}[A-Za-z0-9_@+-])?$")
# RFC 8176: los «amr» que son más de una contraseña
MFA_AMR = {"mfa", "otp", "hwk", "sms", "sc", "fpt", "face", "iris", "retina", "vbm", "tel"}
PROMPTS = ("", "login", "consent", "select_account")
URL_FIELDS = ("authorize_url", "token_url", "userinfo_url", "jwks_url", "logout_url")

# Un proveedor (un elemento de auth.oidc.providers): lo que falta se rellena con esto
ITEM = {
    "uid": "",                      # su uid (UUID): la clave oidc-<uid> (direcciones, cuentas); no se cambia
    "label": "",                    # su nombre: el del botón, la pestaña y el origen de las cuentas
    "preset": "generic",            # la plantilla con la que se dio de alta (presets.PRESETS)
    "enabled": False,
    "issuer": "",                   # el emisor: de él sale el descubrimiento (.well-known/openid-configuration)
    "client_id": "",
    "client_secret": "",            # vacío: cliente público (solo PKCE)
    "scopes": [],                   # además de openid profile email
    "button_label": "",             # vacío: «Iniciar sesión con <nombre>»
    "username_claim": "preferred_username",
    "email_claim": "email",
    "name_claim": "name",
    "groups_claim": "groups",       # vacío: no se leen grupos
    "strip_domain": False,
    "allowed_groups": [],
    "auto_provision": True,
    "default_role": "",
    "role_mappings": {},
    "sync_role_on_login": True,
    "auto_login": False,
    "single_logout": False,
    "prompt": "",                   # login | consent | select_account | vacío
    "openid": True,                 # OpenID Connect (id_token, descubrimiento); falso: solo OAuth2 (GitHub)
    "authorize_url": "", "token_url": "", "userinfo_url": "", "jwks_url": "", "logout_url": "",
    "timeout_seconds": 15,
    "diagnostics": False,           # guardar lo que manda en cada entrada (su pestaña Diagnóstico)
}


@dataclass(frozen=True)
class Kind:
    """Una clase de proveedor que no es el OIDC genérico (Entra ID): ``method`` (la subclase de :class:`AuthMethod` con
    ``from_item``), ``defaults`` (lo suyo además de :data:`ITEM`, o en vez de su valor de serie) y ``validate(elemento,
    ruta)``, que normaliza lo suyo en el sitio o lanza ConfigError con la ruta del campo."""
    key: str
    method: type
    defaults: dict = field(default_factory=dict)
    validate: Callable[[dict, str], None] = lambda item, base: None


KINDS: dict[str, Kind] = {}


def register_kind(kind: Kind) -> None:
    KINDS[kind.key] = kind


def kind_of(item: dict) -> Kind | None:
    """La clase del proveedor ``item`` (por su plantilla), o ``None``: el OIDC genérico."""
    return KINDS.get(presets.get(str(item.get("preset") or "")).kind)


def new_item(**values) -> dict:
    """Un proveedor con todos sus campos: los de :data:`ITEM`, los de su clase (por su plantilla) y ``values``."""
    kind = kind_of(values)
    return {**copy.deepcopy(ITEM), **copy.deepcopy(kind.defaults if kind else {}), **values}


def _url(value, path: str, *, required: bool = False) -> str:
    text = str(value or "").strip()
    if not text:
        if required:
            raise ConfigError(_("%(field)s is required", field=path), path)
        return ""
    if not text.lower().startswith("https://") and not re.match(r"^http://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(/|$)",
                                                                text, re.I):
        raise ConfigError(_("%(field)s must be an https:// address", field=path), path)
    return text


def _validate(section: dict, cfg: dict) -> None:
    items = section.get("providers")
    if not isinstance(items, list):
        raise ConfigError(_("%(field)s must be a list", field="auth.oidc.providers"), "auth.oidc.providers")
    seen: set[str] = set()
    out = []
    for n, raw in enumerate(items):
        path = "auth.oidc.providers"
        if not isinstance(raw, dict):
            raise ConfigError(_("Each OAuth2 / OIDC provider must be an object"), path)
        kind = kind_of(raw)
        known = {*ITEM, *(kind.defaults if kind else ())}
        item = new_item(**{k: v for k, v in raw.items() if k in known})
        item["uid"] = str(item["uid"] or "").strip().lower()
        if not UID_RE.match(item["uid"]):
            raise ConfigError(_("Provider %(num)s: its uid must be a UUID (the web creates one when adding it; in "
                                "config.json or the environment, write one)", num=n + 1), path)
        if item["uid"] in seen:
            raise ConfigError(_("Two OAuth2 / OIDC providers have the uid «%(uid)s»", uid=item["uid"]), path)
        seen.add(item["uid"])
        item["label"] = str(item["label"] or "").strip()[:60] or item["uid"]
        item["preset"] = item["preset"] if item["preset"] in presets.PRESETS else "generic"
        item["enabled"] = bool(item["enabled"])
        # Entra ID no lo necesita: sale de su tenant
        item["issuer"] = _url(item["issuer"], f"{path}.{item['uid']}.issuer", required=kind is None)
        for name in URL_FIELDS:
            item[name] = _url(item[name], f"{path}.{item['uid']}.{name}")
        for name in ("client_id", "client_secret", "button_label", "username_claim", "email_claim", "name_claim",
                     "groups_claim"):
            item[name] = str(item[name] or "").strip()
        item["username_claim"] = item["username_claim"] or "preferred_username"
        item["scopes"] = checks.str_list(item["scopes"], f"{path}.{item['uid']}.scopes")
        item["allowed_groups"] = checks.str_list(item["allowed_groups"], f"{path}.{item['uid']}.allowed_groups")
        if item["default_role"] and not checks.role_key(item["default_role"]):
            checks.one_of(item["default_role"], ROLES, f"{path}.{item['uid']}.default_role")
        item["role_mappings"] = checks.role_mappings(item["role_mappings"], f"{path}.{item['uid']}.role_mappings")
        for name in ("strip_domain", "auto_provision", "sync_role_on_login", "auto_login", "single_logout", "openid",
                     "diagnostics"):
            item[name] = bool(item[name])
        checks.one_of(item["prompt"] or "", PROMPTS, f"{path}.{item['uid']}.prompt")
        item["timeout_seconds"] = checks.int_range(item["timeout_seconds"], 1, 120, f"{path}.{item['uid']}.timeout_seconds")
        if not item["openid"] and not (item["authorize_url"] and item["token_url"] and item["userinfo_url"]):
            raise ConfigError(_("%(name)s is only OAuth2: it needs its authorize, token and userinfo addresses",
                                name=item["label"]), f"{path}.{item['uid']}.authorize_url")
        if kind is not None:
            kind.validate(item, f"{path}.{item['uid']}")
        elif item["enabled"] and not item["client_id"]:
            raise ConfigError(_("%(name)s is on but has no client ID", name=item["label"]),
                              f"{path}.{item['uid']}.client_id")
        out.append(item)
    section["providers"] = out


# Qué es cada campo de un proveedor (su ⓘ en la web; los comunes, settings/auth_methods.COMMON_ITEM_DOCS)
ITEM_DOCS = {
    "issuer": Field(doc=("El emisor del proveedor (`https://<servidor>/realms/<realm>` en Keycloak): de él sale su "
                         "descubrimiento (`.well-known/openid-configuration`), con sus direcciones y sus claves."),
                    label=_l("Issuer"), page="auth"),
    "client_id": Field(doc="El identificador de la aplicación que se registra para StorageWeb en el proveedor.",
                       label="Client ID", page="auth"),
    "client_secret": Field(doc=("El secreto de esa aplicación. Vacío: un cliente público (solo PKCE). Se guarda "
                                "cifrado y nunca se enseña; en el formulario, vacío = conservar el guardado."),
                           label="Client secret", page="auth"),
    "scopes": Field(doc="Permisos que se piden además de `openid profile email`, separados por espacios.",
                    label=_l("Additional scopes"), page="auth"),
    "username_claim": Field(doc=("El claim del nombre de usuario en StorageWeb (en minúsculas): `preferred_username` "
                                 "de serie; `email` en Google."), label=_l("User name claim"), page="auth"),
    "email_claim": Field(doc="El claim del correo.", label=_l("Email claim"), page="auth"),
    "name_claim": Field(doc="El claim del nombre que se enseña.", label=_l("Name claim"), page="auth"),
    "groups_claim": Field(doc="El claim de los grupos. Vacío: no se leen grupos.", label=_l("Groups claim"),
                          page="auth"),
    "single_logout": Field(doc="Al salir de StorageWeb, salir también del proveedor (su cierre de sesión).",
                           label=_l("Also sign out of the provider when signing out"), page="auth"),
    "prompt": Field(doc=("Qué pide el proveedor en cada entrada: vacío (lo que decida), `select_account` (elegir la "
                         "cuenta), `login` (siempre la contraseña) o `consent` (el consentimiento)."),
                    label=_l("On every sign-in"), page="auth"),
    "openid": Field(doc=("OpenID Connect (id_token, descubrimiento). Apagado: solo OAuth2, como GitHub: sus "
                         "direcciones, fijas, y la persona, de *userinfo*."), label="OpenID Connect", page="auth"),
    "authorize_url": Field(doc="Sin descubrimiento (OAuth2): la dirección de autorización.",
                           label=_l("Authorization address"), page="auth"),
    "token_url": Field(doc="Sin descubrimiento (OAuth2): la dirección del token.", label=_l("Token address"),
                       page="auth"),
    "userinfo_url": Field(doc="La dirección de *userinfo* (los claims que faltan en el token).",
                          label=_l("User information address"), page="auth"),
    "jwks_url": Field(doc="Las claves con las que firma (JWKS), si no las da su descubrimiento.",
                      label=_l("Signing keys address"), page="auth"),
    "logout_url": Field(doc="La dirección de su cierre de sesión, si no la da su descubrimiento.",
                        label=_l("Sign-out address"), page="auth"),
    "timeout_seconds": Field(doc="Cuánto se espera al proveedor en cada petición, en segundos (1 a 120).",
                             label=_l("Timeout (s)"), page="auth"),
}


CONFIG = AuthConfig(
    key="oidc",
    defaults={"providers": []},
    fields={"providers": Field(
        doc=("Proveedores OAuth2 / OpenID Connect (Google, Keycloak, authentik, Okta, Auth0, GitLab o cualquiera con "
             "descubrimiento), cada uno una forma de entrar con su botón y sus cuentas. Una lista de objetos: `uid` "
             "(su UUID: la crea la web al darlo de alta; en config.json o el entorno se escribe uno; la dirección de vuelta es `/auth/oidc-<uid>/callback` y el "
             "origen de sus cuentas `oidc-<uid>`), `label`, `enabled`, `issuer` (el emisor, `https://`), `client_id`, "
             "`client_secret` (secreto; vacío = cliente público con PKCE), `scopes` (además de `openid profile "
             "email`), `username_claim` (de serie `preferred_username`), `email_claim`, `name_claim`, `groups_claim` "
             "(vacío = sin grupos), `strip_domain`, `allowed_groups`, `auto_provision`, `default_role`, "
             "`role_mappings` ({grupo: rol}), `sync_role_on_login`, `auto_login`, `single_logout`, `prompt`, "
             "`button_label`, `timeout_seconds` y, si el proveedor no tiene descubrimiento, `authorize_url`, "
             "`token_url`, `userinfo_url`, `jwks_url`, `logout_url`. Con `openid` `false`, uno que solo es OAuth2 "
             "(GitHub): sin descubrimiento ni id_token, con sus `authorize_url`, `token_url` y `userinfo_url` "
             "(obligatorias) y la persona de userinfo (su `sub` o su `id`). Con `\"preset\": \"entraid\"`, un Microsoft "
             "Entra ID (uno por tenant; sin emisor): `tenant_id`, `provider` (`oauth2` o `msal`), `secret_expires`, "
             "`secret_months`, `secret_warn_days`, `desktop_sign_in` (entrar desde VS Code con la cuenta de Windows) y "
             "los de cualquier proveedor; los que falten, los de serie de Entra ID (`scopes` `User.Read`, "
             "`role_mappings` con sus App Roles). La lista se guarda entera desde la web. Cada uno lleva su `uid` (un UUID: la web le da uno al añadirlo; su clave es `oidc-<uid>`). En config.json o el entorno, cada campo de cada proveedor por su `uid`, que se combina con los de la web (`STORAGEWEB_AUTH__OIDC__PROVIDERS__<UID>__<CAMPO>`; los guiones del uid, `_`): ver *Instalación → Configuración*."),
        label=_l("OAuth2 / OIDC providers"), page="auth",
        words="oidc oauth openid google keycloak authentik okta auth0 gitlab sso proveedor provider")},
    validate=_validate,
    items="providers",
    item_template=ITEM,
    item_docs=ITEM_DOCS,
    item_secrets=("client_secret",),
    order=40,
)


def find(cfg: dict, key: str) -> dict | None:
    """El elemento de ``auth.oidc.providers`` de la forma de entrar ``key`` (``oidc-<uid>``)."""
    if not key.startswith(PREFIX):
        return None
    wanted = key[len(PREFIX):]
    return next((i for i in ((cfg.get("auth") or {}).get("oidc") or {}).get("providers") or []
                 if isinstance(i, dict) and str(i.get("uid") or "").lower() == wanted), None)


def _claim(claims: dict, name: str) -> str:
    value = claims.get(name) if name else None
    return str(value).strip() if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def groups_of(claims: dict, name: str) -> list[str]:
    value = claims.get(name) if name else None
    if isinstance(value, str):
        value = [value]
    return sorted({str(g).strip() for g in value or [] if isinstance(g, (str, int)) and str(g).strip()}) \
        if isinstance(value, list) else []


def identity_from_claims(section: dict, claims: dict) -> Identity:
    """Los claims de la persona → :class:`Identity`. :class:`AuthDenied` si falta su identificador o su nombre, o no
    está en ningún grupo permitido."""
    sub = _claim(claims, "sub") or _claim(claims, "id")
    raw = (_claim(claims, section["username_claim"]) or _claim(claims, section.get("email_claim") or "email")).lower()
    if section.get("strip_domain"):
        raw = raw.split("@")[0]
    if not sub or not raw or not USERNAME_RE.match(raw):
        raise AuthDenied(_("The provider did not send a valid identifier or user name."), "claims")
    groups = groups_of(claims, section.get("groups_claim") or "")
    allowed = {g.lower() for g in section.get("allowed_groups") or []}
    if allowed and not allowed & {g.lower() for g in groups}:
        raise AuthDenied(_("Your account is not in any group allowed to use this application."), "not_allowed")
    name = _claim(claims, section.get("name_claim") or "name") or " ".join(
        x for x in (_claim(claims, "given_name"), _claim(claims, "family_name")) if x)
    amr = claims.get("amr")
    two_step = bool(MFA_AMR & {str(x).lower() for x in amr}) if isinstance(amr, list) and amr else None
    return Identity(username=raw, external_id=sub, display_name=name or None,
                    email=_claim(claims, section.get("email_claim") or "email") or None, groups=groups,
                    session_id=_claim(claims, "sid") or None, two_step=two_step)


class OIDCMethod(AuthMethod):
    """Un proveedor OAuth2 / OIDC. Sin ``key`` de clase: los hace :func:`providers.sync` con :meth:`from_item`."""

    config = CONFIG
    family = "oidc"
    template = "oidc"
    description = _l("OpenID Connect")
    add_label = _l("Add SSO")          # la pestaña y la fila de dar de alta otro (Inicio de sesión)
    add_hint = _l("OAuth2 / OpenID Connect: Microsoft Entra ID, Google, GitHub, Keycloak, authentik, Okta, Auth0, GitLab or any other")
    icon = "login"
    order = 40
    sso = True
    profile_from_provider = True
    external_groups = True
    lowercase_usernames = True

    @classmethod
    def from_item(cls, item: dict) -> AuthMethod:
        kind = kind_of(item)
        if kind is not None and cls is OIDCMethod:
            return kind.method.from_item(item)
        method = cls()
        method.key = PREFIX + str(item.get("uid") or "").lower() if item.get("uid") else ""
        method.label = str(item.get("label") or item.get("uid") or "")
        method.preset = presets.get(str(item.get("preset") or ""))
        method.icon = method.preset.icon           # su logotipo: en Formas de entrar, su pestaña y su botón
        method.description = method.preset.description if method.preset.key != "generic" else _l("OpenID Connect")
        method.issuer = str(item.get("issuer") or "")
        method.overrides = tuple(str(item.get(k) or "") for k in URL_FIELDS)
        return method

    @property
    def origins(self) -> tuple:
        """Adonde lleva su inicio y su cierre de sesión (la CSP los permite): el emisor, las direcciones escritas y
        las de su descubrimiento si ya se tienen (nunca se conecta para saberlo)."""
        found = {client.origin(self.issuer), *(client.origin(u) for u in self.overrides)}
        check = client.last_check(self.issuer) or {}
        doc = check.get("document") or {}
        found.update(client.origin(doc.get(k, "")) for k in ("authorize", "logout"))
        return tuple(sorted(o for o in found if o))

    def section(self, cfg: dict) -> dict:
        found = find(cfg, self.key)
        return found if found is not None else new_item(uid=self.key[len(PREFIX):], label=str(self.label))

    def enabled(self, cfg: dict) -> bool:
        return bool(self.section(cfg).get("enabled"))

    def claim_uses(self, section: dict) -> dict[str, str]:
        return {use: section.get(f"{use}_claim") or "" for use in ("username", "email", "name", "groups")}

    def login_button(self, section: dict) -> LoginButton:
        return LoginButton(section.get("button_label") or _("Sign in with %(name)s", name=section.get("label") or
                                                             self.label), "btn-oidc",
                           presets.get(str(section.get("preset") or "")).icon)

    def begin(self, section: dict, redirect_uri: str) -> tuple[str, dict]:
        return client.begin(section, redirect_uri)

    def complete(self, section: dict, flow: dict, args: dict) -> Identity:
        wanted = (section["username_claim"], section.get("email_claim") or "", section.get("name_claim") or "",
                  section.get("groups_claim") or "")
        claims = client.complete(section, flow, args, wanted)
        identity = identity_from_claims(section, claims)
        identity.seen = seen_claims(claims)          # lo que mandó, para su pestaña Diagnóstico
        return identity

    def logout_url(self, section: dict, post_logout_redirect_uri: str) -> str:
        return client.logout_url(section, post_logout_redirect_uri) if section.get("single_logout") else ""

    def status(self, section: dict) -> tuple[str, str] | None:
        if not section.get("enabled"):
            return None
        check = client.last_check(section.get("issuer") or "")
        if check is not None and not check.get("ok"):
            return "bad", _("The provider does not answer")
        return None

    def network_notes(self, section: dict, public_url: str) -> list[tuple[str, str]]:
        if public_url or not section.get("enabled"):
            return []
        return [("warn", _("Without a public address, the return address of %(name)s depends on the name each "
                           "person uses to reach the server, and each one must be registered in the provider. Set the "
                           "public address.", name=section.get("label") or self.label))]

    def frontchannel_session(self, section: dict, args: dict) -> str | None:
        """OpenID Connect Front-Channel Logout: el proveedor manda ``iss`` y ``sid``; solo si el emisor es el suyo."""
        if args.get("iss") and str(args["iss"]).rstrip("/") != (section.get("issuer") or "").rstrip("/"):
            return ""
        return str(args.get("sid") or "")


def check(section: dict) -> dict:
    """*Probar la conexión*: el descubrimiento del emisor ahora (y lo que dice de los grupos y los permisos), sin
    iniciar sesión. ``{"ok", "error"?, "detail"?, "document"?, "notes": [(tono, texto)]}``."""
    try:
        doc = client.discover(section.get("issuer") or "", float(section.get("timeout_seconds") or 15), fresh=True)
    except SSOError as exc:
        return {"ok": False, "error": exc.code, "detail": exc.description, "notes": [],
                "at": (client.last_check(section.get("issuer") or "") or {}).get("at")}
    found = client.summary(doc)
    at = (client.last_check(section.get("issuer") or "") or {}).get("at")
    notes = []
    claims, scopes = set(found["claims"]), set(found["scopes"])
    groups = section.get("groups_claim") or ""
    if groups and claims and groups not in claims:
        notes.append(("warn", _("The provider does not list the claim «%(claim)s» among the ones it sends: groups may "
                                "not arrive (check its configuration).", claim=groups)))
    missing = [s for s in section.get("scopes") or [] if scopes and s not in scopes]
    if missing:
        notes.append(("warn", _("The provider does not offer these scopes: %(scopes)s", scopes=", ".join(missing))))
    if not found["jwks"] and not section.get("jwks_url"):
        notes.append(("bad", _("The provider publishes no signing keys: the sign-in cannot be checked.")))
    return {"ok": True, "at": at, "document": found, "notes": notes}
