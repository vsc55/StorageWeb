"""Microsoft Entra ID (SSO OAuth2/OIDC): la plantilla «entraid» de los proveedores OAuth2 / OIDC (varios a la vez,
uno por tenant)."""
from __future__ import annotations

import dataclasses
import logging

from ... import uids
from ...clock import days_until
from ...i18n import _, _l, format_datetime, ngettext
from ...settings import checks, credentials
from ...settings.auth_methods import add_item_fields
from ...settings.defaults import ROLES, MAX_SECRET_MONTHS
from ...settings.errors import ConfigError
from ...settings.fields import Field
from ..base import (USERNAME_RE, AuthDenied, DirectoryPerson, DirectoryUser, GroupDirectory, Identity, LoginButton,
    Notice, seen_claims)
from ..family import ListMethod, username_from
from . import access_token, directory, msal
from .common import APP_ROLE_MAPPINGS, MS_LOGIN, MULTI_TENANT
from .oauth2 import GRANTED_KEY
from .sso import SSO_LIBRARIES, get_sso_library


_log = logging.getLogger(__name__)


def validate_section(section: dict, base: str) -> None:
    """Normaliza los ajustes de un Entra ID (un elemento de ``auth.oidc.providers``; ``base``: la ruta de sus campos
    en los errores, ``auth.oidc.providers.<uid>``) o lanza ConfigError."""
    checks.one_of(section["sso_library"], list(SSO_LIBRARIES), f"{base}.sso_library")
    section["scopes"] = checks.str_list(section["scopes"], f"{base}.scopes")
    section["allowed_groups"] = checks.str_list(section["allowed_groups"], f"{base}.allowed_groups")
    if section["default_role"] and not checks.is_role_key(section["default_role"]):   # vacío: el de las cuentas nuevas
        checks.one_of(section["default_role"], ROLES, f"{base}.default_role")
    section["role_mappings"] = checks.role_mappings(section["role_mappings"], f"{base}.role_mappings")
    section["timeout_seconds"] = checks.positive_int(section["timeout_seconds"], f"{base}.timeout_seconds")
    section["secret_expires_at"] = checks.iso_datetime(section.get("secret_expires_at"), f"{base}.secret_expires_at")
    section["secret_months"] = checks.int_range(section.get("secret_months"), 1, MAX_SECRET_MONTHS,
                                                f"{base}.secret_months")
    section["secret_warn_days"] = checks.int_range(section.get("secret_warn_days"), 1, 365, f"{base}.secret_warn_days")
    section["client_credential"] = str(section.get("client_credential") or "").strip().lower()
    section["auto_login"] = bool(section.get("auto_login"))
    section["desktop_login"] = bool(section.get("desktop_login"))
    section["diagnostics"] = bool(section.get("diagnostics"))
    if section.get("strip_domain") and (section.get("tenant_id") or "").lower() in MULTI_TENANT:
        # Con varias organizaciones, «juan@otra.com» y «juan@contoso.com» serían la misma cuenta «juan»
        raise ConfigError(_("«Remove the domain» cannot be used with a multi-organization tenant (%(tenant)s): people "
                            "of different organizations would share a user name.", tenant=section["tenant_id"]),
                          f"{base}.strip_domain")
    if section["enabled"]:
        required = ["client_id", "client_secret"]
        custom_endpoints = all(section.get(k) for k in ("authorize_url", "token_url", "issuer"))
        if section["sso_library"] == "msal" or not custom_endpoints:
            required.append("tenant_id")
        # El secreto puede venir de una credencial guardada (client_credential)
        missing = [k for k in required if not section.get(k)
                   and not (k == "client_secret" and section.get("client_credential"))]
        if missing:
            raise ConfigError(_("Entra ID is enabled but these are missing: %(fields)s", fields=", ".join(missing)),
                              f"{base}.{missing[0]}")


