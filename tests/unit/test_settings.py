
import pytest

from storageweb.settings import ConfigError, ensure_secret_key, load_config, mask_secrets
from tests.helpers import L, config_file


def _cfg(tmp_path, data):
    p = config_file(tmp_path, data)
    return p


def test_defaults_without_file(tmp_path):
    cfg = load_config(tmp_path / "no-existe.json")
    assert cfg["default_locale"] == "es"
    assert cfg["server"]["port"] == 8080
    assert cfg["auth"]["local"]["enabled"] is True
    assert cfg["auth"]["entraid"]["provider"] == "oauth2"


def test_relative_paths_resolved_from_config_dir(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"data_dir": "datos",
                                      "storage": {"home_template": "h/{username}",
                                                  "shares": [{"name": "s", "path": "comp"}]}}))
    assert cfg["data_dir"] == str(tmp_path / "datos")
    assert cfg["database"] == str(tmp_path / "datos" / "storageweb.db")
    assert cfg["storage"]["home_template"].startswith(str(tmp_path))
    assert cfg["storage"]["home_template"].endswith("{username}")
    assert cfg["storage"]["shares"][0]["path"] == str(tmp_path / "comp")


def test_share_defaults_and_lowercase(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"storage": {"shares": [
        {"name": "Equipo", "path": "x", "users": ["Ana"], "groups": ["RRHH"]}]}}))
    share = cfg["storage"]["shares"][0]
    assert share["label"] == "Equipo" and share["read_only"] is False
    assert share["users"] == ["ana"] and share["groups"] == ["rrhh"]


@pytest.mark.parametrize("shares", [
    [{"name": "con espacio", "path": "x"}],
    [{"name": "home", "path": "x"}],
    [{"name": "a", "path": "x"}, {"name": "A", "path": "y"}],
    [{"name": "sinpath"}],
])
def test_invalid_shares(tmp_path, shares):
    with pytest.raises(ConfigError):
        load_config(_cfg(tmp_path, {"storage": {"shares": shares}}))


def test_tables_are_configurable(tmp_path):
    """tables (Tablas y listas): las opciones de «Por página» (una lista o un texto con comas, sin repetir y en
    orden) y la de serie."""
    assert load_config(_cfg(tmp_path, {}))["tables"] == {"page_sizes": [10, 25, 50, 100, 250, 500], "per_page": 25}
    got = load_config(_cfg(tmp_path, {"tables": {"page_sizes": "50, 5 15,5", "per_page": 15}}))["tables"]
    assert got == {"page_sizes": [5, 15, 50], "per_page": 15}


@pytest.mark.parametrize("tables, field", [
    ({"page_sizes": []}, "tables.page_sizes"), ({"page_sizes": [0]}, "tables.page_sizes"),
    ({"page_sizes": [1001]}, "tables.page_sizes"), ({"page_sizes": ["muchos"]}, "tables.page_sizes"),
    ({"page_sizes": list(range(1, 14))}, "tables.page_sizes"),
    ({"per_page": 0}, "tables.per_page"), ({"per_page": 1001}, "tables.per_page"), ({"per_page": "x"}, "tables.per_page"),
    ({"per_page": 30}, "tables.per_page"),                    # no es una de las opciones
])
def test_tables_invalid(tmp_path, tables, field):
    with pytest.raises(ConfigError) as err:
        load_config(_cfg(tmp_path, {"tables": tables}))
    assert err.value.field == field


S3 = {"uid": L("s3"), "label": "s3", "type": "s3", "bucket": "b", "secret_key": "SECRETO"}


