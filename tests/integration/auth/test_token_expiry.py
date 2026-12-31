"""Cambiar cuándo caduca un token de API (*Sesiones y tokens → Tokens → Caducidad* y la API): solo uno que vale, nunca más allá
de la política, y fijada si se pide: su dueño conserva la fecha al rotarlo."""
from datetime import timedelta

import pytest

from storageweb.clock import iso_ago, iso_in, local_today, parse_iso, zone_of
from storageweb.core import connect, tokens
from storageweb.core.audit.details import detail_pairs
from storageweb.web.context import get_db, runtime, settings
from tests.helpers import U, add_user, api_token, get_user, last_audit, signed_in, update_settings, visible

PAGE = "/admin/settings/sessions"
JSON = {"Accept": "application/json"}
CHANGED = "api_token_expiry_changed"


def _token(app, label="copias"):
    with app.app_context():
        return next(t for t in tokens.list_all(get_db()) if t["label"] == label)


def _change(admin, token, **data):
    client, csrf = admin
    return client.post(f"{PAGE}/tokens/{token['id']}/expiry", data={"_csrf": csrf, **data}, headers=JSON)


def _day(app, at) -> str:
    with app.app_context():
        return parse_iso(at).astimezone(zone_of(settings())).date().isoformat()


def _today(app, **delta) -> str:
    with app.app_context():
        return (local_today(settings()) + timedelta(**delta)).isoformat()


@pytest.fixture
def ana(app):
    return add_user(app, "ana")


def test_an_admin_changes_when_it_expires(app, admin):
    mine, _csrf = signed_in(app, "ana")
    ana = get_user(app, "ana")["id"]
    plain = api_token(app, "ana", name="copias")
    token = _token(app)
    form = visible(admin[0].get(f"{PAGE}/tokens/{token['id']}/expiry?fragment=form").get_data(as_text=True))
    assert "Cambiar la caducidad" in form and "copias" in form and "Su dueño no puede cambiarla" in form and "<html" not in form
    page = visible(admin[0].get(f"{PAGE}/tokens/{token['id']}/expiry").get_data(as_text=True))       # sin JavaScript, su página
    assert "<html" in page and 'aria-current="page" title="Sesiones y tokens"' in page
    # En una fecha: vale hasta que acaba ese día
    day = _today(app, days=5)
    got = _change(admin, token, expires_in="date", expires_on=day, note=" Solo  esta semana ")
    assert got.status_code == 200 and got.get_json()["ok"]
    assert _day(app, _token(app)["expires_at"]) == day and not _token(app)["expiry_locked"]
    entry = last_audit(app, CHANGED)
    said = detail_pairs(entry["detail"])
    assert (entry["username"], entry["target"], entry["target_uid"]) == ("root", "ana", U(ana))
    assert (said["label"], said["to"], said["note"]) == ("copias", day, "Solo esta semana") and "locked" not in said
    # Un plazo desde hoy, y nunca
    _change(admin, _token(app), expires_in="365")
    assert _day(app, _token(app)["expires_at"]) == _day(app, iso_in(days=365))
    _change(admin, _token(app), expires_in="0")
    assert _token(app)["expires_at"] is None and detail_pairs(last_audit(app, CHANGED)["detail"])["to"] == "never"
    assert app.test_client().get("/api/v1/roots", headers={"Authorization": f"Bearer {plain}"}).status_code == 200    # el mismo secreto
    # Su ficha lo cuenta, y su dueño lo ve en su actividad
    record = visible(admin[0].get(f"{PAGE}/tokens/{token['id']}").get_data(as_text=True))
    assert "Caducidad cambiada: nunca" in record and "«Solo esta semana»" in record
    assert "Un administrador cambió cuándo caduca tu token de API" in visible(mine.get("/profile/activity").get_data(as_text=True))
    # Nada que cambiar: ni aviso de cambio ni otra entrada
    before = last_audit(app, CHANGED)["id"]
    assert "No ha cambiado nada" in _change(admin, _token(app), expires_in="keep").get_json()["message"]
    assert last_audit(app, CHANGED)["id"] == before


