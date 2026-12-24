
import pytest

from storageweb.settings import DEFAULTS, ConfigError, ensure_secret_key, load_config, mask_secrets
from tests.helpers import S, L, P, config_file
from tests.sso_helpers import ENTRAID, entraid_auth, entraid_item, entraid_section


def _cfg(tmp_path, data):
    p = config_file(tmp_path, data)
    return p


def test_defaults_without_file(tmp_path):
    cfg = load_config(tmp_path / "no-existe.json")
    assert cfg["default_locale"] == "es"
    assert cfg["server"]["port"] == 8080
    assert cfg["auth"]["local"]["enabled"] is True
    # Ningún proveedor OAuth2 / OIDC de serie: un Entra ID es uno de la lista, con sus valores de serie
    assert cfg["auth"]["oidc"]["providers"] == []
    entraid = entraid_section(load_config(_cfg(tmp_path, {"auth": entraid_auth()})))
    assert entraid["sso_library"] == "oauth2" and entraid["enabled"] is False and entraid["scopes"] == ["User.Read"]


def test_relative_paths_resolved_from_config_dir(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"data_dir": "datos",
                                      "storage": {"home_template": "h/{username}",
                                                  "shares": [{"uid": S("s"), "address": "s", "path": "comp"}]}}))
    assert cfg["data_dir"] == str(tmp_path / "datos")
    assert cfg["database"] == str(tmp_path / "datos" / "storageweb.db")
    assert cfg["storage"]["home_template"].startswith(str(tmp_path))
    assert cfg["storage"]["home_template"].endswith("{username}")
    assert cfg["storage"]["shares"][0]["path"] == str(tmp_path / "comp")


ANA = "6b0e2c4a-3f1d-4e8b-9a27-5c1d8e3f0b64"     # una persona, por su uid


def test_share_defaults_and_lowercase(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"storage": {"shares": [
        {"uid": S("Equipo").upper(), "address": "Equipo", "path": "x", "users": [ANA.upper()], "groups": ["RRHH"]}]}}))
    share = cfg["storage"]["shares"][0]
    assert share["uid"] == S("Equipo") and share["label"] == "Equipo" and share["read_only"] is False
    assert share["users"] == [ANA] and share["groups"] == ["rrhh"]


def test_share_people_and_uids_are_checked(tmp_path):
    with pytest.raises(ConfigError, match="uid de una persona"):     # una persona va por su uid, no por su nombre
        load_config(_cfg(tmp_path, {"storage": {"shares": [{"uid": S("e"), "address": "e", "path": "x", "users": ["ana"]}]}}))
    with pytest.raises(ConfigError, match="UUID"):
        load_config(_cfg(tmp_path, {"storage": {"shares": [{"uid": "equipo", "address": "e", "path": "x"}]}}))
    with pytest.raises(ConfigError, match="uid"):                    # sin uid
        load_config(_cfg(tmp_path, {"storage": {"shares": [{"address": "e", "path": "x"}]}}))
    with pytest.raises(ConfigError, match="repetido"):
        load_config(_cfg(tmp_path, {"storage": {"shares": [{"uid": S("e"), "address": "e", "path": "x"},
                                                           {"uid": S("e"), "address": "f", "path": "y"}]}}))


@pytest.mark.parametrize("shares", [
    [{"uid": S("con espacio"), "address": "con espacio", "path": "x"}],
    [{"uid": S("home"), "address": "home", "path": "x"}],
    [{"uid": S("a"), "address": "a", "path": "x"}, {"uid": S("A"), "address": "A", "path": "y"}],
    [{"name": "sinpath"}],
])
def test_invalid_shares(tmp_path, shares):
    with pytest.raises(ConfigError):
        load_config(_cfg(tmp_path, {"storage": {"shares": shares}}))


