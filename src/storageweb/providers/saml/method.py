"""La familia «saml»: proveedores de identidad SAML 2.0 (AD FS, Entra ID, Okta, Google Workspace, Keycloak, authentik
o cualquiera con metadatos). Varios a la vez: cada uno es un elemento de ``auth.saml.providers`` y una forma de entrar
con su clave (``saml-<uid>``), su botón, su pestaña y sus cuentas. Se dan de alta en la misma pestaña que los OAuth2 /
OIDC («Añadir un proveedor», eligiendo SAML) con las mismas plantillas (``oidc/presets.py``: ``saml``).

StorageWeb es el proveedor de servicio: su Entity ID es la dirección de sus metadatos (``/auth/saml-<uid>/metadata``) y
la de vuelta (ACS, HTTP-POST) ``/auth/saml-<uid>/callback``. Lo del protocolo, en ``protocol.py``; los metadatos, en
``metadata.py``. Necesita el extra ``[saml]`` (``signxml``): sin él, «No disponible aquí»."""
from __future__ import annotations

import copy
import re
import secrets
import threading
import time

from ...i18n import _, _l, format_datetime, ngettext
from ...settings import checks
from ...settings.auth_methods import AuthConfig
from ...settings.defaults import ROLES
from ...settings.errors import ConfigError
from ...settings.fields import Field
from ..base import AuthDenied, AuthMethod, Identity, LoginButton, Notice, SSOError
from ..oidc import presets
from . import metadata, protocol

PREFIX = "saml-"
# Cada proveedor se identifica por un uid (UUID; lo crea la web al darlo de alta, en config.json o el entorno se
# escribe uno): su clave (saml-<uid>), sus direcciones, el origen de sus cuentas. Nunca un nombre (el suyo es label)
UID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._@+-]{0,126}[A-Za-z0-9_@+-])?$")
FLOW_MAX_AGE = 600
CERT_WARN_DAYS = 30

ITEM = {
    "uid": "",                      # su uid (UUID): la clave saml-<uid> (direcciones, cuentas); no se cambia
    "label": "",
    "preset": "generic",
    "enabled": False,
    "metadata_url": "",             # de dónde se releen sus metadatos (vacío: subidos a mano)
    "metadata_xml": "",             # los metadatos del proveedor (lo último leído o subido)
    "metadata_at": "",              # cuándo se leyeron (ISO 8601)
    "username_attribute": "",       # vacío: el NameID
    "email_attribute": "email",
    "name_attribute": "name",
    "groups_attribute": "groups",   # vacío: no se leen grupos
    "roles_attribute": "",          # vacío: ninguno; sus valores cuentan como grupos (los App Roles de Entra ID)
    "strip_domain": False,
    "allowed_groups": [],
    "auto_provision": True,
    "default_role": "",
    "role_mappings": {},
    "sync_role_on_login": True,
    "auto_login": False,
    "sign_requests": False,         # firmar la petición de entrada (con sp_key; sus metadatos llevan sp_cert)
    "force_authn": False,           # pedir siempre la contraseña
    "name_id_format": "",
    "sp_key": "",                   # secreto: la clave de StorageWeb (la crea él al darlo de alta)
    "sp_cert": "",
    "button_label": "",
    # Su aplicación en Entra ID, si la registró StorageWeb (para renovar su certificado desde su pestaña)
    "entra_tenant_id": "",
    "entra_app_id": "",
    "entra_cert_thumbprint": "",    # la huella SHA-1 del certificado de firma en uso (la anota StorageWeb al registrar,
                                    # renovar o reparar): sus metadatos traen todos los de la aplicación
    "cert_months": 36,              # cuánto dura un certificado de firma nuevo de esa aplicación (como mucho, 36)
    "cert_warn_days": 30,           # cuántos días antes de que caduque su certificado avisa
    "desktop_sign_in": False,       # Entra ID: entrar desde VS Code con la cuenta de Windows (un token de su API)
    "diagnostics": False,           # guardar lo que manda en cada entrada (su pestaña Diagnóstico)
}


def new_item(**values) -> dict:
    return {**copy.deepcopy(ITEM), **values}


