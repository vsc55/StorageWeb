"""Seguridad → Credenciales: guardadas una vez y usadas por las ubicaciones (cambiarla la cambia en todas), probadas
con lo escrito antes de guardarlas, enlazadas, pasadas a credencial desde una ubicación, fijadas en config.json o en el
entorno, y su aviso de «cambiarla antes del»."""
import datetime

import pytest

from storageweb.core import alerts, backends
from storageweb.settings import ConfigError, normalize
from storageweb.web.context import get_db, settings
from tests.fakes import FakeSMB
from tests.helpers import S, L, audit_actions, last_detail, signed_in, stored_settings, visible

C = "7c1e4b2a-5d0f-4e3a-9b61-2f8c0d7a1e55"
SVC = {"uid": C, "label": "Cuenta de servicio", "kind": "password", "username": "DOM\\svc", "password": "CLAVE"}


def _nas(**extra):
    return {"uid": L("nas"), "label": "NAS", "type": "smb", "host":"nas", "share": "files", "path": "sw", **extra}


@pytest.fixture
def smb(monkeypatch, tmp_path):
    """Un SMB falso que solo deja entrar con DOM\\svc y la contraseña de ``smb.password`` (lo que recibió, en
    ``smb.seen``)."""
    root = tmp_path / "smb"
    (root / "nas" / "files" / "sw").mkdir(parents=True)

    class Server:
        password = "CLAVE"
        seen: list = []

        @staticmethod
        def connect(loc):
            Server.seen.append((loc.get("username"), loc.get("password")))
            if loc.get("username") != "DOM\\svc" or loc.get("password") != Server.password:
                raise PermissionError("STATUS_LOGON_FAILURE")
            return FakeSMB(root)

    Server.seen = []
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "smb", Server.connect)
    backends.clear_cache()
    yield Server
    backends.clear_cache()


def _app(make_app, locs=None, creds=None, **storage):
    return make_app({"security": {"credentials": creds if creds is not None else [SVC]},
                     "storage": {"locations": locs if locs is not None else [_nas(credential=C)],
                                 "create_shares": True, **storage}})


def test_a_location_enters_with_its_saved_credential(make_app, smb):
    app = _app(make_app, shares=[{"uid": S("docs"), "address": "docs", "label": "Docs", "location_uid": L("nas"), "path": "docs"}])
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    assert loc["credential"] == C and loc["username"] == "" and loc["password"] == ""   # no se copia en la ubicación
    client, _token = signed_in(app, "ana", csrf_url=None)
    assert client.get("/f/docs/").status_code == 200
    assert ("DOM\\svc", "CLAVE") in smb.seen


def test_validation(tmp_path):
    def check(creds, locs):
        return normalize({"security": {"credentials": creds}, "storage": {"locations": locs}}, tmp_path / "c.json")

    with pytest.raises(ConfigError, match="no existe"):
        check([], [_nas(credential=C)])
    with pytest.raises(ConfigError, match="no es de un tipo"):
        check([{**SVC, "kind": "access_key", "access_key": "AK", "secret_key": "S"}], [_nas(credential=C)])
    with pytest.raises(ConfigError, match="falta «Contraseña»"):
        check([{**SVC, "password": ""}], [])
    with pytest.raises(ConfigError, match="AAAA-MM-DD|YYYY-MM-DD"):
        check([{**SVC, "rotate_by": "mañana"}], [])
    cfg = check([{**SVC, "extra": "x", "private_key": "no es de su tipo"}], [])
    assert set(cfg["security"]["credentials"][0]) == {"uid", "label", "description", "kind", "username", "password",
                                                      "rotate_by", "warn_days", "changed_at", "changed_by"}


def test_pages(make_app, smb):
    app = _app(make_app)
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    now = visible(client.get("/admin/credentials/").get_data(as_text=True))
    assert "Credenciales" in now and "Cuenta de servicio" in now and 'id="cred-band"' in now
    page = visible(client.get(f"/admin/credentials/{C}").get_data(as_text=True))
    assert "CLAVE" not in page and "DOM\\svc" in page and "NAS" in page
    for tab in ("uses", "change", "history"):
        assert client.get(f"/admin/credentials/{C}?tab={tab}").status_code == 200
    types = client.get("/admin/credentials/new").get_data(as_text=True)
    assert 'name="kind" value="ssh_key"' in types and 'data-cred-kind="storage_key"' in types
    assert client.get("/admin/credentials/new?kind=nada").status_code == 404
    # La ubicación la ofrece en su pestaña Conexión
    conn = client.get(f"/admin/locations/{L('nas')}?tab=connection").get_data(as_text=True)
    assert 'name="credential_mode" value="saved" checked' in conn and f'value="{C}" selected' in conn