def test_extending_it_adds_to_the_date_it_has(app, admin, ana):
    """El desplegable de la fila: suma los días a su fecha, sin tocar si está fijada, y nunca más de lo permitido. A uno que no caduca
    le pone fecha, contada desde hoy."""
    api_token(app, "ana", name="copias")
    _change(admin, _token(app), expires_in="30", expiry_locked="1")
    before = _token(app)["expires_at"]
    got = _change(admin, _token(app), extend="90")
    after = _token(app)
    assert parse_iso(after["expires_at"]) - parse_iso(before) == timedelta(days=90) and after["expiry_locked"]
    assert "copias" in got.get_json()["message"]
    assert detail_pairs(last_audit(app, CHANGED)["detail"])["to"] == _day(app, after["expires_at"])
    page = admin[0].get(f"{PAGE}?tab=tokens").get_data(as_text=True)
    assert [f'name="extend" value="{days}"' in page for days in (30, 90, 365, 0)] == [True] * 4
    # Con un máximo de 180 días desde que se creó, solo cabe lo que no lo pasa
    update_settings(app, security={"api_token_max_days": 180})
    assert _change(admin, _token(app), extend="90").status_code == 400 and _change(admin, _token(app), extend="0").status_code == 400
    page = admin[0].get(f"{PAGE}?tab=tokens").get_data(as_text=True)
    assert [f'name="extend" value="{days}"' in page for days in (30, 90, 365, 0)] == [True, False, False, False]
    update_settings(app, security={"api_token_max_days": 0})
    # Nunca, también de un clic; a uno que ya no caduca no se le ofrece
    assert "ya no caduca" in _change(admin, _token(app), extend="0").get_json()["message"]
    assert _token(app)["expires_at"] is None and detail_pairs(last_audit(app, CHANGED)["detail"])["to"] == "never"
    assert _change(admin, _token(app), extend="0").status_code == 400
    page = admin[0].get(f"{PAGE}?tab=tokens").get_data(as_text=True)
    assert [f'name="extend" value="{days}"' in page for days in (30, 90, 365, 0)] == [True, True, True, False]
    assert "Ponerle caducidad" in page and "En 30 días" in page and "días más" not in page
    assert _change(admin, _token(app), extend="30").status_code == 200
    assert _token(app)["expires_at"][:10] == iso_in(days=30)[:10]


@pytest.mark.parametrize("data", [{"expires_in": "date", "expires_on": "2020-01-01"}, {"expires_in": "date"},
                                  {"expires_in": "date", "expires_on": "mañana"}, {"expires_in": "7"}])
def test_what_is_not_a_valid_expiry_changes_nothing(app, admin, ana, data):
    api_token(app, "ana", name="copias")
    token = _token(app)
    got = _change(admin, token, expiry_locked="1", **data)
    assert got.status_code == 400 and got.get_json()["error"]
    after = _token(app)
    assert (after["expires_at"], after["expiry_locked"]) == (token["expires_at"], 0) and last_audit(app, CHANGED) is None


def test_never_past_the_longest_a_token_can_last(app, admin, ana):
    api_token(app, "ana", name="copias")
    with app.app_context():
        get_db().execute("UPDATE api_tokens SET created_at = ?", (iso_ago(days=40),))
        get_db().commit()
    update_settings(app, security={"api_token_max_days": 60})
    token = _token(app)
    with app.app_context():
        assert tokens.expiry_days(token, 60) == []                              # le quedan 20 días: ni 30, ni 90, ni nunca
    assert _change(admin, token, expires_in="365").status_code == 400
    assert _change(admin, token, expires_in="0").status_code == 400
    late = _change(admin, token, expires_in="date", expires_on=_today(app, days=22))
    assert late.status_code == 400 and "como mucho" in late.get_json()["error"]
    assert _change(admin, token, expires_in="date", expires_on=_today(app, days=20)).status_code == 200


def test_an_ended_token_does_not_come_back(app, admin, ana):
    plain = api_token(app, "ana", name="copias")
    token = _token(app)
    with app.app_context():
        get_db().execute("UPDATE api_tokens SET expires_at = ?", (iso_ago(days=1),))
        get_db().commit()
    assert _change(admin, token, expires_in="90").status_code == 400
    assert admin[0].get(f"{PAGE}/tokens/{token['id']}/expiry").status_code == 404
    assert app.test_client().get("/api/v1/roots", headers={"Authorization": f"Bearer {plain}"}).status_code == 401
    with app.app_context():
        tokens.revoke(get_db(), token)
    assert _change(admin, token, expires_in="90").status_code == 400


