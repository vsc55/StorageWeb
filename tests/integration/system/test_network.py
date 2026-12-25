"""Dirección pública, proxy inverso (incluidas cadenas de proxies y subrutas) y diagnóstico de HTTPS."""
import re

import pytest

from storageweb.settings import ConfigError, load_config
from storageweb.web.proxy import TrustedProxyFix
from tests.helpers import PASSWORD, add_user, config_file, get_csrf, settings_form, signed_in
from tests.sso_helpers import ENTRAID_KEY, entraid_auth, entraid_cfg, start_login


PROXY = {"X-Forwarded-For": "203.0.113.7", "X-Forwarded-Proto": "https", "X-Forwarded-Host": "files.example.com"}


# Los campos del proxy, como los envía la página (Red y HTTPS → Proxy y HTTPS)
PROXY_FIELDS = {"proxy_hops": "1", "trusted_proxies": "127.0.0.0/8"}


def _admin(app):
    return signed_in(app, "root", role="admin", csrf_url=None)[0]


@pytest.mark.parametrize("value, expected", [
    ("", ""), ("files.example.com", "https://files.example.com"),
    ("Files.Example.com/", "https://files.example.com"),
    ("files.example.com:8443/archivos/", "https://files.example.com:8443/archivos"),
    ("https://www.example.com/archivos/", "https://www.example.com/archivos"),
    ("http://localhost:8080", "http://localhost:8080"),
])
def test_public_url_normalized(tmp_path, value, expected):
    p = config_file(tmp_path, {"network": {"public_url": value}}, name="c.json")
    assert load_config(p)["network"]["public_url"] == expected


@pytest.mark.parametrize("value", ["files example.com", "ftp://x", "x/?a=1", "https://", "user@host.com",
                                   "-bad-.com"])
def test_public_url_invalid(tmp_path, value):
    p = config_file(tmp_path, {"network": {"public_url": value}}, name="c.json")
    with pytest.raises(ConfigError) as exc:
        load_config(p)
    assert exc.value.field == "network.public_url"


@pytest.mark.parametrize("public, expected", [
    ("https://files.example.com", f"https://files.example.com/auth/{ENTRAID_KEY}/callback"),
    ("https://www.example.com/archivos", f"https://www.example.com/archivos/auth/{ENTRAID_KEY}/callback"),
])
def test_entraid_redirect_uses_public_url(make_app, token_endpoint, public, expected):
    app = make_app({"network": {"public_url": public}, "auth": entraid_auth(**entraid_cfg())})
    _, q = start_login(app.test_client(), token_endpoint)
    assert q["redirect_uri"] == expected


def test_without_public_url_uses_request_host(make_app, token_endpoint):
    app = make_app({"auth": entraid_auth(**entraid_cfg())})
    _, q = start_login(app.test_client(), token_endpoint)
    assert q["redirect_uri"] == f"http://localhost/auth/{ENTRAID_KEY}/callback"


def test_proxy_headers_prefix_and_hops(make_app):
    app = make_app({"server": {"behind_proxy": True}, "network": {"proxy_hops": 2}})
    client = _admin(app)
    headers = {"X-Forwarded-For": "198.51.100.1, 10.0.0.2", "X-Forwarded-Proto": "https, https",
               "X-Forwarded-Host": "files.example.com, files.example.com", "X-Forwarded-Prefix": "/archivos, /archivos"}
    html = client.get("/admin/settings/network", headers=headers, base_url="https://localhost").get_data(as_text=True)
    assert "<code>https://files.example.com/archivos</code>" in html       # esquema, host y subruta del proxy
    assert "<code>198.51.100.1</code>" in html                              # IP real tras dos proxies
    assert 'href="/archivos/admin/users/"' in html                          # las URLs llevan la subruta


def test_network_section_save_and_validate(app):
    from storageweb.web.context import settings

    client = _admin(app)
    token = get_csrf(client, "/admin/settings/network")
    resp = client.post("/admin/settings/network", data={"_csrf": token, "network_public_url": "files example.com", **PROXY_FIELDS})
    html = resp.get_data(as_text=True)
    assert resp.status_code == 400 and 'class="field-error"' in html and "network.public_url" in html
    resp = client.post("/admin/settings/network", data={"_csrf": token, "network_public_url": "files.example.com", **PROXY_FIELDS})
    assert resp.status_code == 302
    with app.test_request_context():
        assert settings()["network"]["public_url"] == "https://files.example.com"
    html = client.get("/admin/settings/network").get_data(as_text=True)
    assert "Estás entrando por localhost" in html and "server_name files.example.com;" in html
    assert 'name="network_public_url" value="files.example.com"' in html             # se muestra sin https://