def test_create_change_and_remove(make_app, smb):
    app = _app(make_app, locs=[])
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    r = client.post("/admin/credentials/new", data={"_csrf": token, "kind": "password", "label": "Otra",
                                                    "username": "u", "password": "clave-de-prueba",
                                                    "rotate_by": "2027-01-15"})
    assert r.status_code == 302
    with app.app_context():
        new = next(c for c in settings()["security"]["credentials"] if c["label"] == "Otra")
    assert new["password"] == "clave-de-prueba" and new["changed_by"] == "root" and new["rotate_by"] == "2027-01-15"
    assert "clave-de-prueba" not in str(stored_settings(app))   # cifrada en la base de datos
    # Un secreto vacío conserva el guardado; cambiar el nombre no cuenta como cambiar el secreto
    changed_at = new["changed_at"]
    client.post(f"/admin/credentials/{new['uid']}", data={"_csrf": token, "part": "details", "label": "Otra 2"})
    client.post(f"/admin/credentials/{new['uid']}", data={"_csrf": token, "part": "change", "username": "u",
                                                         "password": ""})
    with app.app_context():
        cur = next(c for c in settings()["security"]["credentials"] if c["uid"] == new["uid"])
    assert cur["label"] == "Otra 2" and cur["password"] == "clave-de-prueba" and cur["changed_at"] == changed_at
    client.post(f"/admin/credentials/{new['uid']}/delete", data={"_csrf": token})
    with app.app_context():
        assert [c["label"] for c in settings()["security"]["credentials"]] == ["Cuenta de servicio"]
    assert {"credential_created", "credential_updated", "credential_deleted"} <= set(audit_actions(app))


def test_changing_it_changes_every_location(make_app, smb):
    app = _app(make_app, locs=[_nas(credential=C), {**_nas(credential=C), "uid": L("nas2"), "label": "NAS 2"}])
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    # No se puede quitar mientras la usen
    client.post(f"/admin/credentials/{C}/delete", data={"_csrf": token})
    with app.app_context():
        assert settings()["security"]["credentials"]
    # Probar lo escrito: con una mala, no entra en ninguna (y la guardada, sí)
    smb.password = "NUEVA"            # el dominio ya la cambió: la guardada deja de entrar
    r = client.post(f"/admin/credentials/{C}/test-draft", data={"_csrf": token, "username": "DOM\\svc", "password": "MALA"},
                    headers={"Accept": "application/json"})
    answer = r.get_json()
    assert answer["ok"] is False and sorted(answer["failing"]) == ["NAS", "NAS 2"]
    r = client.post(f"/admin/credentials/{C}/test-draft", data={"_csrf": token, "username": "DOM\\svc", "password": "NUEVA"},
                    headers={"Accept": "application/json"})
    assert r.get_json()["ok"] is True and "MALA" not in r.get_json()["html"]
    assert last_detail(app, "credential_tested") == "result=ok count=2 draft=yes"
    client.post(f"/admin/credentials/{C}", data={"_csrf": token, "part": "change", "username": "DOM\\svc",
                                                "password": "NUEVA"})
    with app.app_context():
        assert settings()["security"]["credentials"][0]["password"] == "NUEVA"
    smb.seen.clear()
    r = client.post(f"/admin/credentials/{C}/test", data={"_csrf": token}, headers={"Accept": "application/json"})
    assert r.get_json()["ok"] is True and ("DOM\\svc", "NUEVA") in smb.seen