@pytest.mark.parametrize("storage, match", [
    ({"locations": [{"uid": L("x"), "label": "x", "type": "gopher"}]}, "tipo"),
    # Se identifican por un uid (un UUID), también en config.json: un nombre no vale; y necesitan su etiqueta
    ({"locations": [{"name": "nas", "label": "NAS", "type": "s3", "bucket": "b"}]}, "UUID"),
    ({"locations": [{"uid": "nas", "label": "NAS", "type": "s3", "bucket": "b"}]}, "UUID"),
    ({"locations": [{"uid": L("x"), "type": "s3", "bucket": "b"}]}, "etiqueta"),
    ({"locations": [{"uid": L("x"), "label": "x", "type": "s3"}]}, "bucket"),
    ({"locations": [{"uid": L("x"), "label": "x", "type": "smb", "server": "s"}]}, "share"),
    ({"locations": [S3, S3]}, "repetido"),
    ({"locations": [{**S3, "endpoint_url": "minio:9000"}]}, "https://"),
    ({"locations": [S3], "home_location": L("otra")}, "home_location"),
    ({"locations": [S3], "shares": [{"name": "d", "location": L("otra"), "path": "d"}]}, "no existe"),
    ({"locations": [S3], "shares": [{"name": "d", "location": L("s3"), "path": "../fuera"}]}, "relativa"),
    ({"locations": [S3], "home_location": L("s3"), "home_location_template": "C:/homes/{username}"}, "relativa"),
    ({"locations": [S3], "home_location": L("s3"), "home_location_template": "homes"}, "username"),
])
def test_invalid_locations(tmp_path, storage, match):
    with pytest.raises(ConfigError, match=match):
        load_config(_cfg(tmp_path, {"storage": storage}))


def test_locations_normalized_and_masked(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"storage": {
        "locations": [S3, {"uid": L("nas"), "label": "nas", "type": "smb", "server": "nas", "share": "f", "path": "\\a\\b\\",
                           "password": "CLAVE"}],
        "home_location": L("nas"), "home_location_template": "/homes/{username}/",
        "shares": [{"name": "d", "location": L("s3"), "path": "/docs/"}, {"name": "l", "path": "local"}]}}))
    st = cfg["storage"]
    assert st["locations"][1]["path"] == "a/b" and st["locations"][1]["port"] == 445
    assert st["home_location_template"] == "homes/{username}"
    assert st["shares"][0]["path"] == "docs" and st["shares"][1]["location"] == ""
    masked = str(mask_secrets(cfg))
    assert "SECRETO" not in masked and "CLAVE" not in masked


def test_home_template_requires_placeholder(tmp_path):
    with pytest.raises(ConfigError):
        load_config(_cfg(tmp_path, {"storage": {"home_template": "/srv/homes"}}))


def test_invalid_json(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{no json", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)


def test_entra_requires_credentials(tmp_path):
    with pytest.raises(ConfigError, match="client_secret"):
        load_config(_cfg(tmp_path, {"auth": {"entraid": {"enabled": True, "tenant_id": "t",
                                                       "client_id": "c"}}}))


def test_entra_oauth2_custom_endpoints_without_tenant(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"auth": {"entraid": {
        "enabled": True, "client_id": "c", "client_secret": "s",
        "authorize_url": "https://idp/auth", "token_url": "https://idp/token", "issuer": "https://idp"}}}))
    assert cfg["auth"]["entraid"]["enabled"]


def test_entra_msal_requires_tenant(tmp_path):
    with pytest.raises(ConfigError, match="tenant_id"):
        load_config(_cfg(tmp_path, {"auth": {"entraid": {
            "enabled": True, "provider": "msal", "client_id": "c", "client_secret": "s",
            "authorize_url": "https://idp/auth", "token_url": "https://idp/token", "issuer": "https://idp"}}}))


def test_entra_invalid_provider(tmp_path):
    with pytest.raises(ConfigError, match="provider"):
        load_config(_cfg(tmp_path, {"auth": {"entraid": {"provider": "saml"}}}))


def test_secret_key_generated_once(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"data_dir": "d"}))
    key1 = ensure_secret_key(cfg)
    key2 = ensure_secret_key(cfg)
    assert key1 == key2 and len(key1) == 64
    assert (tmp_path / "d" / "secret_key").read_text().strip() == key1


def test_secret_key_from_config(tmp_path):
    key = "fija-" + "0" * 32
    cfg = load_config(_cfg(tmp_path, {"secret_key": key}))
    assert ensure_secret_key(cfg) == key


