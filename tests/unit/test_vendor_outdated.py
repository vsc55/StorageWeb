"""tools/vendor.py --outdated: versión nueva (con al menos MIN_AGE_DAYS días, o la anterior que ya los lleva si la
última es más reciente) y avisos de seguridad de la fijada, con un registro de npm falso (sin red)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from tests.helpers import load_tool

NOW = datetime(2026, 11, 20, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def vendor():
    return load_tool("tools/vendor.py")


def _registry(vendor, latest: str, published: str, advisories=(), more=None):
    current = vendor.PACKAGES["mermaid"]["version"]

    def get_json(url, body=None):
        if url.endswith("/advisories/bulk"):
            if "mermaid" not in body:
                return {}
            assert body == {"mermaid": [current]}
            return {"mermaid": list(advisories)} if advisories else {}
        if not url.endswith("/mermaid"):        # las demás bibliotecas, al día
            other = next(p for n, p in vendor.PACKAGES.items() if url.endswith(p.get("registry", n).replace("/", "%2F")))
            return {"dist-tags": {"latest": other["version"]}, "time": {other["version"]: "2020-01-01T00:00:00Z"}}
        every = {latest: published, **(more or {})}
        return {"dist-tags": {"latest": latest}, "time": every,
                "versions": {v: {"dist": {"tarball": f"https://registry.npmjs.org/mermaid/-/mermaid-{v}.tgz",
                                          "integrity": f"sha512-{v}"}} for v in every}}
    return get_json


def test_up_to_date(vendor):
    current = vendor.PACKAGES["mermaid"]["version"]
    assert vendor.outdated(_registry(vendor, current, "2026-01-01T00:00:00.000Z"), NOW) == []
    assert "al día" in vendor.report([])


def test_new_version_only_after_a_week(vendor):
    assert vendor.MIN_AGE_DAYS == 7
    assert vendor.outdated(_registry(vendor, "99.0.0", "2026-11-15T00:00:00.000Z"), NOW) == []   # 5 días: espera
    [item] = vendor.outdated(_registry(vendor, "99.0.0", "2026-11-12T00:00:00.000Z"), NOW)      # 8 días
    assert item["latest"] == "99.0.0" and item["integrity"] == "sha512-99.0.0" and item["newest"] == ""
    text = vendor.report([item])
    assert '"version": "99.0.0",' in text and '"integrity": "sha512-99.0.0",' in text
    # Otro plazo
    [item] = vendor.outdated(_registry(vendor, "99.0.0", "2026-11-15T00:00:00.000Z"), NOW, min_days=0)
    assert item["latest"] == "99.0.0"


def test_a_brand_new_latest_proposes_the_settled_one_before_it(vendor):
    """La última salió hoy, pero entre la fijada y ella hay una de hace un mes: se propone esa (y se menciona la
    última); ni las previas ni las desaconsejadas cuentan."""
    more = {"98.0.0": "2026-10-20T00:00:00.000Z", "98.5.0-beta.1": "2026-11-01T00:00:00.000Z",
            "1.0.0": "2020-01-01T00:00:00.000Z"}                       # más vieja que la fijada: no cuenta
    [item] = vendor.outdated(_registry(vendor, "99.0.0", "2026-11-20T00:00:00.000Z", more=more), NOW)
    assert item["latest"] == "98.0.0" and item["integrity"] == "sha512-98.0.0"
    assert item["newest"] == "99.0.0"
    text = vendor.report([item])
    assert "**99.0.0**" in text and "demasiado reciente" in text and '"version": "98.0.0",' in text
    [row] = [r for r in vendor.available(_registry(vendor, "99.0.0", "2026-11-20T00:00:00.000Z", more=more), NOW)
             if r["name"] == "mermaid"]
    assert row["latest"] == "99.0.0" and row["days"] == 0
    assert row["mature"]["version"] == "98.0.0" and row["mature"]["days"] == 31


def test_advisories_even_without_a_new_version(vendor):
    current = vendor.PACKAGES["mermaid"]["version"]
    adv = {"title": "XSS en etiquetas", "severity": "high", "url": "https://github.com/advisories/GHSA-x",
           "vulnerable_versions": f"<={current}"}
    [item] = vendor.outdated(_registry(vendor, current, "2026-01-01T00:00:00.000Z", [adv]), NOW)
    assert item["latest"] == "" and item["advisories"][0]["severity"] == "high"
    assert "Aviso de seguridad (high)" in vendor.report([item])