def test_link_and_from_location(make_app, smb):
    hand = _nas(username="DOM\\svc", password="CLAVE")
    other = {**_nas(username="DOM\\svc", password="CLAVE"), "uid": L("nas2"), "label": "NAS 2"}
    app = _app(make_app, locs=[hand, other])
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    now = client.get("/admin/credentials/").get_data(as_text=True)
    assert "Vincular con la credencial" in now                  # lo mismo escrito a mano que la guardada
    assert f'name="use" value="location:{L("nas")}"' in now     # y el botón envía lo que la ruta lee
    client.post(f"/admin/credentials/{C}/link", data={"_csrf": token, "use": f"location:{L('nas')}"})
    with app.app_context():
        loc = next(x for x in settings()["storage"]["locations"] if x["uid"] == L("nas"))
    assert loc["credential"] == C and loc["password"] == ""
    stored = next(x for x in stored_settings(app)["storage"]["locations"] if x["uid"] == L("nas"))
    assert "password" not in stored or not stored["password"]
    # La otra: guardarla como una credencial nueva (con lo que tenía) y enlazarla
    client.post(f"/admin/credentials/{C}/delete", data={"_csrf": token})     # sigue en uso: no se quita
    r = client.post(f"/admin/credentials/from/location/{L('nas2')}", data={"_csrf": token})
    assert r.status_code == 302
    with app.app_context():
        creds = settings()["security"]["credentials"]
        loc2 = next(x for x in settings()["storage"]["locations"] if x["uid"] == L("nas2"))
    made = next(c for c in creds if c["uid"] != C)
    assert made["label"] == "Credencial de NAS 2" and made["password"] == "CLAVE" and loc2["credential"] == made["uid"]
    assert "credential_linked" in audit_actions(app)


def test_location_form_chooses_one(make_app, smb):
    app = _app(make_app, locs=[_nas(username="x", password="y")])
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    form = {"_csrf": token, "label": "NAS", "host":"nas", "share": "files", "path": "sw", "port": "445",
            "timeout_seconds": "30", "credential_mode": "saved", "credential": C, "username": "", "password": ""}
    assert client.post(f"/admin/locations/{L('nas')}", data=form).status_code == 302
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    assert loc["credential"] == C and loc["username"] == "" and loc["password"] == ""
    # Y de vuelta a lo escrito aquí
    form.update(credential_mode="here", username="DOM\\svc", password="CLAVE")
    assert client.post(f"/admin/locations/{L('nas')}", data=form).status_code == 302
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    assert loc["credential"] == "" and loc["password"] == "CLAVE"


def test_set_outside_the_web(write_config, smb):
    # Definida en config.json: se ve y se prueba, no se cambia ni se quita
    from storageweb import create_app
    app = create_app(str(write_config({"security": {"credentials": [SVC]},
                                       "storage": {"locations": [_nas(credential=C)]}})))
    app.testing = True
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    with app.app_context():
        from storageweb.web.context import runtime
        origin = runtime().locked()
    assert f"security.credentials.{C}.password" in origin
    page = client.get(f"/admin/credentials/{C}?tab=change").get_data(as_text=True)
    assert "STORAGEWEB_SECURITY__CREDENTIALS__7C1E4B2A_5D0F_4E3A_9B61_2F8C0D7A1E55__PASSWORD" in page
    client.post(f"/admin/credentials/{C}", data={"_csrf": token, "part": "details", "label": "Cambiada"})
    with app.app_context():
        assert settings()["security"]["credentials"][0]["label"] == "Cuenta de servicio"


def test_the_secret_only_in_the_environment(make_app, smb, monkeypatch):
    # Definida en la web y su contraseña solo en el entorno: nunca llega a la base de datos
    monkeypatch.setenv("STORAGEWEB_SECURITY__CREDENTIALS__7C1E4B2A_5D0F_4E3A_9B61_2F8C0D7A1E55__PASSWORD", "DEL_ENTORNO")
    app = _app(make_app, creds=[], locs=[])
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    from storageweb.settings import store
    from storageweb.web.context import runtime
    with app.app_context():
        runtime().save(get_db(), {"security": {"credentials": [{**SVC, "password": "web"}]}}, "root")
        cfg = runtime().current(get_db())
        doc = store.read_doc(get_db())
    assert cfg["security"]["credentials"][0]["password"] == "DEL_ENTORNO"
    assert "password" not in doc["security"]["credentials"][0]


