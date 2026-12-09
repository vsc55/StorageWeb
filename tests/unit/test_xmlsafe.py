"""El XML de fuera (storageweb/xmlsafe.py): nunca con DTD, en ninguna codificación (la bomba de entidades), tampoco en el
cliente de las ubicaciones WebDAV."""
import xml.etree.ElementTree as ET

import pytest

from storageweb import xmlsafe


BOMB = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE d [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]>'
        '<d:multistatus xmlns:d="DAV:"><d:response><d:href>&b;</d:href></d:response></d:multistatus>')


def test_xml_without_dtd_in_any_encoding():
    for data in (BOMB.encode("utf-16"), BOMB.replace("UTF-16", "UTF-8").encode(), b"<a><b></a>"):
        with pytest.raises(ET.ParseError):
            xmlsafe.parse(data)
    assert xmlsafe.parse('<?xml version="1.0" encoding="UTF-16"?><a x="1"/>'.encode("utf-16")).get("x") == "1"
    from storageweb.core.backends.webdav import _parse_multistatus      # el cliente de las ubicaciones WebDAV
    with pytest.raises(ET.ParseError):
        _parse_multistatus(BOMB.encode("utf-16"))
