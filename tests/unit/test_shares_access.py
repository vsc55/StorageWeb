"""Acceso por carpeta: read_only_users, entradas «quién entra» y avisos del Resumen."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

import pytest

from storageweb import providers
from storageweb.core import alerts, backups
from storageweb.core import shares as sc
from storageweb.core.backups import archive
from storageweb.core.storage import share_access
from storageweb.settings.defaults import DEFAULTS
from tests.sso_helpers import ENTRAID_KEY, entraid_settings
from tests.helpers import S, backup_tar


def _share(**kw):
    base = {"uid": S("s"), "address": "s", "label": "S", "path": "/x", "read_only": False, "users": [], "read_only_users": [],
            "groups": [], "read_only_groups": []}
    return {**base, **kw}


@pytest.mark.parametrize("share, uname, groups, expected", [
    (_share(users=["ana"]), "ana", set(), "write"),
    (_share(users=["ana"], read_only_users=["ana"]), "ana", set(), "read"),
    (_share(users=["*"], read_only_users=["*"]), "ana", set(), "read"),
    (_share(users=["*"]), "ana", set(), "write"),
    # Basta con una vía con escritura
    (_share(users=["ana"], read_only_users=["ana"], groups=["it"]), "ana", {"it"}, "write"),
    (_share(users=["*"], read_only_users=["*"], groups=["it"], read_only_groups=["it"]), "ana", {"it"}, "read"),
    (_share(groups=["it", "fin"], read_only_groups=["it"]), "ana", {"it", "fin"}, "write"),
    # La carpeta de solo lectura manda
    (_share(users=["ana"], read_only=True), "ana", set(), "read"),
    (_share(users=["eva"], groups=["it"]), "ana", {"fin"}, "none"),
])
def test_share_access(share, uname, groups, expected):
    assert share_access(share, uname, groups) == expected


def test_entries_roundtrip():
    share = _share(users=["*", "ana"], read_only_users=["ana"], groups=["it", "fin"], read_only_groups=["fin"])
    items = sc.entries(share)
    assert items == [{"kind": "all", "ref": "*", "access_level": "write"}, {"kind": "user", "ref": "ana", "access_level": "read"},
                     {"kind": "group", "ref": "it", "access_level": "write"}, {"kind": "group", "ref": "fin", "access_level": "read"}]
    assert sc.with_entries(_share(), items) == share


def test_with_entries_normalizes_and_deduplicates():
    result = sc.with_entries(_share(), [{"kind": "user", "ref": " Ana ", "access_level": "read"},
                                        {"kind": "user", "ref": "ana", "access_level": "write"},
                                        {"kind": "user", "ref": "*", "access_level": "read"},
                                        {"kind": "group", "ref": "", "access_level": "write"}])
    assert result["users"] == ["ana", "*"] and result["read_only_users"] == ["ana", "*"] and result["groups"] == []
    with pytest.raises(sc.ShareError):
        sc.with_entries(_share(), [{"kind": "robot", "ref": "x", "access_level": "write"}])


def test_replace_and_remove():
    shares = [_share(uid=S("a"), address="a"), _share(uid=S("b"), address="b")]
    # Cambiar la dirección de «a» es cambiarla a ella (la misma, por su uid)
    assert [(s["uid"], s["address"]) for s in sc.put(shares, S("a"), _share(uid=S("a"), address="c"))] == \
        [(S("a"), "c"), (S("b"), "b")]
    assert [s["address"] for s in sc.put(shares, None, _share(uid=S("d"), address="d"))] == ["a", "b", "d"]
    with pytest.raises(sc.ShareError):                       # otra con la dirección de una que ya está
        sc.put(shares, None, _share(uid=S("e"), address="a"))
    assert [s["address"] for s in sc.remove(shares, S("a"))] == ["b"]
    assert shares[0]["address"] == "a"  # no se modifica la lista original


@pytest.fixture(autouse=True)
def entraid_method():
    """El aviso del secreto que caduca lo da el método del Entra ID de la lista: registrado mientras dura la prueba."""
    providers.sync({"auth": {"oidc": {"providers": [entraid_settings()]}}})
    yield
    providers.sync({"auth": {"oidc": {"providers": []}}})


def _cfg(tmp_path, **entraid):
    auth = copy.deepcopy(DEFAULTS["auth"])
    auth["oidc"] = {"providers": [entraid_settings(**{"client_id": "", "secret_expires_at": "", **entraid})]}
    return {"auth": auth,
            "quotas": DEFAULTS["quotas"], "finder": DEFAULTS["finder"],
            "storage": {"create_shares": False, "shares": [_share(uid=S("sw"), address="sw", label="Software", path=str(tmp_path / "no"))]},
            "maintenance": {}}


def test_alerts(tmp_path):
    soon = (datetime.now(timezone.utc) + timedelta(days=5, hours=1)).isoformat(timespec="seconds")
    found = alerts.collect(_cfg(tmp_path, client_id="app", secret_expires_at=soon), {"data_dir": str(tmp_path)}, {})
    assert [a["key"] for a in found] == [f"secret_expiring:{ENTRAID_KEY}", "share_missing"]   # uno por Entra ID
    assert found[0]["tone"] == "bad" and found[0]["page"] == "auth" and "5" in found[0]["title"]
    assert found[1]["page"] == "shares" and found[1]["anchor"] == f"share-{S('sw')}"
    (tmp_path / "no").mkdir()
    assert alerts.collect(_cfg(tmp_path), {"data_dir": str(tmp_path)}, {}) == []


def test_backup_alert_only_after_a_try(tmp_path):
    cfg = _cfg(tmp_path)
    (tmp_path / "no").mkdir()
    cfg["maintenance"]["schedule"] = {"backup": 1440}              # la copia automática, cada día
    boot = {"data_dir": str(tmp_path), "database": str(tmp_path / "db.sqlite")}
    assert alerts.collect(cfg, boot, {}) == []                     # recién instalado: aún no tocaba
    found = alerts.collect(cfg, boot, {"backup": "2026-01-01T00:00:00+00:00"})
    assert [a["key"] for a in found] == ["backup_stale"] and found[0]["page"] == "backups"


def test_backup_alert_when_none_can_be_restored(tmp_path):
    """Con copias pero ninguna que sirva aquí (de otra versión, o dañada), el aviso; con una que sí, no."""
    cfg = _cfg(tmp_path)
    (tmp_path / "no").mkdir()
    boot = {"data_dir": str(tmp_path), "database": str(tmp_path / "db.sqlite")}
    folder = backups.backup_dir(boot)
    folder.mkdir()

    def put(num: int, content: bytes) -> None:
        (folder / f"{archive.PREFIX}2026010{num}-000000{archive.SUFFIX}").write_bytes(content)
    put(1, backup_tar({"storageweb.db": b"x"}, {"format": 1, "schema_version": 999}))
    put(2, b"no es una copia")
    found = alerts.collect(cfg, boot, {})
    assert [(a["key"], a["tone"], a["page"]) for a in found] == [("backups_unusable", "warn", "backups")]
    put(3, backup_tar({"storageweb.db": b"x"}, {"format": 1, "schema_version": 1}))
    assert alerts.collect(cfg, boot, {}) == []
