"""Seguridad → Contraseñas: las reglas (longitud, tipos de caracteres, caracteres distintos, nombre de usuario,
palabras prohibidas), la lista propia de contraseñas comunes (subir, descargar, volver a la de serie; web y CLI) y la
consulta de filtraciones (Have I Been Pwned con k-anonimato)."""
from __future__ import annotations

import hashlib
import io

import pytest

from storageweb.core import passwords
from storageweb.httpclient import HTTPFailure
from storageweb.providers import local
from storageweb.settings import ConfigError
from storageweb.settings.loader import normalize
from storageweb.web.context import boot_config
from tests.helpers import (PASSWORD, fake_http, get_csrf, last_audit, run_cli, settings_form, signed_in,
    stored_settings, visible)


def _hibp(monkeypatch, text):
    """Pwned Passwords contesta ``text`` (o, con una excepción, no contesta); devuelve los prefijos pedidos."""
    asked = []

    def answer(method, url, body):
        asked.append(url.rsplit("/", 1)[-1])
        return text if isinstance(text, Exception) else (200, text.encode("ascii"))

    fake_http(monkeypatch, answer)
    return asked


def test_the_rules():
    ok = "caballo-grapa-bateria"
    local.validate_password(ok, require=("lower", "symbol"))
    with pytest.raises(local.PasswordRefused, match="una mayúscula, un número"):
        local.validate_password(ok, require=("upper", "digit", "lower"))
    local.validate_password("Caballo-Grapa-7", require=("lower", "upper", "digit", "symbol"))
    local.validate_password("abcabcabcabc", min_distinct=3, check_common=False)
    with pytest.raises(local.PasswordRefused, match="muy pocos"):
        local.validate_password("abcabcabcabc", min_distinct=4)
    # El nombre de usuario: contenerlo (desde 4 caracteres), y se puede apagar
    with pytest.raises(local.PasswordRefused, match="nombre de usuario"):
        local.validate_password("mi-clave-de-AnaBelen", username="anabelen")
    local.validate_password("mi-clave-de-anabelen", username="anabelen", reject_username=False)
    local.validate_password("una-clave-con-ana-dentro", username="ana")          # 3 letras: solo si es igual
    # Palabras prohibidas: contenerlas, sin distinguir mayúsculas; aunque las comunes estén apagadas
    with pytest.raises(local.PasswordRefused, match="«contoso»"):
        local.validate_password("Contoso-2026-ok", blocklist=("contoso",), check_common=False)
    # Lo que se pide, en una frase
    assert local.describe({"min_length": 12, "require": ("upper", "digit")}) == \
        "Al menos 12 caracteres, con una mayúscula, un número."
    assert local.describe({"min_length": 4}) == "Al menos 10 caracteres."


def test_breach_check_sends_only_a_prefix(monkeypatch):
    password = "caballo-grapa-bateria"
    digest = hashlib.sha1(password.encode()).hexdigest().upper()  # noqa: S324 (lo que pide Have I Been Pwned)
    asked = _hibp(monkeypatch,
                  f"0000000000000000000000000000000000A:3\r\n{digest[5:]}:42\r\nFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF:0")
    with pytest.raises(local.PasswordRefused, match="42 filtraciones"):
        local.validate_password(password, breach_check=True)
    assert asked == [digest[:5]]                                                 # solo los 5 primeros
    local.validate_password(password, breach_check=False)                       # apagado: no pregunta
    assert len(asked) == 1
    _hibp(monkeypatch, "ABC:1")
    local.validate_password(password, breach_check=True)                        # no está
    _hibp(monkeypatch, HTTPFailure("api.pwnedpasswords.com: sin red"))
    local.validate_password(password, breach_check=True)                        # sin servicio: se acepta
    breach = next(r for r in local.checks(password, breach_check=True) if r["key"] == "breach")
    assert breach["ok"] is None and "no ha contestado" in breach["message"]       # y se dice que no se comprobó
    # A la API solo va el prefijo, por su dirección, y con relleno (Add-Padding: el tamaño tampoco dice nada)
    http = fake_http(monkeypatch, lambda method, url, body: (200, b"ABC:1"))
    local.validate_password(password, breach_check=True)
    assert http[0][1] == f"https://api.pwnedpasswords.com/range/{digest[:5]}" and http[0][2] is None
    assert http.headers[0].get("Add-Padding") == "true"
    assert password not in repr(list(http)) + repr(http.headers) and digest[5:] not in repr(list(http))


