"""Versiones y especificadores de PEP 440 (storageweb/versions) y «la más nueva compatible» de *Vulnerabilidades*."""
import pytest

from storageweb import versions
from storageweb.core import advisories as adv
from tests.helpers import fake_http


@pytest.mark.parametrize("low, high", [("1.0.dev1", "1.0a1"), ("1.0a1", "1.0b2"), ("1.0rc1", "1.0"), ("1.0", "1.0.post1"),
                                       ("2.9.0", "2.9.0.post0"), ("1.9", "1.10"), ("1!0.1", "1!0.2"), ("9.0", "1!0.1")])
def test_order(low, high):
    assert versions.key(low) < versions.key(high)


def test_equal_with_trailing_zeros():
    assert versions.key("1.0") == versions.key("1.0.0") and versions.key("x.y") is None


@pytest.mark.parametrize("version, spec, ok", [
    ("2.9.0.post0", ">=2.1,<3.0.0", True), ("4.0.0", ">=2.1,<3.0.0", False), ("1.4.7", "==1.4.*", True),
    ("1.5.0", "==1.4.*", False), ("1.5.0", "!=1.4.*", True), ("2.2.5", "~=2.2", True), ("3.0", "~=2.2", False),
    ("1.4.5", "~=1.4.2", True), ("1.5.0", "~=1.4.2", False), ("1.0", "!=1.0", False), ("1.0", "", True),
    ("1.0", "(>=0.5)", True)])
def test_satisfies(version, spec, ok):
    assert versions.satisfies(version, spec) is ok


def test_prereleases():
    assert versions.is_prerelease("3.0.0rc1") and versions.is_prerelease("1.0.dev2") and not versions.is_prerelease("2.9.0.post0")


def test_markers():
    env = {"python_version": "3.12", "sys_platform": "linux", "os_name": "posix"}
    assert versions.marker_applies('python_version >= "3.10"', env)
    assert not versions.marker_applies('python_version < "3.8"', env)
    assert versions.marker_applies('sys_platform == "win32" or os_name == "posix"', env)
    assert not versions.marker_applies('sys_platform == "win32" and os_name == "posix"', env)
    assert versions.marker_applies('platform_release >= "5"', env)          # no se sabe leer: aplica
    assert versions.marker_applies("", env)


def test_newest_compatible_respects_what_others_ask(monkeypatch):
    """python-dateutil 4.0.0 existe, pero botocore pide <3.0.0: la más nueva que se puede instalar es la 2.9.0.post0,
    y la 4.0.0 sale aparte con quién la bloquea. Las previas, las retiradas y las de otro Python no cuentan."""
    releases = {"2.8.2": [{"requires_python": ">=2.7"}], "2.9.0.post0": [{"requires_python": ">=2.7"}],
                "3.0.0rc1": [{}], "2.9.1": [{"yanked": True}], "4.0.0": [{"requires_python": ">=3.9"}]}
    asked = fake_http(monkeypatch, lambda method, url, body: (200, {"info": {"version": "4.0.0"}, "releases": releases}))
    got = adv.latest_version(("PyPI", "python-dateutil"), wanted={"python-dateutil": [("<3.0.0,>=2.1", "botocore")]})
    assert got["latest"] == "2.9.0.post0" and got["newest"] == "4.0.0"
    assert got["blocked"] == [{"by": "botocore", "spec": "<3.0.0,>=2.1"}]
    free = adv.latest_version(("PyPI", "python-dateutil"), wanted={})
    assert free["latest"] == "4.0.0" and "newest" not in free
    assert asked[0][1] == "https://pypi.org/pypi/python-dateutil/json"          # el proveedor de PyPI
    # Una que exige otro Python
    fake_http(monkeypatch, lambda method, url, body: (200, {
        "info": {"version": "9.0"}, "releases": {"1.0": [{"requires_python": ""}], "9.0": [{"requires_python": ">=3.99"}]}}))
    got = adv.latest_version(("PyPI", "algo"), wanted={})
    assert got["latest"] == "1.0" and got["blocked"] == [{"by": "Python", "spec": ">=3.99"}]


def test_constraints_come_from_what_is_installed():
    found = adv.constraints()
    assert any(by.lower() == "botocore" for _spec, by in found.get("python-dateutil", []))


def test_the_cve_of_an_advisory_and_its_record():
    """El CVE de un aviso: el suyo o el primero de sus alias; su ficha, solo para algo con forma de CVE."""
    from storageweb.providers import osv
    assert osv.cve_of("GHSA-abcd-1234", "PYSEC-2024-1", "CVE-2024-12345") == "CVE-2024-12345"
    assert osv.cve_of("GHSA-abcd-1234") == ""
    assert osv.cve_url("CVE-2024-12345") == "https://www.cve.org/CVERecord?id=CVE-2024-12345"
    assert osv.cve_url("javascript:alert(1)") == "" and osv.cve_url("CVE-1") == ""


def test_required_by_names_who_asks_for_each_package():
    """Quién pide cada paquete instalado, también sin versión concreta; ni uno mismo ni repetidos."""
    found = adv.required_by()
    assert "boto3" in found.get("botocore", [])
    assert all(len(names) == len(set(names)) for names in found.values())
    assert not any(adv.diagnostics.canonical(n) == name for name, names in found.items() for n in names)


def test_default_rows_say_where_each_one_comes_from():
    """El origen de cada fila: StorageWeb, un extra (con lo que activa), las herramientas, otra biblioteca o nadie."""
    rows = {adv.diagnostics.canonical(r["name"]): r for r in adv.default_rows()}
    assert rows["flask"]["group"] == "required"
    assert rows["boto3"]["group"] == "optional" and rows["boto3"]["feature"].startswith("S3")
    assert rows["pytest"]["group"] == "tools"
    assert rows["botocore"]["group"] == "other" and "boto3" in rows["botocore"]["required_by"]