# Los valores de serie de un Entra ID (además de los de cualquier proveedor de la lista, oidc.method.ITEM):
# lo que falte en su elemento de auth.oidc.providers sale de aquí
DEFAULTS = {
    # "oauth2": OAuth2/OIDC propio (librería estándar, sin descubrimiento previo)
    # "msal":   librería oficial de Microsoft (descubre la autoridad por red)
    "sso_library": "oauth2",
    "tenant_id": "",
    "client_id": "",
    "client_secret": "",
    "client_credential": "",        # o una credencial guardada de aplicación (su uid): su secreto
    "scopes": ["User.Read"],
    # Vacío = texto traducido por defecto ("Iniciar sesión con Microsoft")
    "button_label": "",
    "username_claim": "preferred_username",
    "strip_domain": False,
    # IDs de grupo o App Roles permitidos (vacío = cualquiera del tenant)
    "allowed_groups": [],
    # --- Alta de usuarios (opciones comunes de los métodos SSO) ---
    # True: se crea el usuario automáticamente en su primer login
    # False: solo pueden entrar usuarios dados de alta antes por un admin
    "auto_provision": True,
    # Rol asignado a los usuarios nuevos si no aplica ningún mapeo
    "default_role": "",
    # Grupo (Object ID) o App Role -> rol. Ej.: {"StorageWeb.Admin": "admin"}
    # Los App Roles que crea el registro (y «Reparar la aplicación»), uno por rol de serie
    "role_mappings": dict(APP_ROLE_MAPPINGS),
    # True: con role_mappings definidos, el rol se recalcula en cada login
    "sync_role_on_login": True,
    # Cada cuántos minutos se revisan contra Entra ID las cuentas con sesión o token (0 = nunca)
    "single_logout": False,
    # True: /login va directamente a Microsoft (en equipos unidos a Entra ID, sin escribir nada).
    # /login?show_page=1 sigue mostrando la página para entrar con usuario y contraseña
    "auto_login": False,
    # Entrar desde aplicaciones de escritorio (VS Code) con la cuenta de Windows (/connect/desktop)
    "desktop_login": False,
    # Guardar lo que manda Microsoft en cada inicio de sesión (su pestaña Diagnóstico); apagado, nada de nadie
    "diagnostics": False,
    # Solo oauth2: endpoints propios (Entra soberano u otro proveedor OIDC)
    "authorize_url": "",
    "token_url": "",
    "issuer": "",
    "logout_url": "",
    "timeout_seconds": 15,
    # Caducidad del client_secret (ISO 8601); vacía = desconocida. Se avisa secret_warn_days antes.
    "secret_expires_at": "",
    # Meses que vale un secreto que crea StorageWeb (registrar, renovar, reparar); Microsoft admite hasta 24 y
    # las directivas del tenant pueden exigir menos
    "secret_months": 24,
    # Días antes de que caduque el secreto en que empieza el aviso del Resumen
    "secret_warn_days": 30,
}


class EntraIDDirectory(GroupDirectory):
    """El directorio de un Entra ID (``section``: sus ajustes), con lo que piden las páginas de grupos. Los *App
    Roles* son como un grupo más."""

    def __init__(self, section: dict):
        self.section = section

    def configured(self) -> bool:
        return directory.configured(self.section)

    def names_for(self, ids) -> dict[str, str]:
        return directory.names_for(self.section, ids)

    def details(self, ids) -> dict[str, dict]:
        return directory.info_for(self.section, ids)

    def search(self, text: str, limit: int = 20) -> list[dict] | None:
        return directory.search_groups(self.section, text, limit)

    def list(self, cursor: str = "", page_size: int = 50) -> tuple[list[dict], str] | None:
        return directory.list_groups(self.section, cursor, page_size)

    def roles(self) -> list[dict] | None:
        return directory.app_roles(self.section)

    def is_role(self, ref: str) -> bool:
        # Los grupos llegan siempre por su Object ID (un GUID); un App Role, por su valor («storageweb.admin»)
        return not uids.is_uuid(str(ref).lower())

    def clear_cache(self) -> None:
        directory.clear_cache()


def secret_days(section: dict) -> int | None:
    """Días hasta que caduca el secreto (negativo si ya caducó), o ``None`` si no se sabe."""
    return days_until(section.get("secret_expires_at")) if section.get("client_id") else None


def granted_scopes(value) -> list[str] | None:
    """El ``scope`` de la respuesta del token («openid profile https://graph.microsoft.com/User.Read»,
    o una lista) → nombres cortos; None si el proveedor no lo dice."""
    if value is None or value == "":
        return None
    items = value.split() if isinstance(value, str) else list(value)
    return sorted({str(s).rsplit("/", 1)[-1] for s in items if s})


