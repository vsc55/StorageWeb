"""Crear, cambiar y eliminar cuentas (el administrador desde la web o la API, la CLI con ``actor=None``): rol, estado,
contraseña, grupos, carpeta personal; nunca quedarse sin administrador (``_guard_last_admin``).
"""
from __future__ import annotations

from ... import providers
from ...db.types import Connection
from ...db.connection import write_lock
from ...i18n import _
from ...providers import USERNAME_RE
from ...providers.local import PasswordRefused, hash_password
from ...settings import server_paths
from ...settings.defaults import ROLES
from .. import groups as group_core
from .. import people, sessions, tokens, uploads
from .. import roles as role_core
from ..permissions import ADMIN, USER
from ..safe_paths import NameNotAllowed, safe_username_for_path
from ...text import slug
from .common import AccountError
from .auth_methods import profile_from_provider


def _check_role(conn: Connection, role: str) -> None:
    """Uno de serie (admin, user) o uno propio que exista (core/roles.py)."""
    if role not in ROLES and not role_core.exists(conn, str(role or "")):
        raise AccountError(_("Invalid role: %(role)s", role=role), form_field="role")


def _check_role_of(conn: Connection, source: str, role: str) -> None:
    """:func:`_check_role`, y que una cuenta de servicio no sea administradora: la usa un programa, y contaría como la que
    puede arreglarlo todo sin que nadie pudiera entrar con ella."""
    _check_role(conn, role)
    if source == people.SERVICE and role == ADMIN:
        raise AccountError(str(group_core.NOT_FOR_SERVICE), form_field="role")


# Lo de un bloqueo de una cuenta (core/accounts/blocks): activarla o desactivarla a mano lo borra
BLOCK_CLEARED = {"disabled_reason": None, "blocked_until": None, "blocked_note": None, "blocked_at": None,
                 "blocked_by": None, "blocked_by_id": None}


def _guard_last_admin(conn: Connection, user, new_role: str, new_enabled: bool) -> None:
    losing_admin = user["role"] == ADMIN and (new_role != ADMIN or not new_enabled)
    if losing_admin and group_core.is_last_admin(conn, user):
        raise AccountError(str(group_core.LAST_ADMIN), form_field="role")


def _hash(password: str | None, username: str, rules: dict | None) -> str:
    """El hash de la contraseña nueva, que tiene que cumplir las reglas (``local.rules``); si no, :class:`AccountError`
    con el motivo."""
    try:
        return hash_password(password or "", username=username, **(rules or {}))
    except PasswordRefused as exc:
        raise AccountError(exc.message, form_field="password") from exc


def create_account(conn: Connection, *, username: str, source: str, role: str = USER, password: str | None = None,
                   display_name: str | None = None, email: str | None = None,
                   groups: list[str] | None = None, home_path: str | None = None,
                   enabled: bool = True, password_rules: dict | None = None, cfg: dict | None = None) -> int:
    """Da de alta una cuenta. ``password_rules``: las de los ajustes (``local.rules(cfg)``); sin ellas, las de serie.
    ``cfg`` (los ajustes efectivos): la carpeta personal propia tiene que estar en las carpetas permitidas."""
    username = (username or "").strip()
    m = providers.get(source)
    if m is None and source != people.SERVICE:
        raise AccountError(_("Invalid source: %(source)s", source=source), form_field="source")
    if m is None or m.lowercase_usernames:
        username = username.lower()
    if not USERNAME_RE.match(username):
        raise AccountError(_("Invalid user name (letters, digits and . _ @ + -, not ending in a dot)."),
                           form_field="username")
    _check_role_of(conn, source, role)
    check_home_path(cfg, home_path)
    if people.get_by_username(conn, username) is not None:
        raise AccountError(_("A user with that name already exists."), form_field="username")
    check_folder(conn, username)
    password_hash = None
    if m is not None and m.stores_password:
        password_hash = _hash(password, username, password_rules)
    uid = people.create(conn, username=username, source=source, role=role, password_hash=password_hash,
                       display_name=display_name or None, email=email or None,
                       home_path=home_path or None, enabled=enabled)
    if groups:
        _set_groups(conn, uid, groups)
    return uid


