"""Administración de grupos: vistas Lista (A), Paneles (B) y Matriz (C)."""
import pytest

from storageweb import uids
from storageweb.core import groups as gc
from storageweb.core.storage import available_roots
from storageweb.db.repositories import users
from storageweb.db.repositories import groups as repo
from storageweb.web.context import get_db, settings
from tests.helpers import S, add_user, page_form, visible, U, G, audit_actions, last_audit, signed_in, update_settings
from tests.sso_helpers import ENTRAID_KEY, entraid_auth, entraid_cfg


@pytest.fixture
def app(make_app, tmp_path):
    # Con un Entra ID dado de alta (apagado): el origen de las cuentas y grupos «oidc-<uid>» (ENTRAID_KEY) de estas pruebas
    return make_app({"auth": entraid_auth(), "storage": {"create_shares": True, "shares": [
        {"uid": S("software"), "address": "software", "label": "Software", "path": str(tmp_path / "sw"), "users": [], "groups": []},
        {"uid": S("publico"), "address": "publico", "label": "Público", "path": str(tmp_path / "pub"), "users": ["*"]},
        {"uid": S("facturas"), "address": "facturas", "label": "Facturas", "path": str(tmp_path / "fac"), "users": [], "groups": [],
         "read_only": True}]}})


def _group(app, name="it", **kw):
    """Un grupo nuevo; ``name`` es su nombre visible si no se da ``label`` (los grupos ya no tienen identificador
    escrito a mano: se nombran por su uid)."""
    kw.setdefault("label", name)
    with app.app_context():
        return gc.create_group(get_db(), **kw)


def _find(app, ref):
    """El grupo por su uid o su nombre visible (``core/groups.find``)."""
    with app.app_context():
        return gc.find(get_db(), ref)


def _get(app, group_id):
    with app.app_context():
        return repo.get_by_id(get_db(), group_id)


@pytest.mark.parametrize("url", ["/admin/groups/", "/admin/groups/list", "/admin/groups/panel",
                                 "/admin/groups/pending", "/admin/access/shares/matrix", "/admin/groups/new"])
def test_admin_only(logged, url):
    client, _ = logged
    assert client.get(url).status_code == 403


def test_rail_link_and_last_view(admin):
    client, _ = admin
    assert client.get("/admin/groups/").location.endswith("/admin/groups/list")
    html = client.get("/admin/groups/list").get_data(as_text=True)
    assert 'href="/admin/groups/"' in html
    client.get("/admin/groups/panel")
    assert client.get("/admin/groups/").location.endswith("/admin/groups/panel")
    # La matriz es de Acceso: visitarla no cambia a dónde lleva Personas → Grupos
    client.get("/admin/access/shares/matrix")
    assert client.get("/admin/groups/").location.endswith("/admin/groups/panel")
    # La tercera vista, Sin dar de alta, también se recuerda, y es de Personas → Grupos (con el menú de la zona)
    html = client.get("/admin/groups/pending").get_data(as_text=True)
    assert "Sesiones y tokens" in html and 'href="/admin/users/"' in html
    assert client.get("/admin/groups/").location.endswith("/admin/groups/pending")


# --------------------------------------------------------------------------- A: lista + ficha

def test_create_edit_delete_group(app, admin):
    client, token = admin
    page = client.get("/admin/groups/new").get_data(as_text=True)
    assert 'name="name"' not in page and 'name="label"' in page                  # el identificador lo pone StorageWeb
    resp = client.post("/admin/groups/new", data={"_csrf": token, "label": "Recursos Humanos",
                                                  "description": "Personal", "source": "local"})
    group = _find(app, "recursos humanos")
    assert resp.location.endswith(f"/admin/groups/{group['uid']}") and "name" not in group.keys()
    assert f'id="group-uid-{group["uid"]}"' in client.get(f"/admin/groups/{group['uid']}").get_data(as_text=True)
    html = client.get("/admin/groups/list").get_data(as_text=True)
    assert "Recursos Humanos" in html and "Personal" in html

    resp = client.post(f"/admin/groups/{G(group['id'])}", data={
        "_csrf": token, "label": "RR. HH.", "description": "", "source": "local", "external_id": ""})
    assert resp.status_code == 302 and _get(app, group["id"])["label"] == "RR. HH."

    html = client.post("/admin/groups/new", data={"_csrf": token, "label": " ", "source": "local"},
                       follow_redirects=True).get_data(as_text=True)
    assert "El nombre visible es obligatorio" in html

    client.post(f"/admin/groups/{G(group['id'])}/delete", data={"_csrf": token})
    assert _get(app, group["id"]) is None
    assert {"group_created", "group_updated", "group_deleted"} <= set(audit_actions(app))


def test_members_manual_and_sync(app, admin):
    client, token = admin
    group_id = _group(app, "it", label="Sistemas", source=ENTRAID_KEY, external_id="oid-it")
    eva = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva")
    with app.app_context():
        gc.sync_external(get_db(), eva, ENTRAID_KEY, ["oid-it"])
    ana = add_user(app, "ana")

    client.post(f"/admin/groups/{G(group_id)}/members", data={"_csrf": token, "username": "ana"})
    html = client.get(f"/admin/groups/{G(group_id)}").get_data(as_text=True)
    assert "Sincronizado" in html and "Manual" in html and "Se gestiona en Entra ID" in html

    html = client.post(f"/admin/groups/{G(group_id)}/members/{U(eva)}/remove", data={"_csrf": token},
                       follow_redirects=True).get_data(as_text=True)
    assert "se cambia allí" in html
    client.post(f"/admin/groups/{G(group_id)}/members/{U(ana)}/remove", data={"_csrf": token})
    with app.app_context():
        assert repo.get_membership(get_db(), ana, group_id) is None
    html = client.post(f"/admin/groups/{G(group_id)}/members", data={"_csrf": token, "username": "nadie"},
                       follow_redirects=True).get_data(as_text=True)
    assert "no existe" in html
    assert {"group_member_added", "group_member_removed"} <= set(audit_actions(app))


