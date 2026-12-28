"""Secretos cifrados en la base de datos (``settings.secretbox``): web, arranque, config.json, copias y CLI."""
import json
import os
import re

import pytest

from storageweb import create_app
from storageweb.core import backups
from storageweb.core.backups import archive
from storageweb.settings import load_config, secretbox
from storageweb.web.context import boot_config, get_db, settings
from tests.helpers import L, cli_env, get_csrf, run_cli, signed_in, store_settings, stored_settings
from tests.sso_helpers import entraid_item

TOKEN = "prometheus-token-1234567890"


# --------------------------------------------------------------------------- el cifrado en sí

def test_encrypt_decrypt_and_documents():
    key, other = secretbox.parse_key(secretbox.generate_key()), secretbox.parse_key(secretbox.generate_key())
    sealed = secretbox.encrypt(key, "s3cr3to")
    assert sealed.startswith("enc:v1:") and "s3cr3to" not in sealed
    assert secretbox.encrypt(key, "s3cr3to") != sealed                       # nonce distinto cada vez
    assert secretbox.decrypt(key, sealed) == "s3cr3to"
    assert secretbox.decrypt(key, "en claro") == "en claro"                  # los de antes del cifrado
    with pytest.raises(secretbox.SecretError):
        secretbox.decrypt(other, sealed)
    with pytest.raises(secretbox.SecretError):
        secretbox.decrypt(None, sealed)
    with pytest.raises(secretbox.SecretError):
        secretbox.parse_key("corta")
    # El secreto de cada proveedor de la lista OAuth2 / OIDC (un Entra ID aquí) se cifra dentro de la lista
    doc = {"app_name": "X", "auth": {"oidc": {"providers": [entraid_item(client_secret="abc", client_id="c1")]}},
           "metrics": {"token": TOKEN},
           "storage": {"locations": [{"uid": L("nas"), "label": "nas", "type": "smb", "host": "nas", "share": "d", "username": "u",
                                      "password": "clave-smb"}]}}
    sealed_doc = secretbox.encrypt_doc(key, doc)
    entraid = sealed_doc["auth"]["oidc"]["providers"][0]
    assert entraid["client_id"] == "c1" and entraid["label"] == "Entra ID" and sealed_doc["app_name"] == "X"
    for value in (entraid["client_secret"], sealed_doc["metrics"]["token"],
                  sealed_doc["storage"]["locations"][0]["password"]):
        assert value.startswith("enc:v1:")
    assert sealed_doc["storage"]["locations"][0]["username"] == "u"
    assert secretbox.decrypt_doc(key, sealed_doc) == doc
    assert doc["auth"]["oidc"]["providers"][0]["client_secret"] == "abc"            # el original, sin tocar
    assert secretbox.decrypt_doc(other, sealed_doc, lenient=True)["metrics"]["token"] == ""   # no rompe nada


def test_key_from_file_or_environment(tmp_path):
    key = secretbox.load_key(tmp_path)
    path = tmp_path / "encryption.key"
    assert path.exists() and secretbox.load_key(tmp_path) == key            # se crea una vez
    if os.name != "nt":
        assert oct(path.stat().st_mode & 0o777) == "0o600"
    env_key = secretbox.generate_key()
    assert secretbox.load_key(tmp_path, {secretbox.ENV: env_key}) == secretbox.parse_key(env_key)
    assert secretbox.load_key(tmp_path / "otro", {}, create=False) is None


# --------------------------------------------------------------------------- en la aplicación

def _raw(app):
    return stored_settings(app)


def test_secrets_saved_from_the_web_are_encrypted(make_app):
    app = make_app()
    admin, _ = signed_in(app, "root", role="admin", csrf_url=None)
    form = {"_csrf": get_csrf(admin, "/admin/settings/monitoring"), "maintenance_audit_keep_days": "0",
            "backup_interval_hours": "0", "maintenance_backup_keep_count": "7", "maintenance_offsite_keep_count": "14", "metrics_enabled": "on", "metrics_token": TOKEN,
            "metrics_allowed_networks": ""}
    admin.post("/admin/settings/monitoring", data=form)
    stored = _raw(app)["metrics"]["token"]
    assert stored.startswith("enc:v1:") and TOKEN not in json.dumps(_raw(app))
    with app.app_context():
        assert settings()["metrics"]["token"] == TOKEN                     # la aplicación lo ve en claro
    assert admin.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200
    admin.post("/admin/settings/monitoring", data={**form, "metrics_token": ""})   # vacío = se conserva
    with app.app_context():
        assert settings()["metrics"]["token"] == TOKEN


