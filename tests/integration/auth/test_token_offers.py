"""Un administrador da tokens de API (*Sesiones y tokens → Tokens → Nuevo token*, la ficha y la API): a una persona se lo deja por
recoger y solo ella ve el secreto; a una cuenta de servicio, que no puede entrar en la web, se lo crea y lo copia él."""
import re
from datetime import timedelta

import pytest

from storageweb.clock import iso_ago, iso_in, local_today
from storageweb.core import accounts, maintenance, people, token_offers, tokens
from storageweb.core import groups as group_core
from storageweb.core.audit.details import detail_pairs
from storageweb.web.context import get_db, settings
from tests.helpers import U, add_user, get_user, last_audit, signed_in, update_settings, visible

PAGE = "/admin/settings/sessions"
NEW = f"{PAGE}/tokens/new"
JSON = {"Accept": "application/json"}
SECRET = re.compile(r"sw_[A-Za-z0-9_-]{43}")


def _give(admin, **data):
    client, csrf = admin
    return client.post(NEW, data={"_csrf": csrf, "label": "copias", "expires_in": "90", **data}, headers=JSON)


def _waiting(app):
    with app.app_context():
        return [dict(row) for row in token_offers.waiting(get_db())]


def _tokens(app):
    with app.app_context():
        return [dict(row) for row in tokens.list_all(get_db())]


def _bearer(secret):
    return {"Authorization": f"Bearer {secret}"}


def _roots(app, secret):
    return app.test_client().get("/api/v1/roots", headers=_bearer(secret))


@pytest.fixture
def ana(app):
    client, csrf = signed_in(app, "ana")
    return client, csrf


def test_a_person_picks_up_the_token_an_admin_prepared(app, admin, ana):
    client, csrf = ana
    day = None
    with app.app_context():
        day = (local_today(settings()) + timedelta(days=20)).isoformat()
    form = visible(admin[0].get(f"{NEW}?fragment=form").get_data(as_text=True))
    assert "Una persona" in form and "Una cuenta de servicio" in form and "<html" not in form
    got = _give(admin, owner_kind="person", username="ana", scope="write", expires_in="date", expires_on=day, expiry_locked="1", note="Para el script")
    assert got.status_code == 200 and "por recoger" in got.get_json()["message"] and not SECRET.search(got.get_data(as_text=True))
    # Todavía no hay token ni secreto: solo lo que se decidió
    offer, = _waiting(app)
    assert not _tokens(app) and (offer["label"], offer["scope"], offer["expiry_locked"], offer["created_by"]) == ("copias", "write", 1, "root")
    entry = last_audit(app, "api_token_offered")
    assert (entry["username"], entry["target"], entry["target_uid"]) == ("root", "ana", U(get_user(app, "ana")["id"]))
    assert detail_pairs(entry["detail"]) == {"label": "copias", "owner": "ana", "scope": "write", "until": day, "locked": "yes", "note": "Para el script"}
    # Los dos lo ven: el administrador en Tokens, y ella en el Inicio, en su perfil y en su actividad
    assert "Por recoger" in visible(admin[0].get(f"{PAGE}?tab=tokens").get_data(as_text=True))
    assert "ha preparado para ti el token de API «copias»" in visible(client.get("/home").get_data(as_text=True))
    mine = visible(client.get("/profile/tokens").get_data(as_text=True))
    assert "Tienes un token por recoger: «copias»" in mine and "«Para el script»" in mine
    assert "preparó el token de API" in visible(client.get("/profile/activity").get_data(as_text=True))
    # Lo recoge: ahora se hace el secreto, y se enseña una vez
    client.post(f"/profile/tokens/offers/{offer['id']}/collect", data={"_csrf": csrf})
    page = client.get("/profile/tokens").get_data(as_text=True)
    secret = SECRET.search(page).group(0)
    assert _roots(app, secret).status_code == 200 and not SECRET.search(client.get("/profile/tokens").get_data(as_text=True))
    token, = _tokens(app)
    assert not _waiting(app) and (token["label"], token["scope"], token["expiry_locked"], token["expires_at"]) == ("copias", "write", 1, offer["expires_at"])
    made = last_audit(app, "api_token_created")
    assert (made["username"], made["target"], made["detail"].split()[2:]) == ("ana", "copias", ["owner=ana", "scope=write", f"until={day}", "flow=offer"])
    # Dos veces, no
    client.post(f"/profile/tokens/offers/{offer['id']}/collect", data={"_csrf": csrf})
    assert len(_tokens(app)) == 1 and "ya no está por recoger" in visible(client.get("/profile/tokens").get_data(as_text=True))