def test_add_members_by_searching_without_reloading(app, admin):
    """«Añadir» busca personas por nombre, usuario o correo (sin tildes; lo buscado en el cuerpo) y marca a los que ya
    son miembros; la elegida va por su uid, y añadir y quitar contestan JSON (data-quiet: la página no se recarga)."""
    client, token = admin
    group_id = _group(app, "ventas", label="Ventas")
    ana = add_user(app, "ana", display_name="Ana García", email="ana@corp.example")
    add_user(app, "beto")
    url = f"/admin/groups/{G(group_id)}/members/candidates"
    ask = lambda q: client.post(url, json={"q": q}, headers={"X-CSRF-Token": token}).get_json()   # noqa: E731
    found = ask("garcia")                                           # sin tilde: por su nombre visible
    assert [p["label"] for p in found["people"]] == ["Ana García"] and found["people"][0]["member"] is False
    assert found["people"][0]["detail"] == "ana · ana@corp.example" and found["people"][0]["uid"] == U(ana)
    assert [p["username"] for p in ask("corp.example")["people"]] == ["ana"]           # por su correo
    json_headers = {"Accept": "application/json"}
    got = client.post(f"/admin/groups/{G(group_id)}/members", data={"_csrf": token, "user_uid": U(ana)}, headers=json_headers)
    assert got.get_json() == {"ok": True, "message": "«Ana García» añadido al grupo «Ventas»."}
    assert ask("ana")["people"][0]["member"] is True                # ya es miembro: marcado
    page = client.get(f"/admin/groups/{G(group_id)}").get_data(as_text=True)
    assert 'id="group-members"' in page and 'data-quiet-swap="#group-member-count, #group-members"' in page
    assert f'data-member-add="/admin/groups/{G(group_id)}/members/candidates"' in page
    got = client.post(f"/admin/groups/{G(group_id)}/members/{U(ana)}/remove", data={"_csrf": token}, headers=json_headers)
    assert got.get_json()["ok"] is True and ask("ana")["people"][0]["member"] is False
    got = client.post(f"/admin/groups/{G(group_id)}/members", data={"_csrf": token, "user_uid": "no-existe"}, headers=json_headers)
    assert got.get_json()["ok"] is False
    panel = client.get(f"/admin/groups/panel?group_uid={G(group_id)}&tab=members").get_data(as_text=True)
    assert 'id="group-tabs"' in panel and 'data-quiet-swap="#group-tabs, #group-member-count, #group-members"' in panel


def test_detected_groups_can_be_registered(app, admin):
    client, _ = admin
    eva = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva")
    with app.app_context():
        gc.sync_external(get_db(), eva, ENTRAID_KEY, [G_SALES])                     # un grupo: su Object ID
    # Lista y Paneles dicen cuántos hay en la vista «Sin dar de alta», que es donde se ven
    html = client.get("/admin/groups/list").get_data(as_text=True)
    assert 'href="/admin/groups/pending"' in html and '<span class="segment-count">1</span>' in html
    assert G_SALES not in html
    html = client.get("/admin/groups/pending").get_data(as_text=True)
    assert 'aria-current="page"' in html and G_SALES in html and 'href="#i-microsoft"' in html
    html = client.get(f"/admin/groups/new?source={ENTRAID_KEY}&external_id={G_SALES}").get_data(as_text=True)
    assert f'name="external_id" value="{G_SALES}"' in html and f'name="source" value="{ENTRAID_KEY}"' in html


# --------------------------------------------------------------------------- B: paneles

def test_panel_view_tabs(app, admin):
    client, token = admin
    first = _group(app, "aaa", label="Alfa")
    second = _group(app, "bbb", label="Beta")
    html = client.get("/admin/groups/panel").get_data(as_text=True)
    assert '<h2 class="panel-detail-title">Administradores</h2>' in html          # el grupo de serie va primero
    html = client.get(f"/admin/groups/panel?group_uid={G(first)}").get_data(as_text=True)
    assert '<h2 class="panel-detail-title">Alfa</h2>' in html
    # Propiedades, Rol y Cuota: cada pestaña con sus campos, y cada una guarda solo lo suyo
    html = client.get(f"/admin/groups/panel?group_uid={G(second)}&tab=properties").get_data(as_text=True)
    assert '<h2 class="panel-detail-title">Beta</h2>' in html and 'name="label"' in html and 'name="role"' not in html
    assert ">Propiedades<" in html and ">Rol<" in html and ">Cuota<" in html
    # Guardar, en la cabecera (sale al cambiar algo, admin/forms.js), y solo en las pestañas con formulario
    head = html[html.index('class="head-actions"'):]
    assert 'form="group-tab-form" data-record-save="group-tab-form"' in head[:head.index("</div>")]
    assert 'id="group-tab-form" data-record' in html and "form-actions" not in html
    assert "data-record-save" not in client.get(f"/admin/groups/panel?group_uid={G(second)}&tab=members").get_data(as_text=True)
    from storageweb.core import roles
    with app.app_context():
        role = roles.create(get_db(), "Editores", permissions=["edit"])     # existe, pero el grupo aún no lo da
    update = {"role": ("role", role), "quota": ("home_quota_mb", "300")}
    for tab, (field, value) in update.items():
        html = client.get(f"/admin/groups/panel?group_uid={G(second)}&tab={tab}").get_data(as_text=True)
        assert f'name="{field}"' in html and 'name="label"' not in html
        resp = client.post(f"/admin/groups/{G(second)}", data={
            "_csrf": token, field: value, "next": f"/admin/groups/panel?group_uid={G(second)}&tab={tab}"})
        assert resp.location.endswith(f"/admin/groups/panel?group_uid={G(second)}&tab={tab}")
    resp = client.post(f"/admin/groups/{G(second)}", data={
        "_csrf": token, "label": "Beta 2", "description": "", "source": "local", "external_id": "",
        "next": f"/admin/groups/panel?group_uid={G(second)}&tab=properties"})
    assert resp.location.endswith(f"/admin/groups/panel?group_uid={G(second)}&tab=properties")
    with app.app_context():
        beta = gc.get_by_id(get_db(), second)
        quota = settings()["quotas"]["group_quotas"].get(beta["uid"])
    assert (beta["label"], beta["role"], quota) == ("Beta 2", role, 300)   # nada pisó lo de otra pestaña
    html = client.get(f"/admin/groups/panel?group_uid={G(first)}&tab=shares").get_data(as_text=True)
    assert "no da acceso a ninguna carpeta" in html