def test_diagnostics_headers_ignored_without_behind_proxy(app):
    client = _admin(app)
    html = client.get("/admin/settings/network", headers=PROXY).get_data(as_text=True)
    assert "server.behind_proxy está apagado" in html and "<code>203.0.113.7</code>" in html


def test_diagnostics_proxy_bypassed(make_app):
    app = make_app({"server": {"behind_proxy": True, "host": "0.0.0.0"}})
    client = _admin(app)
    html = client.get("/admin/settings/network").get_data(as_text=True)
    assert "no trae X-Forwarded-For" in html and "falsear" in html


def test_diagnostics_all_consistent(make_app):
    app = make_app({"server": {"behind_proxy": True}, "session": {"cookie_secure": True},
                    "network": {"public_url": "https://files.example.com"}})
    add_user(app, "root", role="admin")
    client = app.test_client()
    # La cookie es solo HTTPS: el cliente de pruebas tiene que usar https y las cabeceras del proxy
    token_page = client.get("/login", base_url="https://files.example.com", headers=PROXY)
    assert token_page.status_code == 200
    csrf = re.search(r'name="_csrf" value="([^"]+)"', token_page.get_data(as_text=True)).group(1)
    client.post("/login", data={"_csrf": csrf, "username": "root", "password": PASSWORD},
                base_url="https://files.example.com", headers=PROXY)
    html = client.get("/admin/settings/network", base_url="https://files.example.com", headers=PROXY).get_data(as_text=True)
    assert "coinciden" in html and 'class="fail"' not in html