def test_due_alert(make_app, smb):
    soon = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
    late = (datetime.date.today() - datetime.timedelta(days=3)).isoformat()      # con margen: las pruebas cuentan en UTC
    other = {**SVC, "uid": "1c1e4b2a-5d0f-4e3a-9b61-2f8c0d7a1e55", "label": "Vieja", "rotate_by": late}
    app = _app(make_app, creds=[{**SVC, "rotate_by": soon, "warn_days": 30}, other])
    with app.app_context():
        found = {a["key"]: a["tone"] for a in alerts.collect(settings(), settings(), {}, conn=get_db())}
    assert found[f"credential_due:{C}"] == "warn" and found[f"credential_late:{other['uid']}"] == "bad"


def test_what_happened(make_app, smb):
    app = _app(make_app, locs=[])
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    client.post(f"/admin/credentials/{C}", data={"_csrf": token, "part": "change", "username": "DOM\\svc",
                                                "password": "OTRA"})
    now = visible(client.get("/admin/credentials/").get_data(as_text=True))
    assert "cambió el secreto de «Cuenta de servicio»" in now and "Registro de auditoría" in now
    history = visible(client.get(f"/admin/credentials/{C}?tab=history").get_data(as_text=True))
    assert "cambió el secreto de «Cuenta de servicio»" in history


# --------------------------------------------------------------------------- LDAP y SMTP

LDAP_UID = "4b6c2d1e-0f3a-4e5b-9c7d-8a1b2c3d4e5f"


@pytest.fixture
def directory(monkeypatch):
    from storageweb import providers
    from tests import ldap_fake
    yield ldap_fake.directory(monkeypatch)
    providers.sync({"auth": {"ldap": {"providers": []}, "oidc": {"providers": []}, "saml": {"providers": []}}})


def test_ldap_service_account_from_a_credential(make_app, directory, smb):
    from storageweb import providers
    from tests import ldap_fake
    svc = {**SVC, "username": ldap_fake.SERVICE, "password": ldap_fake.SERVICE_PASSWORD}
    app = make_app({"security": {"credentials": [svc]},
                    "auth": {"ldap": {"providers": [ldap_fake.item(LDAP_UID, bind_dn="", bind_password="",
                                                                   bind_credential=C)]}}})
    with app.app_context():
        cfg = settings()
        providers.sync(cfg)
        m = next(x for x in providers.methods() if x.key == f"ldap-{LDAP_UID}")
        ready, stored = m.section(cfg), m.stored(cfg)
    assert ready["bind_dn"] == ldap_fake.SERVICE and ready["bind_password"] == ldap_fake.SERVICE_PASSWORD
    assert stored["bind_password"] == "" and stored["bind_credential"] == C         # lo guardado, sin la credencial
    # La credencial la ve usada por el directorio, y «Probar en todas» enlaza con su cuenta de servicio
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    page = client.get(f"/admin/credentials/{C}?tab=uses").get_data(as_text=True)
    assert "Directorio LDAP" in page and "Directorio" in page
    r = client.post(f"/admin/credentials/{C}/test", data={"_csrf": token}, headers={"Accept": "application/json"})
    assert r.get_json()["ok"] is True
    # Una mala, probada con lo escrito, no entra
    r = client.post(f"/admin/credentials/{C}/test-draft", data={"_csrf": token, "username": ldap_fake.SERVICE,
                                                        "password": "MALA"}, headers={"Accept": "application/json"})
    assert r.get_json()["ok"] is False
    # Una credencial que no existe o no es de usuario y contraseña: no vale
    from pathlib import Path
    with pytest.raises(ConfigError, match="no existe"):
        normalize({"auth": {"ldap": {"providers": [ldap_fake.item(LDAP_UID, bind_credential=L("nada"))]}}},
                  Path("c.json"))
    with pytest.raises(ConfigError, match="no es de usuario y contraseña"):
        normalize({"security": {"credentials": [{**SVC, "kind": "access_key", "access_key": "A", "secret_key": "S"}]},
                   "notifications": {"email": {"credential": C}}}, Path("c.json"))


