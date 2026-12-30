"""Las cuentas de las personas: **la única puerta** a sus datos (tabla ``users``). Nada fuera de este módulo importa
``db/repositories/users`` (lo vigila ``tests/unit/test_data_doors.py``): para leer una cuenta, listarlas o
contarlas se llama aquí; las reglas de cambiarlas (roles, el último administrador, renombrar, entrar) son de
``core/accounts``, que también escribe por aquí.

Y quién es una persona: con qué nombre se enseña una cuenta y a qué cuenta se refiere lo que quedó guardado (la
auditoría, la papelera, los enlaces, el estado de una ubicación…).

Lo guardado lleva la cuenta (su ``id`` dentro de la base; su ``uid`` en la auditoría, que sale de ella: CSV, SIEM, API)
y el nombre que tenía entonces. Para enseñarlo se busca la cuenta **ahora**: su nombre visible (``display_name``) o, si
no tiene, su nombre de usuario; así sale bien aunque la cuenta se haya renombrado (el UPN de Entra ID cambia). Si la
cuenta ya no existe, el nombre guardado, marcado como cuenta eliminada. «cli» y «system» no son cuentas: la línea de
órdenes y StorageWeb solo.

Las listas buscan a todas sus personas de una vez (:func:`resolve`, una consulta), nunca una por fila.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Iterable

from ..db.types import Connection
from ..db.repositories import users as repo
from ..i18n import _
from ..text import fold, initials
from ..uids import ACTORS

NOT_ACCOUNTS = repo.NOT_ACCOUNTS        # «cli» y «system»: quien lo hizo no es una cuenta
_ACTOR_OF = {uid: name for name, uid in ACTORS.items()}     # su uid fijo (uids.py) -> «system» / «cli»
DIRECTORY = repo.DIRECTORY              # disabled_reason: la desactivó la revisión contra su proveedor
SERVICE = repo.SERVICE                  # source: una cuenta de servicio
BLOCKED = repo.BLOCKED                  # disabled_reason: bloqueada un tiempo (core/accounts/blocks)

# --------------------------------------------------------------------------- leer cuentas (la fila entera o None)

get_by_id = repo.get_by_id                          # por su id (la clave de dentro: sesiones, tokens, trabajos…)
get_by_uid = repo.get_by_uid                        # por su uid (el de las direcciones y la API)
get_by_username = repo.get_by_username              # por su nombre de ahora (entrar, importar, comprobar nombres)
get_by_external = repo.get_by_external              # por su proveedor y su id en él (Entra ID)
id_of = repo.id_of                                  # el id de la cuenta que se llama así ahora («cli», «system»: None)
list_all = repo.list_all                            # todas, con búsqueda, estado, origen y orden
with_own_home = repo.with_own_home                  # las que tienen carpeta personal propia
directory_candidates = repo.directory_candidates    # las que revisa la sincronización con el directorio
names = repo.names                                  # id y nombre de todas (comprobar carpetas personales)
counts = repo.counts                                # cuántas: en total, activas, de servicio…
count_by_source = repo.count_by_source              # cuántas de cada origen
count_by_state = repo.count_by_state                # cuántas de cada origen y estado (las métricas)
count_admins = repo.count_admins                    # cuántos administradores (el último no se quita)
blocked = repo.blocked                              # las bloqueadas un tiempo (Seguridad → Bloqueos)
blocks_due = repo.blocks_due                        # las bloqueadas cuya hora de vuelta ya pasó
set_effective_groups = repo.set_effective_groups    # los de varias cuentas a la vez (core/groups/membership)
groups_of = repo.groups_of                          # los grupos efectivos de una cuenta (su columna ``groups``)


def active(conn, memo: dict | None = None) -> list:
    """Las cuentas activas. ``memo``: lo ya calculado en esta petición (los avisos y la página que las usa las leen
    una vez)."""
    if memo is None:
        return repo.list_all(conn, enabled=True)
    if "active_people" not in memo:
        memo["active_people"] = repo.list_all(conn, enabled=True)
    return memo["active_people"]


def is_service(user) -> bool:
    """Si es una cuenta de servicio: la de un programa. No tiene contraseña ni proveedor, así que no puede iniciar sesión:
    solo se entra con sus tokens de API, que crea y ve el administrador."""
    return user["source"] == SERVICE


def by_usernames(conn: Connection, usernames: Iterable[str]) -> dict:
    """Las cuentas que se llaman así ahora, por su nombre, en una sola consulta (las cuentas más intentadas de
    *Seguridad → Bloqueos*: cuáles existen); las que no existen, no están."""
    return {row["username"]: row for row in repo.who_by(conn, "username", usernames)}


def search(conn: Connection, text: str = "") -> list:
    """Las cuentas cuyo nombre visible, usuario o correo contienen ``text`` (sin tildes ni mayúsculas), por nombre de
    usuario; sin texto, todas. Los buscadores de personas (Quién entra de una carpeta, los miembros de un grupo)."""
    query = fold(text or "")
    return [user for user in repo.list_all(conn)
            if not query or any(query in fold(str(v or "")) for v in (shown_name(user), user["username"], user["email"]))]


def choice(user) -> dict:
    """Una persona en un buscador (SW.combo): su nombre, sus iniciales, debajo su usuario y su correo (y si está
    desactivada), su uid y si está activa."""
    name = shown_name(user)
    detail = [user["username"]] + ([user["email"]] if user["email"] else [])
    if not user["enabled"]:
        detail.append(str(_("disabled account")))
    return {"uid": user["uid"], "username": user["username"], "label": name, "initials": initials(name),
            "enabled": bool(user["enabled"]), "detail": " · ".join(detail)}

# --------------------------------------------------------------------------- escribir (las reglas: core/accounts)

create = repo.create
update = repo.update


def ui_pref(user, key: str):
    """Lo que la persona eligió para ver la pieza ``key`` de la web (``users.ui_prefs``, JSON por clave; ``None``: de
    serie). Lo valida quien lo usa (p. ej. core/browse.browse_layout)."""
    raw = user["ui_prefs"] if user is not None and "ui_prefs" in user.keys() else None
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        return None
    return data.get(key) if isinstance(data, dict) else None


def with_ui_pref(conn: Connection, key: str) -> list:
    """Las cuentas que tienen algo propio en ``users.ui_prefs[key]`` (las de serie, no), por su nombre."""
    return [user for user in repo.with_ui_prefs(conn) if ui_pref(user, key) is not None]


def update_ui(conn, user, key: str, change):
    """Cambia lo elegido para ``key`` con ``change(lo de ahora) → lo nuevo`` (``None``: volver a lo de serie) leyendo
    la fila una sola vez: las demás claves quedan como estaban (dos pestañas no se pisan otras claves) y lo de ahora
    es lo guardado, no lo de cuando empezó la petición. Devuelve lo nuevo."""
    fresh = repo.get_by_id(conn, user["id"])
    try:
        data = json.loads(fresh["ui_prefs"]) if fresh is not None and fresh["ui_prefs"] else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    value = change(data.get(key))
    if value is None:
        data.pop(key, None)
    else:
        data[key] = value
    repo.update(conn, user["id"], ui_prefs=json.dumps(data, separators=(",", ":")) if data else None)
    return value


def set_ui_pref(conn, user, key: str, value) -> None:
    """Guarda ``value`` (ya validado; ``None``: volver a lo de serie) como lo elegido para ``key`` (:func:`update_ui`)."""
    update_ui(conn, user, key, lambda _now: value)


rename = repo.rename
delete = repo.delete
touch_login = repo.touch_login


def shown_name(user) -> str:
    """El nombre con el que se enseña una cuenta: su nombre visible o, si no tiene, su usuario. ``user``: una fila, un
    diccionario o un objeto con ``display_name`` y ``username`` (una persona del directorio)."""
    if user is None:
        return ""
    if hasattr(user, "keys"):
        return user["display_name"] or user["username"]
    return getattr(user, "display_name", None) or user.username


@dataclass(frozen=True)
class Person:
    """Una persona tal como se enseña. ``exists``: su cuenta sigue ahí (si no, ``username`` es el nombre guardado);
    ``account``: es una cuenta (no «cli» ni «system»)."""
    username: str
    display_name: str | None = None
    uid: str | None = None
    id: int | None = None
    source: str | None = None
    enabled: bool = True
    exists: bool = True

    @property
    def name(self) -> str:
        if not self.account:
            return {"cli": _("Command line"), "system": _("StorageWeb")}.get(self.username, self.username)
        return self.display_name or self.username

    @property
    def account(self) -> bool:
        if self.uid in _ACTOR_OF:                     # «system» o «cli», por su uid fijo
            return False
        return self.uid is not None or self.id is not None or self.username not in NOT_ACCOUNTS

    @property
    def title(self) -> str:
        """Lo que se ve al pasar el ratón: la cuenta (su usuario o UPN) y, si ya no existe, que se eliminó."""
        if not self.account:
            return ""
        return self.username if self.exists else _("%(name)s (deleted account)", name=self.username)


def _person(row) -> Person:
    return Person(username=row["username"], display_name=row["display_name"], uid=row["uid"], id=row["id"],
                  source=row["source"], enabled=bool(row["enabled"]))


class People:
    """Las personas ya buscadas, por id, por uid y por nombre. :meth:`need` busca de una vez solo lo que aún no se
    buscó (también lo que no se encontró: una cuenta borrada no se vuelve a pedir), así una lista o una página entera
    cuesta una consulta (la web guarda una por petición: ``templating.person``)."""

    def __init__(self, rows=()):
        self.by_id: dict[int, Person] = {}
        self.by_uid: dict[str, Person] = {}
        self.by_name: dict[str, Person] = {}
        self._asked_ids: set = set()
        self._asked_uids: set = set()
        self.add(rows)

    def add(self, rows) -> None:
        for row in rows:
            p = _person(row)
            self.by_id[p.id] = p
            self.by_uid[p.uid] = p
            self.by_name[p.username.casefold()] = p
            self._asked_ids.add(p.id)
            self._asked_uids.add(p.uid)

    def need(self, conn: Connection, *, ids: Iterable = (), uids: Iterable = ()) -> People:
        # Solo ids y uids de verdad: lo que falte en lo guardado (None, o un Undefined de Jinja) no es una cuenta
        ids = {i for i in ids if isinstance(i, int) and not isinstance(i, bool)} - self._asked_ids
        uids = {u for u in uids if isinstance(u, str) and u} - self._asked_uids
        if ids:
            self.add(repo.who_by(conn, "id", ids))
            self._asked_ids |= ids
        if uids:
            self.add(repo.who_by(conn, "uid", uids))
            self._asked_uids |= uids
        return self

    def get(self, name: str | None = None, *, uid: str | None = None, id: int | None = None) -> Person | None:
        """La persona de una fila guardada: por su cuenta (``uid`` o ``id``) si sigue existiendo; si ya no existe, el
        nombre guardado (``exists=False``); sin cuenta guardada (lo de antes, «cli», «system»), el nombre tal cual.
        ``None`` si no hay nadie (sin nombre ni cuenta)."""
        found = (self.by_uid.get(uid) if uid else None) or (self.by_id.get(id) if id is not None else None)
        if found is not None:
            return found
        if uid in _ACTOR_OF:                          # «system» o «cli»: su uid fijo, no una cuenta
            return Person(username=_ACTOR_OF[uid], uid=uid, exists=True)
        if not name:
            return None
        return Person(username=name, uid=uid, id=id, exists=not uid and id is None)


def resolve(conn: Connection, *, ids: Iterable = (), uids: Iterable = ()) -> People:
    """Las cuentas de esos ids y uids, buscadas de una vez."""
    return People().need(conn, ids=ids, uids=uids)


def of_rows(conn: Connection, rows, *, uid_column: str | None = None, id_column: str | None = None,
            into: People | None = None) -> People:
    """Las personas de una lista de filas guardadas (``uid_column``/``id_column`` = las columnas que dicen su cuenta), añadidas a
    ``into`` si se da."""
    rows = list(rows)
    return (into or People()).need(conn, uids=[r[uid_column] for r in rows] if uid_column else (),
                                   ids=[r[id_column] for r in rows] if id_column else ())


def one(conn: Connection, name: str | None = None, *, uid: str | None = None, id: int | None = None) -> Person | None:
    """Una sola (lo mismo que ``resolve(...).get(...)``)."""
    return resolve(conn, ids=[id] if id is not None else (), uids=[uid] if uid else ()).get(name, uid=uid, id=id)


def filter_of(conn: Connection, *, uid: str | None = None, name: str | None = None) -> tuple[str | None, str | None]:
    """Filtrar lo guardado por una persona: ``(username, user_uid)``. Con ``uid``, esa cuenta; con un nombre, su cuenta
    si es la de alguien ahora (así sale todo lo suyo, también con el nombre que tenía antes) o, si no, ese nombre tal
    cual («cli», un intento de entrar con un usuario que no existe)."""
    if uid:
        return None, uid
    if not name:
        return None, None
    account = repo.account_of(conn, name)
    return (None, account["uid"]) if account is not None else (name, None)