def test_apache_example_with_the_configured_values(make_app):
    """La página de red genera también el ejemplo de Apache con el nombre, la subruta y el tamaño máximo."""
    app = make_app({"network": {"public_url": "www.example.com/archivos"}, "server": {"max_request_mb": 100}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    html = client.get("/admin/settings/network").get_data(as_text=True)
    assert "<legend>Apache 2.4</legend>" in html and 'id="ex-apache"' in html
    assert "ServerName www.example.com" in html
    assert "ProxyPass        /archivos/ http://" in html and "nocanon" in html
    assert 'RequestHeader set X-Forwarded-Prefix "/archivos"' in html
    assert "LimitRequestBody " in html and "&lt;VirtualHost *:443&gt;" in html
    assert "RewriteRule ^ https://%{SERVER_NAME}%{REQUEST_URI} [R=301,L]" in html



def test_traefik_example_with_a_subpath(make_app):
    """Bajo una subruta, Traefik quita la del cliente y luego stripprefix pone la buena (en ese orden)."""
    app = make_app({"network": {"public_url": "www.example.com/archivos"}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    html = client.get("/admin/settings/network").get_data(as_text=True)
    assert "Host(`www.example.com`) &amp;&amp; PathPrefix(`/archivos`)" in html
    assert "routers.storageweb.middlewares=storageweb-noprefix,storageweb-prefix" in html
    assert "storageweb-prefix.stripprefix.prefixes=/archivos" in html


def test_proxy_examples_never_pass_a_client_prefix(make_app):
    """Sin subruta, los ejemplos quitan la X-Forwarded-Prefix que pudiera mandar el cliente; con subruta, la ponen."""
    app = make_app({"network": {"public_url": "files.example.com"}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    html = client.get("/admin/settings/network").get_data(as_text=True)
    assert 'proxy_set_header X-Forwarded-Prefix "";' in html                  # nginx
    assert "RequestHeader unset X-Forwarded-Prefix" in html                    # Apache
    assert "header_up -X-Forwarded-Prefix" in html                             # Caddy
    assert "customrequestheaders.X-Forwarded-Prefix=" in html                  # Traefik
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in html and "SSLProtocol -all +TLSv1.2 +TLSv1.3" in html
    assert "server_tokens off;" in html and "ServerSignature Off" in html


def test_waitress_passes_the_proxy_headers_to_the_application(make_app):
    """Con un servidor Waitress de verdad: por defecto borra X-Forwarded-* que no vienen de un trusted_proxy, y
    entonces la aplicación veía todo como HTTP y desde la IP del proxy (auditoría, sesiones y bloqueo de IPs
    con la IP del proxy, que además nunca se bloquea por ser local). Detrás de un proxy no debe borrarlas."""
    import urllib.error
    import urllib.request

    from storageweb.cli.server import waitress_options
    from storageweb.web.context import get_db
    from tests.helpers import serve_in_thread

    app = make_app({"server": {"behind_proxy": True}})
    with serve_in_thread(app, **waitress_options(app.config["SW"]["server"])) as port:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/login", data=b"username=x",
                                     headers={"X-Forwarded-For": "203.0.113.7", "X-Forwarded-Proto": "https"})
        with pytest.raises(urllib.error.HTTPError) as err:   # sin token CSRF: 400 y cuenta como infracción
            urllib.request.urlopen(req, timeout=10)
        err.value.close()                                    # lleva la respuesta abierta
        assert err.value.code == 400
    with app.app_context():
        ips = [r["ip"] for r in get_db().execute("SELECT ip FROM ip_offenses")]
    assert ips == ["203.0.113.7"]                            # la del cliente, no la del proxy (127.0.0.1)
    assert waitress_options({**app.config["SW"]["server"], "behind_proxy": False})["clear_untrusted_proxy_headers"]


def test_the_proxy_chain_says_which_address_is_the_users():
    from storageweb.core.network import proxy_chain
    nets = ["127.0.0.0/8", "10.0.0.0/8", "192.168.0.0/16"]
    # Una CDN (10.0.0.5) que no se cuenta: se toma su dirección; con 2 saltos sería la del usuario
    chain = proxy_chain("192.0.2.15, 10.0.0.5", "127.0.0.1", 1, nets)
    assert (chain["taken_ip"], chain["suggested"], chain["real_ip"], chain["fits"]) == ("10.0.0.5", 2, "192.0.2.15", False)
    assert [n["ip"] for n in chain["nodes"]] == ["192.0.2.15", "10.0.0.5", "127.0.0.1"]
    # Alguien de la red local que entra por nginx: no es un proxy, está bien
    assert proxy_chain("192.168.1.20", "127.0.0.1", 1, nets)["fits"]
    # Un salto de más: no hay tantos valores y se toma la de quien conecta (el proxy)
    chain = proxy_chain("192.0.2.15", "127.0.0.1", 2, nets)
    assert (chain["taken_ip"], chain["suggested"], chain["fits"]) == ("127.0.0.1", 1, False)


def test_the_check_tab_draws_the_chain_and_proposes_the_hops(make_app):
    app = make_app({"server": {"behind_proxy": True}, "network": {"proxy_hops": 1}})
    client = _admin(app)
    headers = {"X-Forwarded-For": "192.0.2.15, 10.0.0.5", "X-Forwarded-Proto": "https"}
    html = client.get("/admin/settings/network", headers=headers, base_url="https://localhost").get_data(as_text=True)
    assert "La dirección del usuario es la real" in html and "parece un proxy" in html
    # El camino dibujado (Ahora): la que toma ahora (la del proxy) y la que parece la real (la del usuario)
    now = html[html.index('id="net-now"'):]
    assert "la que se toma ahora" in now and "la real" in now and "<code>192.0.2.15</code>" in now
    assert 'data-set-field="network_proxy_hops" data-set-value="2"' in html and "Contar 2 proxies" in html
    # La dirección del usuario y otra más de esta instalación de pruebas: dos cosas a revisar, en Ahora (la primera
    # pestaña) y en la banda
    assert re.findall(r'data-tab-state="(\w+)" data-tab-note="([^"]*)"', html)[0] == ("warn", "2 para revisar")
    assert 'id="net-band"' in html and "2 cosas que revisar" in html
    assert 'name="network_proxy_hops" value="1"' in html and "10.0.0.0/8" in html and 'name="network_trusted_proxies"' in html


def test_the_hops_are_set_from_the_web_without_restarting(make_app):
    """Proxies encadenados y de confianza se guardan en Red y HTTPS y valen desde la petición siguiente (el filtro de
    cabeceras los toma de apply_process_settings), sin reiniciar."""
    app = make_app({"server": {"behind_proxy": True}})
    client = _admin(app)
    form = settings_form(client, "network")
    headers = {"X-Forwarded-For": "192.0.2.15, 10.0.0.5"}
    form.update({"network_proxy_hops": ["2"], "network_trusted_proxies": ["127.0.0.1, 10.0.0.0/8"]})
    assert client.post("/admin/settings/network", data=form).status_code == 302
    client.get("/home")                                  # la que toma los ajustes nuevos
    html = client.get("/admin/settings/network", headers=headers, base_url="https://localhost").get_data(as_text=True)
    assert "<code>192.0.2.15</code>" in html             # con 2 saltos, la del usuario (no la de la CDN)
    assert 'name="network_proxy_hops" value="2"' in html and "127.0.0.1/32" in html


def test_the_hops_locked_by_config_json(write_config):
    from storageweb import create_app
    path = write_config({"server": {"behind_proxy": True}, "network": {"proxy_hops": 1}})
    app = create_app(str(path))
    client = _admin(app)
    headers = {"X-Forwarded-For": "192.0.2.15, 10.0.0.5"}
    html = client.get("/admin/settings/network", headers=headers, base_url="https://localhost").get_data(as_text=True)
    assert 'name="network_proxy_hops" value="1" min="1" max="10"' not in html or "disabled" in html
    assert 'data-set-field="network_proxy_hops"' not in html and '"proxy_hops": 2' in html   # bloqueado: el trozo de config.json


def test_the_recipe_without_a_proxy(make_app):
    """Sin proxy: qué significa y la receta para ponerlo (el proxy, activarlo con config.json o con Docker, y
    comprobarlo). Los ajustes del proxy no se enseñan y, al guardar el nombre público, se quedan como estaban."""
    app = make_app({"server": {"behind_proxy": False}, "network": {"proxy_hops": 2}})
    client = _admin(app)
    html = client.get("/admin/settings/network").get_data(as_text=True)
    assert "Hoy llegan directos, sin HTTPS" in html and 'name="network_proxy_hops"' not in html and 'name="network_trusted_proxies"' not in html
    assert "Sin proxy:" in html and "Configurar el proxy, paso a paso" in html             # la banda y la pestaña
    assert "Actívalo en StorageWeb" in html and "Compruébalo" in html
    assert 'STORAGEWEB_BEHIND_PROXY: "true"' in html and '"behind_proxy": true' in html
    assert app.config["SW"]["_config_path"] in html                       # el config.json de verdad, con su ruta
    assert "macOS: vuelve a lanzar storageweb serve" in html and "nginx del equipo" in html
    # La receta, en su propia pestaña; desde Proxy y HTTPS, una tarjeta que la abre (el ancla)
    assert "<legend>Configurar el proxy</legend>" in html and 'href="#f-proxy-setup"' in html and 'id="f-proxy-setup"' in html
    assert "Cómo hacerlo" in html and "Sin proxy: también cómo activarlo" in html
    for legend in ("Instalado en el equipo", "Con Docker", "nginx", "Apache 2.4", "Caddy", "Traefik"):
        assert f"<legend>{legend}</legend>" in html, legend
    form = settings_form(client, "network")
    form["network_public_url"] = ["files.example.com"]
    assert client.post("/admin/settings/network", data=form).status_code == 302
    from tests.helpers import stored_settings
    assert stored_settings(app)["network"]["proxy_hops"] == 2               # sin tocar


def test_the_recipe_with_a_proxy_is_only_the_proxy_file(make_app):
    app = make_app({"server": {"behind_proxy": True}})
    html = _admin(app).get("/admin/settings/network").get_data(as_text=True)
    assert "net-settings" in html and "La configuración del proxy, con estos valores" in html
    assert "Actívalo en StorageWeb" not in html and 'id="ex-nginx"' in html and 'id="ex-traefik"' in html



def _forwarded_app():
    seen = {}

    def app(environ, start_response):
        seen.update(addr=environ.get("REMOTE_ADDR"), proto=environ.get("wsgi.url_scheme"),
                    xff=environ.get("HTTP_X_FORWARDED_FOR"))
        start_response("200 OK", [])
        return [b""]
    return app, seen


@pytest.mark.parametrize("peer, trusted", [("127.0.0.1", True), ("10.1.2.3", True), ("::ffff:192.168.1.5", True),
                                           ("::1", True), ("203.0.113.5", False), ("2001:db8::1", False)])
def test_forwarded_headers_only_from_trusted_proxies(peer, trusted):
    inner, seen = _forwarded_app()
    app = TrustedProxyFix(inner, 1, ["127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                     "fc00::/7"])
    environ = {"REMOTE_ADDR": peer, "REQUEST_METHOD": "GET", "PATH_INFO": "/", "SERVER_NAME": "x", "SERVER_PORT": "80",
               "wsgi.url_scheme": "http", "HTTP_X_FORWARDED_FOR": "127.0.0.1", "HTTP_X_FORWARDED_PROTO": "https"}
    app(environ, lambda *a: None)
    if trusted:
        assert seen["addr"] == "127.0.0.1" and seen["proto"] == "https"
    else:   # quien llega directo no puede decir que es el propio servidor
        assert seen["addr"] == peer and seen["proto"] == "http" and seen["xff"] is None


def test_trusted_proxies_are_validated(tmp_path):
    from storageweb.settings.errors import ConfigError
    from storageweb.settings.loader import normalize
    with pytest.raises(ConfigError) as err:
        normalize({"network": {"trusted_proxies": ["no-es-una-red"]}}, tmp_path / "config.json")
    assert err.value.field == "network.trusted_proxies"
