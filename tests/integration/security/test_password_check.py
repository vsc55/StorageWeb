"""Contraseñas comunes (security.password_reject_common): la regla, la lista que viaja con StorageWeb y los tres sitios donde
se pone una contraseña (alta y cambio del administrador, Mi perfil, la CLI)."""
from __future__ import annotations

import subprocess
import sys

import pytest

from storageweb.providers import local
from tests.helpers import PASSWORD, ROOT, cli_env, run_cli, signed_in


@pytest.mark.parametrize("password, why", [
    ("1234567890", "más comunes"), ("Password123", "más comunes"), ("QWERTYUIOP", "más comunes"),
    ("contraseña", "más comunes"), ("aaaaaaaaaaaa", "muy pocos"), ("abababababab", "muy pocos"),
    ("anabelen2020", "nombre de usuario"),
])
def test_rejected(password, why):
    with pytest.raises(local.PasswordRefused, match=why):
        local.validate_password(password, username="AnaBelen2020")


def test_accepted_and_the_switch():
    local.validate_password(PASSWORD, username="ana")                      # la de los tests
    local.validate_password("caballo-grapa-bateria", username="ana")
    local.validate_password("1234567890", check_common=False)              # apagado: solo la longitud
    with pytest.raises(local.PasswordRefused, match="al menos"):
        local.validate_password("corta", check_common=False)


def test_the_shipped_list():
    words = local.common_passwords()
    assert len(words) > 10_000 and all(len(w) >= local.MIN_PASSWORD_LENGTH and w == w.lower() for w in words)
    assert "password123" in words and not any(w.startswith("#") for w in words)
    res = subprocess.run([sys.executable, "tools/common_passwords.py", "--check"], cwd=ROOT, env=cli_env(),
                         capture_output=True, text=True, encoding="utf-8")
    assert res.returncode == 0, res.stdout                                 # nadie la tocó a mano


def test_admin_my_profile_and_the_switch(app, admin, make_app):
    client, token = admin
    page = client.post("/admin/users/new", data={"_csrf": token, "username": "luis", "password": "qwertyuiop",
                                                 "source": "local", "role": "user"}, follow_redirects=True)
    assert "de las más comunes" in page.get_data(as_text=True)
    page = client.post("/admin/users/new", data={"_csrf": token, "username": "luis", "password": "caballo-grapa-77",
                                                 "source": "local", "role": "user"}, follow_redirects=True)
    assert "creado" in page.get_data(as_text=True)

    ana, t = signed_in(app, "ana", csrf_url="/profile/security")
    page = ana.post("/profile/password", data={"_csrf": t, "current_password": PASSWORD, "new_password": "1q2w3e4r5t",
                                               "repeat_password": "1q2w3e4r5t"}, follow_redirects=True)
    assert "de las más comunes" in page.get_data(as_text=True)

    off = make_app({"security": {"password_reject_common": False}})       # la misma base de datos: otra cuenta
    ana, t = signed_in(off, "eva", csrf_url="/profile/security")
    page = ana.post("/profile/password", data={"_csrf": t, "current_password": PASSWORD, "new_password": "1q2w3e4r5t",
                                               "repeat_password": "1q2w3e4r5t"}, follow_redirects=True)
    assert "Contraseña cambiada" in page.get_data(as_text=True)


def test_the_cli_follows_the_setting(cli, write_config):
    res = cli("user-create", "ana", "--password", "password123", ok=False)
    assert res.returncode != 0 and "más comunes" in res.stderr
    cli("user-create", "ana", "--password", "contraseña-larga")
    res = cli("user-password", "ana", "--password", "ana", ok=False)
    assert res.returncode != 0
    # Apagado en config.json: la CLI lo respeta
    cfg = write_config({"security": {"password_reject_common": False}})
    run_cli(cfg, "user-password", "ana", "--password", "password123", ok=True)


def test_the_task_downloads_the_list_again(make_app, monkeypatch):
    """La tarea «Lista de contraseñas comunes»: de serie nunca (sale a internet y cambia la de serie por la
    descargada); a mano, la vuelve a descargar, lo apunta en la auditoría y dice si cambió (sin contar la cabecera,
    que lleva la fecha)."""
    from storageweb.core import maintenance
    from storageweb.web.context import get_db, settings
    from tests.helpers import fake_http, last_audit
    fake_http(monkeypatch, lambda method, url, body: (200, b"contrasena-uno\ncontrasena-dos\n"))
    app = make_app({"security": {"password_common_urls": ["https://ejemplo.com/lista.txt"]}})
    task = maintenance.find_task("common_passwords")
    with app.test_request_context():
        cfg = settings()
        assert task.available(cfg) and task.hours(cfg) == 0                 # de serie, nunca
        run = maintenance.run_task(get_db(), cfg, task)
        again = maintenance.run_task(get_db(), cfg, task)
    first = {f["key"]: f["value"] for f in run.figures}
    assert first == {"count": 2, "changed": 1} and not run.error
    assert {f["key"]: f["value"] for f in again.figures}["changed"] == 0     # la misma lista
    row = last_audit(app, "common_passwords_updated")
    assert row["detail"] == "source=auto count=2" and row["username"] == "system" and row["target"] == "lista.txt"
    assert run.total == 2 and run.done == 2                                  # un paso por fichero y el de instalarla
    off = make_app({"security": {"password_reject_common": False}})
    with off.test_request_context():
        assert not task.available(settings())                                # sin la comprobación, no tiene sentido
