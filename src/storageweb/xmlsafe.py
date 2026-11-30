"""XML de fuera (el cuerpo de una petición WebDAV, la respuesta de un servidor WebDAV) sin DTD.

``<!DOCTYPE`` trae las entidades: las que crecen («billion laughs») y las externas (XXE). Se rechaza al leer, con
expat, no buscando el texto en los bytes: en UTF-16 ``<!DOCTYPE`` no se parece a sí mismo y pasaba.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
import xml.parsers.expat as expat


def _refuse(*_args) -> None:
    raise ET.ParseError("DTD not allowed")


def parse(data: bytes) -> ET.Element:
    """Como ``ET.fromstring``, sin DTD en ninguna codificación. :class:`xml.etree.ElementTree.ParseError` si el XML
    no vale o trae ``<!DOCTYPE``/``<!ENTITY``."""
    check = expat.ParserCreate()
    check.StartDoctypeDeclHandler = _refuse
    check.EntityDeclHandler = _refuse
    try:
        check.Parse(data, True)
    except expat.ExpatError as exc:
        raise ET.ParseError(str(exc)) from exc
    return ET.fromstring(data)