def has_groups_overage(claims: dict) -> bool:
    """Más grupos de los que caben en el token (200): Entra ID no manda ``groups`` y deja una referencia."""
    names = claims.get("_claim_names")
    return bool((isinstance(names, dict) and "groups" in names) or claims.get("hasgroups"))


# El claim del token que da el nombre de usuario (su username_claim) → el campo de Graph que lleva lo mismo
_CLAIM_FIELDS = {"preferred_username": "userPrincipalName", "upn": "userPrincipalName", "unique_name": "userPrincipalName",
                 "email": "mail"}


def person_from_graph(section: dict, user: dict) -> DirectoryPerson | None:
    """Una cuenta de Graph → :class:`DirectoryPerson`, con el nombre de usuario que le dará su primer inicio de
    sesión (el mismo claim que ``identity_from_claims``; si es uno que Graph no tiene, el UPN)."""
    field = _CLAIM_FIELDS.get(section.get("username_claim") or "preferred_username", "userPrincipalName")
    username = username_from(section, user.get(field) or user.get("userPrincipalName") or user.get("mail") or "")
    if not user.get("id") or not username:
        return None
    detail = " · ".join(str(x) for x in (user.get("jobTitle"), user.get("department")) if x)
    return DirectoryPerson(external_id=str(user["id"]).lower(), username=username,
                           display_name=str(user.get("displayName") or ""),
                           email=str(user.get("mail") or user.get("userPrincipalName") or ""),
                           enabled=bool(user.get("accountEnabled", True)), detail=detail)


NOT_ASSIGNED = _l("Not assigned to the application in Entra ID («Assignment required» is on): they cannot sign in "
                  "until an administrator assigns them, or one of their groups, in the enterprise application.")


def _with_assignment(section: dict, people: list[DirectoryPerson]) -> list[DirectoryPerson]:
    """Las personas con el aviso de las que no podrían entrar porque la aplicación exige asignación y no lo están (ni
    ellas ni un grupo del que sean miembros directos). Lo que no se sabe no se avisa."""
    info = directory.assignment(section)
    if not info or not info["required"]:
        return people
    return [p if directory.assigned(p.external_id, info) else DirectoryPerson(**{**p.__dict__,
                                                                                   "warning": str(NOT_ASSIGNED)})
            for p in people]


MFA_AMR = frozenset({"mfa", "multipleauthn"})   # los valores de «amr» que Microsoft solo pone tras el segundo paso


def mfa_of(claims: dict) -> bool | None:
    """Si Microsoft pidió la verificación en dos pasos, por el claim «amr» (cómo se autenticó: ``["pwd", "mfa"]``).
    ``None`` sin él: Entra ID lo incluye en los tokens v2.0 desde junio de 2026, en los de antes podía faltar."""
    amr = claims.get("amr")
    if not isinstance(amr, list) or not amr:
        return None
    return bool(MFA_AMR & {str(x).lower() for x in amr})


def identity_from_claims(section: dict, claims: dict) -> Identity:
    """Claims del id_token ya validados → :class:`Identity`. :class:`AuthDenied` si no puede entrar.

    Si la persona está en tantos grupos que no caben en el token, se leen de Microsoft Graph; si tampoco se
    puede, sus grupos quedan como «no se sabe» (``None``) y se conservan los que tenía."""
    tenant = (section.get("tenant_id") or "").lower()
    if tenant and tenant not in MULTI_TENANT and str(claims.get("tid", "")).lower() != tenant:
        raise AuthDenied(_("Your account does not belong to the allowed organization."), "tenant")
    oid = claims.get("oid") or claims.get("sub")
    raw_username = str(claims.get(section["username_claim"]) or claims.get("email") or "").strip().lower()
    username = username_from(section, raw_username)
    if not oid or not username or not USERNAME_RE.match(username):
        raise AuthDenied(_("The Microsoft account did not return a valid identifier."), "claims")
    roles = {str(x).lower() for x in claims.get("roles") or []}
    found: set[str] | None = {str(x).lower() for x in claims.get("groups") or []}
    if has_groups_overage(claims):
        fetched = directory.member_groups(section, oid)
        if fetched is None:
            _log.warning("Too many groups for the token and they could not be read from Graph (User.Read.All)")
        found = set(fetched) if fetched is not None else None
    groups = sorted(found | roles) if found is not None else None
    allowed = {x.lower() for x in section["allowed_groups"]}
    if allowed and groups is None and not allowed & roles:
        raise AuthDenied(_("Your groups could not be read from Microsoft, so access cannot be checked. Contact the "
                           "administrator."), "groups_unknown")
    if allowed and groups is not None and not allowed.intersection(groups):
        raise AuthDenied(_("Your account is not allowed to access this application."), "group")
    return Identity(username=username, external_id=oid, display_name=claims.get("name"),
                    email=claims.get("email") or raw_username, groups=groups,
                    granted_scopes=granted_scopes(claims.get(GRANTED_KEY)),
                    provider_sid=str(claims["sid"]) if claims.get("sid") else None,
                    links_by_name=tenant not in MULTI_TENANT, mfa=mfa_of(claims))


