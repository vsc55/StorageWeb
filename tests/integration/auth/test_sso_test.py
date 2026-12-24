"""Seguridad → Inicio de sesión → Probar SSO: una entrada de prueba con un proveedor (SSO) que vuelve a la
pestaña con lo que pasaría, sin abrir sesión ni crear la cuenta (``accounts.test_sso``)."""
import re
from urllib.parse import parse_qs, urlparse

from storageweb.web.context import get_db
from tests.helpers import add_user, signed_in, visible
from tests.sso_helpers import ENTRAID_KEY

URL = "/admin/settings/auth"


def _start(client, token, token_endpoint, method=ENTRAID_KEY, fresh=True):
    data = {"_csrf": token, "method": method, **({"fresh": "1"} if fresh else {})}
    resp = client.post(f"{URL}/test-sso", data=data)
    assert resp.status_code == 302 and resp.location.startswith("https://login.microsoftonline.com/")
    q = {k: v[0] for k, v in parse_qs(urlparse(resp.location).query).items()}
    token_endpoint.nonce = q["nonce"]
    return q


def _back(client, q):
    return client.get(f"/auth/{ENTRAID_KEY}/callback?code=codigo&state={q['state']}")


def _result(client, q) -> str:
    """La vuelta del proveedor → la página de la ventana (avisa a la de StorageWeb y se cierra) → sin ella, la pestaña
    con el resultado (su data-full): su HTML."""
    done = _back(client, q)
    assert done.status_code == 302 and "/admin/settings/auth/test-sso/" in done.location
    page = client.get(done.location).get_data(as_text=True)
    full = re.search(r'data-full="([^"]+)"', page).group(1).replace("&amp;", "&")
    assert full.startswith(f"{URL}?test_id=") and full.endswith("#p-test-sso")
    return visible(client.get(full).get_data(as_text=True))


def _audit(app):
    with app.app_context():
        return get_db().execute("SELECT username, target, detail FROM audit_log WHERE action = 'login_tested' "
                                "ORDER BY id DESC").fetchone()


def test_a_test_sign_in_does_not_sign_in_nor_create(entraid_app, token_endpoint):
    app = entraid_app(enabled=False)                         # apagado: se prueba antes de encenderlo
    client, token = signed_in(app, "root", role="admin", csrf_url=URL)
    q = _start(client, token, token_endpoint)
    html = _result(client, q)
    with app.app_context():
        from storageweb.core import people
        assert people.get_by_username(get_db(), "juan@contoso.com") is None      # nada creado
    assert "juan@contoso.com entraría" in html and "Aún no existe: se crearía al entrar" in html
    assert "está desactivado: hoy no entraría" in html and "Claims · " in html and "Cambiaría al entrar" in html
    # La sesión sigue siendo la del administrador
    assert client.get("/admin/users/list").status_code == 200
    row = _audit(app)
    assert (row["username"], row["target"], row["detail"]) == ("root", "juan@contoso.com", f"method={ENTRAID_KEY} flow=sso result=ok")


def test_what_would_not_sign_in(entraid_app, token_endpoint):
    app = entraid_app(allowed_groups=["solo-estos"])
    client, token = signed_in(app, "root", role="admin", csrf_url=URL)
    q = _start(client, token, token_endpoint)
    html = _result(client, q)
    assert "No entraría" in html
    assert _audit(app)["detail"].startswith(f"method={ENTRAID_KEY} flow=sso result=failed reason=")
    assert not _audit(app)["detail"].endswith(":ok")


def test_a_name_of_another_way_is_a_conflict(entraid_app, token_endpoint):
    app = entraid_app()
    add_user(app, "juan@contoso.com")                     # local, con el mismo nombre
    client, token = signed_in(app, "root", role="admin", csrf_url=URL)
    q = _start(client, token, token_endpoint)
    html = _result(client, q)
    assert "juan@contoso.com no entraría" in html and "nunca se vincula sola" in html
    assert _audit(app)["detail"] == f"method={ENTRAID_KEY} flow=sso result=failed reason=conflict"


def test_results_are_only_of_who_tested(entraid_app, token_endpoint):
    app = entraid_app()
    client, token = signed_in(app, "root", role="admin", csrf_url=URL)
    q = _start(client, token, token_endpoint)
    tid = _back(client, q).location.split("/test-sso/")[1].split("/")[0]
    got = client.get(f"{URL}/test-sso/{tid}").get_json()                 # lo que pide la página al volver la ventana
    assert "juan@contoso.com entraría" in visible(got["html"])
    other, _token = signed_in(app, "otra", role="admin", csrf_url=URL)
    assert other.get(f"{URL}/test-sso/{tid}").status_code == 404
    assert "juan@contoso.com entraría" not in visible(other.get(f"{URL}?test_id={tid}").get_data(as_text=True))


def test_only_admins_and_only_sso_ways(entraid_app, token_endpoint):
    app = entraid_app()
    client, token = signed_in(app, "ana", csrf_url="/f/home/")
    assert client.post(f"{URL}/test-sso", data={"_csrf": token, "method": ENTRAID_KEY}).status_code in (302, 403)
    assert client.get("/admin/users/list").status_code == 403
    admin, token = signed_in(app, "root", role="admin", csrf_url=URL)
    resp = admin.post(f"{URL}/test-sso", data={"_csrf": token, "method": "local"})
    assert resp.status_code == 302 and resp.location.endswith("#p-test-sso")
    assert "no se puede probar con su proveedor" in admin.get(URL).get_data(as_text=True)


def test_the_test_waits_on_the_server_not_in_the_cookie(entraid_app, token_endpoint):
    """La página de detrás sigue haciendo peticiones mientras la ventana está en el proveedor, y sus respuestas
    devolvían la cookie de la sesión sin la prueba («La sesión de inicio expiró»): la prueba espera en el servidor."""
    app = entraid_app()
    client, token = signed_in(app, "root", role="admin", csrf_url=URL)
    q = _start(client, token, token_endpoint)
    with client.session_transaction() as sess:
        assert "sso" not in sess
    assert "juan@contoso.com entraría" in _result(client, q)
    # Otra cuenta con la vuelta de esa prueba: nada
    other, token2 = signed_in(app, "otra", role="admin", csrf_url=URL)
    q = _start(client, token, token_endpoint)
    resp = other.get(f"/auth/{ENTRAID_KEY}/callback?code=codigo&state={q['state']}")
    assert "/test-sso/" not in (resp.location or "")