def test_file_wins_over_web_settings(tmp_path):
    """config.json gana sobre los ajustes web campo a campo; lo que no fija lo deciden la web o los predeterminados."""
    p = _cfg(tmp_path, {"app_name": "Fichero", "auth": {"entraid": {"role_mappings": {"G1": "admin"}}}})
    cfg = load_config(p, overrides={"app_name": "Web", "storage": {"shares": []}, "default_locale": "es",
                                    "auth": {"entraid": {"role_mappings": {}, "client_id": "web"}},
                                    "server": {"port": 1}})
    assert cfg["app_name"] == "Fichero"
    assert cfg["auth"]["entraid"]["role_mappings"] == {"G1": "admin"}
    assert cfg["default_locale"] == "es" and cfg["auth"]["entraid"]["client_id"] == "web"
    assert cfg["server"]["port"] == 8080                       # server no es editable desde la web


@pytest.mark.parametrize("entra", [
    {"default_role": "Super User!"},             # la clave de un rol propio: minúsculas, números, - y _
    {"role_mappings": {"g": "Root Admin"}},
    {"role_mappings": ["no", "dict"]},
    {"timeout_seconds": 0},
])
def test_invalid_entra_roles(tmp_path, entra):
    with pytest.raises(ConfigError):
        load_config(_cfg(tmp_path, {"auth": {"entraid": entra}}))


def test_role_mapping_keys_keep_their_case_and_lose_surrounding_spaces(tmp_path):
    """Se guardan como se escribieron (se comparan sin mayúsculas al entrar), sin espacios, tabuladores, espacios duros
    ni caracteres invisibles en los extremos (lo que se cuela al copiar de un portal)."""
    raw = {"  StorageWeb.Admin\t": "admin", "\u200bStorageWeb.User\u00a0 ": "user", "\ufeff11111111-aaaa": "none"}
    cfg = load_config(_cfg(tmp_path, {"auth": {"entraid": {"role_mappings": raw}}}))
    assert cfg["auth"]["entraid"]["role_mappings"] == {"StorageWeb.Admin": "admin", "StorageWeb.User": "user",
                                                     "11111111-aaaa": "none"}


@pytest.mark.parametrize("mappings, message", [
    ({"StorageWeb.User": "user", "storageweb.user ": "admin"}, "son el mismo"),   # solo cambian las mayúsculas
    ({" \u200b ": "admin"}, "no tiene grupo"),                                      # nada más que espacios
])
def test_role_mapping_keys_that_collide_or_are_empty_are_refused(tmp_path, mappings, message):
    with pytest.raises(ConfigError, match=message) as err:
        load_config(_cfg(tmp_path, {"auth": {"entraid": {"role_mappings": mappings}}}))
    assert err.value.field == "auth.entraid.role_mappings"


def test_at_least_one_login_method(tmp_path):
    with pytest.raises(ConfigError, match="al menos un"):
        load_config(_cfg(tmp_path, {"auth": {"local": {"enabled": False}}}))


def test_permissions_normalized(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"permissions": {"user": {"delete": 1, "otro": True}}}))
    # Los permisos no indicados toman el valor por defecto; las claves desconocidas se ignoran
    assert cfg["permissions"]["user"] == {"upload": True, "download": True, "mkdir": True,
                                          "rename": False, "delete": True, "edit": False, "share": False,
                                          "trash": False, "quarantine": False}


def test_default_user_permissions(tmp_path):
    perms = load_config(tmp_path / "nada.json")["permissions"]["user"]
    assert perms["upload"] and perms["download"] and not perms["delete"] and not perms["rename"]


def test_mask_secrets(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"auth": {"entraid": {"client_secret": "s3cr3t"}}}))
    assert mask_secrets(cfg)["auth"]["entraid"]["client_secret"] == "********"
    assert cfg["auth"]["entraid"]["client_secret"] == "s3cr3t"


def test_environment_wins_over_everything(tmp_path):
    p = _cfg(tmp_path, {"app_name": "Fichero", "server": {"port": 9000}})
    env = {"STORAGEWEB_APP_NAME": "Entorno", "STORAGEWEB_PORT": "7000", "STORAGEWEB_AUTH__ENTRAID__SCOPES": "a, b",
           "STORAGEWEB_SECURITY__IPBAN_ENABLED": "false", "STORAGEWEB_STORAGE__SHARES": '[{"name": "x", "path": "/x"}]',
           "STORAGEWEB_LANG": "es", "STORAGEWEB_CONFIG": "no-cuenta"}
    cfg = load_config(p, overrides={"app_name": "Web"}, environ=env)
    assert cfg["app_name"] == "Entorno" and cfg["server"]["port"] == 7000
    assert cfg["auth"]["entraid"]["scopes"] == ["a", "b"] and cfg["security"]["ipban_enabled"] is False
    assert [s["name"] for s in cfg["storage"]["shares"]] == ["x"]