class EntraIDMethod(ListMethod):
    """Un Microsoft Entra ID: un proveedor de la lista OAuth2 / OIDC (``auth.oidc.providers``) con la plantilla
    «entraid». Puede haber varios, uno por tenant, cada uno con su clave (``oidc-<uid>``), su pestaña
    (``auth/oidc_entraid.html``, con sus asistentes: registrar, probar, reparar, renovar el secreto) y sus cuentas. Sin
    ``key`` de clase: lo hace ``providers.sync`` (``oidc.method.OIDCMethod.from_item`` por su plantilla)."""

    def section(self, cfg: dict) -> dict:
        """Su elemento listo para usarlo: con el secreto de su credencial guardada de aplicación, si elige una (todo
        lo que conecta lee de aquí; su pestaña enseña y guarda :meth:`stored`)."""
        return credentials.with_secret(cfg, self.stored(cfg), "client_credential", "client_secret")


    key = ""
    label = "Entra ID"
    origins = (MS_LOGIN,)          # el inicio y el cierre de sesión de Microsoft
    description = _l("Microsoft accounts of your organization (SSO)")
    icon = "microsoft"         # el logotipo: sus grupos y cuentas se reconocen de un vistazo
    order = 30
    sso = True
    profile_from_provider = True
    external_groups = True
    lowercase_usernames = True
    family = "oidc"
    template = "oidc_entraid"
    # El ancla del aviso del secreto (Resumen → Inicio de sesión) y lo que distingue sus avisos de los de otro Entra ID
    secret_anchor = ""
    notice_key = ""
    # Encendido con la biblioteca de Microsoft (``sso_library``), que es un extra
    needs_msal = False

    @classmethod
    def from_item(cls, item: dict) -> EntraIDMethod:
        method = cls.from_list_item(item)          # su logotipo es siempre el de Microsoft (icon), no el de su plantilla
        method.secret_anchor = f"f-{method.key}-secret_expires_at"
        method.notice_key = f":{method.key}"
        method.needs_msal = bool(item.get("enabled")) and item.get("sso_library") == msal.MSALProvider.name
        return method

    def unavailable(self) -> str | None:
        """Sin el extra ``msal``, el que lo usa. Solo si está encendido: apagado, su ficha se sigue viendo entera, que es
        donde se elige la otra implementación."""
        if self.needs_msal and not msal.available():
            return _("It needs the «msal» extra (the Microsoft library): install it or choose the OAuth2 / OIDC "
                     "implementation in Advanced.")
        return None

    def blank_item(self) -> dict:
        from ..oidc import method as oidc  # noqa: PLC0415 (oidc no sabe de Entra ID: él lo registra)
        return oidc.new_item(uid=self.uid(), label=str(self.label), preset="entraid")

    def login_button(self, section: dict) -> LoginButton:
        """Con su nombre («Iniciar sesión con Fabrikam»), con el logotipo de Microsoft: puede haber varios."""
        return LoginButton(section.get("button_label") or _("Sign in with %(name)s", name=section.get("label") or
                                                            self.label), "btn-microsoft", "microsoft")

    def begin(self, section: dict, redirect_uri: str) -> tuple[str, dict]:
        return get_sso_library(section).begin(redirect_uri)

    def complete(self, section: dict, flow: dict, args: dict) -> Identity:
        claims = get_sso_library(section, flow.get("sso_library")).complete(flow, args)
        # Lo que mandó (Diagnóstico): solo en la entrada web, no con el token de VS Code
        return dataclasses.replace(identity_from_claims(section, claims), seen=seen_claims(claims))

    def logout_url(self, section: dict, post_logout_redirect_uri: str) -> str:
        if not section["single_logout"]:
            return ""
        return get_sso_library(section).logout_url(post_logout_redirect_uri)

    def claim_uses(self, section: dict) -> dict[str, str]:
        # El nombre de usuario, del suyo; los grupos y los App Roles, de groups y roles
        return {"username": section.get("username_claim") or "", "email": "email", "name": "name", "groups": "groups",
                "roles": "roles"}

    def notices(self, section: dict) -> list[Notice]:
        days = secret_days(section)
        if days is None or days > int(section.get("secret_warn_days") or 30):
            return []
        date = format_datetime(section["secret_expires_at"])
        if days < 0:
            return [Notice("bad", "secret_expired" + self.notice_key, _("The Entra ID client secret has expired"),
                           _("Since %(date)s nobody can sign in with Microsoft.", date=date), _("Renew the secret"),
                           self.secret_anchor)]
        return [Notice("bad" if days <= 7 else "warn", "secret_expiring" + self.notice_key,
                       ngettext("The Entra ID client secret expires in %(num)s day",
                                "The Entra ID client secret expires in %(num)s days", days),
                       _("On %(date)s; after that nobody can sign in with Microsoft.", date=date),
                       _("Renew the secret"), self.secret_anchor)]

    def status(self, section: dict) -> tuple[str, str] | None:
        days = secret_days(section)
        if days is None or days > int(section.get("secret_warn_days") or 30):
            return None
        if days < 0:
            return "bad", _("secret expired")
        return ("bad" if days <= 7 else "warn"), ngettext("secret: %(num)s day", "secret: %(num)s days", days)

    def network_notes(self, section: dict, public_url: str) -> list[tuple[str, str]]:
        if public_url:
            return []
        return [("warn", _("Without a public address, the Entra ID return address depends on the name each person "
                           "uses to reach the server, and each one must be registered in Entra ID. Set the public "
                           "address."))]

    def directory(self, section: dict) -> GroupDirectory:
        return EntraIDDirectory(section)

    def can_sync(self, section: dict) -> bool:
        return bool(section.get("enabled")) and directory.configured(section)

    # --- entrar desde VS Code con la cuenta de Windows (/connect/desktop, access_token.py)
    def desktop(self, section: dict) -> dict | None:
        custom = any(section.get(k) for k in ("authorize_url", "token_url", "issuer"))
        # Cuentas de trabajo: Windows unido a Entra ID (nunca consumers, las cuentas personales)
        personal = str(section.get("tenant_id") or "").lower() == "consumers"
        if not (section.get("enabled") and section.get("desktop_login") and section.get("client_id")
                and section.get("tenant_id")) or custom or personal:
            return None
        return {"provider": "microsoft", "tenant_id": section["tenant_id"], "scopes": access_token.scopes(section)}

    def desktop_identity(self, section: dict, token: str) -> Identity:
        if self.desktop(section) is None:
            raise AuthDenied(_("Signing in from desktop applications is off."), "not_enabled")
        claims = access_token.verify(section, token)
        # El token de acceso no lleva los mismos claims que el id_token: sin el del nombre de usuario,
        # identity_from_claims usaría otro (email) y la cuenta se renombraría en cada cambio de web a VS Code
        claim = section.get("username_claim") or ""
        if not claim or not claims.get(claim):
            raise AuthDenied(_("The Microsoft token of the Windows account does not include the «%(claim)s» claim "
                               "that gives the user name: add it to the access token in Entra ID (Token "
                               "configuration).", claim=claim), "claims")
        identity = identity_from_claims(section, claims)
        # El email, solo si viene (es claim opcional del id_token, no del token de acceso): si no, el UPN que pone
        # identity_from_claims machacaría el correo que dejó la entrada web
        return dataclasses.replace(identity, email=claims.get("email") or None)

    # --- importar personas (Personas → Importar de Microsoft Entra ID)
    def can_import(self, section: dict) -> bool:
        return bool(section.get("enabled")) and directory.configured(section)

    def search_people(self, section: dict, text: str, limit: int = 25) -> list[DirectoryPerson] | None:
        found = directory.search_users(section, text, limit)
        if found is None:
            return None
        people = [p for p in (person_from_graph(section, u) for u in found) if p]
        return _with_assignment(section, people)

    def list_people(self, section: dict, cursor: str = "",
                    page_size: int = 50) -> tuple[list[DirectoryPerson], str] | None:
        page = directory.list_users(section, cursor, page_size)
        if page is None:
            return None
        found, following = page
        return _with_assignment(section, [p for p in (person_from_graph(section, u) for u in found) if p]), following

    def import_notice(self, section: dict) -> str:
        if directory.assignment(section) is None:
            return _("Whether the application requires assignment (and so who can sign in) could not be checked: it "
                     "needs the Application.Read.All permission («Repair the application» adds it).")
        return ""

    def get_person(self, section: dict, external_id: str) -> DirectoryPerson | None:
        found = directory.get_user(section, external_id)
        person = person_from_graph(section, found) if found else None
        if person is None:
            return None
        groups = directory.member_groups(section, person.external_id) if person.enabled else None
        return _with_assignment(section, [DirectoryPerson(**{**person.__dict__, "groups": groups})])[0]

    def lookup_user(self, section: dict, user) -> DirectoryUser | None:
        state = directory.user_state(section, user["external_id"] or "")
        if state is None:
            return None
        if not state["exists"]:
            return DirectoryUser(exists=False)
        if not state["enabled"]:
            return DirectoryUser(exists=True, enabled=False)
        groups = None
        if state["groups"] is not None:
            # Los App Roles no se pueden leer sin más permisos: se conservan los del último inicio de sesión
            app_roles = {g for g in (user["external_groups"] or "").split(",") if g and not uids.is_uuid(g)}
            groups = sorted(set(state["groups"]) | app_roles)
        allowed = {x.lower() for x in section["allowed_groups"]}
        return DirectoryUser(exists=True, enabled=True, groups=groups,
                             allowed=not allowed or groups is None or bool(allowed.intersection(groups)))

    def frontchannel_session(self, section: dict, args: dict) -> str | None:
        # Entra ID llama a la «URL de cierre de sesión de canal frontal» con ?sid=…&iss=… (el claim sid del token)
        return str(args.get("sid") or "")