# --------------------------------------------------------------------------- C: matriz

def test_matrix_changes_share_access(app, admin):
    client, token = admin
    group_id = _group(app, "it", label="Sistemas")
    uid = add_user(app, "luis")
    with app.app_context():
        gc.set_manual_groups(get_db(), uid, [G(group_id)])

    html = client.get("/admin/access/shares/matrix").get_data(as_text=True)
    assert f'name="access_{G(group_id)}_{S("software")}"' in html
    assert f'name="access_{G(group_id)}_{S("publico")}"' not in html and "Todos" in html   # abierta a todos

    def roots():
        with app.test_request_context():
            return {r["address"]: r["read_only"] for r in available_roots(users.get_by_id(get_db(), uid), settings())}
    assert "software" not in roots()

    resp = client.post("/admin/access/shares/matrix", data={"_csrf": token, f"access_{G(group_id)}_{S('software')}": "write",
                                                     f"access_{G(group_id)}_{S('facturas')}": "write"})
    assert resp.status_code == 302
    assert roots()["software"] is False and roots()["facturas"] is True      # carpeta de solo lectura
    client.post("/admin/access/shares/matrix", data={"_csrf": token, f"access_{G(group_id)}_{S('software')}": "read",
                                              f"access_{G(group_id)}_{S('facturas')}": "read"})
    assert roots()["software"] is True
    html = client.post("/admin/access/shares/matrix", data={"_csrf": token, f"access_{G(group_id)}_{S('software')}": "read"},
                       follow_redirects=True).get_data(as_text=True)
    assert "No había cambios" in html
    client.post("/admin/access/shares/matrix", data={"_csrf": token, f"access_{G(group_id)}_{S('software')}": "none"})
    assert "software" not in roots()
    assert "group_access_updated" in audit_actions(app)


def test_settings_page_keeps_read_only_groups(app, admin):
    client, token = admin
    group_id = _group(app, "it")
    client.post("/admin/access/shares/matrix", data={"_csrf": token, f"access_{G(group_id)}_{S('software')}": "read"})
    # La ficha de la carpeta lo muestra y guardarla sin cambios lo conserva
    data = page_form(client, f"/admin/access/shares/{S('software')}")
    assert data["entry_ref"] == [G(group_id)] and data["entry_access_level"] == ["read"]
    assert client.post(f"/admin/access/shares/{S('software')}", data=data).status_code == 302
    with app.test_request_context():
        assert settings()["storage"]["shares"][0]["read_only_groups"] == [G(group_id)]


# --------------------------------------------------------------------------- ficha de usuario

def test_user_form_groups_tab(app, admin):
    """La pestaña Grupos de la ficha: a los que pertenece (cómo y quitar los de a mano, sin recargar) y, aparte, los que
    su proveedor dice que tiene pero no existen en StorageWeb, con «Dar de alta»; y, aparte, los roles de la aplicación
    (App Roles: no son grupos), con el rol de StorageWeb que dan por el mapeo de roles."""
    client, token = admin
    update_settings(app, auth=entraid_auth(**entraid_cfg(role_mappings={"StorageWeb.Admin": "admin"})))
    group_id = _group(app, "fin", label="Finanzas")
    entraid = _group(app, "it", label="Sistemas", source=ENTRAID_KEY, external_id="oid-it")
    eva = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva")
    raro = "0b5c6a2e-0000-4000-8000-00000000abcd"                                   # un grupo: su Object ID
    with app.app_context():
        gc.sync_external(get_db(), eva, ENTRAID_KEY, ["oid-it", raro, "storageweb.admin"])
    html = visible(client.get(f"/admin/users/{U(eva)}").get_data(as_text=True))
    assert 'id="user-groups"' in html and "Pertenece a (1)" in html and "Sincronizado desde Entra ID" in html
    assert "Sistemas" in html and "En Entra ID, sin dar de alta (1)" in html and raro in html
    assert f"external_id={raro}" in html and 'href="#i-microsoft"' in html        # «Dar de alta», con su icono
    # El App Role, aparte: no es un grupo; da el rol Administrador por el mapeo
    assert "Roles de la aplicación en Entra ID (1)" in html and "storageweb.admin" in html
    assert "Da el rol Administrador" in html and "Dar de alta como grupo" in html
    assert f'<option value="{G(group_id)}">Finanzas</option>' in html and f'value="{G(entraid)}"' not in html

    got = client.post(f"/admin/users/{U(eva)}/groups", data={"_csrf": token, "group_uid": G(group_id)},
                      headers={"Accept": "application/json"})
    assert got.get_json()["ok"] is True                                            # sin recargar
    with app.app_context():
        assert gc.split(users.get_by_id(get_db(), eva)["effective_groups"]) == {"oid-it", raro, "storageweb.admin", G(entraid),
                                                                      G(group_id)}
    html = client.get(f"/admin/users/{U(eva)}").get_data(as_text=True)
    assert "Pertenece a (2)" in html and f'/admin/groups/{G(group_id)}/members/{U(eva)}/remove' in html
    assert 'data-quiet-swap="#user-groups"' in html