def test_tables_are_configurable(tmp_path):
    """tables (Tablas y listas): las opciones de «Por página» (una lista o un texto con comas, sin repetir y en
    orden) y la de serie."""
    assert load_config(_cfg(tmp_path, {}))["tables"] == DEFAULTS["tables"]
    assert (DEFAULTS["tables"]["page_sizes"], DEFAULTS["tables"]["per_page"]) == ([10, 25, 50, 100, 250, 500], 25)
    got = load_config(_cfg(tmp_path, {"tables": {"page_sizes": "50, 5 15,5", "per_page": 15}}))["tables"]
    assert (got["page_sizes"], got["per_page"]) == ([5, 15, 50], 15)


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
    ({"locations": [{"uid": L("x"), "label": "x", "type": "smb", "host": "s"}]}, "share"),
    ({"locations": [S3, S3]}, "repetido"),
    ({"locations": [{**S3, "endpoint_url": "minio:9000"}]}, "https://"),
    ({"locations": [S3], "home_location": L("otra")}, "home_location"),
    ({"locations": [S3], "shares": [{"uid": S("d"), "address": "d", "location_uid": L("otra"), "path": "d"}]}, "no existe"),
    ({"locations": [S3], "shares": [{"uid": S("d"), "address": "d", "location_uid": L("s3"), "path": "../fuera"}]}, "relativa"),
    ({"locations": [S3], "home_location": L("s3"), "home_location_template": "C:/homes/{username}"}, "relativa"),
    ({"locations": [S3], "home_location": L("s3"), "home_location_template": "homes"}, "username"),
])
def test_invalid_locations(tmp_path, storage, match):
    with pytest.raises(ConfigError, match=match):
        load_config(_cfg(tmp_path, {"storage": storage}))


def test_locations_normalized_and_masked(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"storage": {
        "locations": [S3, {"uid": L("nas"), "label": "nas", "type": "smb", "host":"nas", "share": "f", "path": "\\a\\b\\",
                           "password": "CLAVE"}],
        "home_location": L("nas"), "home_location_template": "/homes/{username}/",
        "shares": [{"uid": S("d"), "address": "d", "location_uid": L("s3"), "path": "/docs/"}, {"uid": S("l"), "address": "l", "path": "local"}]}}))
    st = cfg["storage"]
    assert st["locations"][1]["path"] == "a/b" and st["locations"][1]["port"] == 445
    assert st["home_location_template"] == "homes/{username}"
    assert st["shares"][0]["path"] == "docs" and st["shares"][1]["location_uid"] == ""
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


def test_entraid_requires_credentials(tmp_path):
    with pytest.raises(ConfigError, match="client_secret"):
        load_config(_cfg(tmp_path, {"auth": entraid_auth(enabled=True, tenant_id="t", client_id="c")}))


def test_entraid_oauth2_custom_endpoints_without_tenant(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"auth": entraid_auth(
        enabled=True, client_id="c", client_secret="s",
        authorize_url="https://idp/auth", token_url="https://idp/token", issuer="https://idp")}))
    assert entraid_section(cfg)["enabled"]


def test_entraid_msal_requires_tenant(tmp_path):
    with pytest.raises(ConfigError, match="tenant_id") as err:
        load_config(_cfg(tmp_path, {"auth": entraid_auth(
            enabled=True, sso_library="msal", client_id="c", client_secret="s",
            authorize_url="https://idp/auth", token_url="https://idp/token", issuer="https://idp")}))
    assert err.value.field == f"auth.oidc.providers.{ENTRAID}.tenant_id"


def test_entraid_invalid_provider(tmp_path):
    with pytest.raises(ConfigError, match="sso_library") as err:
        load_config(_cfg(tmp_path, {"auth": entraid_auth(sso_library="saml")}))
    assert err.value.field == f"auth.oidc.providers.{ENTRAID}.sso_library"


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
    p = _cfg(tmp_path, {"app_name": "Fichero", "auth": {"pam": {"role_mappings": {"G1": "admin"}}}})
    cfg = load_config(p, overrides={"app_name": "Web", "storage": {"shares": []}, "default_locale": "es",
                                    "auth": {"pam": {"role_mappings": {}, "service": "web"}},
                                    "server": {"port": 1}})
    assert cfg["app_name"] == "Fichero"
    assert cfg["auth"]["pam"]["role_mappings"] == {"g1": "admin"}
    assert cfg["default_locale"] == "es" and cfg["auth"]["pam"]["service"] == "web"
    assert cfg["server"]["port"] == 8080                       # server no es editable desde la web