def test_link_ldap_and_smtp(make_app, directory, smb, monkeypatch):
    from tests import ldap_fake
    svc = {**SVC, "username": ldap_fake.SERVICE, "password": ldap_fake.SERVICE_PASSWORD}
    app = make_app({"security": {"credentials": [svc]},
                    "auth": {"ldap": {"providers": [ldap_fake.item(LDAP_UID)]}},
                    "notifications": {"email": {"host": "smtp.example.com", "sender": "a@example.com",
                                                "username": ldap_fake.SERVICE,
                                                "password": ldap_fake.SERVICE_PASSWORD}}})
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    now = client.get("/admin/credentials/").get_data(as_text=True)
    assert now.count("Vincular con la credencial") == 2            # el directorio y el correo tienen lo mismo a mano
    client.post(f"/admin/credentials/{C}/link", data={"_csrf": token, "use": f"ldap:{LDAP_UID}"})
    client.post(f"/admin/credentials/{C}/link", data={"_csrf": token, "use": "smtp:smtp"})
    with app.app_context():
        cfg = settings()
    item = cfg["auth"]["ldap"]["providers"][0]
    assert item["bind_credential"] == C and item["bind_password"] == "" and item["bind_dn"] == ""
    assert cfg["notifications"]["email"]["credential"] == C
    # El correo entra con la credencial
    seen = []

    class SMTP:
        def __init__(self, host, port, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            pass

        def login(self, user, password):
            seen.append((user, password))

    from storageweb.providers import smtp
    monkeypatch.setattr(smtp.smtplib, "SMTP", SMTP)
    r = client.post(f"/admin/credentials/{C}/test", data={"_csrf": token}, headers={"Accept": "application/json"})
    assert r.get_json()["ok"] is True and (ldap_fake.SERVICE, ldap_fake.SERVICE_PASSWORD) in seen
    # Las páginas de LDAP y de notificaciones la ofrecen elegida
    auth = client.get("/admin/settings/auth").get_data(as_text=True)
    assert f'name="ldap-{LDAP_UID}_bind_mode" value="saved" checked' in auth
    notif = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert 'name="notifications_email_credential_mode" value="saved" checked' in notif


# --------------------------------------------------------------------------- secretos de aplicación (OIDC, Entra ID, M365)

APP = "9d3e5f7a-1b2c-4d6e-8f0a-2b4c6d8e0f13"


def _app_cred(client_id, secret="S-APP"):
    return {"uid": APP, "label": "App de Entra ID", "kind": "app_secret", "client_id": client_id,
            "client_secret": secret}


@pytest.fixture
def microsoft(monkeypatch):
    """El endpoint de token de Microsoft: un token de aplicación solo con el secreto ``microsoft.secret``."""
    from storageweb.providers.entraid import oauth2

    class Fake:
        secret = "S-APP"
        asked: list = []

    def post(url, data, timeout):
        Fake.asked.append(data.get("client_secret"))
        return {"access_token": "t"} if data.get("client_secret") == Fake.secret else {"error": "invalid_client"}
    Fake.asked = []
    monkeypatch.setattr(oauth2, "_http_post", post)
    return Fake


def test_entraid_secret_from_a_credential(make_app, microsoft):
    from storageweb import providers
    from tests.sso_helpers import CLIENT_ID, ENTRAID_KEY, entraid_auth, entraid_cfg
    app = make_app({"security": {"credentials": [_app_cred(CLIENT_ID)]},
                    "auth": entraid_auth(**entraid_cfg(client_secret="", client_credential=APP))})
    with app.app_context():
        cfg = settings()
        providers.sync(cfg)
        m = providers.get(ENTRAID_KEY)
        assert m.section(cfg)["client_secret"] == "S-APP" and m.stored(cfg)["client_secret"] == ""
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    page = client.get(f"/admin/credentials/{APP}?tab=uses").get_data(as_text=True)
    assert "Inicio de sesión con Entra ID" in page
    r = client.post(f"/admin/credentials/{APP}/test", data={"_csrf": token}, headers={"Accept": "application/json"})
    assert r.get_json()["ok"] is True and "S-APP" in microsoft.asked
    r = client.post(f"/admin/credentials/{APP}/test-draft", data={"_csrf": token, "client_id": CLIENT_ID,
                                                          "client_secret": "MALO"}, headers={"Accept": "application/json"})
    assert r.get_json()["ok"] is False
    auth = client.get("/admin/settings/auth").get_data(as_text=True)
    assert f'name="{ENTRAID_KEY}_client_mode" value="saved" checked' in auth


def test_app_secret_of_another_application_is_refused(tmp_path):
    from tests.sso_helpers import entraid_auth, entraid_cfg
    with pytest.raises(ConfigError, match="otra aplicación"):
        normalize({"security": {"credentials": [_app_cred("00000000-1111-2222-3333-444444444444")]},
                   "auth": entraid_auth(**entraid_cfg(client_secret="", client_credential=APP))}, tmp_path / "c.json")
    with pytest.raises(ConfigError, match="no es un secreto de aplicación"):
        normalize({"security": {"credentials": [SVC]},
                   "notifications": {"email": {"graph_credential": C}}}, tmp_path / "c.json")


def test_a_renewed_secret_goes_to_the_credential(make_app):
    from storageweb.core import credentials as core
    from tests.sso_helpers import CLIENT_ID, entraid_auth, entraid_cfg
    app = make_app({"security": {"credentials": [_app_cred(CLIENT_ID)]},
                    "auth": entraid_auth(**entraid_cfg(client_secret="", client_credential=APP))})
    keys = dict(secret_key="client_secret", expires_key="secret_expires_at", client_key="client_id",
                link_key="client_credential", by="root")
    with app.app_context():
        cfg = settings()
    # La misma aplicación (renovar, reparar): a la credencial, con su caducidad
    fields, extra = core.put_secret(cfg, APP, {"client_secret": "NUEVO", "secret_expires_at": "2028-06-03T10:00:00+00:00"},
                                      **keys)
    assert fields["client_secret"] == "" and extra["security"]["credentials"][0]["client_secret"] == "NUEVO"
    assert extra["security"]["credentials"][0]["rotate_by"] == "2028-06-03"
    # Otra aplicación (registrar una nueva): deja la credencial y guarda el suyo
    fields, extra = core.put_secret(cfg, APP, {"client_id": "00000000-9999-2222-3333-444444444444",
                                                 "client_secret": "OTRO"}, **keys)
    assert fields["client_credential"] == "" and fields["client_secret"] == "OTRO" and extra == {}


def test_m365_and_generic_oidc(make_app, microsoft):
    from tests.sso_helpers import TENANT
    CLIENT_ID = "5d1c7e2a-9b3f-4c8d-a6e1-2f4b8c0d9e17"      # el correo pide un GUID
    oidc_uid = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
    app = make_app({"security": {"credentials": [_app_cred(CLIENT_ID)]},
                    "auth": {"oidc": {"providers": [{"uid": oidc_uid, "label": "Keycloak", "preset": "generic",
                                                     "issuer": "https://sso.example.com/realms/x",
                                                     "client_id": CLIENT_ID, "client_secret": "S-APP"}]}},
                    "notifications": {"email": {"method": "graph", "graph_auth": "app", "graph_tenant_id": TENANT,
                                                "graph_client_id": CLIENT_ID, "graph_client_secret": "S-APP",
                                                "sender": "a@example.com"}}})
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/credentials/")
    now = client.get("/admin/credentials/").get_data(as_text=True)
    assert now.count("Vincular con la credencial") == 2          # el OIDC y el correo tienen el mismo secreto a mano
    client.post(f"/admin/credentials/{APP}/link", data={"_csrf": token, "use": f"oidc:{oidc_uid}"})
    client.post(f"/admin/credentials/{APP}/link", data={"_csrf": token, "use": "m365:m365"})
    with app.app_context():
        cfg = settings()
    assert cfg["auth"]["oidc"]["providers"][0]["client_credential"] == APP
    assert cfg["notifications"]["email"]["graph_credential"] == APP
    # El correo se prueba pidiendo un token de aplicación; un OIDC cualquiera no se puede probar aquí (no es un fallo)
    r = client.post(f"/admin/credentials/{APP}/test", data={"_csrf": token}, headers={"Accept": "application/json"})
    assert r.get_json()["ok"] is True
    page = client.get(f"/admin/credentials/{APP}?tab=uses").get_data(as_text=True)
    assert "no se puede probar aquí" in page and "Correo por Microsoft 365" in page
    notif = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert 'name="notifications_email_graph_credential_mode" value="saved" checked' in notif
