"""Grupos: pertenencias manuales y sincronizadas, lista efectiva y acceso a carpetas."""
import pytest

from storageweb import providers, uids
from storageweb.core import accounts
from storageweb.core import groups as gc
from storageweb.core.storage import available_roots
from storageweb.db.repositories import groups as repo
from storageweb.db.repositories import users
from storageweb.providers.entraid.method import identity_from_claims
from storageweb.providers.oidc import method as oidc
from tests.sso_helpers import ENTRAID_KEY, entraid_item
from tests.helpers import S


def _section():
    """Los ajustes del Entra ID de las pruebas (un proveedor de la lista OAuth2 / OIDC), validados."""
    section = {"providers": [entraid_item(tenant_id="t1")]}
    oidc._validate(section, {})
    return section["providers"][0]


def _cfg():
    return {"auth": {"oidc": {"providers": [_section()]}}}


@pytest.fixture(autouse=True)
def entraid_method():
    """Las cuentas y los grupos de Entra ID (origen ``oidc-<uid>``) necesitan su forma de entrar registrada."""
    providers.sync(_cfg())
    yield
    providers.sync({"auth": {"oidc": {"providers": []}}})


def _login(conn, groups, oid="o1", name="eva@x.com"):
    claims = {"tid": "t1", "oid": oid, "preferred_username": name, "groups": groups}
    return accounts.login_sso(conn, _cfg(), ENTRAID_KEY, identity_from_claims(_section(), claims))


def _eff(conn, uid):
    return gc.split(users.get_by_id(conn, uid)["effective_groups"])


def test_create_validates(db_conn):
    with pytest.raises(gc.GroupError, match="nombre visible es obligatorio"):
        gc.create_group(db_conn, label="  ")
    with pytest.raises(gc.GroupError, match="identificador del grupo externo"):
        gc.create_group(db_conn, label="IT", source=ENTRAID_KEY)
    group_id = gc.create_group(db_conn, label="Recursos Humanos")
    group = repo.get_by_id(db_conn, group_id)
    assert group["label"] == "Recursos Humanos" and group["source"] == "local" and group["external_id"] is None
    assert "name" not in group.keys()                        # se nombra por su uid
    assert not uids.is_reserved(group["uid"])
    other = gc.create_group(db_conn, label="Recursos Humanos")  # el nombre visible se puede repetir: otro uid
    assert repo.get_by_id(db_conn, other)["uid"] != group["uid"]
    gc.create_group(db_conn, label="IT", source=ENTRAID_KEY, external_id="OID-1")
    with pytest.raises(gc.GroupError, match="ya está vinculado"):
        gc.create_group(db_conn, label="IT 2", source=ENTRAID_KEY, external_id="oid-1")


def test_find_by_uid_or_label(db_conn):
    group = repo.get_by_id(db_conn, gc.create_group(db_conn, label="Ventas"))
    assert gc.find(db_conn, group["uid"].upper())["id"] == group["id"]
    assert gc.find(db_conn, "ventas")["id"] == group["id"]
    assert gc.find(db_conn, "nadie") is None and gc.find(db_conn, "") is None
    assert gc.find(db_conn, uids.GROUP_ADMINS)["builtin"] == 1   # por uid sí; por nombre, nunca el de serie
    assert gc.find(db_conn, "Administradores") is None


def test_sso_login_syncs_and_keeps_manual(db_conn):
    it = repo.get_by_id(db_conn, gc.create_group(db_conn, label="IT", source=ENTRAID_KEY, external_id="oid-it"))
    finance = repo.get_by_id(db_conn, gc.create_group(db_conn, label="Finanzas"))
    user = _login(db_conn, ["OID-IT", "otro"])
    assert _eff(db_conn, user["id"]) == {"oid-it", "otro", it["uid"]}
    assert repo.get_membership(db_conn, user["id"], it["id"])["origin"] == "sync"

    gc.add_member(db_conn, finance, user)                        # un admin lo añade a mano
    user = _login(db_conn, [])                               # Entra ya no le da grupos
    assert _eff(db_conn, user["id"]) == {finance["uid"]}         # el manual se conserva
    assert repo.get_membership(db_conn, user["id"], it["id"]) is None


def test_manual_membership_wins_and_sync_cannot_be_removed(db_conn):
    it = repo.get_by_id(db_conn, gc.create_group(db_conn, label="IT", source=ENTRAID_KEY, external_id="oid-it"))
    user = _login(db_conn, ["oid-it"])
    with pytest.raises(gc.GroupError, match="se cambia allí"):
        gc.remove_member(db_conn, it, user)
    gc.add_member(db_conn, it, user)
    assert repo.get_membership(db_conn, user["id"], it["id"])["origin"] == "manual"
    _login(db_conn, ["oid-it"])
    assert repo.get_membership(db_conn, user["id"], it["id"])["origin"] == "manual"
    gc.remove_member(db_conn, it, user)                      # sigue en Entra: vuelve como sync
    assert repo.get_membership(db_conn, user["id"], it["id"])["origin"] == "sync"