def _validate(section: dict, cfg: dict) -> None:
    items = section.get("providers")
    if not isinstance(items, list):
        raise ConfigError(_("%(field)s must be a list", field="auth.saml.providers"), "auth.saml.providers")
    seen: set[str] = set()
    out = []
    for n, raw in enumerate(items):
        path = "auth.saml.providers"
        if not isinstance(raw, dict):
            raise ConfigError(_("Each SAML provider must be an object"), path)
        item = new_item(**{k: v for k, v in raw.items() if k in ITEM})
        item["uid"] = str(item["uid"] or "").strip().lower()
        if not UID_RE.match(item["uid"]):
            raise ConfigError(_("Provider %(num)s: its uid must be a UUID (the web creates one when adding it; in "
                                "config.json or the environment, write one)", num=n + 1), path)
        if item["uid"] in seen:
            raise ConfigError(_("Two SAML providers have the uid «%(uid)s»", uid=item["uid"]), path)
        seen.add(item["uid"])
        base = f"{path}.{item['uid']}"
        item["label"] = str(item["label"] or "").strip()[:60] or item["uid"]
        item["preset"] = item["preset"] if item["preset"] in presets.PRESETS else "generic"
        for name in ("enabled", "strip_domain", "auto_provision", "sync_role_on_login", "auto_login", "sign_requests",
                     "force_authn", "desktop_sign_in", "diagnostics"):
            item[name] = bool(item[name])
        for name in ("metadata_url", "metadata_xml", "metadata_at", "username_attribute", "email_attribute",
                     "name_attribute", "groups_attribute", "roles_attribute", "name_id_format", "sp_key", "sp_cert",
                     "button_label", "entra_tenant_id", "entra_app_id"):
            item[name] = str(item[name] or "").strip()
        item["entra_cert_thumbprint"] = str(item["entra_cert_thumbprint"] or "").strip().lower()
        where = f"{base}.metadata_url"
        if item["metadata_url"] and not item["metadata_url"].lower().startswith("https://"):
            raise ConfigError(_("%(field)s must be an https:// address", field=where), where)
        if item["metadata_xml"]:
            try:
                metadata.parse(item["metadata_xml"])
            except metadata.MetadataError as exc:
                raise ConfigError(_("%(name)s: %(error)s", name=item["label"], error=exc.message),
                                  f"{base}.metadata_xml") from exc
        elif item["enabled"]:
            raise ConfigError(_("%(name)s is on but has no metadata of its provider", name=item["label"]),
                              f"{base}.metadata_xml")
        if item["sign_requests"] and not (item["sp_key"] and item["sp_cert"]):
            raise ConfigError(_("%(name)s signs its requests but has no key: give it one (sp_key, sp_cert)",
                                name=item["label"]), f"{base}.sign_requests")
        item["cert_months"] = checks.int_range(item["cert_months"], 1, 36, f"{base}.cert_months")
        item["cert_warn_days"] = checks.int_range(item["cert_warn_days"], 1, 365, f"{base}.cert_warn_days")
        item["allowed_groups"] = checks.str_list(item["allowed_groups"], f"{base}.allowed_groups")
        if item["default_role"] and not checks.role_key(item["default_role"]):
            checks.one_of(item["default_role"], ROLES, f"{base}.default_role")
        item["role_mappings"] = checks.role_mappings(item["role_mappings"], f"{base}.role_mappings")
        out.append(item)
    section["providers"] = out