def _env_uid(uid: str) -> str:
    """Cómo va un uid en el nombre de una variable de entorno: en mayúsculas y con «_» en vez de «-»."""
    return uid.upper().replace("-", "_")


def test_providers_combine_field_by_field_by_their_uid(tmp_path):
    """Los proveedores de una lista no van enteros: por su uid y campo a campo (web < config.json < entorno). Lo que
    fija config.json gana; lo que no, sigue siendo lo de la web; uno que solo está fuera, se añade."""
    p = _cfg(tmp_path, {"auth": {"oidc": {"providers": [
        {"uid": ENTRAID, "role_mappings": {"G1": "admin"}}, {"uid": P("otro"), "label": "Otro", "preset": "keycloak",
                                                               "issuer": "https://k.example.com/realms/x"}]}}})
    entraid, other = _env_uid(ENTRAID), _env_uid(P("otro"))
    cfg = load_config(p, overrides={"auth": {"oidc": {"providers": [entraid_item(role_mappings={}, client_id="web")]}}},
                      environ={f"STORAGEWEB_AUTH__OIDC__PROVIDERS__{entraid}__TENANT_ID": "t-env",
                               f"STORAGEWEB_AUTH__OIDC__PROVIDERS__{other}__ENABLED": "true",
                               f"STORAGEWEB_AUTH__OIDC__PROVIDERS__{other}__CLIENT_ID": "storageweb"})
    en = entraid_section(cfg)
    assert en["role_mappings"] == {"G1": "admin"} and en["client_id"] == "web" and en["tenant_id"] == "t-env"
    other = next(i for i in cfg["auth"]["oidc"]["providers"] if i["uid"] == P("otro"))
    assert other["enabled"] is True and other["label"] == "Otro"


@pytest.mark.parametrize("entraid", [
    {"default_role": "Super User!"},             # la clave de un rol propio: minúsculas, números, - y _
    {"role_mappings": {"g": "Root Admin"}},
    {"role_mappings": ["no", "dict"]},
    {"timeout_seconds": 0},
])
def test_invalid_entraid_roles(tmp_path, entraid):
    with pytest.raises(ConfigError):
        load_config(_cfg(tmp_path, {"auth": entraid_auth(**entraid)}))


def test_role_mapping_keys_keep_their_case_and_lose_surrounding_spaces(tmp_path):
    """Se guardan como se escribieron (se comparan sin mayúsculas al entrar), sin espacios, tabuladores, espacios duros
    ni caracteres invisibles en los extremos (lo que se cuela al copiar de un portal)."""
    raw = {"  StorageWeb.Admin\t": "admin", "\u200bStorageWeb.User\u00a0 ": "user", "\ufeff11111111-aaaa": "none"}
    cfg = load_config(_cfg(tmp_path, {"auth": entraid_auth(role_mappings=raw)}))
    assert entraid_section(cfg)["role_mappings"] == {"StorageWeb.Admin": "admin", "StorageWeb.User": "user",
                                                     "11111111-aaaa": "none"}


@pytest.mark.parametrize("mappings, message", [
    ({"StorageWeb.User": "user", "storageweb.user ": "admin"}, "son el mismo"),   # solo cambian las mayúsculas
    ({" \u200b ": "admin"}, "no tiene grupo"),                                      # nada más que espacios
])
def test_role_mapping_keys_that_collide_or_are_empty_are_refused(tmp_path, mappings, message):
    with pytest.raises(ConfigError, match=message) as err:
        load_config(_cfg(tmp_path, {"auth": entraid_auth(role_mappings=mappings)}))
    assert err.value.field == f"auth.oidc.providers.{ENTRAID}.role_mappings"