def test_new_user_groups_create_local_groups(app, admin):
    client, token = admin
    client.post("/admin/users/new", data={"_csrf": token, "username": "nuevo", "source": "local",
                                          "password": "contraseña-larga", "role": "user", "groups": "Ventas",
                                          "enabled": "on"})
    ventas = _find(app, "Ventas")                                   # se crea con ese nombre visible
    assert ventas["source"] == "local" and ventas["label"] == "Ventas"
    with app.app_context():
        assert users.get_by_username(get_db(), "nuevo")["effective_groups"] == ventas["uid"]


def test_sso_login_keeps_manual_groups(entraid_app, token_endpoint):
    """Un grupo puesto a mano a un usuario de Entra ID ya no se pierde al volver a iniciar sesión."""
    from tests.sso_helpers import sso_login

    app = entraid_app()
    client = app.test_client()
    sso_login(client, token_endpoint)
    with app.app_context():
        user = users.get_by_username(get_db(), "juan@contoso.com")
        gc.set_manual_groups(get_db(), user["id"], ["Finanzas"])
        finanzas = gc.find(get_db(), "Finanzas")["uid"]
    other = app.test_client()
    sso_login(other, token_endpoint)
    with app.app_context():
        assert finanzas in users.get_by_username(get_db(), "juan@contoso.com")["effective_groups"]


def test_builtin_admins_group_pages(app, admin):
    client, token = admin
    with app.app_context():
        admins = repo.get_builtin(get_db())
    html = client.get("/admin/groups/list").get_data(as_text=True)
    assert "Administradores" in html
    assert admins["uid"] == uids.GROUP_ADMINS == "00000000-0000-5000-8000-000000000001"     # uid fijo
    html = client.get(f"/admin/groups/{G(admins['id'])}").get_data(as_text=True)
    assert uids.GROUP_ADMINS in html                                                    # el identificador, en la cabecera
    assert "Grupo de serie" in html and "Eliminar grupo" not in html and 'name="label"' in html   # su nombre, sí
    assert 'name="role"' not in html and 'name="source"' not in html                 # su rol y su origen, no
    assert "Rol de administrador" in html and "root" in html

    html = client.post(f"/admin/groups/{G(admins['id'])}/delete", data={"_csrf": token},
                       follow_redirects=True).get_data(as_text=True)
    assert "no se puede eliminar" in html
    # Su nombre visible y su descripción se cambian (vacíos: los de serie, traducidos); su rol y su origen, nunca
    with app.app_context():
        assert repo.get_builtin(get_db())["label"] == ""              # vacío: lo de serie, traducido
    client.post(f"/admin/groups/{G(admins['id'])}", data={"_csrf": token, "label": "Equipo de TI", "description": "Los de IT",
                                                         "source": ENTRAID_KEY, "external_id": "x", "role": "user"})
    with app.app_context():
        row = repo.get_builtin(get_db())
    assert (row["label"], row["description"], row["source"], row["external_id"]) == ("Equipo de TI", "Los de IT", "local", None)
    assert "Equipo de TI" in client.get("/admin/groups/list").get_data(as_text=True)
    with app.app_context():
        assert repo.get_builtin(get_db())["uid"] == uids.GROUP_ADMINS                    # cambiar el nombre no lo toca
    client.post(f"/admin/groups/{G(admins['id'])}", data={"_csrf": token, "label": "", "description": ""})
    assert "Administradores" in client.get("/admin/groups/list").get_data(as_text=True)          # vuelve al de serie

    ana = add_user(app, "ana")
    client.post(f"/admin/groups/{G(admins['id'])}/members", data={"_csrf": token, "username": "ana"})
    with app.app_context():
        assert users.get_by_id(get_db(), ana)["role"] == "admin"
    client.post(f"/admin/groups/{G(admins['id'])}/members/{U(ana)}/remove", data={"_csrf": token})
    with app.app_context():
        assert users.get_by_id(get_db(), ana)["role"] == "user"
    # En Paneles también se cambian su nombre y su descripción; ni rol, ni vínculo, ni Eliminar
    html = client.get(f"/admin/groups/panel?group_uid={G(admins['id'])}&tab=properties").get_data(as_text=True)
    assert "no se puede eliminar" in html and 'name="label"' in html
    assert 'name="role"' not in html and 'name="external_id"' not in html
    assert f"/admin/groups/{G(admins['id'])}/delete" not in html


# --------------------------------------------------------------------------- alta desde el directorio (Entra ID)

G_SALES, G_IT = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
DIRECTORY = {G_SALES: {"label": "Ventas España", "description": "Equipo comercial"},
             G_IT: {"label": "Permitir Instalación", "description": ""}}