def test_nobody_else_picks_it_up(app, admin, ana):
    other, csrf = signed_in(app, "luis")
    _give(admin, owner_kind="person", username="ana")
    offer, = _waiting(app)
    assert "por recoger" not in visible(other.get("/profile/tokens").get_data(as_text=True))
    other.post(f"/profile/tokens/offers/{offer['id']}/collect", data={"_csrf": csrf})
    assert other.post(f"/profile/tokens/offers/{offer['id']}/decline", data={"_csrf": csrf}).status_code == 404
    assert other.post(f"{PAGE}/tokens/offers/{offer['id']}/withdraw", data={"_csrf": csrf}).status_code == 403
    assert other.get(NEW).status_code == 403 and other.post(NEW, data={"_csrf": csrf}).status_code == 403
    assert _waiting(app) == [offer] and not _tokens(app)


def test_the_admin_withdraws_it_and_the_owner_declines_it(app, admin, ana):
    client, csrf = ana
    _give(admin, owner_kind="person", username="ana")
    url = f"{PAGE}/tokens/offers/{_waiting(app)[0]['id']}/withdraw"
    assert "retirado" in admin[0].post(url, data={"_csrf": admin[1]}, headers=JSON).get_json()["message"]
    said = last_audit(app, "api_token_offer_withdrawn")
    assert (said["username"], said["target"]) == ("root", "ana") and detail_pairs(said["detail"]) == {"label": "copias", "owner": "ana", "scope": "read", "reason": "admin"}
    assert "Se retiró el token de API" in visible(client.get("/profile/activity").get_data(as_text=True))
    assert "ya se había recogido o retirado" in admin[0].post(url, data={"_csrf": admin[1]}, headers=JSON).get_json()["message"]
    _give(admin, owner_kind="person", username="ana")
    client.post(f"/profile/tokens/offers/{_waiting(app)[0]['id']}/decline", data={"_csrf": csrf})
    said = last_audit(app, "api_token_offer_withdrawn")
    assert not _waiting(app) and said["username"] == "ana" and detail_pairs(said["detail"])["reason"] == "owner"
    assert "No quisiste el token de API" in visible(client.get("/profile/activity").get_data(as_text=True))


def test_what_nobody_picks_up_goes_away(app, admin, ana):
    client, csrf = ana
    _give(admin, owner_kind="person", username="ana")
    offer, = _waiting(app)
    with app.app_context():
        get_db().execute("UPDATE api_token_offers SET collect_until = ?", (iso_ago(minutes=1),))
        get_db().commit()
    client.post(f"/profile/tokens/offers/{offer['id']}/collect", data={"_csrf": csrf})      # pasó su hora, sin esperar a la tarea
    assert not _tokens(app) and not _waiting(app)
    with app.app_context():
        maintenance.run_task(get_db(), settings(), maintenance.find_task("token_cleanup"))
        assert get_db().execute("SELECT COUNT(*) FROM api_token_offers").fetchone()[0] == 0
    said = last_audit(app, "api_token_offer_withdrawn")
    assert said["username"] == "system" and detail_pairs(said["detail"])["reason"] == "late"


def test_the_policy_rules_when_giving_and_when_picking_up(app, admin, ana):
    client, csrf = ana
    update_settings(app, security={"api_token_max_days": 60, "api_token_max_scope": "read", "api_token_max_per_user": 1})
    for wrong in ({"scope": "write"}, {"scope": "admin"}, {"expires_in": "0"}, {"expires_in": "365"}, {"expires_in": ""}, {"label": ""},
                  {"expires_in": "date"}, {"username": "nadie"}, {"username": ""}):
        got = _give(admin, **{"owner_kind": "person", "username": "ana", "expires_in": "30", **wrong})
        assert got.status_code == 400 and got.get_json()["error"], wrong
    assert not _waiting(app)
    assert _give(admin, owner_kind="person", username="ana", expires_in="30").status_code == 200
    assert "ya tiene por recoger" in _give(admin, owner_kind="person", username="ana", expires_in="30", label="Copias").get_json()["error"]
    # Con el máximo de tokens, sigue por recoger hasta que revoque uno
    with app.app_context():
        user = get_user(app, "ana")
        tokens.create(get_db(), user, label="otro", scope="read", days=30)
    client.post(f"/profile/tokens/offers/{_waiting(app)[0]['id']}/collect", data={"_csrf": csrf})
    assert len(_waiting(app)) == 1 and "revoca uno antes" in visible(client.get("/profile/tokens").get_data(as_text=True)).lower()
    # Apagados los tokens, ni se dan ni se anuncian
    update_settings(app, security={"api_tokens_enabled": False})
    assert _give(admin, owner_kind="person", username="ana").status_code == 403
    assert "ha preparado para ti" not in visible(client.get("/home").get_data(as_text=True))