def test_settings_are_validated(tmp_path):
    def norm(sec):
        return normalize({"security": sec}, tmp_path / "config.json")
    got = norm({"password_require": ["digit", "upper"], "password_reject_words": "Contoso\ncontoso\n madrid ",
                "password_common_urls": "https://ejemplo.es/a.txt\n"})["security"]
    assert got["password_require"] == ["upper", "digit"] and got["password_reject_words"] == ["contoso", "madrid"]
    assert got["password_common_urls"] == ["https://ejemplo.es/a.txt"]
    for sec, field in (({"password_require": ["emoji"]}, "security.password_require"),
                       ({"password_reject_words": ["abc"]}, "security.password_reject_words"),
                       ({"password_common_urls": ["http://ejemplo.es/a.txt"]}, "security.password_common_urls"),
                       ({"password_min_distinct": 0}, "security.password_min_distinct")):
        with pytest.raises(ConfigError) as exc:
            norm(sec)
        assert exc.value.field == field


def test_own_list(tmp_path):
    assert not passwords.status(tmp_path)["own"]
    with pytest.raises(passwords.PasswordListError):
        passwords.install(tmp_path, ["corta\notra\n"], "prueba")                  # nada de 10 o más
    count = passwords.install(tmp_path, ["# comentario\nNuestraClave2026\nnuestraclave2026\ncorta\n"], "prueba")
    state = passwords.status(tmp_path)
    assert count == 1 and state["own"] and state["count"] == 1 and state["source"] == "prueba" and state["updated_at"]
    rules = local.rules({"security": {}, "data_dir": str(tmp_path)})
    with pytest.raises(local.PasswordRefused, match="más comunes"):
        local.validate_password("NuestraClave2026", **rules)
    local.validate_password("password1234", **rules)                    # la de serie ya no se usa
    passwords.install(tmp_path, ["otra-clave-nueva\n"], "prueba")       # cambia el fichero: se vuelve a leer
    local.validate_password("NuestraClave2026", **rules)
    assert passwords.reset(tmp_path) and not passwords.reset(tmp_path)
    with pytest.raises(local.PasswordRefused, match="más comunes"):
        local.validate_password("password1234", **local.rules({"security": {}, "data_dir": str(tmp_path)}))


def test_download(tmp_path, monkeypatch):
    with pytest.raises(passwords.PasswordListError, match="https"):
        passwords.download(tmp_path, ["http://ejemplo.es/lista.txt"])
    got = {"https://a/1.txt": b"primera-clave-1\n", "https://a/2.txt": "segunda-contraseña\n".encode()}
    fake_http(monkeypatch, lambda method, url, body: (200, got[url]) if url in got else
              (302, b"", {"Location": "https://otro.example.com/lista.txt"}))
    assert passwords.download(tmp_path, list(got)) == 2
    assert passwords.status(tmp_path)["source"] == "https://a/1.txt https://a/2.txt"
    # Las dos juntas: una contraseña de cada fuente se rechaza
    rules = local.rules({"security": {}, "data_dir": str(tmp_path)})
    for word in ("primera-clave-1", "segunda-contraseña"):
        with pytest.raises(local.PasswordRefused, match="más comunes"):
            local.validate_password(word, **rules)
    # Una dirección que redirige no se sigue: se dice adónde lleva, y la lista que había se queda como estaba
    with pytest.raises(passwords.PasswordListError, match="HTTP 302 → https://otro.example.com/lista.txt"):
        passwords.download(tmp_path, ["https://a/movida.txt"])
    assert passwords.status(tmp_path)["source"] == "https://a/1.txt https://a/2.txt"
    with pytest.raises(local.PasswordRefused, match="más comunes"):
        local.validate_password("primera-clave-1", **rules)
    monkeypatch.setattr(passwords, "MAX_BYTES", 10)
    with pytest.raises(passwords.PasswordListError, match="MB"):
        passwords.upload(tmp_path, b"x" * 11, "grande.txt")
    with pytest.raises(passwords.PasswordListError, match="MB"):
        passwords.download(tmp_path, ["https://a/1.txt", "https://a/2.txt"])