@pytest.mark.parametrize("name, value", [("STORAGEWEB_SERVER__PORT", "mucho"),
                                         ("STORAGEWEB_SECURITY__API_TOKENS", "quizá"),
                                         ("STORAGEWEB_STORAGE__SHARES", "[roto")])
def test_invalid_environment_values(tmp_path, name, value):
    with pytest.raises(ConfigError, match=name):
        load_config(tmp_path / "nada.json", environ={name: value})


def test_env_names():
    from storageweb.settings import env_name, setting_paths

    assert env_name("auth.entraid.client_id") == "STORAGEWEB_AUTH__ENTRAID__CLIENT_ID"
    assert env_name("app_name") == "STORAGEWEB_APP_NAME"
    paths = setting_paths()
    assert "storage.shares" in paths and "auth.entraid.role_mappings" in paths and "auth.entraid" not in paths


def test_diff_and_paths_helpers():
    from storageweb.settings import diff_overrides, drop_path, leaf_paths

    base = {"app_name": "A", "auth": {"entraid": {"tenant_id": "t", "role_mappings": {"g": "admin"}}}}
    new = {"app_name": "A", "auth": {"entraid": {"tenant_id": "x", "role_mappings": {}}}}
    diff = diff_overrides(base, new)
    assert diff == {"auth": {"entraid": {"tenant_id": "x", "role_mappings": {}}}}
    assert leaf_paths(diff) == {"auth.entraid.tenant_id", "auth.entraid.role_mappings"}
    assert drop_path(diff, "auth.entraid.tenant_id") == {"auth": {"entraid": {"role_mappings": {}}}}
    assert drop_path({"auth": {"entraid": {"tenant_id": "x"}}}, "auth.entraid.tenant_id") == {}


def test_runtime_saves_only_differences_from_defaults(tmp_path, db_conn):
    from storageweb.settings import RuntimeSettings, read_config_file, runtime_view

    p = _cfg(tmp_path, {"app_name": "Fichero"})
    rt = RuntimeSettings(*read_config_file(p))
    view = runtime_view(rt.current(db_conn))
    view["security"]["lockout_minutes"] = 42
    view["app_name"] = "Intento"                      # bloqueado por config.json: no se guarda
    assert rt.save(db_conn, view, "root") == {"security": {"lockout_minutes": 42}}
    assert rt.current(db_conn)["app_name"] == "Fichero"
    assert rt.origins(db_conn) == {"security.lockout_minutes": "web", "app_name": "file"}
    assert rt.modified_paths(db_conn) == {"security.lockout_minutes", "app_name"}
    rt.reset_path(db_conn, "security.lockout_minutes", "root")     # vuelve al predeterminado
    assert rt.overrides(db_conn) == {} and rt.current(db_conn)["security"]["lockout_minutes"] == 15
    with pytest.raises(ConfigError, match="config.json"):
        rt.reset_path(db_conn, "app_name", "root")


def test_runtime_locks_and_strict_save(tmp_path, db_conn):
    from storageweb.settings import RuntimeSettings, read_config_file, runtime_view

    p = _cfg(tmp_path, {"storage": {"shares": []}})
    rt = RuntimeSettings(*read_config_file(p), env_cfg={"auth": {"entraid": {"client_id": "env"}}})
    # Las carpetas de config.json no bloquean la lista: se bloquea cada una (su «origin»; ver test_entities)
    assert rt.locked() == {"auth.entraid.client_id": "env"}
    assert rt.lock_of("storage.shares") is None and rt.lock_of("auth.entraid.client_id") == "env"
    assert rt.lock_of("auth.entraid.tenant_id") is None
    view = runtime_view(rt.current(db_conn))
    view["auth"]["entraid"]["client_id"] = "otro"
    with pytest.raises(ConfigError, match="STORAGEWEB_AUTH__ENTRAID__CLIENT_ID"):
        rt.save(db_conn, view, "root", strict=True)
    rt.save(db_conn, view, "root")                     # sin strict, el campo bloqueado se ignora
    assert rt.current(db_conn)["auth"]["entraid"]["client_id"] == "env" and rt.overrides(db_conn) == {}