def test_not_for_a_disabled_account(app, admin):
    user_id = add_user(app, "ana")
    with app.app_context():
        accounts.set_enabled(get_db(), people.get_by_id(get_db(), user_id), None, False)
    assert "desactivada" in _give(admin, owner_kind="person", username="ana").get_json()["error"] and not _waiting(app)
    found = admin[0].post(f"{PAGE}/tokens/people", json={"q": "ana"}, headers={"X-CSRF-Token": admin[1]}).get_json()
    assert found == {"items": [], "more_count": 0}


def test_the_list_of_people(app, admin):
    """Sin escribir nada salen todas las cuentas activas; escribir las filtra. Las de servicio no son personas."""
    add_user(app, "ana", display_name="Ana Gil", email="ana@example.com")
    _give(admin, owner_kind="service", account_label="Copias nocturnas", role="user", scope="read", label="nas")

    def people_found(text):
        return admin[0].post(f"{PAGE}/tokens/people", json={"q": text}, headers={"X-CSRF-Token": admin[1]}).get_json()["items"]

    assert [p["value"] for p in people_found("")] == ["ana", "root"]
    assert people_found("gil") == [{"value": "ana", "label": "Ana Gil", "detail": "ana · ana@example.com", "initials": "AG"}]


# --------------------------------------------------------------------------- cuentas de servicio

def _service(app):
    with app.app_context():
        return dict(people.get_by_username(get_db(), "copias-nocturnas"))


def test_a_new_service_account_with_its_token(app, admin):
    got = _give(admin, owner_kind="service", account_label="Copias nocturnas", role="user", scope="write", label="nas")
    assert got.status_code == 200
    html = got.get_json()["html"]
    secret = SECRET.search(html).group(0)
    assert "Cópialo ahora" in visible(html) and "Copias nocturnas" in visible(html)
    account = _service(app)
    assert (account["source"], account["role"], account["display_name"], account["password_hash"], account["created_by"]) == (
        "service", "user", "Copias nocturnas", None, "root")
    assert detail_pairs(last_audit(app, "user_created")["detail"]) == {"source": "service", "role": "user"}
    made = last_audit(app, "api_token_created")
    assert (made["username"], made["target"], made["target_uid"]) == ("root", "nas", account["uid"])
    assert detail_pairs(made["detail"])["flow"] == "service" and secret not in made["detail"]
    # Trabaja con su token, y lo que hace sale con su nombre
    client = app.test_client()
    assert _roots(app, secret).status_code == 200
    assert client.post("/api/v1/files/home/", json={"folder": "Copias"}, headers=_bearer(secret)).status_code == 201
    assert last_audit(app, "mkdir")["username"] == "copias-nocturnas"
    # Su ficha y las listas la dicen por su nombre; otro token, en la que ya hay
    now = visible(admin[0].get(PAGE).get_data(as_text=True)).split("Quién está conectado")
    assert "0 de personas · 1 de una cuenta de servicio" in now[0] and "Copias nocturnas" in now[1].split("Con qué navegador")[0]
    record = visible(admin[0].get(f"/admin/users/{account['uid']}").get_data(as_text=True))
    assert "Es la cuenta de un programa" in record and "Cuenta de servicio" in record and "Cambiar contraseña" not in record
    assert "Administrador</option>" not in record
    assert "Cuenta de servicio" in visible(admin[0].get("/admin/users/list").get_data(as_text=True))
    again = _give(admin, owner_kind="service", account_uid=account["uid"], label="otro")
    assert SECRET.search(again.get_json()["html"]).group(0) != secret
    fixed = _give(admin, user_uid=account["uid"], label="desde su ficha")
    assert SECRET.search(fixed.get_json()["html"]) and len(_tokens(app)) == 3