def test_the_page_tabs_and_band(admin):
    """Cuatro pestañas (Reglas, Rechazadas, Filtraciones, Probar) en un solo formulario con la barra de guardar; la
    banda, verde con las comunes (las filtraciones apagadas, de serie, se dicen en gris y su pestaña lleva el punto
    «info») y naranja sin ellas; el probador no es parte del formulario (form= de ninguno: ni se guarda ni cuenta como
    cambio)."""
    client, _token = admin
    html = client.get("/admin/settings/passwords").get_data(as_text=True)
    page = visible(html)
    for tab in ("Reglas", "Rechazadas", "Filtraciones", "Probar"):
        assert f"<legend>{tab}</legend>" in html
    assert html.count("data-save-bar") == 1 and 'class="status-bar is-ok" id="password-band"' in html
    assert "Contraseñas en orden" in page and "las filtraciones conocidas no se miran" in page
    assert 'data-tab-state="info" data-tab-state-text="Las filtraciones conocidas están apagadas"' in html
    for name in ("test_password", "test_username"):
        assert f'name="{name}" form="password-tester"' in html
    # Probar: «Las reglas de ahora», ya en la página (sin JavaScript también), esperando; la apagada, en gris
    assert "Las reglas de ahora" in page and html.count('<li class="is-wait"') >= 3 and '<li class="is-off"' in html
    # Encendidas: verde, sin punto
    data = settings_form(client, "passwords")
    data.update({"security_password_reject_breached": ["on"], "security_password_reject_words": ["contoso\nmadrid"]})
    assert client.post("/admin/settings/passwords", data=data).status_code == 302
    html = client.get("/admin/settings/passwords").get_data(as_text=True)
    assert 'class="status-bar is-ok" id="password-band"' in html and "data-tab-state=" not in html
    assert "Todas las defensas encendidas" in visible(html) and "2 palabras prohibidas" in visible(html)
    # Sin las comunes: naranja, y el punto en Rechazadas
    data = settings_form(client, "passwords")
    data.pop("security_password_reject_common", None)
    assert client.post("/admin/settings/passwords", data=data).status_code == 302
    html = client.get("/admin/settings/passwords").get_data(as_text=True)
    assert 'class="status-bar is-warn" id="password-band"' in html and "Se aceptan las contraseñas comunes" in visible(html)
    assert 'data-tab-state="warn" data-tab-state-text="Se aceptan las contraseñas comunes"' in html


def test_the_list_actions_answer_in_place(app, admin):
    """Las acciones de la lista de comunes no recargan la página: a JavaScript le contestan JSON con el aviso (la
    página renueva la tarjeta y la banda); sin él, aviso y vuelta a la página."""
    client, token = admin
    h = {"Accept": "application/json", "X-CSRF-Token": token}
    got = client.post("/admin/settings/passwords/list/upload", headers=h, content_type="multipart/form-data",
                      data={"file": (io.BytesIO(b"Mi-Clave-De-Empresa1\n"), "lista.txt")}).get_json()
    assert got["ok"] is True and "1 contraseñas" in got["message"]
    html = client.get("/admin/settings/passwords").get_data(as_text=True)
    assert "Actualizada el" in visible(html) and 'formaction="/admin/settings/passwords/list/reset"' in html
    got = client.post("/admin/settings/passwords/list/reset", headers=h).get_json()
    assert got["ok"] is True and "vuelve a usar" in got["message"]
    with app.app_context():
        assert not passwords.status(boot_config()["data_dir"])["own"]
    # Sin JavaScript: el aviso, de vuelta en la página (en su tarjeta)
    response = client.post("/admin/settings/passwords/list/reset", data={"_csrf": token})
    assert response.status_code == 302 and response.headers["Location"].endswith("/admin/settings/passwords#common-list")