def test_at_least_one_login_method(tmp_path):
    with pytest.raises(ConfigError, match="al menos un"):
        load_config(_cfg(tmp_path, {"auth": {"local": {"enabled": False}}}))


def test_permissions_normalized(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"permissions": {"user": {"delete": 1, "otro": True}}}))
    # Los permisos no indicados toman el valor por defecto; las claves desconocidas se ignoran
    assert cfg["permissions"]["user"] == {"upload": True, "download": True, "mkdir": True,
                                          "rename": False, "delete": True, "edit": False, "share_links": False,
                                          "view_trash": False, "download_quarantined": False}


def test_default_user_permissions(tmp_path):
    perms = load_config(tmp_path / "nada.json")["permissions"]["user"]
    assert perms["upload"] and perms["download"] and not perms["delete"] and not perms["rename"]


def test_mask_secrets(tmp_path):
    cfg = load_config(_cfg(tmp_path, {"auth": entraid_auth(client_secret="s3cr3t")}))
    assert entraid_section(mask_secrets(cfg))["client_secret"] == "********"
    assert entraid_section(cfg)["client_secret"] == "s3cr3t"


def test_environment_wins_over_everything(tmp_path):
    p = _cfg(tmp_path, {"app_name": "Fichero", "server": {"port": 9000}})
    env = {"STORAGEWEB_APP_NAME": "Entorno", "STORAGEWEB_PORT": "7000", "STORAGEWEB_AUTH__PAM__ALLOWED_GROUPS": "a, b",
           "STORAGEWEB_SECURITY__IP_BAN_ENABLED": "false", "STORAGEWEB_STORAGE__SHARES": f'[{{"uid": "{S("x")}", "address": "x", "path": "/x"}}]',
           "STORAGEWEB_LANG": "es", "STORAGEWEB_CONFIG": "no-cuenta"}
    cfg = load_config(p, overrides={"app_name": "Web"}, environ=env)
    assert cfg["app_name"] == "Entorno" and cfg["server"]["port"] == 7000
    assert cfg["auth"]["pam"]["allowed_groups"] == ["a", "b"] and cfg["security"]["ip_ban_enabled"] is False
    assert [s["address"] for s in cfg["storage"]["shares"]] == ["x"]


@pytest.mark.parametrize("name, value", [("STORAGEWEB_SERVER__PORT", "mucho"),
                                         ("STORAGEWEB_SECURITY__API_TOKENS_ENABLED", "quizá"),
                                         ("STORAGEWEB_STORAGE__SHARES", "[roto")])
def test_invalid_environment_values(tmp_path, name, value):
    with pytest.raises(ConfigError, match=name):
        load_config(tmp_path / "nada.json", environ={name: value})


def test_env_names():
    from storageweb.settings import env_name, setting_paths

    assert env_name("auth.pam.service") == "STORAGEWEB_AUTH__PAM__SERVICE"
    assert env_name("auth.oidc.providers") == "STORAGEWEB_AUTH__OIDC__PROVIDERS"
    assert env_name("app_name") == "STORAGEWEB_APP_NAME"
    paths = setting_paths()
    # Las listas y los LEAF_PATHS son un único campo: la de proveedores OAuth2 / OIDC entera, nada por dentro
    assert "storage.shares" in paths and "auth.pam.role_mappings" in paths and "auth.pam" not in paths
    assert "auth.oidc.providers" in paths and not any(p.startswith("auth.oidc.providers.") for p in paths)
    assert not any(p.startswith("auth.entraid") for p in paths)