@pytest.fixture
def directory(monkeypatch):
    from storageweb.providers.entraid import directory as entraid_directory
    monkeypatch.setattr(entraid_directory, "info_for",
                        lambda section, ids: {i: DIRECTORY[i] for i in ids if i in DIRECTORY})
    monkeypatch.setattr(entraid_directory, "names_for",
                        lambda section, ids: {i: DIRECTORY[i]["label"] for i in ids if i in DIRECTORY})


def test_register_form_is_filled_from_the_directory(app, admin, directory):
    client, token = admin
    eva = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva")
    with app.app_context():
        gc.sync_external(get_db(), eva, ENTRAID_KEY, [G_SALES])
    html = client.get("/admin/groups/pending").get_data(as_text=True)
    assert f"/admin/groups/new?source={ENTRAID_KEY}&amp;external_id={G_SALES}" in html and "<strong>Ventas España</strong>" in html
    html = client.get(f"/admin/groups/new?source={ENTRAID_KEY}&external_id={G_SALES}").get_data(as_text=True)
    assert 'name="name"' not in html and 'value="Ventas España"' in html
    assert '>Equipo comercial</textarea>' in html                                  # la descripción, en varias líneas
    # El vínculo no se elige en el formulario: llega de «Dar de alta» y se ve, con su identificador
    assert "Vinculado con un grupo de Entra ID" in html and f'name="external_id" value="{G_SALES}"' in html
    # Sin nombre en el envío se toma el del directorio
    client.post("/admin/groups/new", data={"_csrf": token, "label": "", "description": "",
                                           "source": ENTRAID_KEY, "external_id": G_SALES})
    with app.app_context():
        group = repo.get_by_external(get_db(), ENTRAID_KEY, G_SALES)
    assert group["label"] == "Ventas España" and group["description"] is None   # vaciada a propósito: se respeta


def test_new_group_with_its_members(app, admin):
    """El alta lleva «Añadir miembro»: las personas elegidas (su uid; sin JavaScript, sus usuarios separados por comas),
    de cualquier origen, se añaden a mano al crearlo."""
    client, token = admin
    ana = add_user(app, "ana")
    eva = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva", display_name="Eva Ruiz")
    html = client.get("/admin/groups/new").get_data(as_text=True)
    assert "data-member-pick" in html and "Añadir miembro" in html and 'name="source" value="local"' in html
    # El buscador del alta (sin grupo todavía): personas de cualquier origen, ninguna marcada
    found = client.post("/admin/groups/members/search", json={"q": "eva"},
                        headers={"X-CSRF-Token": token}).get_json()["people"]
    assert [(p["label"], p["member"]) for p in found] == [("Eva Ruiz", False)]
    # Un usuario que no existe: no se crea nada y se vuelve con los elegidos
    resp = client.post("/admin/groups/new", data={"_csrf": token, "label": "Obra", "user_uids": [U(eva)],
                                                  "member_names": "ana, nadie"})
    page = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "Estos usuarios no existen: nadie" in page
    assert f'name="user_uids" value="{U(eva)}"' in page
    with app.app_context():
        assert gc.find(get_db(), "Obra") is None
    resp = client.post("/admin/groups/new", data={"_csrf": token, "label": "Obra", "user_uids": [U(eva), U(eva)],
                                                  "member_names": "ana"})
    assert resp.status_code == 302
    with app.app_context():
        group = gc.find(get_db(), "Obra")
        members = {m["username"]: m["origin"] for m in repo.members(get_db(), group["id"])}
        assert group["source"] == "local"
        assert set(users.get_by_id(get_db(), ana)["effective_groups"].split(",")) == {group["uid"]}
    assert members == {"eva@x.com": "manual", "ana": "manual"}
    assert last_audit(app, "group_member_added")["target"] == "Obra"