def create_service_account(conn: Connection, *, label: str, role: str, cfg: dict | None = None) -> int:
    """Una cuenta de servicio por su nombre visible («Copias nocturnas»): su nombre de usuario sale de él
    («copias-nocturnas»)."""
    label = " ".join((label or "").split())
    username = slug(label, 60)
    if not username or len(label) > 200:
        raise AccountError(_("Give the service account a name, with letters or digits."), form_field="account_label")
    if people.get_by_username(conn, username) is not None:
        raise AccountError(_("There is already an account with the user name «%(name)s»: choose another name.", name=username),
                           form_field="account_label")
    return create_account(conn, username=username, source=people.SERVICE, role=role, display_name=label, cfg=cfg)


def _set_groups(conn: Connection, user_id: int, groups: list[str]) -> None:
    try:
        group_core.set_manual_groups(conn, user_id, groups)
    except group_core.GroupError as exc:
        raise AccountError(exc.message, form_field="groups") from exc


def folder_owner(conn: Connection, username: str, exclude_id: int | None = None):
    """La cuenta (otra que ``exclude_id``) cuya carpeta personal de la plantilla (``{username}`` saneado) sería la
    misma que la de ``username``, o ``None``. Al sanear se cambia lo que no vale en un nombre de carpeta por ``_`` y
    se quitan los puntos de los extremos, así que dos nombres distintos pueden dar la misma («a+b» y «a_b»): esa
    cuenta vería y cambiaría los archivos de la otra. Se mira con todas, también con las que tienen ruta propia (se
    la pueden quitar)."""
    try:
        mine = safe_username_for_path(username)
    except NameNotAllowed:
        return None
    for row in people.names(conn):
        if row["id"] == exclude_id:
            continue
        try:
            if safe_username_for_path(row["username"]) == mine:
                return row
        except NameNotAllowed:
            continue
    return None


def check_folder(conn: Connection, username: str, exclude_id: int | None = None, code: str = "error") -> None:
    """:class:`AccountError` si ``username`` compartiría la carpeta personal de otra cuenta (:func:`folder_owner`)."""
    other = folder_owner(conn, username, exclude_id)
    if other is not None:
        raise AccountError(_("The user name «%(name)s» would have the same personal folder as «%(other)s».",
                             name=username, other=other["username"]), code, form_field="username")


UNSET = object()  # parámetro que no se cambia


def check_home_path(cfg: dict | None, home_path: str | None) -> None:
    """Una carpeta personal propia en el disco del servidor (sin ``storage.home_location``) tiene que estar dentro
    de ``storage.allowed_folders``, si hay; una ruta de red, siempre dentro de una de ellas. Sin ``cfg``, nada."""
    if not cfg or not home_path or cfg["storage"].get("home_location"):
        return
    allowed = cfg["storage"].get("allowed_folders") or []
    if not server_paths.permitted(home_path, allowed) and server_paths.is_network_path(home_path):
        raise AccountError(_("The personal folder %(path)s is a network path: it is only accepted inside an allowed "
                             "server folder (System → Storage → Server disk).", path=home_path), form_field="home_path")
    if not server_paths.permitted(home_path, allowed):
        raise AccountError(_("The personal folder %(path)s is outside the allowed server folders: %(allowed)s.",
                             path=home_path, allowed=", ".join(allowed)), form_field="home_path")


def update_account(conn: Connection, user, actor, *, role: str, enabled: bool, display_name: str | None,
                   email: str | None, home_path: str | None, groups: list[str] | None = None,
                   home_quota_mb=UNSET, cfg: dict | None = None) -> None:
    """Edita la cuenta. ``groups`` (si se pasa) son sus grupos manuales; los sincronizados no cambian. El nombre y
    el email de las cuentas cuyo proveedor los pone (Entra ID) no se tocan."""
    _check_role_of(conn, user["source"], role)
    if user["id"] == actor["id"]:
        if role != ADMIN:
            raise AccountError(str(group_core.NOT_YOURSELF), form_field="role")
        if not enabled:
            raise AccountError(_("You cannot disable your own account."))
    if (home_path or None) != user["home_path"]:
        check_home_path(cfg, home_path)     # la que ya tenía no se vuelve a mirar: se puede editar lo demás
    fields = {"role": role, "enabled": enabled, "home_path": home_path or None}
    if bool(enabled) != bool(user["enabled"]):
        fields.update(BLOCK_CLEARED)  # lo decide un admin: el directorio ya no la reactiva sola, ni un bloqueo con su hora
    if not profile_from_provider(user["source"]):
        fields.update(display_name=display_name or None, email=email or None)
    if home_quota_mb is not UNSET:  # None = la de por defecto; 0 = sin cuota
        if home_quota_mb is not None and (not isinstance(home_quota_mb, int) or home_quota_mb < 0):
            raise AccountError(_("The quota must be a whole number of MB (0 = no quota; empty = the default one)."),
                               form_field="home_quota_mb")
        fields["home_quota_mb"] = home_quota_mb
    with write_lock(conn, "accounts"):  # comprobar que queda otro administrador y guardar, sin nadie entre medias
        _guard_last_admin(conn, user, role, enabled)
        people.update(conn, user["id"], **fields)
    if groups is not None:
        _set_groups(conn, user["id"], groups)
    if not enabled:
        sessions.delete_for_user(conn, user["id"])  # fuera las sesiones abiertas