# --------------------------------------------------------------------------- la plantilla «entraid» de la lista

def _item_validate(item: dict, base: str) -> None:
    validate_section(item, base)


# Qué es cada campo propio de un Entra ID (su ⓘ en la web); los de cualquier OIDC, en oidc.method.ITEM_DOCS
ITEM_DOCS = {
    "tenant_id": Field(doc=("El ID del tenant (en el portal, «Id. de directorio (inquilino)») de la "
                            "organización: centro de administración de Entra → Información general. `organizations` admite cualquier organización."),
                       label=_l("Tenant ID"), page="auth"),
    "sso_library": Field(doc=("Cómo se habla con Microsoft: `oauth2`, el propio de StorageWeb, sin dependencias (de "
                           "serie), o `msal`, la biblioteca de Microsoft (el extra `msal`)."), label=_l("Implementation"), page="auth"),
    "secret_expires_at": Field(doc=("Cuándo caduca el secreto (ISO 8601). Lo apuntan el registro, *Renovar secreto* y "
                                 "*Reparar la aplicación*; vacío, no se sabe."), label=_l("Secret expiry"),
                            page="auth"),
    "secret_months": Field(doc=("Cuántos meses dura un secreto que crea StorageWeb (registrar, renovar, reparar). El "
                                "portal de Entra ofrece hasta 24, por la API puede ser más; las directivas del tenant "
                                "pueden pedir menos."), label=_l("New secrets last (months)"), page="auth"),
    "secret_warn_days": Field(doc="Cuántos días antes de que caduque el secreto avisa (el Resumen y su pestaña).",
                              label=_l("Warn before the secret expires (days)"), page="auth"),
}


def _register_kind() -> None:
    from ..oidc import method as oidc  # noqa: PLC0415
    oidc.register_kind(oidc.Kind("entraid", EntraIDMethod, defaults=DEFAULTS, validate=_item_validate))
    # Sus campos (tenant, secreto, App Roles…) también se pueden fijar uno a uno en el entorno (settings/items.py)
    add_item_fields("oidc", DEFAULTS, ITEM_DOCS)


_register_kind()