def test_register_all_detected(app, admin, directory):
    client, token = admin
    eva = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva")
    with app.app_context():
        gc.create_group(get_db(), label="Permitir Instalación")    # otro con el mismo nombre visible: no estorba
        gc.sync_external(get_db(), eva, ENTRAID_KEY, [G_SALES, G_IT, "storageweb.admin"])
    html = client.get("/admin/groups/pending").get_data(as_text=True)
    assert "Dar de alta todos (2)" in html                              # los grupos: el App Role va aparte
    assert "1 rol de la aplicación" in html and "Dar de alta como grupo" in html
    resp = client.post("/admin/groups/register-detected", data={"_csrf": token, "next": "/admin/groups/pending"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/admin/groups/pending")
    with app.app_context():
        sales = repo.get_by_external(get_db(), ENTRAID_KEY, G_SALES)
        it = repo.get_by_external(get_db(), ENTRAID_KEY, G_IT)
        role = repo.get_by_external(get_db(), ENTRAID_KEY, "storageweb.admin")
        groups_of_eva = users.get_by_id(get_db(), eva)["effective_groups"]
    assert (sales["label"], sales["description"]) == ("Ventas España", "Equipo comercial")
    assert it["label"] == "Permitir Instalación"
    assert role is None                                    # un App Role no es un grupo: solo uno a uno, a propósito
    assert sales["uid"] in gc.split(groups_of_eva)                                      # miembro sincronizado ya
    html = client.get("/admin/groups/pending").get_data(as_text=True)
    assert "Dar de alta todos" not in html and "1 rol de la aplicación" in html          # queda el App Role
    assert 'class="segment-count"' not in client.get("/admin/groups/list").get_data(as_text=True)
    assert audit_actions(app).count("group_created") >= 2


# --------------------------------------------------------------------------- desactivar, clonar e importar

def _roots(app, uid):
    with app.app_context():
        return {r["address"] for r in available_roots(users.get_by_id(get_db(), uid), settings())}


def _with_access(client, token, group_id, share="software", level="write"):
    client.post("/admin/access/shares/matrix", data={"_csrf": token, f"access_{G(group_id)}_{S(share)}": level})


def _builtin(app):
    with app.app_context():
        return repo.get_builtin(get_db())


def _editors_role(app, group_id):
    from storageweb.core import roles
    with app.app_context():
        role = roles.create(get_db(), "Editores", permissions=["edit"])
        gc.set_role(get_db(), _get(app, group_id), role)
    return role


def test_a_disabled_group_gives_nothing_until_enabled(app, admin):
    client, token = admin
    group_id = _group(app, "it", label="Sistemas")
    ana = add_user(app, "ana")
    with app.app_context():
        gc.add_member(get_db(), _get(app, group_id), users.get_by_id(get_db(), ana))
    role = _editors_role(app, group_id)
    _with_access(client, token, group_id)
    assert "software" in _roots(app, ana)
    resp = client.post(f"/admin/groups/{G(group_id)}/status", data={"_csrf": token, "enabled": "0"})
    assert resp.status_code == 302
    with app.app_context():
        assert G(group_id) not in users.groups_of(users.get_by_id(get_db(), ana)) and not _get(app, group_id)["enabled"]
    assert "software" not in _roots(app, ana)                         # ni su carpeta…
    html = client.get("/admin/groups/list").get_data(as_text=True)
    assert 'class="row-off"' in html and "avatar-ban" in html
    assert "Sistemas" in client.get("/admin/groups/list?enabled=0").get_data(as_text=True)
    assert "Sistemas" not in visible(client.get("/admin/groups/list?enabled=1").get_data(as_text=True))
    # …pero se conserva entero: miembros, rol y acceso
    with app.app_context():
        assert [m["username"] for m in gc.members(get_db(), _get(app, group_id))] == ["ana"]
        assert _get(app, group_id)["role"] == role
    client.post(f"/admin/groups/{G(group_id)}/status", data={"_csrf": token, "enabled": "1"})
    assert "software" in _roots(app, ana)
    assert audit_actions(app)[:2] == ["group_enabled", "group_disabled"]
    admins = _builtin(app)
    client.post(f"/admin/groups/{G(admins['id'])}/status", data={"_csrf": token, "enabled": "0"})
    assert _builtin(app)["enabled"]                                   # el de serie, nunca


def test_the_provider_cannot_bring_back_a_disabled_group(make_app):
    from tests.sso_helpers import entraid_auth
    app = make_app({"auth": entraid_auth()})           # sus grupos y sus cuentas son de un Entra ID dado de alta
    group_id = _group(app, "it", label="Sistemas", source=ENTRAID_KEY, external_id="oid-it")
    eva = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva")
    with app.app_context():
        gc.set_enabled(get_db(), _get(app, group_id), False)
        gc.sync_external(get_db(), eva, ENTRAID_KEY, ["oid-it", "oid-otro"])
        assert users.groups_of(users.get_by_id(get_db(), eva)) == {"oid-otro"}   # ni el uid ni el Object ID
        gc.set_enabled(get_db(), _get(app, group_id), True)
        assert users.groups_of(users.get_by_id(get_db(), eva)) == {"oid-it", "oid-otro", G(group_id)}


def test_clone_with_members_role_and_access(app, admin):
    client, token = admin
    group_id = _group(app, "it", label="Sistemas", source=ENTRAID_KEY, external_id="oid-it", description="Soporte")
    eva = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva")
    ana = add_user(app, "ana")
    with app.app_context():
        gc.sync_external(get_db(), eva, ENTRAID_KEY, ["oid-it"])            # sincronizada
        gc.add_member(get_db(), _get(app, group_id), users.get_by_id(get_db(), ana))
    role = _editors_role(app, group_id)
    _with_access(client, token, group_id, level="read")
    page = client.get(f"/admin/groups/new?copy={G(group_id)}").get_data(as_text=True)
    assert "Clonar «Sistemas»" in page and 'value="Sistemas (copia)"' in page and '>Soporte</textarea>' in page
    assert "Sus miembros (2)" in page and "Su acceso a 1 carpeta compartida" in page
    assert 'name="source" value="local"' in page and 'name="external_id" value=""' in page
    resp = client.post("/admin/groups/new", data={
        "_csrf": token, "copy": G(group_id), "label": "Sistemas (copia)", "description": "Soporte",
        "source": ENTRAID_KEY, "role": role, "home_quota_mb": "", "copy_members": "1", "copy_access": "1"})
    assert resp.status_code == 302
    with app.app_context():
        clone = gc.find(get_db(), "Sistemas (copia)")
        members = {m["username"]: m["origin"] for m in repo.members(get_db(), clone["id"])}
        software = next(s for s in settings()["storage"]["shares"] if s["address"] == "software")
    assert clone["source"] == "local" and clone["role"] == role       # siempre local, aunque se mande otro
    assert members == {"ana": "manual", "eva@x.com": "manual"}
    assert gc.share_level(clone, software) == "read"
    assert 'from="Sistemas"' in last_audit(app, "group_created")["detail"]
    # Sin las casillas: solo los datos
    client.post("/admin/groups/new", data={"_csrf": token, "copy": G(group_id), "label": "Vacío", "source": "local"})
    with app.app_context():
        empty = gc.find(get_db(), "Vacío")
        software = next(s for s in settings()["storage"]["shares"] if s["address"] == "software")
        assert not repo.members(get_db(), empty["id"])
    assert gc.share_level(empty, software) == "none"
    # Clonar la copia propone «(copia 2)», no «(copia) (copia)»
    assert 'value="Sistemas (copia 2)"' in client.get(f"/admin/groups/new?copy={G(clone['id'])}").get_data(as_text=True)


def test_clone_from_the_panels_goes_to_the_new_group(app, admin):
    client, token = admin
    group_id = _group(app, "it", label="Sistemas")
    page = client.get(f"/admin/groups/panel?group_uid={G(group_id)}").get_data(as_text=True)
    assert f"/admin/groups/new?copy={G(group_id)}" in page and "Desactivar" in page
    resp = client.post("/admin/groups/new", data={"_csrf": token, "copy": G(group_id), "label": "Otro",
                                                  "source": "local", "next": f"/admin/groups/panel?group_uid={G(group_id)}"})
    new = _find(app, "Otro")
    assert resp.location.endswith(f"/admin/groups/panel?group_uid={new['uid']}")


def test_group_avatar_with_initials(app, admin):
    client, _ = admin
    _group(app, "rrhh", label="Recursos humanos")
    html = client.get("/admin/groups/list").get_data(as_text=True)
    assert 'class="avatar group-avatar" aria-hidden="true">RH</span>' in html
    assert ">RH</span>" in client.get("/admin/groups/panel").get_data(as_text=True)


@pytest.fixture
def groups_directory(monkeypatch):
    from storageweb.providers.entraid import directory as entraid_directory
    everyone = sorted(({"external_id": k, **v} for k, v in DIRECTORY.items()), key=lambda g: g["label"])
    monkeypatch.setattr(entraid_directory, "configured", lambda section: True)
    monkeypatch.setattr(entraid_directory, "info_for",
                        lambda section, ids: {i: DIRECTORY[i] for i in ids if i in DIRECTORY})
    monkeypatch.setattr(entraid_directory, "search_groups", lambda section, text, limit=20: [
        g for g in everyone if g["label"].lower().startswith(text.lower())])

    def pages(section, skiptoken="", page_size=50):
        start = int(skiptoken or 0)
        return everyone[start:start + 1], (str(start + 1) if start + 1 < len(everyone) else "")
    monkeypatch.setattr(entraid_directory, "list_groups", pages)


def test_import_groups_from_entraid(entraid_app, groups_directory):
    app = entraid_app()
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/groups/list")
    assert f"/admin/groups/import?method={ENTRAID_KEY}" in client.get("/admin/groups/list").get_data(as_text=True)
    def find(text, **extra):         # lo buscado, por POST: nunca en la URL
        return client.post("/admin/groups/import", data={"_csrf": token, "method": ENTRAID_KEY, "q": text, "search_only": "1",
                                                         **extra}).get_data(as_text=True)
    page = find("ven")
    assert "Ventas España" in page and "Permitir Instalación" not in page and "directory-import.js" in page
    assert "Permitir" in find("per", partial="1")
    # Todos, por páginas (uno por página aquí): la siguiente se pide sola con ?fragment=rows
    page = client.get(f"/admin/groups/import?method={ENTRAID_KEY}&all=1").get_data(as_text=True)
    assert "Permitir Instalación" in page and 'id="import-more"' in page
    rows = client.get(f"/admin/groups/import?method={ENTRAID_KEY}&all=1&cursor=1&fragment=rows")
    assert "Ventas España" in rows.get_data(as_text=True) and rows.headers["X-StorageWeb-Next"] == ""
    # Uno, y luego varios (el ya importado no se duplica)
    client.post("/admin/groups/import", data={"_csrf": token, "method": ENTRAID_KEY, "external_id": G_SALES})
    with app.app_context():
        sales = repo.get_by_external(get_db(), ENTRAID_KEY, G_SALES)
    assert (sales["label"], sales["description"]) == ("Ventas España", "Equipo comercial")
    assert "ya dado de alta" in find("ven")
    client.post("/admin/groups/import", data={"_csrf": token, "method": ENTRAID_KEY, "external_ids": [G_SALES, G_IT, "no-existe"]})
    with app.app_context():
        assert repo.get_by_external(get_db(), ENTRAID_KEY, G_IT)["label"] == "Permitir Instalación"
        assert len([g for g in repo.list_all(get_db()) if g["source"] == ENTRAID_KEY]) == 2
    assert last_audit(app, "group_created")["detail"].endswith(" flow=import")


def test_import_groups_needs_the_directory(app, admin):
    client, _ = admin
    resp = client.get("/admin/groups/import")
    assert resp.status_code == 302 and resp.location.endswith("/admin/groups/")
    assert "/admin/groups/import" not in client.get("/admin/groups/list").get_data(as_text=True)


def test_clone_the_builtin_group(app, admin):
    """El de serie también se clona: la copia es local, con quienes tienen el rol Administrador como miembros a mano
    (no les da ese rol) y su acceso a carpetas; no se desactiva."""
    client, token = admin
    admins = _builtin(app)
    _with_access(client, token, admins["id"], level="read")
    page = client.get(f"/admin/groups/panel?group_uid={admins['uid']}").get_data(as_text=True)
    assert f"/admin/groups/new?copy={admins['uid']}" in page and "Desactivar" not in page
    page = client.get(f"/admin/groups/new?copy={admins['uid']}").get_data(as_text=True)
    assert "Sus miembros (1)" in page or "Su miembro (1)" in page
    client.post("/admin/groups/new", data={"_csrf": token, "copy": admins["uid"], "label": "Jefes",
                                           "source": "local", "copy_members": "1", "copy_access": "1"})
    with app.app_context():
        clone = gc.find(get_db(), "Jefes")
        software = next(s for s in settings()["storage"]["shares"] if s["address"] == "software")
        assert [m["origin"] for m in repo.members(get_db(), clone["id"])] == ["manual"]
    assert not clone["builtin"] and clone["source"] == "local" and clone["role"] is None
    assert gc.share_level(clone, software) == "read"

def test_a_disabled_group_gives_no_permissions_or_quota(app, admin):
    """Lo que da un grupo (rol con sus permisos, cuota de la carpeta personal) desaparece al desactivarlo y vuelve al
    activarlo, sin volver a entrar: todo se calcula con la lista efectiva de grupos de la persona."""
    from storageweb.core.permissions import permissions_for
    from storageweb.core.storage import home_quota_mb
    from storageweb.db.repositories import catalog
    client, token = admin
    group_id = _group(app, "it", label="Sistemas")
    ana = add_user(app, "ana")
    _editors_role(app, group_id)
    with app.app_context():
        gc.add_member(get_db(), _get(app, group_id), users.get_by_id(get_db(), ana))
        catalog.set_group_quota(get_db(), G(group_id), 50)
        catalog.bump_all(get_db(), None)
        get_db().commit()

    def gives():
        with app.app_context():
            user = users.get_by_id(get_db(), ana)
            return "edit" in permissions_for(user, settings()), home_quota_mb(user, settings())
    assert gives() == (True, 50)
    client.post(f"/admin/groups/{G(group_id)}/status", data={"_csrf": token, "enabled": "0"})
    assert gives() == (False, 0)
    # La persona lo ve marcado en su ficha y en la lista (sigue siendo miembro)
    page = client.get(f"/admin/users/{U(ana)}").get_data(as_text=True)
    assert 'class="row-off"' in page and "desactivado: no da nada" in page
    assert 'class="group-tag is-off"' in client.get("/admin/users/list").get_data(as_text=True)
    client.post(f"/admin/groups/{G(group_id)}/status", data={"_csrf": token, "enabled": "1"})
    assert gives() == (True, 50)


# --------------------------------------------------------------------------- grupos por uid (ADR 0023)

def _software(app):
    with app.app_context():
        return next(s for s in settings()["storage"]["shares"] if s["address"] == "software")


def test_deleting_a_group_removes_its_access_to_the_shares(app, admin):
    """Borrar un grupo lo quita de las carpetas compartidas guardadas desde la web (su uid no queda colgando)."""
    client, token = admin
    group_id = _group(app, "it", label="Sistemas")
    uid = G(group_id)
    _with_access(client, token, group_id, level="read")
    assert uid in _software(app)["groups"] and uid in _software(app)["read_only_groups"]
    # Eliminar está en la cabecera (con Clonar y Desactivar) y su confirmación dice qué carpetas lo usan
    page = client.get(f"/admin/groups/{uid}").get_data(as_text=True)
    head = page[page.index('class="head-actions"'):]
    assert f'action="/admin/groups/{uid}/delete"' in head[:head.index("</div>")]
    assert "Carpetas compartidas que lo usan: Software." in page
    client.post(f"/admin/groups/{uid}/delete", data={"_csrf": token})
    software = _software(app)
    assert uid not in software["groups"] and uid not in software["read_only_groups"]
    with app.app_context():
        assert not get_db().execute("SELECT 1 FROM share_access WHERE ref = ?", (uid,)).fetchall()


def test_two_groups_with_the_same_name_do_not_mix(app, admin):
    """El nombre visible se puede repetir: cada grupo es su uid, con su acceso y sus miembros."""
    client, token = admin
    first, second = _group(app, "Ventas"), _group(app, "Ventas")
    assert G(first) != G(second)
    ana, beto = add_user(app, "ana"), add_user(app, "beto")
    with app.app_context():
        gc.add_member(get_db(), _get(app, first), users.get_by_id(get_db(), ana))
        gc.add_member(get_db(), _get(app, second), users.get_by_id(get_db(), beto))
    _with_access(client, token, first)
    assert "software" in _roots(app, ana) and "software" not in _roots(app, beto)
    assert gc.share_level(_get(app, second), _software(app)) == "none"
    html = client.get("/admin/groups/list").get_data(as_text=True)
    assert f"/admin/groups/{G(first)}" in html and f"/admin/groups/{G(second)}" in html


def test_a_new_group_does_not_inherit_a_deleted_one(app, admin):
    """Un grupo nuevo con el nombre de uno borrado tiene otro uid: no hereda su acceso a las carpetas."""
    client, token = admin
    old = _group(app, "it", label="Sistemas")
    _with_access(client, token, old)
    client.post(f"/admin/groups/{G(old)}/delete", data={"_csrf": token})
    new = _group(app, "it", label="Sistemas")
    ana = add_user(app, "ana")
    with app.app_context():
        gc.add_member(get_db(), _get(app, new), users.get_by_id(get_db(), ana))
    assert gc.share_level(_get(app, new), _software(app)) == "none"
    assert "software" not in _roots(app, ana)


def test_the_builtin_group_keeps_its_fixed_uid(app, admin):
    """El de serie tiene siempre el mismo uid (uids.GROUP_ADMINS), aunque se cambie su nombre o se clone."""
    client, token = admin
    admins = _builtin(app)
    assert admins["uid"] == uids.GROUP_ADMINS
    client.post(f"/admin/groups/{admins['uid']}", data={"_csrf": token, "label": "Jefatura", "description": ""})
    client.post("/admin/groups/new", data={"_csrf": token, "copy": admins["uid"], "label": "Copia", "source": "local"})
    assert _builtin(app)["uid"] == uids.GROUP_ADMINS and _builtin(app)["label"] == "Jefatura"
    assert not uids.is_reserved(_find(app, "Copia")["uid"])                     # la copia, un uid generado
