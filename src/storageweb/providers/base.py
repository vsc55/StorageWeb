"""Interfaces de los proveedores: métodos de inicio de sesión (:class:`AuthMethod`) y protocolos SSO.

Un **método de inicio de sesión** (local, PAM, Entra ID…) es una subclase de :class:`AuthMethod` en
su carpeta ``providers/<método>/``: declara su configuración (``config``, un
``settings.auth_methods.AuthConfig``), qué sabe hacer (contraseña o SSO, grupos externos…) y lo
específico de su proveedor. ``providers.discover()`` los encuentra solos; el resto del código
(cuentas, grupos, login, Resumen, CLI, ajustes) solo usa esta interfaz.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import uids
from ..i18n import _
from ..settings import checks
from ..settings.defaults import ROLES
from ..settings.errors import ConfigError
from ..settings.auth_methods import AuthConfig
from ..settings.errors import UserError

# Un nombre de usuario válido en StorageWeb: el de las cuentas (core/accounts) y el que da cada forma de entrar a partir
# de lo que manda su proveedor (si no lo es, no se entra: AuthDenied «claims»)
USERNAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._@+-]{0,126}[A-Za-z0-9_@+-])?$")

BASE_SCOPES = ["openid", "profile", "email"]


class SSOError(Exception):
    def __init__(self, code: str, description: str = ""):
        super().__init__(f"{code}: {description}" if description else code)
        self.code = code
        self.description = description


class SSOProvider:
    """Un proveedor SSO implementa el flujo Authorization Code en dos pasos.

    ``begin`` devuelve la URL a la que redirigir al usuario y un ``flow`` (dict serializable a
    JSON) que se guarda en la sesión; ``complete`` recibe ese ``flow`` y los parámetros del
    callback y devuelve los claims del id_token ya validados.
    """

    name = ""

    def __init__(self, ecfg: dict):
        self.cfg = ecfg

    def begin(self, redirect_uri: str) -> tuple[str, dict]:
        raise NotImplementedError

    def complete(self, flow: dict, args: dict) -> dict:
        raise NotImplementedError

    def logout_url(self, post_logout_redirect_uri: str) -> str:
        """URL de cierre de sesión en el proveedor (vacía si no tiene)."""
        return ""


class AuthDenied(UserError):
    """El proveedor reconoce a la persona pero no la deja entrar (tenant, grupo…). ``message`` es para ella."""

    def __init__(self, message: str, code: str = "denied"):
        super().__init__(message)
        self.code = code


@dataclass
class Identity:
    """Quién es, según el proveedor. ``role`` solo si el proveedor lo decide (PAM: grupos de admins)."""
    username: str
    external_id: str | None = None
    display_name: str | None = None
    email: str | None = None
    # None = no se sabe (p. ej. demasiados grupos para el token y no se pudieron leer): se conservan los de antes
    groups: list[str] | None = field(default_factory=list)
    role: str | None = None
    home: str | None = None
    # Sesión en el proveedor (claim «sid»): su cierre de sesión de canal frontal cierra la de StorageWeb
    session_id: str | None = None
    # Permisos (scopes) que el proveedor dice haber concedido en este inicio de sesión; None si no lo dice.
    # Se guarda el último por método para que la comprobación de la conexión pueda decir si faltan.
    granted_scopes: list[str] | None = None
    # Si el proveedor responde del nombre: entonces una cuenta dada de alta a mano con ese nombre (sin identificador
    # externo) se vincula a esta persona en su primer inicio de sesión. No, si puede venir de otra organización
    # (Entra ID multi-tenant: el nombre lo pone cada organización) y quedarse con la cuenta de otro.
    links_by_name: bool = True
    # Si el proveedor pidió la verificación en dos pasos en esta entrada (Entra ID: el claim «amr» con «mfa»); None si
    # no lo dice. Solo para la auditoría (``login`` con ``+mfa``/``+no-mfa``): StorageWeb no la exige a las de SSO.
    two_step: bool | None = None
    # Lo que mandó el proveedor (atributos de SAML: nombre → valores), para enseñarlo en su pestaña («Lo que manda el
    # proveedor»: de cuál sale cada cosa); ``None`` si no lo cuenta
    seen: dict | None = None


# Los claims de un token que no dicen nada de la persona (quién lo firmó, para quién, cuándo, comprobaciones): fuera de
# lo que se enseña en «Diagnóstico»
TECHNICAL_CLAIMS = frozenset({"iss", "aud", "exp", "iat", "nbf", "auth_time", "nonce", "at_hash", "c_hash", "s_hash",
                              "aio", "uti", "rh", "ver", "azp", "azpacr", "acr", "jti", "typ", "sid", "xms_tcdt"})


def seen_claims(claims: dict, limit: int = 5) -> dict:
    """Lo que mandó un proveedor OIDC (los claims del id_token y de *userinfo*) como lo de SAML (``Identity.seen``):
    nombre → valores (texto, como mucho ``limit``), sin los técnicos ni los propios (``_…``)."""
    out = {}
    for name, value in claims.items():
        if name in TECHNICAL_CLAIMS or str(name).startswith("_"):
            continue
        values = value if isinstance(value, list) else [value]
        out[str(name)] = [v if isinstance(v, str) else str(v) for v in values[:limit]]
    return out


@dataclass(frozen=True)
class PasswordCheck:
    """Lo que dice un método de un usuario y su contraseña, sin efectos (*Probar una cuenta*): ``ok`` y, si no,
    ``reason`` (``no_user``, ``bad_password``, ``not_allowed`` —la contraseña vale pero no está en un grupo
    permitido—, ``unavailable``); ``identity`` si vale; ``groups``, los que se sepan (también si no está permitido)."""
    ok: bool
    reason: str = ""
    identity: Identity | None = None
    groups: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Upcoming:
    """Un método de inicio de sesión que llegará (docs/proyecto/hoja-de-ruta.md): sale como «Próximamente» en
    *Seguridad → Inicio de sesión* hasta que exista el de verdad con la misma clave."""
    key: str
    label: str
    description: object
    icon: str
    sso: bool = False


@dataclass(frozen=True)
class DirectoryUser:
    """Estado de una cuenta en el directorio del proveedor (revisión periódica, sin que la persona entre)."""
    exists: bool
    enabled: bool = True
    allowed: bool = True          # cumple los grupos permitidos del método
    groups: list[str] | None = None  # grupos actuales; None = no se sabe (se conservan)


@dataclass(frozen=True)
class DirectoryPerson:
    """Una persona del directorio del proveedor, para importarla antes de que entre (Personas → Importar).
    ``username`` es el que tendrá al iniciar sesión (las mismas reglas que el método aplica al entrar), y
    ``external_id`` el que la enlaza con esa cuenta en su primer inicio de sesión."""
    external_id: str
    username: str
    display_name: str = ""
    email: str = ""
    enabled: bool = True
    detail: str = ""                    # cargo, departamento… (solo para reconocerla en la lista)
    groups: list[str] | None = None     # sus grupos, si se saben (al importar: rol y carpetas desde ya)
    warning: str = ""                   # por qué no podría entrar aunque se importe (p. ej. sin asignar a la app)


@dataclass(frozen=True)
class Notice:
    """Aviso para el Resumen (``core.alerts``); se resuelve en la página de inicio de sesión."""
    level: str          # danger | warn | info
    key: str
    title: str
    detail: str
    action: str
    anchor: str = ""


@dataclass(frozen=True)
class LoginButton:
    label: str
    css_class: str = ""
    icon: str = ""      # símbolo del sprite de iconos (``#i-<icon>``), si lo hay


class GroupDirectory:
    """Directorio de grupos del proveedor: nombres legibles y búsqueda (opcional)."""

    def configured(self) -> bool:
        return False

    def names_for(self, ids) -> dict[str, str]:
        return {}

    def details(self, ids) -> dict[str, dict]:
        """``{id: {"name", "description"}}`` para rellenar el alta de un grupo; por defecto, solo el nombre."""
        return {ref: {"name": name, "description": ""} for ref, name in self.names_for(ids).items()}

    def search(self, text: str, limit: int = 20) -> list[dict] | None:
        """Los grupos cuyo nombre empieza por ``text``: ``[{"id", "name"}]`` (y ``description`` si se sabe);
        ``None`` si no se puede leer el directorio."""
        return []

    def known(self, ids) -> list[dict] | None:
        """Lo que se sabe de los grupos ``ids`` **sin preguntar al directorio** (la página los enseña al abrirse: no
        puede esperar a un servidor), como :meth:`search`; ``None`` si no se sabe sin preguntar (entonces se busca)."""
        return None

    def list(self, cursor: str = "", page_size: int = 50) -> tuple[list[dict], str] | None:
        """Una página de todos los grupos (como :meth:`search`) y el cursor de la siguiente (``""`` = no hay más), para
        importarlos; ``None`` si no se puede leer o no se sabe listar."""
        return None

    def roles(self) -> list[dict] | None:
        """Los roles de la aplicación que el proveedor manda en el token junto a los grupos (Entra ID: App Roles):
        ``[{"value", "name", "description"}]``; ``None`` si no se pueden leer o el proveedor no tiene."""
        return None

    def is_role(self, ref: str) -> bool:
        """Si ``ref``, de lo que el proveedor manda junto a los grupos, es un rol de la aplicación y no un grupo (la
        pestaña Grupos de una persona los enseña aparte)."""
        return False

    def clear_cache(self) -> None:
        """Olvida lo que tenga guardado en memoria (p. ej. tras restaurar una copia de seguridad)."""


class AuthMethod:
    """Un método de inicio de sesión. Las subclases con ``key`` se registran solas (``providers.discover``)."""

    key: str = ""                 # auth.<key> y users.source / groups.source
    label: object = ""            # «Local», «Sistema (PAM)», «Entra ID»
    description: object = ""      # una línea para la página de ajustes
    icon: str = "lock"            # icono de su tarjeta en los ajustes
    config: AuthConfig | None = None
    order: int = 50
    # Vuelve del proveedor con un POST (SAML, HTTP-POST): esa petición viene de otro sitio y no trae la cookie de la
    # sesión (SameSite=Lax), así que lo que se esperaba se guarda en el servidor (``remember``/``recall``) y la vuelta no
    # pide el token CSRF (la respuesta va firmada y tiene que responder a esa petición)
    post_callback: bool = False
    # De una familia (``auth.<family>.<items>``, OAuth2 / OIDC): el método es un elemento de esa lista, con su clave
    # propia (``oidc-google``); no se descubre, lo crea ``providers.sync`` desde los ajustes. Vacío: un método solo
    family: str = ""
    # La plantilla de su pestaña (``admin/settings/auth/<template>.html``); vacía, la de su clave
    template: str = ""

    # Qué sabe hacer
    password: bool = False        # entra con el formulario de usuario y contraseña
    sso: bool = False             # entra por redirección al proveedor (begin/complete)
    stores_password: bool = False # la contraseña se guarda en StorageWeb (se puede cambiar aquí)
    profile_from_provider: bool = False  # nombre y email llegan del proveedor en cada inicio de sesión: no se editan
    provisions: bool = False      # (contraseña) crea la cuenta en el primer inicio de sesión correcto
    external_groups: bool = False # trae grupos del proveedor (pertenencias sincronizadas)
    lowercase_usernames: bool = False
    # Los orígenes (``https://servidor``) a los que lleva su inicio de sesión y que pueden enmarcar su cierre de
    # sesión: la CSP de la web los permite (``form-action``, ``frame-ancestors``), y solo esos
    origins: tuple = ()

    # Textos de los grupos de este origen (Personas → Grupos)

    def section(self, cfg: dict) -> dict:
        """Sus ajustes (``auth.<clave>``; los de un elemento de una familia, su elemento de la lista)."""
        return cfg["auth"][self.key]

    def enabled(self, cfg: dict) -> bool:
        return bool(self.section(cfg).get("enabled"))

    # --- contraseña
    def verify(self, section: dict, user, username: str, password: str) -> Identity | None:
        """Comprueba la contraseña. ``user`` es la cuenta si ya existe (o ``None``)."""
        raise NotImplementedError

    # --- SSO (opciones comunes en su configuración: auto_provision, default_role, role_mappings,
    #     sync_role_on_login y auto_login, que manda /login directamente al proveedor)
    def login_button(self, section: dict) -> LoginButton:
        return LoginButton(str(self.label))

    def begin(self, section: dict, redirect_uri: str) -> tuple[str, dict]:
        """URL del proveedor y ``flow`` (dict serializable) que se guarda en la sesión."""
        raise NotImplementedError

    def complete(self, section: dict, flow: dict, args: dict) -> Identity:
        """Valida la vuelta del proveedor. :class:`SSOError` (protocolo) o :class:`AuthDenied`."""
        raise NotImplementedError

    def logout_url(self, section: dict, post_logout_redirect_uri: str) -> str:
        """Cierre de sesión también en el proveedor (vacío = no)."""
        return ""

    def remember(self, pending: dict) -> None:
        """Guarda en el servidor el inicio de sesión que empieza (``{"method", "flow", "next"}``), para una vuelta sin
        la cookie de la sesión (``post_callback``)."""

    def recall(self, args: dict) -> dict | None:
        """El inicio de sesión guardado con :meth:`remember` al que responde ``args`` (una sola vez), o ``None``."""
        return None

    def sp_metadata(self, section: dict, entity_id: str, callback: str) -> str | None:
        """Los metadatos de StorageWeb para registrarlo en el proveedor (SAML), o ``None`` si no tiene."""
        return None

    # --- administración
    def unavailable(self) -> str | None:
        """Por qué este método no puede funcionar en este servidor (otro sistema operativo, falta un paquete…), para
        que su tarjeta no deje activarlo; ``None`` si puede."""
        return None

    def notices(self, section: dict) -> list[Notice]:
        """Avisos para el Resumen (secretos que caducan…)."""
        return []

    def claim_uses(self, section: dict) -> dict[str, str]:
        """De qué claim o atributo de su proveedor sale cada cosa: ``{"username" | "email" | "name" | "groups" |
        "roles": nombre}`` (vacío: de ninguno). Lo usan *Diagnóstico* y *Probar SSO* para decir para qué se usa cada
        cosa que mandó."""
        return {}

    def seen_uses(self, section: dict, names) -> dict[str, str]:
        """Para qué se usa cada uno de ``names`` (lo que mandó el proveedor, ``Identity.seen``): ``{nombre: uso o ""}``."""
        by_name = {name: use for use, name in self.claim_uses(section).items() if name}
        return {name: by_name.get(name, "") for name in names}

    def can_test(self) -> bool:
        """Si se puede probar una cuenta con él (*Seguridad → Inicio de sesión → Probar una cuenta*): los de contraseña
        que funcionan en este servidor. La pestaña ofrece los que lo publican, sin nombrar ninguno."""
        return self.password and not self.unavailable()

    def check_password(self, section: dict, user, username: str, password: str) -> PasswordCheck:
        """Como :meth:`verify` pero diciendo por qué no, y **sin efectos** (no crea, no cambia nada): *Probar una
        cuenta*. ``user``: la cuenta si existe y es de este método. De serie, con ``verify`` (que no distingue: un
        fallo es ``bad_password``); un método que sabe más (PAM: no existe, fuera de los grupos) lo cambia."""
        identity = self.verify(section, user, username, password)
        if identity is None:
            return PasswordCheck(False, "bad_password")
        return PasswordCheck(True, identity=identity, groups=list(identity.groups or []))

    def status(self, section: dict) -> tuple[str, str] | None:
        """Cómo está, si tiene algo que decir, en una etiqueta corta para *Seguridad → Inicio de sesión → Formas de
        entrar*: ``(tono, texto)`` con tono ``ok``, ``warn`` o ``bad`` (Entra ID: el secreto a punto de caducar).
        ``None``: «En orden» si está encendido."""
        return None

    def network_notes(self, section: dict, public_url: str) -> list[tuple[str, str]]:
        """Avisos del diagnóstico de red (direcciones de vuelta que no usan la pública…)."""
        return []

    def directory(self, section: dict) -> GroupDirectory | None:
        return None

    # --- revisión periódica de las cuentas contra el directorio (tarea ``directory_sync``,
    # ``core.accounts.directory.sync_directory``; cada cuánto, en Sistema → Mantenimiento → Programación)
    def can_sync(self, section: dict) -> bool:
        """Si sus cuentas se pueden revisar ahora contra su directorio (activado y con acceso a él)."""
        return False

    def lookup_user(self, section: dict, user) -> DirectoryUser | None:
        """Estado actual de la cuenta en el directorio; ``None`` si no se puede saber (no se toca nada)."""
        return None

    # --- importar personas del directorio antes de que entren (Personas → Importar, ``core.accounts``)
    def can_import(self, section: dict) -> bool:
        """Si se pueden buscar e importar personas de su directorio ahora (activado y con acceso a él)."""
        return False

    def search_people(self, section: dict, text: str, limit: int = 25) -> list[DirectoryPerson] | None:
        """Personas cuyo nombre, usuario o correo empieza por ``text``; ``None`` si no se puede preguntar."""
        return None

    def list_people(self, section: dict, cursor: str = "",
                    page_size: int = 50) -> tuple[list[DirectoryPerson], str] | None:
        """Todas, por páginas (*Mostrar todos*, que va cargando al bajar): ``(personas, cursor de la siguiente o
        "")``. El cursor viene del navegador: el método lo valida y nunca lo usa como dirección. ``None`` si no se
        puede preguntar."""
        return None

    def import_notice(self, section: dict) -> str:
        """Algo que no se ha podido comprobar al buscar (p. ej. un permiso que falta), o ``""``."""
        return ""

    def get_person(self, section: dict, external_id: str) -> DirectoryPerson | None:
        """Una persona por su identificador (al importar se vuelve a leer: nunca se fía de lo que manda el
        navegador), con sus grupos si se pueden leer; ``None`` si no existe o no se puede saber."""
        return None

    # --- entrar desde una aplicación de escritorio con la cuenta del sistema (``/connect/desktop``)
    def desktop(self, section: dict) -> dict | None:
        """Si se puede entrar desde una aplicación de escritorio con la cuenta del sistema (VS Code con la cuenta de
        Windows) y lo que la aplicación necesita para pedir el token a su proveedor: ``{"provider", "tenant",
        "scopes"}``; ``None`` si no."""
        return None

    def desktop_identity(self, section: dict, access_token: str) -> Identity:
        """La persona de un token del proveedor que manda la aplicación (comprobado de verdad: firma, destinatario,
        caducidad…). :class:`AuthDenied` si no vale (código ``invalid_token``) o no puede entrar."""
        raise AuthDenied(_("This sign-in method does not support desktop applications."), "not_enabled")

    # --- cierre de sesión iniciado por el proveedor (canal frontal)
    def frontchannel_session(self, section: dict, args: dict) -> str | None:
        """La sesión del proveedor que se cierra (de los parámetros de la petición); ``None`` = no lo admite."""
        return None


# --------------------------------------------------------------------------- lo que manda el proveedor

def username_from(section: dict, value) -> str:
    """El nombre de usuario de lo que manda el proveedor: sin espacios alrededor, en minúsculas y, con
    ``strip_domain``, sin lo que va tras la «@». Quien entra lo comprueba después con :data:`USERNAME_RE`."""
    raw = str(value or "").strip().lower()
    return raw.split("@")[0] if section.get("strip_domain") else raw


def groups_allowed(section: dict, groups) -> bool:
    """Si con esos grupos se puede entrar: sin grupos permitidos (``allowed_groups``), siempre; si no, estando en
    alguno (sin distinguir mayúsculas)."""
    allowed = {str(g).lower() for g in section.get("allowed_groups") or []}
    return not allowed or bool(allowed & {str(g).lower() for g in groups or []})


# --------------------------------------------------------------------------- las familias (listas de proveedores)

def find_item(cfg: dict, family: str, key: str) -> dict | None:
    """El elemento de ``auth.<family>.providers`` de la forma de entrar ``key`` (``<family>-<uid>``), o ``None``."""
    prefix = f"{family}-"
    if not key.startswith(prefix):
        return None
    wanted = key[len(prefix):]
    return next((i for i in ((cfg.get("auth") or {}).get(family) or {}).get("providers") or []
                 if isinstance(i, dict) and str(i.get("uid") or "").lower() == wanted), None)


def check_items(section: dict, path: str, *, build, presets, each: str, twice, check=None,
                lower: bool = False) -> None:
    """Lo común de comprobar la lista de una familia (``section["providers"]``, en ``path``): que sea una lista de
    objetos, cada uno con un uid que sea un UUID y que no se repita, su nombre (60 como mucho; vacío = su uid), su
    plantilla (de ``presets``; desconocida = ``generic``) y quién entra y con qué rol (``allowed_groups``,
    ``default_role``, ``role_mappings``; ``lower``: grupos y claves en minúsculas, como los manda su proveedor).

    ``build(raw)`` hace el elemento completo (sus campos de serie y los dados), ``check(item, base)`` comprueba lo
    propio de la familia (``base`` = la ruta del elemento) después de lo común; ``each`` es el error de un elemento que
    no es un objeto y ``twice(uid)`` el de un uid repetido (sus textos los pone cada familia)."""
    items = section.get("providers")
    if not isinstance(items, list):
        raise ConfigError(_("%(field)s must be a list", field=path), path)
    seen: set[str] = set()
    out = []
    for n, raw in enumerate(items):
        if not isinstance(raw, dict):
            raise ConfigError(each, path)
        item = build(raw)
        item["uid"] = str(item["uid"] or "").strip().lower()
        if not uids.is_uuid(item["uid"]):
            raise ConfigError(_("Provider %(num)s: its uid must be a UUID (the web creates one when adding it; in "
                                "config.json or the environment, write one)", num=n + 1), path)
        if item["uid"] in seen:
            raise ConfigError(twice(item["uid"]), path)
        seen.add(item["uid"])
        base = f"{path}.{item['uid']}"
        item["label"] = str(item["label"] or "").strip()[:60] or item["uid"]
        item["preset"] = item["preset"] if item["preset"] in presets else "generic"
        item["allowed_groups"] = checks.str_list(item["allowed_groups"], f"{base}.allowed_groups", lower=lower)
        if item["default_role"] and not checks.role_key(item["default_role"]):
            checks.one_of(item["default_role"], ROLES, f"{base}.default_role")
        mappings = checks.role_mappings(item["role_mappings"], f"{base}.role_mappings")
        item["role_mappings"] = {str(k).lower(): v for k, v in mappings.items()} if lower else mappings
        if check is not None:
            check(item, base)
        out.append(item)
    section["providers"] = out


class ListMethod(AuthMethod):
    """Una forma de entrar que es un elemento de la lista de su familia (``auth.<family>.providers``): su clave es
    ``<family>-<uid>`` y sus ajustes, los de ese elemento (:func:`find_item`). Cada familia dice cómo es uno vacío
    (:meth:`blank_item`: lo que da :meth:`section` si ya no está en la lista) y completa :meth:`from_list_item`."""

    @classmethod
    def from_list_item(cls, item: dict, presets=None) -> ListMethod:
        """Lo común de hacer el método de un elemento: su clave, su nombre y, con ``presets`` (el módulo de las
        plantillas de la familia), su plantilla y su logotipo."""
        method = cls()
        uid = str(item.get("uid") or "").lower()
        method.key = f"{cls.family}-{uid}" if uid else ""
        method.label = str(item.get("label") or item.get("uid") or "")
        if presets is not None:
            method.preset = presets.get(str(item.get("preset") or ""))
            method.icon = method.preset.icon
        return method

    def blank_item(self) -> dict:
        raise NotImplementedError

    def uid(self) -> str:
        return self.key[len(self.family) + 1:]

    def section(self, cfg: dict) -> dict:
        found = find_item(cfg, self.family, self.key)
        return found if found is not None else self.blank_item()

    def enabled(self, cfg: dict) -> bool:
        return bool(self.section(cfg).get("enabled"))