def test_diff_and_paths_helpers():
    from storageweb.settings import diff_overrides, drop_path, leaf_paths

    base = {"app_name": "A", "auth": {"pam": {"service": "t", "role_mappings": {"g": "admin"}}}}
    new = {"app_name": "A", "auth": {"pam": {"service": "x", "role_mappings": {}}}}
    diff = diff_overrides(base, new)
    assert diff == {"auth": {"pam": {"service": "x", "role_mappings": {}}}}
    assert leaf_paths(diff) == {"auth.pam.service", "auth.pam.role_mappings"}
    assert drop_path(diff, "auth.pam.service") == {"auth": {"pam": {"role_mappings": {}}}}
    assert drop_path({"auth": {"pam": {"service": "x"}}}, "auth.pam.service") == {}
    # La lista de proveedores OAuth2 / OIDC cambia entera: un solo campo
    old = {"auth": {"oidc": {"providers": [entraid_item(tenant_id="t")]}}}
    changed = {"auth": {"oidc": {"providers": [entraid_item(tenant_id="x")]}}}
    assert leaf_paths(diff_overrides(old, changed)) == {"auth.oidc.providers"}


def test_runtime_saves_only_differences_from_defaults(tmp_path, db_conn):
    from storageweb.settings import RuntimeSettings, read_config_file, runtime_view

    p = _cfg(tmp_path, {"app_name": "Fichero"})
    rt = RuntimeSettings(*read_config_file(p))
    view = runtime_view(rt.current(db_conn))
    view["security"]["block_minutes"] = 42
    view["app_name"] = "Intento"                      # bloqueado por config.json: no se guarda
    assert rt.save(db_conn, view, "root") == {"security": {"block_minutes": 42}}
    assert rt.current(db_conn)["app_name"] == "Fichero"
    assert rt.origins(db_conn) == {"security.block_minutes": "web", "app_name": "file"}
    assert rt.modified_paths(db_conn) == {"security.block_minutes", "app_name"}
    rt.reset_path(db_conn, "security.block_minutes", "root")     # vuelve al predeterminado
    assert rt.overrides(db_conn) == {} and rt.current(db_conn)["security"]["block_minutes"] == 15
    with pytest.raises(ConfigError, match="config.json"):
        rt.reset_path(db_conn, "app_name", "root")


def test_runtime_locks_and_strict_save(tmp_path, db_conn):
    from storageweb.settings import RuntimeSettings, read_config_file, runtime_view

    p = _cfg(tmp_path, {"storage": {"shares": []}})
    rt = RuntimeSettings(*read_config_file(p), env_cfg={"auth": {"pam": {"service": "env"}}})
    # Las carpetas de config.json no bloquean la lista: se bloquea cada una (su «origin»; ver test_entities)
    assert rt.locked() == {"auth.pam.service": "env"}
    assert rt.lock_of("storage.shares") is None and rt.lock_of("auth.pam.service") == "env"
    assert rt.lock_of("auth.pam.role_mappings") is None
    view = runtime_view(rt.current(db_conn))
    view["auth"]["pam"]["service"] = "otro"
    with pytest.raises(ConfigError, match="STORAGEWEB_AUTH__PAM__SERVICE"):
        rt.save(db_conn, view, "root", strict=True)
    rt.save(db_conn, view, "root")                     # sin strict, el campo bloqueado se ignora
    assert rt.current(db_conn)["auth"]["pam"]["service"] == "env" and rt.overrides(db_conn) == {}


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
        load_config(_cfg(tmp_path, {"auth": entraid_auth(tenant_id=tenant, strip_domain=True)}))
    assert err.value.field == f"auth.oidc.providers.{ENTRAID}.strip_domain"
    assert entraid_section(load_config(_cfg(tmp_path, {"auth": entraid_auth(tenant_id="contoso.onmicrosoft.com",
                                                                       strip_domain=True)})))["strip_domain"]


