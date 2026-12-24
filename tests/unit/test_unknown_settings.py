"""Avisar de los ajustes que no existen (settings/unknown.py): en config.json y en las variables de entorno."""
from __future__ import annotations

import json
import re
from pathlib import Path

import storageweb.core  # noqa: F401 (registra los tipos de ubicación)
from storageweb.settings import DEFAULTS
from storageweb.settings.env import ENV_ALIASES, ENV_OTHERS, env_name, setting_paths
from storageweb.settings.items import lists
from storageweb.settings.unknown import unknown_settings
from tests.helpers import L, P, S

ROOT = Path(__file__).resolve().parents[2]


def test_in_config_json():
    cfg = {"app_nam": "x", "server": {"port": 80, "puerto": 1}, "maintenance": {"schedule": {"lo_que_sea": 5}},
           "permissions": {"user": {"uplod": True}},
           "storage": {"shares": [{"uid": S("a"), "address": "a", "users": ["*"], "name": "a"}],
                       "locations": [{"uid": L("nas"), "label": "NAS", "type": "smb", "server": "nas", "credential": "",
                                      "bucket": "x"}]},
           "security": {"credentials": [{"uid": P("c"), "label": "C", "kind": "password", "user": "svc"}]},
           "auth": {"ldap": {"providers": [{"uid": P("d"), "preset": "ad", "bind_dn": "x", "bind_pass": "x"}]}}}
    found = dict(unknown_settings(cfg, {}))
    assert list(found) == ["app_nam", "server.puerto", "permissions.user.uplod", "storage.shares[0].name",
                           "storage.locations[0].bucket", "security.credentials[0].user",
                           "auth.ldap.providers[0].bind_pass"]
    assert found["app_nam"] == "app_name" and found["permissions.user.uplod"] == "permissions.user.upload"


def test_in_the_environment():
    uid = P("d").upper().replace("-", "_")
    environ = {"STORAGEWEB_APP_NAME": "x", "STORAGEWEB_PORT": "80", "STORAGEWEB_CONFIG": "x", "PATH": "x",
               f"STORAGEWEB_AUTH__LDAP__PROVIDERS__{uid}__BIND_PASSWORD": "x",
               f"STORAGEWEB_AUTH__LDAP__PROVIDERS__{uid}__BIND_PASS": "x", "STORAGEWEB_SERVER__PROT": "80"}
    assert unknown_settings({}, environ) == [
        (f"STORAGEWEB_AUTH__LDAP__PROVIDERS__{uid}__BIND_PASS", f"STORAGEWEB_AUTH__LDAP__PROVIDERS__{uid}__BIND_PASSWORD"),
        ("STORAGEWEB_SERVER__PROT", "STORAGEWEB_SERVER__PORT")]


def test_the_defaults_and_the_examples_are_known():
    assert unknown_settings(DEFAULTS, {}) == []
    for name in ("config.example.json", "config.dev.json"):
        assert unknown_settings(json.loads((ROOT / "config" / name).read_text(encoding="utf-8")), {}) == [], name


def test_every_variable_of_the_project_is_known():
    """Las que usan los guiones, Docker y la documentación existen: un ajuste, un nombre corto o de ENV_OTHERS."""
    known = {env_name(p) for p in setting_paths()} | set(ENV_ALIASES) | ENV_OTHERS
    listed = tuple(env_name(path) + "__" for path in lists())
    places = [ROOT / "Dockerfile", ROOT / "compose.yaml",
              *(p for folder in ("packaging", "docs", ".github") for p in (ROOT / folder).rglob("*") if p.is_file())]
    wrong = {}
    for path in places:
        if path.suffix in (".webp", ".png", ".vsix", ".tgz", ".gz"):
            continue
        for name in re.findall(r"\bSTORAGEWEB_[A-Z0-9_]+[A-Z0-9]\b", path.read_text(encoding="utf-8", errors="replace")):
            if name not in known and not name.startswith(listed):
                wrong.setdefault(name, path.relative_to(ROOT).as_posix())
    assert wrong == {}