# Qué es cada campo de un proveedor SAML (su ⓘ en la web; los comunes, settings/auth_methods.COMMON_ITEM_DOCS)
ITEM_DOCS = {
    "metadata_url": Field(doc=("La dirección de los metadatos del proveedor (su Entity ID, dónde se entra y se sale y "
                               "los certificados con que firma), de donde se releen. Vacía si se subieron. Con Entra ID "
                               "sale de su tenant y su aplicación."), label=_l("Its metadata"), page="auth"),
    "metadata_xml": Field(doc="Los metadatos del proveedor (lo último leído o subido): lo que se usa al entrar.",
                          label=_l("Metadata of the provider"), page="auth"),
    "metadata_at": Field(doc="Cuándo se leyeron sus metadatos (ISO 8601).", label=_l("Metadata read"), page="auth"),
    "username_attribute": Field(doc=("El atributo cuyo valor es el nombre de usuario en StorageWeb (en minúsculas). "
                                     "Vacío: el *NameID* de la respuesta."), label=_l("User name attribute"),
                                page="auth"),
    "email_attribute": Field(doc="El atributo del correo.", label=_l("Email attribute"), page="auth"),
    "name_attribute": Field(doc="El atributo del nombre que se enseña.", label=_l("Name attribute"), page="auth"),
    "groups_attribute": Field(doc="El atributo de los grupos. Vacío: no se leen grupos.",
                              label=_l("Groups attribute"), page="auth"),
    "roles_attribute": Field(doc=("El atributo de los roles. Sus valores cuentan como grupos (la tabla de grupos y "
                                  "roles, los grupos permitidos): los App Roles de Entra ID llegan en este, no con los "
                                  "grupos."), label=_l("Roles attribute"), page="auth"),
    "name_id_format": Field(doc=("El formato del *NameID* que se pide (p. ej. "
                                 "`urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress`). Vacío: el que mande."),
                            label=_l("NameID format"), page="auth"),
    "sign_requests": Field(doc=("Firmar las peticiones de entrada (AuthnRequest) con la clave de StorageWeb (su "
                                "certificado va en sus metadatos). Solo si el proveedor lo pide."),
                           label=_l("Sign the sign-in requests (AuthnRequest)"), page="auth"),
    "force_authn": Field(doc="Pedir siempre la contraseña (`ForceAuthn`), aunque haya una sesión abierta en el "
                             "proveedor.", label=_l("Always ask for the password (ForceAuthn)"), page="auth"),
    "sp_key": Field(doc=("La clave de StorageWeb para este proveedor (la crea al darlo de alta), para firmar las "
                         "peticiones. Secreta: se guarda cifrada."), label=_l("Key of StorageWeb"), page="auth"),
    "sp_cert": Field(doc="El certificado de esa clave (va en los metadatos de StorageWeb).",
                     label=_l("Certificate of StorageWeb"), page="auth"),
    "entra_tenant_id": Field(doc="Con Entra ID: el Id. de directorio (inquilino) de la organización.",
                             label="Tenant ID", page="auth"),
    "entra_app_id": Field(doc=("Con Entra ID: el Id. de la aplicación SAML (Aplicaciones empresariales → la aplicación "
                               "→ Información general). Con el tenant, de él salen sus metadatos."),
                          label=_l("Application ID"), page="auth"),
    "entra_cert_thumbprint": Field(doc=("Con Entra ID: la huella SHA-1 (hexadecimal) del certificado de firma que usa "
                                        "su aplicación ahora. La anota StorageWeb al registrarla, renovar el certificado "
                                        "o repararla: los metadatos de Entra ID traen todos los certificados de la "
                                        "aplicación, también los que ya no usa."),
                                   label=_l("Certificate in use"), page="auth"),
    "cert_months": Field(doc=("Con Entra ID: cuántos meses dura un certificado de firma que crea StorageWeb en su "
                              "aplicación (registrar, renovar, reparar), de 1 a 36 (lo más que deja Entra)."),
                         label=_l("New certificates last (months)"), page="auth"),
    "cert_warn_days": Field(doc="Cuántos días antes de que caduque su certificado de firma avisa.",
                            label=_l("Warn before the certificate expires (days)"), page="auth"),
}


CONFIG = AuthConfig(
    key="saml",
    defaults={"providers": []},
    fields={"providers": Field(
        doc=("Proveedores SAML 2.0 (AD FS, Entra ID, Okta, Google Workspace, Keycloak, authentik o cualquiera con "
             "metadatos), cada uno una forma de entrar con su botón y sus cuentas. Una lista de objetos: `uid` (su "
             "UUID: la crea la web al darlo de alta; en config.json o el entorno se escribe uno; su Entity ID es `/auth/saml-<uid>/metadata` y su dirección "
             "de vuelta (ACS, HTTP-POST) `/auth/saml-<uid>/callback`; el origen de sus cuentas, `saml-<uid>`), `label`, "
             "`enabled`, `metadata_url` (de dónde se releen sus metadatos) y `metadata_xml` (los metadatos del "
             "proveedor), `username_attribute` (vacío = el NameID), `email_attribute`, `name_attribute`, "
             "`groups_attribute` (vacío = sin grupos), `roles_attribute` (vacío = ninguno; sus valores cuentan "
             "como grupos: los App Roles de Entra ID), `strip_domain`, `allowed_groups`, `auto_provision`, "
             "`default_role`, `role_mappings` ({grupo: rol}), `sync_role_on_login`, `auto_login`, `sign_requests` "
             "(firmar las peticiones con `sp_key`, secreto, y `sp_cert`, que StorageWeb crea al darlo de alta), "
             "`force_authn`, `name_id_format`, `button_label` y, con Entra ID, `entra_tenant_id` y `entra_app_id` "
             "(sus metadatos salen de ahí), `entra_cert_thumbprint` (la huella del certificado en uso, que anota StorageWeb) y `cert_months` (los meses de un certificado de firma nuevo, de 1 a 36; "
             "36 de serie) y `cert_warn_days` (cuántos días antes de que caduque su certificado avisa; 30) y `desktop_sign_in` (entrar desde VS Code con la cuenta de Windows: un token de la API de su aplicación). Necesita el extra `saml` (signxml). La lista se "
             "guarda entera desde la web. Cada uno lleva su `uid` (un UUID: la web le da uno al añadirlo; su clave es "
             "`saml-<uid>`). En config.json o el entorno, cada campo de cada proveedor por su `uid`, que "
             "se combina con los de la web (`STORAGEWEB_AUTH__SAML__PROVIDERS__<UID>__<CAMPO>`; los guiones del uid, `_`): "
             "ver *Instalación → Configuración*."),
        label=_l("SAML 2.0 providers"), page="auth",
        words="saml adfs ad fs federation sso proveedor provider metadatos metadata")},
    validate=_validate,
    items="providers",
    item_template=ITEM,
    item_docs=ITEM_DOCS,
    item_secrets=("sp_key",),
    order=45,
)