@pytest.mark.parametrize("key", ["corta", "x" * 31])
def test_a_short_secret_key_is_refused(tmp_path, key):
    """Con una clave corta se podrían adivinar y falsificar las cookies de sesión: al menos 32 caracteres, venga de
    config.json o del fichero ``<data_dir>/secret_key``."""
    with pytest.raises(ConfigError) as err:
        load_config(_cfg(tmp_path, {"secret_key": key}))
    assert err.value.field == "secret_key"
    assert load_config(_cfg(tmp_path, {"secret_key": "x" * 32}))["secret_key"] == "x" * 32
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "secret_key").write_text(key, encoding="utf-8")
    with pytest.raises(ConfigError):
        ensure_secret_key({"data_dir": str(tmp_path / "data")})


@pytest.mark.parametrize("session, ok", [({"max_hours": 0}, True), ({"max_hours": 8760}, True),
                                         ({"max_hours": -1}, False), ({"max_hours": 8761}, False),
                                         ({"lifetime_hours": 0}, False), ({"lifetime_hours": "x"}, False)])
def test_session_durations_are_checked(tmp_path, session, ok):
    if ok:
        assert load_config(_cfg(tmp_path, {"session": session}))["session"]["max_hours"] == session["max_hours"]
    else:
        with pytest.raises(ConfigError):
            load_config(_cfg(tmp_path, {"session": session}))


@pytest.mark.parametrize("tenant", ["organizations", "common", "Organizations"])
def test_strip_domain_needs_a_single_tenant(tmp_path, tenant):
    """Con varias organizaciones, «juan@otra.com» y «juan@contoso.com» serían la misma cuenta «juan»."""
    with pytest.raises(ConfigError) as err:
        load_config(_cfg(tmp_path, {"auth": {"entraid": {"tenant_id": tenant, "strip_domain": True}}}))
    assert err.value.field == "auth.entraid.strip_domain"
    assert load_config(_cfg(tmp_path, {"auth": {"entraid": {"tenant_id": "contoso.onmicrosoft.com",
                                                          "strip_domain": True}}}))["auth"]["entraid"]["strip_domain"]


@pytest.mark.parametrize("storage, field", [
    ({"shares": [{"name": "s", "path": ".", "groups": ["00000000-0000-5000-8000-000000000002"]}]}, "storage.shares"),
    ({"shares": [{"name": "s", "path": ".", "groups": ["x"],
                  "read_only_groups": ["00000000-0000-5000-8000-0000000000AB"]}]}, "storage.shares"),
    ({"group_quotas": {"00000000-0000-1000-8000-000000000009": 100}}, "storage.group_quotas"),
])
def test_unknown_reserved_group_uid_is_an_error(tmp_path, storage, field):
    """Un uid del rango reservado (uids.py) que no es de serie no lo tiene ningún grupo ni lo tendrá: es un error."""
    with pytest.raises(ConfigError, match="reservado") as err:
        load_config(_cfg(tmp_path, {"storage": storage}))
    assert err.value.field == field


def test_group_refs_by_uid_and_builtin_admins(tmp_path):
    """Los grupos se escriben por su uid (en minúsculas) o por su identificador externo; el de serie, por su uid fijo."""
    from storageweb import uids
    cfg = load_config(_cfg(tmp_path, {"storage": {
        "shares": [{"name": "s", "path": ".", "groups": [uids.GROUP_ADMINS.upper(), " OID-Externo "],
                    "read_only_groups": ["oid-externo"]}],
        "group_quotas": {uids.GROUP_ADMINS: 0, "6F1C2A3B-0D4E-4F5A-8B6C-7D8E9F0A1B2C": 2048}}}))
    share = next(s for s in cfg["storage"]["shares"] if s["name"] == "s")
    assert share["groups"] == [uids.GROUP_ADMINS, "oid-externo"] and share["read_only_groups"] == ["oid-externo"]
    assert cfg["storage"]["group_quotas"] == {uids.GROUP_ADMINS: 0, "6f1c2a3b-0d4e-4f5a-8b6c-7d8e9f0a1b2c": 2048}