def test_encrypted_secret_in_config_json(write_config, tmp_path):
    path = write_config()
    key = secretbox.load_key(tmp_path / "data")
    cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg["metrics"] = {"enabled": True, "token": secretbox.encrypt(key, TOKEN)}
    path.write_text(json.dumps(cfg), encoding="utf-8")
    assert load_config(path, environ={})["metrics"]["token"] == TOKEN       # la CLI
    app = create_app(str(path))
    with app.app_context():
        assert settings()["metrics"]["token"] == TOKEN                     # y el servicio
    (tmp_path / "data" / "encryption.key").write_text(secretbox.generate_key(), encoding="utf-8")
    with pytest.raises(Exception, match="config.json"):
        create_app(str(path))                                               # otra clave: error claro


def test_backup_carries_the_key_and_another_server_re_encrypts(make_app, tmp_path):
    first = make_app()
    admin, _ = signed_in(first, "root", role="admin", csrf_url=None)
    form = {"_csrf": get_csrf(admin, "/admin/settings/monitoring"), "maintenance_audit_keep_days": "0",
            "backup_interval_hours": "0", "maintenance_backup_keep_count": "7", "maintenance_offsite_keep_count": "14", "metrics_enabled": "on", "metrics_token": TOKEN,
            "metrics_allowed_networks": ""}
    admin.post("/admin/settings/monitoring", data=form)
    with first.app_context():
        made = backups.create_backup(boot_config(), by_hand=True)
    import tarfile
    with tarfile.open(made) as tar:
        assert "encryption.key" in tar.getnames()

    other_dir = tmp_path / "otro"
    other_dir.mkdir()
    (other_dir / "config.json").write_text(json.dumps({"data_dir": "data", "default_locale": "es",
                                                       "session": {"cookie_secure": False}}), encoding="utf-8")
    second = create_app(str(other_dir / "config.json"))                     # otro servidor, con su propia clave
    with second.app_context():
        archive.restore_online(boot_config(), made)
        second.extensions["storageweb.runtime"]._rev = None
        assert settings()["metrics"]["token"] == TOKEN                     # se lee con la clave de este
    assert secretbox.load_key(other_dir / "data") != secretbox.load_key(tmp_path / "data")


def test_cli_encrypt_and_rotate(write_config, tmp_path, make_app):
    path = write_config()
    env = cli_env(**{secretbox.ENV: None})             # la clave, la del fichero de data_dir

    def cli(*args):
        return run_cli(path, *args, env=env, ok=True).stdout

    sealed = cli("secret-encrypt", "--value", "clave-de-ubicacion").strip().splitlines()[-1]
    key = secretbox.load_key(tmp_path / "data")
    assert secretbox.decrypt(key, sealed) == "clave-de-ubicacion"
    app = create_app(str(path))
    store_settings(app, secretbox.encrypt_doc(key, {"metrics": {"token": TOKEN}}))
    out = cli("encryption-key-rotate")
    assert "1" in out and "secret-encrypt" in out
    new_key = secretbox.load_key(tmp_path / "data")
    assert new_key != key
    stored = stored_settings(app)["metrics"]["token"]
    assert secretbox.decrypt(new_key, stored) == TOKEN


def test_a_new_key_reaches_every_secret(app, logged, home):
    """Al cambiar la clave no queda nada cifrado con la de antes, esté en la tabla que esté: ni los ajustes, ni las
    semillas de la verificación en dos pasos, ni la dirección de los enlaces (su dueño la puede volver a copiar)."""
    from storageweb.core import links, mfa
    from storageweb.core.people import get_by_username
    client, token = logged
    old = app.extensions["storageweb.runtime"].encryption_key
    store_settings(app, secretbox.encrypt_doc(old, {"metrics": {"token": TOKEN},
                                                    "permissions": {"user": {"share_links": True}}}))
    app.extensions["storageweb.runtime"]._rev = None
    (home / "a.txt").write_text("a")
    url = client.post("/links", data={"address": "home", "path": "a.txt"},
                      headers={"X-CSRF-Token": token, "Accept": "application/json"}).get_json()["url"]
    new = secretbox.parse_key(secretbox.generate_key())
    with app.app_context():
        conn = get_db()
        mfa.enroll_begin(conn, old, get_by_username(conn, "ana"), "StorageWeb")
        assert secretbox.rekey(conn, old, new) >= 3
        link = links.get_by_token(conn, url.rsplit("/s/", 1)[1])
        assert links.token_of(link, new) == url.rsplit("/s/", 1)[1] and links.token_of(link, old) == ""
        found = 0
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            for row in conn.execute(f'SELECT * FROM "{table}"').fetchall():
                for sealed in re.findall(r"enc:v1:[A-Za-z0-9+/=_-]+", " ".join(str(v) for v in tuple(row))):
                    assert secretbox.decrypt(new, sealed), table
                    found += 1
        assert found >= 3