def find(cfg: dict, key: str) -> dict | None:
    if not key.startswith(PREFIX):
        return None
    wanted = key[len(PREFIX):]
    return next((i for i in ((cfg.get("auth") or {}).get("saml") or {}).get("providers") or []
                 if isinstance(i, dict) and str(i.get("uid") or "").lower() == wanted), None)


def _first(attributes: dict, name: str) -> str:
    values = attributes.get(name) or [] if name else []
    return values[0].strip() if values else ""


def identity_from(section: dict, found: dict) -> Identity:
    """Lo que dijo la respuesta → :class:`Identity`. :class:`AuthDenied` si falta el nombre o no está en ningún grupo
    permitido."""
    attributes = found["attributes"]
    raw = (_first(attributes, section.get("username_attribute") or "") or found["name_id"]).lower()
    if section.get("strip_domain"):
        raw = raw.split("@")[0]
    if not raw or not USERNAME_RE.match(raw):
        raise AuthDenied(_("The provider did not send a valid identifier or user name."), "claims")
    # El NameID es su identidad, salvo uno transitorio (cambia en cada entrada): entonces, el nombre
    external = found["name_id"] if found["name_id"] and found["name_id_format"] != protocol.TRANSIENT else raw
    # Los grupos y, si se dice de qué atributo, los roles (los App Roles de Entra ID llegan aparte): para la tabla de
    # grupos y roles y los grupos permitidos, todos son grupos
    groups = sorted({g for name in (section.get("groups_attribute"), section.get("roles_attribute")) if name
                     for g in attributes.get(name, []) if g})
    allowed = {g.lower() for g in section.get("allowed_groups") or []}
    if allowed and not allowed & {g.lower() for g in groups}:
        raise AuthDenied(_("Your account is not in any group allowed to use this application."), "not_allowed")
    seen = {name: values[:5] for name, values in attributes.items()}
    if found["name_id"]:
        seen = {f"NameID ({found['name_id_format'] or 'unspecified'})": [found["name_id"]], **seen}
    return Identity(username=raw, external_id=external,
                    display_name=_first(attributes, section.get("name_attribute") or "") or None,
                    email=_first(attributes, section.get("email_attribute") or "") or None, groups=groups,
                    session_id=found["session_index"] or None, two_step=protocol.two_step(found["authn_context"]),
                    seen=seen)


_lock = threading.Lock()
_pending: dict[str, tuple[float, dict]] = {}    # RelayState → (hasta cuándo, el inicio de sesión que espera)