def test_registering_group_syncs_existing_users(db_conn):
    user = _login(db_conn, ["oid-nuevo"])
    group_id = gc.create_group(db_conn, label="Nuevo", source=ENTRAID_KEY, external_id="oid-nuevo")
    group = repo.get_by_id(db_conn, group_id)
    assert group["uid"] in _eff(db_conn, user["id"])
    gc.update_group(db_conn, group, label="Nuevo", description="", source=ENTRAID_KEY, external_id="otro-oid")
    assert group["uid"] not in _eff(db_conn, user["id"])
    gc.update_group(db_conn, repo.get_by_id(db_conn, group_id), label="Nuevo", description="", source=ENTRAID_KEY,
                    external_id="oid-nuevo")
    gc.delete_group(db_conn, repo.get_by_id(db_conn, group_id))
    assert _eff(db_conn, user["id"]) == {"oid-nuevo"}


def test_set_manual_groups_creates_local_groups(db_conn):
    uid = accounts.create_account(db_conn, username="ana", source="local", password="contraseña-larga",
                                  groups=["RRHH", "it"])
    rrhh, it = gc.find(db_conn, "rrhh"), gc.find(db_conn, "IT")  # los que faltan, locales con ese nombre
    assert rrhh["label"] == "RRHH" and rrhh["source"] == "local" and it["label"] == "it"
    assert _eff(db_conn, uid) == {rrhh["uid"], it["uid"]}
    gc.set_manual_groups(db_conn, uid, [it["uid"]])          # también por su uid
    assert _eff(db_conn, uid) == {it["uid"]}
    with pytest.raises(gc.GroupError, match="no existe"):
        gc.set_manual_groups(db_conn, uid, ["otro"], create_missing=False)


def test_detected_groups(db_conn):
    _login(db_conn, ["oid-a", "oid-b"])
    _login(db_conn, ["oid-a"], oid="o2", name="luis@x.com")
    b = repo.get_by_id(db_conn, gc.create_group(db_conn, label="B", source=ENTRAID_KEY, external_id="oid-b"))
    shares = [{"uid": S("s"), "address": "s", "label": "S", "groups": ["fantasma", b["uid"]], "users": [], "read_only": False}]
    found = {d["external_id"]: d for d in gc.detected(db_conn, shares)}
    assert set(found) == {"oid-a", "fantasma"}
    assert found["oid-a"]["user_count"] == 2 and found["oid-a"]["source"] == ENTRAID_KEY
    assert found["fantasma"]["source"] is None and found["fantasma"]["shares"] == ["S"]


def test_share_levels_and_apply_access(tmp_path):
    group = {"uid": "6f1c2a3b-0d4e-4f5a-8b6c-7d8e9f0a1b2c", "external_id": "oid-it"}
    share = {"uid": S("sw"), "address": "sw", "label": "SW", "path": str(tmp_path), "read_only": False, "users": [],
             "groups": ["oid-it"], "read_only_groups": []}
    assert gc.share_level(group, share) == "write"
    shares = gc.apply_access([share], group, S("sw"), "read")      # la carpeta, por su uid; el grupo se guarda por el suyo
    assert shares[0]["groups"] == [group["uid"]] and shares[0]["read_only_groups"] == [group["uid"]]
    assert gc.share_level(group, shares[0]) == "read"
    assert share["groups"] == ["oid-it"]                     # no modifica el original
    assert gc.apply_access(shares, group, S("sw"), "none")[0]["groups"] == []
    ro = {**share, "read_only": True}
    assert gc.share_level(group, gc.apply_access([ro], group, S("sw"), "write")[0]) == "read"
    with pytest.raises(gc.GroupError):
        gc.apply_access(shares, group, S("sw"), "admin")


JEFA = "9c4e1b7a-2d8f-4a63-b0e5-7f1c3a9d5e28"       # una persona, por su uid


def test_storage_read_only_per_group(tmp_path):
    cfg = {"data_dir": str(tmp_path), "quotas": {}, "storage": {"home_template": str(tmp_path / "{username}"), "shares": [
        {"uid": S("sw"), "address": "sw", "label": "SW", "path": str(tmp_path / "sw"), "read_only": False, "users": [JEFA],
         "groups": ["it", "lectores"], "read_only_groups": ["lectores"]}]}}
    user = {"uid": "2d7f0a8c-6e1b-4c39-8f54-0a9b3e7d1c62", "username": "x", "home_path": None, "effective_groups": "",
            "role": "user"}

    def mode(**kw):
        roots = {r["address"]: r for r in available_roots({**user, **kw}, cfg)}
        return None if "sw" not in roots else ("ro" if roots["sw"]["read_only"] else "rw")
    assert mode() is None
    assert mode(effective_groups="lectores") == "ro"
    assert mode(effective_groups="lectores,it") == "rw"               # otro grupo le da escritura
    assert mode(uid=JEFA, effective_groups="lectores") == "rw"  # entra por usuario


