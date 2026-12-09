"""Plantillas de los proveedores de identidad conocidos: lo que se sabe de cada uno para no tener que escribirlo
(el emisor si es siempre el mismo, de qué claims salen el nombre de usuario y los grupos, qué permisos pedir) y dónde
se registra la aplicación; con OpenID Connect (OAuth2) y, los que lo admiten, con SAML 2.0 (``protocols``, ``saml``:
lo de su alta como proveedor SAML, ``providers/saml``). Las direcciones y nombres de cada servicio viven aquí, en su proveedor (ADR 0021).

Una plantilla solo rellena el alta: después, cada proveedor guarda sus propios valores y se pueden cambiar."""
from __future__ import annotations

from dataclasses import dataclass, field

from ...i18n import _l


@dataclass(frozen=True)
class SamlPreset:
    """Lo que se sabe de un proveedor con SAML 2.0: dónde están sus metadatos y de qué atributos salen el nombre de
    usuario (vacío = el NameID), el correo, el nombre y los grupos."""
    metadata_hint: str = ""          # cómo es la dirección de sus metadatos
    username_attribute: str = ""
    email_attribute: str = "email"
    name_attribute: str = "name"
    groups_attribute: str = "groups"
    roles_attribute: str = ""        # de dónde salen los roles (los App Roles de Entra ID), que cuentan como grupos
    help: object = ""                # dónde se registra StorageWeb (el Entity ID y la dirección de vuelta)


CLAIMS = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims"     # los nombres de atributo de Microsoft (AD FS, Entra)


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    description: object
    issuer: str = ""                 # el emisor si es fijo (Google), o vacío
    issuer_hint: str = ""            # cómo es el suyo (``https://<servidor>/realms/<realm>``)
    username_claim: str = "preferred_username"
    groups_claim: str = "groups"     # vacío: el proveedor no manda grupos
    scopes: tuple[str, ...] = ()     # además de openid profile email
    help: object = ""                # dónde se registra la aplicación y qué hay que poner
    # Qué método hace (method.KINDS): vacío, el OIDC genérico; «entraid», el de Entra ID (su pestaña, sus asistentes)
    kind: str = ""
    icon: str = "login"              # su logotipo en el sprite de iconos (_icons.html): ajustes, lista, botón de entrada
    # Uno que solo es OAuth2, sin OpenID Connect (GitHub): sin descubrimiento ni id_token; sus direcciones, fijas
    # (``authorize_url``, ``token_url``, ``userinfo_url``) y la persona, de userinfo
    openid: bool = True
    endpoints: tuple[tuple[str, str], ...] = ()
    # Cómo se puede conectar: «oidc» (también OAuth2 a secas, como GitHub) y/o «saml» (con ``saml``)
    protocols: tuple[str, ...] = ("oidc",)
    saml: SamlPreset | None = field(default=None)
    # En pruebas: se marca «Beta» al elegirla y en la pestaña de sus proveedores (todas menos Entra ID, la probada)
    beta: bool = True


