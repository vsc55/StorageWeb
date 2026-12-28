"""Método de inicio de sesión «pam»: usuarios del sistema operativo (Linux)."""
from __future__ import annotations

import sys

from ...i18n import _, _l
from ...settings import checks
from ...settings.auth_methods import AuthConfig
from ...settings.defaults import ROLES
from ...settings.errors import ConfigError
from ...settings.fields import Field
from ..base import AuthMethod, GroupDirectory, Identity, PasswordCheck
from . import authenticate, available, check, simulated, system_groups, system_home


def _validate(section: dict, cfg: dict) -> None:
    section["service"] = str(section.get("service") or "login").strip() or "login"
    section["allowed_groups"] = checks.str_list(section["allowed_groups"], "auth.pam.allowed_groups", lower=True)
    if section["default_role"] and not checks.is_role_key(section["default_role"]):   # vacío: el de las cuentas nuevas
        checks.one_of(section["default_role"], ROLES, "auth.pam.default_role")
    # Los grupos del sistema llegan en minúsculas (providers.pam.check): las claves, también
    section["role_mappings"] = {k.lower(): v for k, v in
                                checks.role_mappings(section["role_mappings"], "auth.pam.role_mappings").items()}
    section["sync_role_on_login"] = bool(section["sync_role_on_login"])
    section["use_system_home"] = bool(section["use_system_home"])
    if section["enabled"] and sys.platform == "win32" and not simulated():
        raise ConfigError(_("auth.pam is not available on Windows"), "auth.pam.enabled")


class PAMMethod(AuthMethod):
    """Las cuentas del servidor Linux. La cuenta de StorageWeb se crea la primera vez que entran y sus grupos son los
    del sistema."""

    key = "pam"
    label = _l("System (PAM)")
    description = _l("Accounts of the Linux server")
    icon = "monitor"
    order = 20
    password = True
    provisions = True
    external_groups = True
    config = AuthConfig(
        key="pam",
        defaults={
            # Usuarios del sistema operativo (solo Linux, requiere python-pam)
            "enabled": False,
            "service": "login",
            # Si no está vacío, solo pueden entrar miembros de estos grupos del SO
            "allowed_groups": [],
            # Grupo del SO → rol (cualquiera: admin, user, none o uno propio), como en Entra ID
            "role_mappings": {},
            # Rol de quien no está en ningún grupo con rol (vacío = permissions.default_role)
            "default_role": "",
            # Con role_mappings, recalcular el rol en cada inicio de sesión (si no, el puesto a mano se respeta)
            "sync_role_on_login": True,
            # True = usar el home real del usuario (/home/usuario) en vez de home_template
            "use_system_home": False,
        },
        fields={
            "enabled": Field(
                doc="Permitir el inicio de sesión de usuarios del sistema operativo mediante PAM (Linux).",
                label=_l("System users (PAM)"), page="auth", words="pam linux sistema system"),
            "service": Field(doc="Servicio PAM que se usa para autenticar.", label=_l("PAM service"), page="auth"),
            "allowed_groups": Field(doc="Si no está vacío, solo entran los miembros de estos grupos del sistema.",
                                    label=_l("Allowed groups"), page="auth", words="pam grupos permitidos"),
            "role_mappings": Field(
                doc=("Grupo del sistema → rol, p. ej. `{\"wheel\": \"admin\", \"contabilidad\": \"contabilidad\"}`: "
                     "`admin`, `user`, `none` o la clave de un rol propio. Los nombres de grupo, sin mirar mayúsculas. "
                     "Si una persona está en varios, gana `admin`, luego un rol propio, luego `user` y, solo si es lo "
                     "único, `none` (como en Entra ID). Con mapeos y `sync_role_on_login`, el rol se recalcula en cada "
                     "inicio de sesión."),
                label=_l("System group → role"), page="auth", words="pam rol roles grupos administradores mapeo"),
            "default_role": Field(
                doc=("Rol de quien no está en ningún grupo con rol (`role_mappings`): a las cuentas nuevas y, con "
                     "`sync_role_on_login`, en cada inicio de sesión. `user`, `admin`, `none` o la clave de un rol "
                     "propio; vacío = el general de StorageWeb (`permissions.default_role`)."),
                label=_l("Role of whoever is in no group with a role"), page="auth", words="pam rol defecto default"),
            "sync_role_on_login": Field(
                doc=("Con `role_mappings`, recalcular el rol en cada inicio de sesión según los grupos del sistema. "
                     "Apagado, el rol se decide al crear la cuenta y luego se respeta el que se ponga a mano."),
                label=_l("Recalculate the role on every sign-in"), page="auth", words="pam rol recalcular sincronizar"),
            "use_system_home": Field(
                doc="Usar el home real del usuario (`/home/<usuario>`) en vez de `storage.home_template`.",
                label=_l("Use the system home folder (/home/user)"), page="auth"),
        },
        validate=_validate,
        leaf=("role_mappings",),
        order=20,
    )

    def directory(self, section: dict) -> GroupDirectory | None:
        """Los grupos del sistema (para buscarlos al darles un rol o dejarlos entrar), si PAM funciona aquí."""
        return _SystemGroups() if not self.unavailable() else None

    def unavailable(self) -> str | None:
        if simulated():                  # la píldora DEV de serve --dev (providers/pam.simulate)
            return None
        if sys.platform == "win32":
            return _("It only works on Linux, and this server runs Windows.")
        if not available():
            return _("The python-pam package is missing on the server (pip install python-pam).")
        return None

    def verify(self, section: dict, user, username: str, password: str) -> Identity | None:
        groups = authenticate(section, username, password)
        if groups is None:
            return None
        return self._identity(section, username, groups)

    def check_password(self, section: dict, user, username: str, password: str) -> PasswordCheck:
        found = check(section, username, password)      # también apagado: se puede probar antes de encenderlo
        if not found["ok"]:
            return PasswordCheck(False, found["reason"], groups=found["groups"])
        return PasswordCheck(True, identity=self._identity(section, username, found["groups"]), groups=found["groups"])

    def _identity(self, section: dict, username: str, groups: list[str]) -> Identity:
        # El rol no lo decide PAM: sale de sus grupos con role_mappings (core/accounts.resolve_role)
        home = system_home(username) if section["use_system_home"] else None
        return Identity(username=username, groups=groups, home=home)


class _SystemGroups(GroupDirectory):
    """Los grupos del sistema operativo: su nombre es su identificador; ``count`` = cuántas cuentas tiene."""

    def configured(self) -> bool:
        return True

    def names_for(self, ids) -> dict[str, str]:
        # Solo los que son grupos del sistema: los demás son de otro directorio (el Object ID de un grupo de Entra ID
        # tiene nombre en el suyo), y quien pregunta (core/groups.directory_lookup) se queda con la primera respuesta
        found = system_groups()
        names = {g["external_id"] for g in found or []}
        return {i: i for i in ids if str(i).lower() in names}

    def search(self, text: str, limit: int = 20) -> list[dict] | None:
        found = system_groups()
        if found is None:
            return None
        text = text.strip().lower()
        hits = [g for g in found if g["external_id"].startswith(text)] + [
            g for g in found if text in g["external_id"] and not g["external_id"].startswith(text)]
        return hits[:limit]
