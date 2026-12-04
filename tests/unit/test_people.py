"""Quién es una persona (core/people) y a qué cuenta se refiere lo guardado: la auditoría guarda la cuenta al escribir
(``user_uid``/``target_uid``), así lo de una persona no se pierde al renombrarla y se enseña con su nombre de ahora."""
from types import SimpleNamespace

from storageweb import uids
from storageweb.core import activity, people
from storageweb.db.repositories import audit, users
from storageweb.settings import DEFAULTS


def _account(conn, name, **kw):
    users.create(conn, username=name, source="local", **kw)
    return users.get_by_username(conn, name)


def test_shown_name_of_rows_dicts_and_objects(db_conn):
    ana = _account(db_conn, "ana", display_name="Ana García")
    assert people.shown_name(ana) == "Ana García"
    assert people.shown_name({"display_name": None, "username": "beto"}) == "beto"
    assert people.shown_name(SimpleNamespace(display_name="", username="carla@x.com")) == "carla@x.com"
    assert people.shown_name(None) == ""


def test_audit_keeps_who_did_it_and_who_it_is_about(db_conn):
    root, ana = _account(db_conn, "root", role="admin"), _account(db_conn, "ana")
    audit.log(db_conn, "user_disabled", "ana", username="root")                         # objetivo = su nombre
    audit.log(db_conn, "group_member_added", "Ventas", username="root", detail="ana")    # detalle = su nombre
    audit.log(db_conn, "link_download", "home:/x", detail="link=ab owner=ana")          # dueño del enlace
    audit.log(db_conn, "upload", "home:/x", username="ana")                             # no es sobre nadie
    rows = {r["action"]: r for r in audit.recent(db_conn, 10)}
    assert rows["user_disabled"]["user_uid"] == root["uid"] and rows["user_disabled"]["target_uid"] == ana["uid"]
    assert rows["group_member_added"]["target_uid"] == ana["uid"]
    assert rows["link_download"]["user_uid"] is None and rows["link_download"]["target_uid"] == ana["uid"]
    assert rows["upload"]["user_uid"] == ana["uid"] and rows["upload"]["target_uid"] is None


def test_cli_and_system_are_never_an_account(db_conn):
    _account(db_conn, "system")                     # aunque alguien se llamara así
    _account(db_conn, "cli")
    audit.log(db_conn, "settings_reset", username="cli")
    audit.log(db_conn, "user_disabled", "ana", username="system")
    # Llevan su uid fijo (uids.py), nunca el de una cuenta que se llame así
    assert [r["user_uid"] for r in audit.recent(db_conn, 10)] == [uids.ACTOR_SYSTEM, uids.ACTOR_CLI]
    found = people.resolve(db_conn)
    assert found.get("cli").name == "Línea de órdenes" and not found.get("cli").account
    assert found.get("system").name == "StorageWeb"
    by_uid = people.resolve(db_conn, uids=[uids.ACTOR_CLI])
    assert by_uid.get(uid=uids.ACTOR_CLI).name == "Línea de órdenes" and not by_uid.get(uid=uids.ACTOR_CLI).account


def test_a_renamed_account_keeps_its_activity_and_shows_its_new_name(db_conn):
    ana = _account(db_conn, "ana@old.example", display_name="Ana")
    audit.log(db_conn, "upload", "home:/Informe.pdf", username="ana@old.example")
    audit.log(db_conn, "login", username="ana@old.example")
    users.rename(db_conn, ana["id"], "ana@new.example")              # el UPN de Entra ID cambió
    audit.log(db_conn, "upload", "home:/Otro.pdf", username="ana@new.example")
    ana = users.get_by_uid(db_conn, ana["uid"])
    cfg = {**DEFAULTS, "timezone": "UTC"}
    assert [e["action"] for e in activity.entries(db_conn, cfg, ana, "all", "all", limit=10)] == \
        ["upload", "login", "upload"]
    assert audit.last_of(db_conn, ana["uid"], "login") is not None
    assert len(audit.for_user(db_conn, ana["uid"])) == 3
    # El filtro de la auditoría por el nombre de ahora trae también lo de antes
    username, user_uid = people.filter_of(db_conn, name="ana@new.example")
    assert username is None and audit.count(db_conn, user_uid=user_uid) == 3
    # Un nombre que no es de ninguna cuenta, tal cual
    assert people.filter_of(db_conn, name="nadie") == ("nadie", None)
    old = audit.recent(db_conn, 10)[-1]
    shown = people.resolve(db_conn, uids=[old["user_uid"]]).get(old["username"], uid=old["user_uid"])
    assert shown.name == "Ana" and shown.title == "ana@new.example" and shown.exists


def test_a_deleted_account_shows_the_saved_name(db_conn):
    beto = _account(db_conn, "beto")
    audit.log(db_conn, "upload", "home:/x", username="beto")
    users.delete(db_conn, beto["id"])
    row = audit.recent(db_conn, 1)[0]
    gone = people.resolve(db_conn, uids=[row["user_uid"]]).get(row["username"], uid=row["user_uid"])
    assert gone.name == "beto" and not gone.exists and gone.title == "beto (cuenta eliminada)"
    # Un nombre guardado sin cuenta (lo de antes de la migración 023): tal cual, sin decir que se eliminó
    plain = people.People().get("carla")
    assert plain.exists and plain.title == "carla"


def test_one_query_for_a_whole_list_and_never_twice(db_conn):
    ids = [_account(db_conn, f"p{i}")["id"] for i in range(5)]
    asked = []
    db_conn.set_trace_callback(lambda sql: asked.append(sql) if "FROM users" in sql else None)
    found = people.resolve(db_conn, ids=ids + [999])
    found.need(db_conn, ids=ids + [999])                              # ya buscadas (también la que no existe)
    db_conn.set_trace_callback(None)
    assert len(asked) == 1 and found.get(None, id=ids[2]).username == "p2" and found.get(None, id=999) is None


def test_my_activity_lists_are_the_audit_person_rules():
    """Lo que «Mi actividad» cuenta como «sobre mí» es lo que la auditoría guarda con ``target_uid``."""
    assert set(activity.ABOUT) <= audit.PERSON_IN_TARGET
    assert set(activity.MEMBER) == audit.PERSON_IN_DETAIL


def test_what_is_missing_in_a_saved_row_is_no_account(db_conn):
    """Un campo que falta en lo guardado (llega de la plantilla como ``Undefined``, o None) no es una cuenta: no se
    busca (SQLite no sabría qué hacer con él) y se enseña el nombre guardado."""
    from jinja2 import Undefined
    _account(db_conn, "ana")
    found = people.People().need(db_conn, ids=[Undefined(), None, True], uids=[Undefined(), None, ""])
    assert not found.by_id and found.get("ana").username == "ana"