def test_the_owner_keeps_the_date_an_admin_set(app, admin):
    """Al rotarlo, uno sin fijar empieza otra vez el plazo; uno fijado, no: tampoco al reutilizarlo una aplicación."""
    mine, csrf = signed_in(app, "ana")
    api_token(app, "ana", name="copias")
    day = _today(app, days=5)
    _change(admin, _token(app), expires_in="date", expires_on=day, expiry_locked="1")
    assert _token(app)["expiry_locked"] == 1 and detail_pairs(last_audit(app, CHANGED)["detail"])["locked"] == "yes"
    assert "La fijó un administrador" in visible(admin[0].get(f"{PAGE}?tab=tokens").get_data(as_text=True))
    assert "fijada por un administrador" in visible(mine.get("/profile/tokens").get_data(as_text=True))
    old = _token(app)
    mine.post(f"/profile/tokens/{old['id']}/rotate", data={"_csrf": csrf})
    new = _token(app)
    assert new["id"] != old["id"] and (new["expires_at"], new["expiry_locked"]) == (old["expires_at"], 1)
    with app.app_context():
        user = get_user(app, "ana")
        _plain, again = tokens.rotate(get_db(), user, new)
        assert tokens.days_left(get_db(), again) in (5, 6)
    # Sin fijar, vuelve a empezar
    _change(admin, _token(app), expires_in="keep")
    assert not _token(app)["expiry_locked"]
    mine.post(f"/profile/tokens/{_token(app)['id']}/rotate", data={"_csrf": csrf})
    assert _day(app, _token(app)["expires_at"]) != day


def test_connecting_again_keeps_it_too(app, ana):
    """El que sustituye al de la cuenta del equipo conserva la caducidad fijada, y la aplicación recibe los días de verdad."""
    with app.app_context():
        conn, user = get_db(), get_user(app, "ana")
        connect.desktop_token(conn, runtime().encryption_key, user, "vscode", "PC", proof="uno")
        old = tokens.list_all(conn)[0]
        tokens.change_expiry(conn, old, settings(), on=local_today(settings()) + timedelta(days=3), locked=True)
        _plain, _label, days, replaced = connect.desktop_token(conn, runtime().encryption_key, user, "vscode", "PC",
                                                                proof="uno")
        new = tokens.list_all(conn)[0]
        assert replaced and days in (3, 4) and new["expiry_locked"] == 1
        assert new["expires_at"] == tokens.get_by_id(conn, old["id"])["expires_at"]


def test_only_an_admin(app):
    mine, csrf = signed_in(app, "ana")
    api_token(app, "ana", name="copias")
    url = f"{PAGE}/tokens/{_token(app)['id']}/expiry"
    assert mine.get(url).status_code == 403 and mine.post(url, data={"_csrf": csrf, "expires_in": "0"}).status_code == 403


def test_by_the_api(app, admin, ana):
    api_token(app, "ana", name="copias")
    client, csrf = admin
    url, day = f"/api/v1/admin/tokens/{_token(app)['id']}", _today(app, days=9)

    def patch(**data):
        return client.patch(url, json=data, headers={"X-CSRF-Token": csrf})

    got = patch(expires_on=day, expiry_locked=True, note="Prueba")
    assert got.status_code == 200 and got.get_json()["expiry_locked"] is True and _day(app, got.get_json()["expires_at"]) == day
    assert detail_pairs(last_audit(app, CHANGED)["detail"])["note"] == "Prueba"
    assert patch(days=0).get_json()["expires_at"] is None and _token(app)["expiry_locked"] == 1   # lo que no se manda se queda
    for wrong in ({"days": 7}, {"days": True}, {"days": "30"}, {"expires_on": "2020-01-01"}, {"expires_on": "nunca"}, {"expiry_locked": "sí"}):
        assert patch(**wrong).status_code == 400, wrong
    assert client.patch("/api/v1/admin/tokens/999", json={"days": 30}, headers={"X-CSRF-Token": csrf}).status_code == 404
