"""Ajustes web por campo (``settings.store``): una fila por perfil y campo, quién y cuándo, y guardados que no se
pisan."""
import json

from storageweb.settings import runtime_view, store
from storageweb.web.context import get_db, runtime, settings
from tests.helpers import add_user, get_csrf, login
from tests.sso_helpers import entraid_item


def test_flatten_keeps_lists_and_leaf_dicts_whole():
    # role_mappings de PAM es un dict de LEAF_PATHS y la lista de proveedores OAuth2 / OIDC, una lista: un campo cada uno
    entraid = entraid_item(tenant_id="t", role_mappings={"g1": "admin"})
    doc = {"app_name": "X", "auth": {"pam": {"service": "s", "role_mappings": {"g1": "admin"}},
                                     "oidc": {"providers": [entraid]}},
           "storage": {"shares": [{"address": "a"}]}, "quotas": {"group_quotas": {}}, "network": {}}
    flat = store.flatten(doc)
    assert flat == {"app_name": "X", "auth.pam.service": "s", "auth.pam.role_mappings": {"g1": "admin"},
                    "auth.oidc.providers": [entraid],
                    "storage.shares": [{"address": "a"}], "quotas.group_quotas": {}}
    assert store.unflatten(flat) == {k: v for k, v in doc.items() if k != "network"}


def _rows(app):
    with app.app_context():
        return {r["field"]: dict(r) for r in get_db().execute("SELECT * FROM settings_values WHERE profile = 'default'")}


def _save_general(client, name):
    form = {"_csrf": get_csrf(client, "/admin/settings/general"), "app_name": name, "default_locale": "es",
            "branding_primary_color": ""}
    return client.post("/admin/settings/general", data=form)


def test_one_row_per_field_with_who_and_when(make_app):
    app = make_app()
    add_user(app, "ana", role="admin")
    add_user(app, "eva", role="admin")
    ana, eva = app.test_client(), app.test_client()
    login(ana, "ana")
    login(eva, "eva")
    _save_general(ana, "Archivos")
    rows = _rows(app)
    assert json.loads(rows["app_name"]["value"]) == "Archivos" and rows["app_name"]["updated_by"] == "ana"
    # La retención de la auditoría se guarda en Mantenimiento → Cuánto se guarda
    form = {"_csrf": get_csrf(eva, "/admin/settings/maintenance"), "maintenance_audit_keep_days": "30"}
    eva.post("/admin/settings/maintenance", data=form)
    rows = _rows(app)
    assert rows["app_name"]["updated_by"] == "ana"                            # no lo tocó quien guardó otra cosa
    assert rows["maintenance.audit_keep_days"]["updated_by"] == "eva"
    page = ana.get("/admin/settings/about").get_data(as_text=True)
    assert "Perfil de ajustes" in page and "<code>default</code>" in page and '· <span class="person-name" title="ana">ana</span>' in page and 'title="eva">eva</span>' in page

    with app.app_context():                                                  # restablecer: se va solo esa fila
        runtime().reset_path(get_db(), "app_name", "ana")
    assert "app_name" not in _rows(app) and "maintenance.audit_keep_days" in _rows(app)


def test_concurrent_saves_of_different_things_do_not_overwrite_each_other(make_app):
    app = make_app()
    with app.test_request_context():
        stale = runtime_view(settings())                                     # lo que tenía en pantalla el admin A
    with app.test_request_context():
        base = runtime_view(settings())
        runtime().save(get_db(), {**base, "app_name": "De B"}, "b", base=base)       # B guarda antes
    with app.test_request_context():
        mine = json.loads(json.dumps(stale))
        mine["maintenance"]["audit_keep_days"] = 90
        runtime().save(get_db(), mine, "a", base=stale)                     # A, con su vista vieja
    with app.test_request_context():
        assert settings()["app_name"] == "De B"                             # no se pierde lo de B
        assert settings()["maintenance"]["audit_keep_days"] == 90


def test_checking_if_the_settings_changed_takes_one_query(make_app):
    """En cada petición se mira si los ajustes, los roles, los modos de las ubicaciones o los servicios cerrados
    cambiaron: una sola consulta (antes, una por cada uno), y con lo mismo que darían por separado."""
    app = make_app()
    with app.app_context():
        conn = get_db()
        separate = (store.revision(conn), store.roles_revision(conn), store.location_modes_revision(conn),
                    store.service_closures_revision(conn))
        runtime().current(conn)                                      # ya en memoria
        seen = []
        conn.set_trace_callback(seen.append)
        try:
            together = store.revisions(conn)
            runtime().current(conn)                                  # nada cambió: solo esa consulta
        finally:
            conn.set_trace_callback(None)
    assert together == separate
    assert len(seen) == 2 and all("revision" in sql for sql in seen)
    with app.app_context():
        store.roles_changed(get_db(), "ana")                         # cambia un rol: se nota en la suya
        assert store.revisions(get_db())[1] == separate[1] + 1
        store.put_service_closures(get_db(), {"webdav": {}}, "ana")      # cierra un servicio: se nota en la suya
        assert store.revisions(get_db())[3] == separate[3] + 1