def test_the_page(app, admin, monkeypatch):
    client, token = admin
    page = visible(client.get("/admin/settings/passwords").get_data(as_text=True))
    assert "La que viene con StorageWeb, de SecLists." in page and "Volver a la lista predeterminada" not in page
    assert "Solo con el botón: no se descarga sola." in page             # la tarea, de serie nunca
    assert 'name="security_password_reject_common"' not in client.get("/admin/settings/auth").get_data(as_text=True)
    data = settings_form(client, "passwords")
    data.update({"security_password_require": ["upper", "digit"], "security_password_reject_words": ["Contoso"],
                 "security_password_min_distinct": ["6"], "security_password_reject_breached": ["on"]})
    assert client.post("/admin/settings/passwords", data=data).status_code == 302
    sec = stored_settings(app)["security"]
    assert sec["password_require"] == ["upper", "digit"] and sec["password_reject_words"] == ["contoso"]
    assert sec["password_min_distinct"] == 6 and sec["password_reject_breached"] is True
    # Lo que se pide se dice al poner una contraseña
    _hibp(monkeypatch, "")
    ana, _ = signed_in(app, "ana", csrf_url=None)
    assert "con una mayúscula, un número" in ana.get("/profile/security").get_data(as_text=True)
    t = get_csrf(ana, "/profile/security")
    page = ana.post("/profile/password", data={"_csrf": t, "current_password": PASSWORD,
                                               "new_password": "Contoso-clave-9", "repeat_password": "Contoso-clave-9"},
                    follow_redirects=True).get_data(as_text=True)
    assert "«contoso»" in page
    # Subir una lista, y volver a la de serie
    response = client.post("/admin/settings/passwords/list/upload", content_type="multipart/form-data",
                           data={"_csrf": token, "file": (io.BytesIO(b"Mi-Clave-De-Empresa1\n"), "lista.txt")},
                           follow_redirects=True)
    assert "1 contraseñas" in response.get_data(as_text=True)
    with app.app_context():
        assert passwords.status(boot_config()["data_dir"])["own"]
    assert "Volver a la lista predeterminada" in client.get("/admin/settings/passwords").get_data(as_text=True)
    t = get_csrf(ana, "/profile/security")
    page = ana.post("/profile/password", data={"_csrf": t, "current_password": PASSWORD,
                                               "new_password": "Mi-Clave-De-Empresa1",
                                               "repeat_password": "Mi-Clave-De-Empresa1"},
                    follow_redirects=True).get_data(as_text=True)
    assert "más comunes" in page
    client.post("/admin/settings/passwords/list/reset", data={"_csrf": token})
    with app.app_context():
        assert not passwords.status(boot_config()["data_dir"])["own"]
    # Descargar ahora: la tarea «Lista de contraseñas comunes» (sin JavaScript, «Ejecutar ahora», que vuelve aquí),
    # de las direcciones guardadas; en la auditoría, de dónde y cuántas
    fake_http(monkeypatch, lambda method, url, body: (200, b"descargada-clave-1\n"))
    response = client.post("/admin/settings/maintenance/run",
                           data={"_csrf": token, "task": "common_passwords", "page_key": "passwords"})
    assert response.status_code == 302 and response.headers["Location"].endswith("/admin/settings/passwords")
    with app.app_context():
        state = passwords.status(boot_config()["data_dir"])
    assert state["own"] and state["count"] == 1 and state["sources"][0]["host"] == "raw.githubusercontent.com"
    row = last_audit(app, "common_passwords_updated")
    assert row["detail"] == "source=download count=1" and row["target"].endswith(".txt")
    page = visible(client.get("/admin/settings/passwords").get_data(as_text=True))
    assert "Propia" in page and "Actualizada el" in page and "raw.githubusercontent.com" in page


def test_the_cli(write_config, tmp_path):
    cfg = write_config()
    own_list = tmp_path / "lista.txt"
    own_list.write_text("clave-de-la-casa-1\n", encoding="utf-8")

    def run(*args):
        return run_cli(cfg, *args, ok=True).stdout
    assert "La lista que viene con StorageWeb" in run("common-passwords")
    assert "1 contraseñas" in run("common-passwords", "--file", str(own_list))
    assert "Lista propia" in run("common-passwords")
    assert "Se vuelve a usar" in run("common-passwords", "--reset")