@pytest.mark.parametrize("doc, field", [
    ({"storage": {"shares": [{"uid": S("s"), "address": "s", "path": ".",
                              "groups": ["00000000-0000-5000-8000-000000000002"]}]}}, "storage.shares"),
    ({"storage": {"shares": [{"uid": S("s"), "address": "s", "path": ".", "groups": ["x"],
                              "read_only_groups": ["00000000-0000-5000-8000-0000000000AB"]}]}}, "storage.shares"),
    ({"quotas": {"group_quotas": {"00000000-0000-1000-8000-000000000009": 100}}}, "quotas.group_quotas"),
])
def test_unknown_reserved_group_uid_is_an_error(tmp_path, doc, field):
    """Un uid del rango reservado (uids.py) que no es de serie no lo tiene ningún grupo ni lo tendrá: es un error."""
    with pytest.raises(ConfigError, match="reservado") as err:
        load_config(_cfg(tmp_path, doc))
    assert err.value.field == field


def test_group_refs_by_uid_and_builtin_admins(tmp_path):
    """Los grupos se escriben por su uid (en minúsculas) o por su identificador externo; el de serie, por su uid fijo."""
    from storageweb import uids
    cfg = load_config(_cfg(tmp_path, {"storage": {"shares": [{"uid": S("s"), "address": "s", "path": ".", "groups": [uids.GROUP_ADMINS.upper(), " OID-Externo "],
                    "read_only_groups": ["oid-externo"]}]}, "quotas": {"group_quotas": {uids.GROUP_ADMINS: 0, "6F1C2A3B-0D4E-4F5A-8B6C-7D8E9F0A1B2C": 2048}}}))
    share = next(s for s in cfg["storage"]["shares"] if s["address"] == "s")
    assert share["groups"] == [uids.GROUP_ADMINS, "oid-externo"] and share["read_only_groups"] == ["oid-externo"]
    assert cfg["quotas"]["group_quotas"] == {uids.GROUP_ADMINS: 0, "6f1c2a3b-0d4e-4f5a-8b6c-7d8e9f0a1b2c": 2048}



def test_defaults_keep_the_old_values():
    search, sec = DEFAULTS["finder"], DEFAULTS["security"]
    assert (search["max_results"], search["max_seconds"], search["max_folders"]) == (200, 8, 20000)
    assert DEFAULTS["uploads"]["keep_unused_hours"] == 24 and DEFAULTS["quotas"]["warn_percent"] == 90
    assert sec["password_min_length"] == 10 and sec["api_token_unused_days"] == 90
    # Los de un Entra ID (un proveedor de la lista OAuth2 / OIDC): sus valores de serie viven en su proveedor
    from storageweb.providers.entraid.method import DEFAULTS as ENTRAID_DEFAULTS
    assert ENTRAID_DEFAULTS["secret_months"] == 24 and ENTRAID_DEFAULTS["secret_warn_days"] == 30


@pytest.mark.parametrize("overrides, field", [
    ({"security": {"password_min_length": 9}}, "security.password_min_length"),       # nunca menos de 10
    ({"security": {"password_min_length": 129}}, "security.password_min_length"),
    ({"quotas": {"warn_percent": 100}}, "quotas.warn_percent"),
    ({"finder": {"max_seconds": 0}}, "finder.max_seconds"),
    ({"finder": {"max_results": "muchos"}}, "finder.max_results"),
    ({"uploads": {"keep_unused_hours": 721}}, "uploads.keep_unused_hours"),
    ({"security": {"api_token_unused_days": -1}}, "security.api_token_unused_days"),
    ({"auth": entraid_auth(secret_months=1201)}, f"auth.oidc.providers.{ENTRAID}.secret_months"),     # más de 24 sí (por la API)
    ({"notifications": {"email": {"graph_secret_months": 1201}}}, "notifications.email.graph_secret_months"),
    ({"auth": entraid_auth(secret_warn_days=0)}, f"auth.oidc.providers.{ENTRAID}.secret_warn_days"),
])
def test_out_of_range_is_refused(write_config, overrides, field):
    from storageweb.settings import load_config
    with pytest.raises(ConfigError) as err:
        load_config(str(write_config(overrides)))
    assert err.value.field == field