def test_builtin_admins_group(db_conn):
    admins = repo.get_builtin(db_conn)
    assert admins is not None and gc.label(admins) == "Administradores"
    assert admins["uid"] == uids.GROUP_ADMINS     # el uid fijo, igual en todas las instalaciones
    a = users.get_by_id(db_conn, accounts.create_account(db_conn, username="a", source=ENTRAID_KEY, role="admin"))
    b = users.get_by_id(db_conn, accounts.create_account(db_conn, username="b", source=ENTRAID_KEY))
    assert [m["username"] for m in gc.members(db_conn, admins)] == ["a"]
    assert repo.list_all(db_conn)[0]["member_count"] == 1 and repo.list_all(db_conn)[0]["builtin"] == 1

    with pytest.raises(gc.GroupError, match="no se puede eliminar"):
        gc.delete_group(db_conn, admins)
    with pytest.raises(gc.GroupError, match="no se puede cambiar"):
        gc.update_group(db_conn, admins, label="x", description="", source="local", external_id=None)
    with pytest.raises(gc.GroupError, match="cambia el rol"):
        gc.set_manual_groups(db_conn, b["id"], [uids.GROUP_ADMINS])

    gc.add_member(db_conn, admins, b)                        # añadir = dar el rol
    assert users.get_by_id(db_conn, b["id"])["role"] == "admin"
    with pytest.raises(gc.GroupError, match="ti mismo"):
        gc.remove_member(db_conn, admins, a, actor=a)
    gc.remove_member(db_conn, admins, a, actor=b)            # quitar = retirar el rol
    assert users.get_by_id(db_conn, a["id"])["role"] == "user"
    with pytest.raises(gc.GroupError, match="al menos un administrador"):
        gc.remove_member(db_conn, admins, users.get_by_id(db_conn, b["id"]), actor=a)
    assert {m["uid"] for m in gc.memberships(db_conn, users.get_by_id(db_conn, b["id"]))} == {uids.GROUP_ADMINS}


def test_admins_group_gives_share_access(tmp_path):
    cfg = {"data_dir": str(tmp_path), "quotas": {}, "storage": {"home_template": str(tmp_path / "{username}"), "shares": [
        {"uid": S("it"), "address": "it", "label": "IT", "path": str(tmp_path / "it"), "read_only": False, "users": [],
         "groups": [uids.GROUP_ADMINS], "read_only_groups": []}]}}
    base = {"uid": "2d7f0a8c-6e1b-4c39-8f54-0a9b3e7d1c62", "username": "x", "home_path": None, "effective_groups": ""}
    assert "it" in {r["address"] for r in available_roots({**base, "role": "admin"}, cfg)}
    assert "it" not in {r["address"] for r in available_roots({**base, "role": "user"}, cfg)}




def test_deleting_a_group_removes_its_access_and_quota(db_conn):
    """Borrar un grupo quita su acceso a las carpetas guardadas desde la web (y su cuota, que va en el grupo): un
    grupo nuevo, con otro uid, nunca lo hereda aunque se llame igual."""
    from storageweb.db.repositories import catalog
    old = repo.get_by_id(db_conn, gc.create_group(db_conn, label="Obra"))
    catalog.set_group_quota(db_conn, old["uid"], 500)
    catalog.save_share(db_conn, "default", {"uid": S("planos"), "address": "planos", "path": "/srv/planos", "users": [],
                                            "groups": [old["uid"], "oid-externo"]}, 0, None)
    assert catalog.list_shares(db_conn, "default")[0]["groups"] == sorted([old["uid"], "oid-externo"])
    assert catalog.group_quotas(db_conn) == {old["uid"]: 500}
    gc.delete_group(db_conn, old)
    assert catalog.list_shares(db_conn, "default")[0]["groups"] == ["oid-externo"]
    assert catalog.group_quotas(db_conn) == {}
    new = repo.get_by_id(db_conn, gc.create_group(db_conn, label="Obra"))
    assert new["uid"] != old["uid"]


def test_memberships_of_a_whole_list_takes_two_queries(db_conn):
    """La lista de usuarios pide los grupos de todos de una vez: sus pertenencias y el grupo de serie (si hay algún
    administrador), nunca una consulta por persona (antes, una por persona y otra por cada administrador)."""
    team = repo.get_by_id(db_conn, gc.create_group(db_conn, label="Equipo"))
    people = []
    for n in range(6):
        uid = users.create(db_conn, username=f"p{n}", source="local", role="admin" if n % 2 else "user")
        gc.add_member(db_conn, team, users.get_by_id(db_conn, uid))
        people.append(users.get_by_id(db_conn, uid))
    seen = []
    db_conn.set_trace_callback(seen.append)
    try:
        every = gc.memberships_of(db_conn, people)
    finally:
        db_conn.set_trace_callback(None)
    assert len(seen) == 2
    for person in people:
        assert every[person["id"]] == gc.memberships(db_conn, person)      # lo mismo que de una en una
        origins = [m["origin"] for m in every[person["id"]]]
        assert origins == (["role", "manual"] if person["role"] == "admin" else ["manual"])
