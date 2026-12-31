"""La cabecera ``If`` de WebDAV (``web/if_header.py``, RFC 4918 10.4)."""
from __future__ import annotations

import pytest

from storageweb.web import if_header

ONE, TWO = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
T1, T2 = f"<urn:uuid:{ONE}>", f"<urn:uuid:{TWO}>"


def _holds(header: str, locked=(ONE,), version: str | None = '"v1"', others: dict | None = None) -> bool:
    return if_header.holds(if_header.parse(header), lambda target: ({*locked}, version) if target is None
                           else (others or {}).get(target, (set(), None)))


@pytest.mark.parametrize(("header", "expected"), [
    (f"({T1})", True),
    (f"({T2})", False),
    (f'({T1} ["v1"])', True),
    (f'({T1} ["v2"])', False),
    (f'({T2}) (["v1"])', True),
    (f"(Not {T2})", True),
    ("(Not <DAV:no-lock>)", True),
    ("(<DAV:no-lock>)", False),
    (f'({T1} ["v2"]) (Not <DAV:no-lock> {T1})', True),
    (f'({T1}["v1"])', True),
])
def test_conditions(header, expected):
    assert _holds(header) is expected


def test_a_condition_about_another_path():
    header = f"<http://localhost/dav/team/a> ({T2}) <http://localhost/dav/team/b> ({T1})"
    assert _holds(header, others={"http://localhost/dav/team/a": ({TWO}, None)})
    assert not _holds(header)
    assert if_header.tokens(if_header.parse(header)) == {ONE, TWO}


def test_a_missing_file_has_no_version():
    assert not _holds('(["v1"])', version=None) and _holds('(Not ["v1"])', version=None)


@pytest.mark.parametrize("header", ["x", "(", "()", f"({T1}", f"{T1}", "(Not)", f"({T1} (", f"(Not Not {T1})", '(["v1)',
                                    f"({' '.join([T1] * 201)})"])
def test_what_is_not_understood(header):
    with pytest.raises(if_header.BadIfHeader):
        if_header.parse(header)
