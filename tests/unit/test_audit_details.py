"""El detalle de un suceso (core/audit/details.py): pares «clave=valor», con los nombres enteros y sin confundirse con
otra clave."""
from __future__ import annotations

import pytest

from storageweb.core.audit import details


@pytest.mark.parametrize("name", ["docs:/Informe final.pdf", 'con "comillas".txt', "a via=api token=x webdav.txt", "barra\\n.txt",
                                  "ñandú 100%.txt", "salto\nde línea"])
def test_a_name_comes_back_whole(name):
    detail = details.detail_of(size=3, to=name, via="api", token="script")
    assert details.detail_pairs(detail) == {"size": "3", "to": name, "via": "api", "token": "script"}
    assert "token=x" not in detail and detail.endswith(' via=api token="script"')     # también para una consulta SQL


def test_what_is_written():
    assert details.detail_of(size=0, count=12, result="ok") == "size=0 count=12 result=ok"
    assert details.detail_of(from_="a", fields=["email", "role"], enabled=True, draft=False) == \
        'from="a" fields=email,role enabled=yes draft=no'
    assert details.detail_of(reason=None, note="", fields=[]) is None
    assert details.detail_of(kind="dos palabras") == 'kind="dos palabras"'


def test_without_the_pair():
    assert details.value_of("webdav", "to") == details.value_of(None, "to") == ""
    assert details.value_of('from="a"', "to") == "" and details.detail_pairs("lo de antes") == {}
    assert details.number_of("size=12 via=webdav", "size") == 12 and details.number_of("size=x", "size") == 0


def test_targets():
    assert details.split_target("docs:/a/b.txt") == ("docs", "a/b.txt") and details.split_target("ana") == ("", "")
    assert details.parent_target("docs:/a/b.txt") == "docs:/a" and details.parent_target("docs:/b.txt") == "docs:/"