PRESETS: dict[str, Preset] = {p.key: p for p in (
    Preset("entraid", "Microsoft Entra ID", _l("Microsoft accounts of an organization (a tenant)"),
           help=_l("In the Entra admin center → App registrations → your application: Overview gives the tenant "
                   "(Directory ID) and the client (Application ID); Certificates & secrets, a secret; Authentication "
                   "(Web), the return address below."), kind="entraid", icon="microsoft", protocols=("oidc", "saml"), beta=False,
           saml=SamlPreset(metadata_hint="https://login.microsoftonline.com/<tenant>/federationmetadata/2007-06/"
                                         "federationmetadata.xml?appid=<application>",
                           email_attribute=f"{CLAIMS}/emailaddress",
                           name_attribute="http://schemas.microsoft.com/identity/claims/displayname",
                           groups_attribute="http://schemas.microsoft.com/ws/2008/06/identity/claims/groups",
                           roles_attribute="http://schemas.microsoft.com/ws/2008/06/identity/claims/role",
                           help=_l("Enterprise applications → New application → Create your own → «Integrate any other "
                                   "application» → Single sign-on → SAML: the Entity ID and the return address below; "
                                   "then its Application ID (its Overview) and the Tenant ID of your organization "
                                   "here: its metadata come from them."))),
    Preset("adfs", "AD FS", _l("Your Active Directory Federation Services farm"), icon="adfs", protocols=("saml",),
           saml=SamlPreset(metadata_hint="https://adfs.example.com/FederationMetadata/2007-06/FederationMetadata.xml",
                           email_attribute=f"{CLAIMS}/emailaddress", name_attribute=f"{CLAIMS}/name",
                           groups_attribute="http://schemas.xmlsoap.org/claims/Group",
                           help=_l("AD FS management → Relying Party Trusts → Add Relying Party Trust → «Import data "
                                   "about the relying party published online» with the metadata of StorageWeb below. "
                                   "Claim rules: UPN as Name ID, E-Mail-Addresses, Display-Name and Token-Groups as "
                                   "Group."))),
    Preset("google", "Google", _l("Google accounts and Google Workspace"), issuer="https://accounts.google.com",
           username_claim="email", groups_claim="",
           help=_l("In the Google Cloud console: APIs & Services → Credentials → Create credentials → OAuth client ID, "
                   "type «Web application», with the return address below. Google does not send groups."), icon="google",
           protocols=("oidc", "saml"),
           saml=SamlPreset(email_attribute="", name_attribute="", groups_attribute="groups",
                           help=_l("Google Admin → Apps → Web and mobile apps → Add a custom SAML app: download its "
                                   "metadata (IdP metadata) and upload it here; the ACS URL and the Entity ID, the ones "
                                   "below. Groups only if you add a «Group membership» mapping."))),
    Preset("keycloak", "Keycloak", _l("A realm of your Keycloak"), issuer_hint="https://sso.example.com/realms/<realm>",
           help=_l("In the realm: Clients → Create client (OpenID Connect, «Client authentication» on), with the "
                   "return address below in «Valid redirect URIs». For the groups, add a «Group Membership» mapper "
                   "named «groups» to its dedicated client scope."), icon="keycloak", protocols=("oidc", "saml"),
           saml=SamlPreset(metadata_hint="https://sso.example.com/realms/<realm>/protocol/saml/descriptor",
                           username_attribute="", email_attribute="email", name_attribute="", groups_attribute="groups",
                           help=_l("Clients → Create client → SAML, with the Entity ID below as its «Client ID» and "
                                   "the return address in «Valid redirect URIs»; add a «Group list» mapper named "
                                   "«groups»."))),
    Preset("authentik", "authentik", _l("An application of your authentik"),
           issuer_hint="https://authentik.example.com/application/o/<application>/",
           help=_l("Applications → Providers → Create → OAuth2/OpenID Provider (confidential), with the return "
                   "address below; then an application that uses it. The groups come in the «groups» claim."), icon="authentik",
           protocols=("oidc", "saml"),
           saml=SamlPreset(metadata_hint="https://authentik.example.com/application/saml/<application>/metadata/",
                           username_attribute="http://schemas.goauthentik.io/2021/02/saml/username",
                           email_attribute=f"{CLAIMS}/emailaddress", name_attribute=f"{CLAIMS}/name",
                           groups_attribute="http://schemas.xmlsoap.org/claims/Group",
                           help=_l("Applications → Providers → Create → SAML Provider, with the return address below "
                                   "as «ACS URL» and the Entity ID as «Audience»; then an application that uses it."))),
    Preset("okta", "Okta", _l("Your Okta organization"), issuer_hint="https://<organization>.okta.com",
           scopes=("groups",),
           help=_l("Applications → Create App Integration → OIDC, «Web Application», with the return address below. "
                   "For the groups, add a «groups» claim to the token (Sign On → OpenID Connect ID Token)."), icon="okta",
           protocols=("oidc", "saml"),
           saml=SamlPreset(metadata_hint="https://<organization>.okta.com/app/<application>/sso/saml/metadata",
                           email_attribute="email", name_attribute="", groups_attribute="groups",
                           help=_l("Applications → Create App Integration → SAML 2.0: «Single sign on URL» = the return "
                                   "address below, «Audience URI» = the Entity ID; add a «groups» group attribute "
                                   "statement."))),
    Preset("auth0", "Auth0", _l("An Auth0 tenant"), issuer_hint="https://<tenant>.auth0.com/",
           username_claim="email", groups_claim="",
           help=_l("Applications → Create Application → «Regular Web Applications», with the return address below "
                   "in «Allowed Callback URLs». Auth0 sends no groups unless an Action adds them."), icon="auth0"),
    Preset("gitlab", "GitLab", _l("gitlab.com or your own GitLab"), issuer="https://gitlab.com",
           issuer_hint="https://gitlab.com", username_claim="nickname", groups_claim="groups_direct",
           help=_l("User settings (or the group's, or Admin) → Applications → Add new application, confidential, "
                   "with the scopes openid, profile and email and the return address below."), icon="gitlab"),
    Preset("github", "GitHub", _l("GitHub accounts"), issuer="https://github.com", username_claim="login",
           groups_claim="", scopes=("read:user", "user:email"), openid=False,
           endpoints=(("authorize_url", "https://github.com/login/oauth/authorize"),
                      ("token_url", "https://github.com/login/oauth/access_token"),
                      ("userinfo_url", "https://api.github.com/user")),
           help=_l("In GitHub: Settings → Developer settings → OAuth Apps → New OAuth App, with the return address below "
                   "as «Authorization callback URL». GitHub is not OpenID Connect: StorageWeb signs in with OAuth2 and "
                   "reads the account from its API (the user name is its login). It sends no groups."),
           icon="github"),
    Preset("generic", _l("Other provider"), _l("Any provider with OpenID Connect or SAML 2.0"),
           issuer_hint="https://idp.example.com", protocols=("oidc", "saml"),
           help=_l("Register a confidential web application in your provider with the return address below and "
                   "copy its client ID and secret here."),
           saml=SamlPreset(help=_l("Register StorageWeb in your provider with the Entity ID and the return address "
                                   "below (or import its metadata), and give here the address of its metadata or "
                                   "upload them."))),
)}


def get(key: str) -> Preset:
    return PRESETS.get(key) or PRESETS["generic"]