def test_what_fails_creates_nothing(app, admin):
    for wrong in ({"account_label": "¡¡!!"}, {"account_label": ""}, {"role": "admin"}, {"role": "nada"}, {"label": ""}, {"scope": "admin"},
                  {"expires_in": "7"}, {"account_label": "root"}, {"account_uid": "no-existe"}):
        got = _give(admin, **{"owner_kind": "service", "account_label": "Copias nocturnas", "role": "user", **wrong})
        assert got.status_code == 400 and got.get_json()["error"], wrong
        if wrong.get("account_label") == "root":          # dice cuál es el usuario que ya existe
            assert "Ya hay una cuenta con el usuario «root»" in got.get_json()["error"]
    with app.app_context():
        assert people.list_all(get_db(), source=people.SERVICE) == [] and not tokens.list_all(get_db())


def test_a_service_account_never_signs_in_nor_administers(app, admin):
    _give(admin, owner_kind="service", account_label="Copias nocturnas", role="user")
    account = _service(app)
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as session:
        csrf = session["_csrf"]
    for password in ("", "x", "copias-nocturnas"):
        client.post("/login", data={"_csrf": csrf, "username": "copias-nocturnas", "password": password})
        assert client.get("/profile").status_code in (302, 401)
    with app.app_context():
        conn = get_db()
        user = people.get_by_id(conn, account["id"])
        with pytest.raises(accounts.AccountError):
            accounts.set_role(conn, user, None, "admin")
        with pytest.raises(accounts.AccountError):
            accounts.set_password(conn, user, None, "Una-contraseña-larga-1")
        with pytest.raises(group_core.GroupError):
            group_core.add_member(conn, next(g for g in group_core.list_all(conn) if g["builtin"]), user)
        with pytest.raises(tokens.TokenError):
            tokens.create(conn, user, label="x", scope="admin", days=30)
        assert people.get_by_id(conn, account["id"])["role"] == "user"


def test_disabling_it_stops_its_tokens(app, admin):
    secret = SECRET.search(_give(admin, owner_kind="service", account_label="Copias nocturnas").get_json()["html"]).group(0)
    admin[0].post(f"/admin/users/{_service(app)['uid']}/status", data={"_csrf": admin[1], "enabled": "0"})
    assert _roots(app, secret).status_code == 401
    assert "desactivada" in _give(admin, user_uid=_service(app)["uid"]).get_json()["error"]


def test_without_javascript(app, admin):
    client, csrf = admin
    page = client.get(NEW).get_data(as_text=True)
    assert "<html" in page and "Nuevo token" in visible(page)
    wrong = client.post(NEW, data={"_csrf": csrf, "owner_kind": "service", "account_label": "Copias nocturnas", "label": ""})
    assert wrong.status_code == 400 and 'value="Copias nocturnas"' in wrong.get_data(as_text=True)
    done = client.post(NEW, data={"_csrf": csrf, "owner_kind": "service", "account_label": "Copias nocturnas", "label": "nas", "expires_in": "0"})
    assert done.status_code == 200 and SECRET.search(done.get_data(as_text=True))


def test_by_the_api(app, admin, ana):
    client, csrf = admin
    head = {"X-CSRF-Token": csrf}

    def post(**data):
        return client.post("/api/v1/admin/tokens", json=data, headers=head)

    offer = post(user="ana", label="copias", days=30, note="Hola")
    assert offer.status_code == 201 and offer.get_json()["offer"]["note"] == "Hola" and "secret" not in offer.get_json()
    listed = client.get("/api/v1/admin/tokens/offers").get_json()["offers"]
    assert [o["label"] for o in listed] == ["copias"] and listed[0]["username"] == "ana"
    url = f"/api/v1/admin/tokens/offers/{listed[0]['id']}"
    assert client.delete(url, headers=head).status_code == 204 and client.delete(url, headers=head).status_code == 404
    made = client.post("/api/v1/admin/users", json={"username": "escaner", "source": "service", "role": "user"}, headers=head)
    assert made.status_code == 201 and made.get_json()["source"] == "service"
    got = post(user="escaner", label="oficina", scope="write")
    assert got.status_code == 201 and _roots(app, got.get_json()["secret"]).status_code == 200
    assert got.get_json()["token"]["expires_at"][:10] == iso_in(days=90)[:10]
    for wrong in ({"label": ""}, {"scope": "admin"}, {"days": 7}, {"days": True}, {"expires_on": "2020-01-01"}, {"expiry_locked": "sí"}):
        assert post(**{"user": "escaner", "label": "x", **wrong}).status_code == 400, wrong
    assert post(user="nadie", label="x").status_code == 404
    assert client.post("/api/v1/admin/users", json={"username": "otra", "source": "service", "role": "admin"}, headers=head).status_code == 400