class SAMLMethod(AuthMethod):
    """Un proveedor SAML 2.0. Sin ``key`` de clase: los hace :func:`providers.sync` con :meth:`from_item`."""

    config = CONFIG
    family = "saml"
    template = "saml"
    description = _l("SAML 2.0")
    icon = "login"
    order = 45
    sso = True
    post_callback = True
    profile_from_provider = True
    external_groups = True
    lowercase_usernames = True
    secret_anchor = ""

    @classmethod
    def from_item(cls, item: dict) -> SAMLMethod:
        method = cls()
        method.key = PREFIX + str(item.get("uid") or "").lower() if item.get("uid") else ""
        method.label = str(item.get("label") or item.get("uid") or "")
        method.preset = presets.get(str(item.get("preset") or ""))
        method.icon = method.preset.icon
        method.description = _l("SAML 2.0")
        method.secret_anchor = f"f-{method.key}-certificate"
        method.idp = metadata.idp_of(str(item.get("metadata_xml") or ""))
        return method

    @property
    def origins(self) -> tuple:
        from ..oidc.client import origin  # noqa: PLC0415
        idp = getattr(self, "idp", None)
        return tuple(o for o in {origin(idp.sso_redirect), origin(idp.slo)} if o) if idp else ()

    def section(self, cfg: dict) -> dict:
        found = find(cfg, self.key)
        return found if found is not None else new_item(uid=self.key[len(PREFIX):], label=str(self.label))

    def enabled(self, cfg: dict) -> bool:
        return bool(self.section(cfg).get("enabled"))

    def unavailable(self) -> str | None:
        if protocol.available() is not None:
            return _("It needs the «saml» extra (signxml): install it to sign in with SAML.")
        return None

    def login_button(self, section: dict) -> LoginButton:
        return LoginButton(section.get("button_label") or _("Sign in with %(name)s", name=section.get("label") or
                                                             self.label), "btn-oidc", self.icon)

    def _idp(self, section: dict):
        idp = metadata.idp_of(section.get("metadata_xml") or "")
        if idp is None:
            raise SSOError("no_metadata", "the provider has no valid metadata")
        return idp

    def begin(self, section: dict, redirect_uri: str) -> tuple[str, dict]:
        idp = self._idp(section)
        entity = sp_entity_id(redirect_uri)
        relay = secrets.token_urlsafe(24)
        url, request_id = protocol.authn_request(
            idp, acs=redirect_uri, entity_id=entity, relay=relay,
            sign_key=section.get("sp_key") if section.get("sign_requests") else "",
            force=bool(section.get("force_authn")), name_id_format=section.get("name_id_format") or "")
        return url, {"request_id": request_id, "relay": relay, "acs": redirect_uri, "entity": entity,
                     "created": int(time.time())}

    def remember(self, pending: dict) -> None:
        relay = (pending.get("flow") or {}).get("relay")
        if not relay:
            return
        now = time.time()
        with _lock:
            for key in [k for k, (until, _p) in _pending.items() if until < now]:
                _pending.pop(key, None)
            _pending[relay] = (now + FLOW_MAX_AGE, pending)

    def recall(self, args: dict) -> dict | None:
        with _lock:
            found = _pending.pop(str(args.get("RelayState") or ""), None)
        return found[1] if found and found[0] >= time.time() else None

    def complete(self, section: dict, flow: dict, args: dict) -> Identity:
        if str(args.get("RelayState") or "") != flow.get("relay"):
            raise SSOError("invalid_state", "RelayState does not match")
        if time.time() - flow.get("created", 0) > FLOW_MAX_AGE:
            raise SSOError("flow_expired", "the sign-in expired")
        # Con la huella del certificado en uso (Entra ID: la anota StorageWeb), solo ese vale
        found = protocol.read_response(str(args.get("SAMLResponse") or ""), self._idp(section), acs=flow["acs"],
                                       entity_id=flow["entity"], request_id=flow["request_id"],
                                       only=section.get("entra_cert_thumbprint") or "")
        return identity_from(section, found)

    def sp_metadata(self, section: dict, entity_id: str, callback: str) -> str | None:
        return metadata.sp_metadata(entity_id, callback, section.get("sp_cert") or "",
                                    bool(section.get("sign_requests")))

    def _cert_days(self, section: dict) -> tuple[int, str] | None:
        """Los días que le quedan al certificado de firma del proveedor: el que está en uso si se sabe (Entra ID), si no
        el que más dura; y hasta cuándo."""
        idp = metadata.idp_of(section.get("metadata_xml") or "")
        if idp is None or not idp.certificates:
            return None
        best = (metadata.in_use(idp, section.get("entra_cert_thumbprint") or "")
                or max(idp.certificates, key=lambda c: c.not_after))
        return best.days_left, best.not_after.isoformat()

    def claim_uses(self, section: dict) -> dict[str, str]:
        return {use: section.get(f"{use}_attribute") or "" for use in ("username", "email", "name", "groups", "roles")}

    def seen_uses(self, section: dict, names) -> dict[str, str]:
        # Sin atributo del nombre de usuario, sale del NameID (lo que mandó lo trae como «NameID (<formato>)»)
        found = super().seen_uses(section, names)
        if not section.get("username_attribute"):
            found.update({n: "username" for n in names if str(n).startswith("NameID")})
        return found

    def notices(self, section: dict) -> list[Notice]:
        found = self._cert_days(section) if section.get("enabled") else None
        if found is None or found[0] > int(section.get("cert_warn_days") or CERT_WARN_DAYS):
            return []
        days, until = found
        label = section.get("label") or self.label
        if days < 0:
            return [Notice("danger", f"saml_certificate:{self.key}",
                           _("The signing certificate of %(name)s has expired", name=label),
                           _("Since %(date)s nobody can sign in with it: read its metadata again.",
                             date=format_datetime(until)), _("Read the metadata again"), self.secret_anchor)]
        return [Notice("danger" if days <= 7 else "warn", f"saml_certificate:{self.key}",
                       ngettext("The signing certificate of %(name)s expires in %(num)s day",
                                "The signing certificate of %(name)s expires in %(num)s days", days, name=label),
                       _("On %(date)s; read its metadata again when the provider publishes the new one.",
                         date=format_datetime(until)), _("Read the metadata again"), self.secret_anchor)]

    def status(self, section: dict) -> tuple[str, str] | None:
        if not section.get("enabled"):
            return None
        found = self._cert_days(section)
        if found is None:
            return "bad", _("no metadata")
        if found[0] < 0:
            return "bad", _("certificate expired")
        if found[0] <= int(section.get("cert_warn_days") or CERT_WARN_DAYS):
            return "warn", ngettext("certificate: %(num)s day", "certificate: %(num)s days", found[0])
        return None

    # --- entrar desde VS Code con la cuenta de Windows (Entra ID): el mismo token que con OpenID Connect, de la API de
    # su aplicación (``api://<aplicación>/access_as_user``, que exponen el registro y «Reparar»), comprobado contra su
    # tenant y su aplicación. La cuenta es la misma que la de la entrada por SAML: la reconoce su NameID, el UPN, que es
    # el «preferred_username» del token
    @staticmethod
    def _entra_app(section: dict) -> dict:
        return {"tenant_id": section.get("entra_tenant_id") or "", "client_id": section.get("entra_app_id") or ""}

    def desktop(self, section: dict) -> dict | None:
        if not (section.get("enabled") and section.get("desktop_sign_in") and section.get("preset") == "entraid"
                and section.get("entra_tenant_id") and section.get("entra_app_id")):
            return None
        if section.get("username_attribute"):       # el nombre saldría de otro sitio que en la web: otra cuenta
            return None
        from ..entraid import access_token  # noqa: PLC0415
        app = self._entra_app(section)
        return {"provider": "microsoft", "tenant": app["tenant_id"], "scopes": access_token.scopes(app)}

    def desktop_identity(self, section: dict, token: str) -> Identity:
        if self.desktop(section) is None:
            raise AuthDenied(_("Signing in from desktop applications is not enabled."), "not_enabled")
        from ..entraid import access_token  # noqa: PLC0415
        claims = access_token.verify(self._entra_app(section), token)
        upn = str(claims.get("preferred_username") or claims.get("upn") or "").strip()
        raw = upn.lower()
        if section.get("strip_domain"):
            raw = raw.split("@")[0]
        if not raw or not USERNAME_RE.match(raw):
            raise AuthDenied(_("The Microsoft account did not return a valid identifier."), "claims")
        groups = sorted({str(g) for g in [*(claims.get("groups") or []), *(claims.get("roles") or [])] if g})
        allowed = {g.lower() for g in section.get("allowed_groups") or []}
        if allowed and not allowed & {g.lower() for g in groups}:
            raise AuthDenied(_("Your account is not in any group allowed to use this application."), "not_allowed")
        # El correo no viene en el token de acceso: se queda el que dejó la entrada web
        return Identity(username=raw, external_id=upn, display_name=claims.get("name") or None, email=None,
                        groups=groups)

    def network_notes(self, section: dict, public_url: str) -> list[tuple[str, str]]:
        if public_url or not section.get("enabled"):
            return []
        return [("warn", _("Without a public address, the Entity ID and the return address of %(name)s depend on the "
                           "name each person uses to reach the server, and the provider only knows one. Set the "
                           "public address.", name=section.get("label") or self.label))]


def sp_entity_id(callback: str) -> str:
    """El Entity ID de StorageWeb para un proveedor: la dirección de sus metadatos (junto a la de vuelta)."""
    return callback.rsplit("/", 1)[0] + "/metadata"