def test_the_tester(app, admin, monkeypatch):
    client, token = admin
    h = {"X-CSRF-Token": token}
    got = client.post("/admin/settings/passwords/check", data={"test_password": "qwertyuiop", "test_username": "ana"},
                      headers=h).get_json()
    by_key = {c["key"]: c for c in got["checks"]}
    assert not got["ok"] and "Se rechazaría: no cumple 1 regla" in got["summary"]
    assert by_key["length"]["ok"] and by_key["username"]["ok"] and by_key["common"]["ok"] is False
    # Las apagadas se ven, en gris (las filtraciones, de serie); cada una con su pestaña y el ancla de su campo
    assert by_key["breach"]["state"] == "off" and by_key["breach"]["tab"] == "Filtraciones"
    assert by_key["length"]["state"] == "ok" and by_key["common"]["state"] == "bad"
    assert by_key["length"]["anchor"] == "f-security-password_min_length" and by_key["common"]["tab"] == "Rechazadas"
    # Sin contraseña: las reglas de ahora, todas esperando (sin veredicto)
    got = client.post("/admin/settings/passwords/check", data={"test_password": ""}, headers=h).get_json()
    assert got["pending"] and {c["state"] for c in got["checks"]} == {"wait", "off"} and got["summary"] == ""
    # Con la regla del usuario y sin escribir de quién sería: espera
    got = client.post("/admin/settings/passwords/check", data={"test_password": "caballo-grapa-bateria"}, headers=h)
    assert {c["key"]: c for c in got.get_json()["checks"]}["username"]["state"] == "wait"
    got = client.post("/admin/settings/passwords/check", data={"test_password": "caballo-grapa-bateria"}, headers=h)
    assert got.get_json()["ok"] and got.get_json()["summary"] == "Se aceptaría."
    # Con las filtraciones: sin servicio, «sin comprobar», y no cuenta como fallo
    from tests.helpers import update_settings
    update_settings(app, security={"password_reject_breached": True, "password_require": ["upper"]})
    _hibp(monkeypatch, HTTPFailure("api.pwnedpasswords.com: sin red"))
    got = client.post("/admin/settings/passwords/check", data={"test_password": "Caballo-grapa-bateria"},
                      headers=h).get_json()
    by_key = {c["key"]: c for c in got["checks"]}
    assert got["ok"] and by_key["breach"]["ok"] is None and "no ha contestado" in by_key["breach"]["message"]
    assert by_key["require"]["label"] == "Con una mayúscula"
    # Solo administradores, y solo desde la página (CSRF)
    assert client.post("/admin/settings/passwords/check", data={"test_password": "x"}).status_code in (400, 403)
    luis, _ = signed_in(app, "luis", csrf_url=None)
    assert luis.post("/admin/settings/passwords/check", data={"test_password": "x"},
                     headers={"X-CSRF-Token": get_csrf(luis, "/profile/security")}).status_code == 403



def test_the_tester_uses_the_page(app, admin, monkeypatch):
    """Con el formulario de la página (``use_form_rules=1``), sus reglas aunque no estén guardadas; mal escritas, el error
    de la validación; nunca guarda nada."""
    client, token = admin
    h = {"X-CSRF-Token": token}
    _hibp(monkeypatch, "")
    page = settings_form(client, "passwords")
    page.update({"security_password_reject_breached": ["on"], "security_password_require": ["upper"], "use_form_rules": ["1"],
                 "test_password": ["caballo-grapa-bateria"]})
    got = client.post("/admin/settings/passwords/check", data=page, headers=h).get_json()
    keys = [c["key"] for c in got["checks"]]
    assert "breach" in keys and "require" in keys and not got["ok"]
    assert stored_settings(app).get("security", {}).get("password_reject_breached") is not True     # no se ha guardado
    page["security_password_reject_words"] = ["abc"]                                                 # demasiado corta
    got = client.post("/admin/settings/passwords/check", data=page, headers=h).get_json()
    assert not got["ok"] and "demasiado corta" in got["summary"]



def test_password_min_length(make_app):
    with pytest.raises(local.PasswordRefused, match="al menos 14"):
        local.validate_password("caballo-grapa", **local.rules({"security": {"password_min_length": 14,
                                                                            "password_reject_common": True}}))
    with pytest.raises(local.PasswordRefused, match="al menos 10"):
        local.validate_password("corta-ya", min_length=4)                    # por debajo de 10, nunca
    app = make_app({"security": {"password_min_length": 20}})
    client, _ = signed_in(app, "ana", csrf_url=None)
    page = client.get("/profile/security").get_data(as_text=True)
    assert 'minlength="20"' in page and 'minlength="10"' not in page
    token = get_csrf(client, "/profile/security")
    resp = client.post("/profile/password", data={"_csrf": token, "current_password": PASSWORD,
                                                  "new_password": "caballo-grapa-1", "repeat_password": "caballo-grapa-1"},
                       follow_redirects=True)
    assert "al menos 20" in resp.get_data(as_text=True)
