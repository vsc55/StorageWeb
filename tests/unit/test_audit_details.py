"""Los nombres dentro del detalle de un suceso (core/audit/details.py): enteros, y sin confundirse con las marcas."""
from __future__ import annotations

import pytest

from storageweb.core.audit import details


@pytest.mark.parametrize("name", ["docs:/Informe final.pdf", 'con "comillas".txt', "a api token=x webdav.txt", "barra\\n.txt",
                                  "ñandú 100%.txt", ""])
def test_a_name_comes_back_whole(name):
    detail = f"api {details.pair('to', name)} token=script"
    assert details.value_of(detail, "to") == name
    assert details.marks(detail) == "api token=script"          # lo que hay en el nombre no es una marca
    assert "token=x" not in detail


def test_without_the_pair():
    assert details.value_of("webdav", "to") == details.value_of(None, "to") == ""
    assert details.value_of('from="a"', "to") == ""
    assert details.marks(None) == "" and details.marks("api") == "api"