def set_password(conn: Connection, user, actor, password: str, *, password_rules: dict | None = None) -> int:
    """Pone una contraseña nueva a OTRA cuenta que la guarda aquí (un administrador a otra persona) y cierra todas sus
    sesiones abiertas. Devuelve cuántas cerró.

    Las reglas están aquí y no en la página: el botón desactivado de la lista es solo una pista, y una petición
    hecha a mano llega igual. La propia se cambia en Mi perfil, que pide la actual (si no, una sesión olvidada
    abierta bastaría para quedarse con la cuenta)."""
    if actor is not None and user["id"] == actor["id"]:
        raise AccountError(_("Change your own password in My profile, with the current one."))
    m = providers.get(user["source"])
    if m is None or not m.stores_password:
        raise AccountError(_("Only local users have a password that can be changed."))
    people.update(conn, user["id"], password_hash=_hash(password, user["username"], password_rules))
    return sessions.delete_for_user(conn, user["id"])


def set_role(conn: Connection, user, actor, role: str) -> None:
    """Cambia solo el rol (acciones en bloque, edición rápida y la CLI). ``actor=None`` es la CLI: la vía de
    rescate, sin las comprobaciones de la propia cuenta ni la del último administrador (igual en las siguientes)."""
    _check_role_of(conn, user["source"], role)
    if actor is not None:
        if user["id"] == actor["id"] and role != ADMIN:
            raise AccountError(str(group_core.NOT_YOURSELF))
        with write_lock(conn, "accounts"):
            _guard_last_admin(conn, user, role, bool(user["enabled"]))
            people.update(conn, user["id"], role=role)
        return
    people.update(conn, user["id"], role=role)


def set_enabled(conn: Connection, user, actor, enabled: bool) -> None:
    """Activa o desactiva una cuenta de cualquier origen.

    Desactivar bloquea el acceso aunque la identidad siga siendo válida en Entra ID o en el
    sistema, y cierra la sesión abierta en su siguiente petición. Para bloquear a un usuario de
    SSO hay que desactivarlo: si se elimina y ``auto_provision`` está activo, se crea de nuevo.
    """
    if actor is not None:
        if user["id"] == actor["id"] and not enabled:
            raise AccountError(_("You cannot disable your own account."))
    with write_lock(conn, "accounts"):
        if actor is not None:
            _guard_last_admin(conn, user, user["role"], enabled)
        people.update(conn, user["id"], enabled=enabled, **BLOCK_CLEARED)
    if not enabled:
        sessions.delete_for_user(conn, user["id"])
        uploads.discard_for_user(conn, user["id"])   # sus subidas a medias: ya no puede seguirlas


def delete_account(conn: Connection, user, actor) -> list[str]:
    """Elimina la cuenta. Sus tokens de API se revocan y siguen en el histórico: devuelve el detalle de cada uno para la
    auditoría (``api_token_revoked``)."""
    if actor is not None:
        if user["id"] == actor["id"]:
            raise AccountError(_("You cannot delete your own account."))
        with write_lock(conn, "accounts"):
            # Desactivada a la vez que se comprueba: desde ya no cuenta como administradora (la eliminación de
            # abajo hace antes otras escrituras)
            _guard_last_admin(conn, user, USER, False)
            people.update(conn, user["id"], enabled=False)
    uploads.discard_for_user(conn, user["id"])
    revoked = tokens.revoke_for_deleted(conn, user)
    people.delete(conn, user["id"])
    return revoked
