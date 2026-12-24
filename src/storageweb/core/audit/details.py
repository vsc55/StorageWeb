"""Los nombres y las rutas dentro del detalle de un suceso: ``to="docs:/Informe final.pdf"``.

El detalle es un texto con marcas separadas por espacios (``zip``, ``via=webdav``, ``token=<nombre>``…) y un nombre de
archivo puede llevar cualquiera de ellas dentro. Por eso va entre comillas (como en JSON, con los ``=`` escapados para que
``token=`` solo aparezca si lo puso ``web/guards/auditing``): :func:`pair` lo escribe, :func:`value_of` lo lee entero y
:func:`marks` da lo demás, para mirar las marcas sin tropezar con el nombre. Lo usan ``rename`` y ``move`` (``to``: el
nombre nuevo o a dónde fue) y ``copy`` (``from``: de dónde viene)."""
from __future__ import annotations

import json
import re

_PAIR = re.compile(r'(?:^|(?<= ))(\w+)=("(?:[^"\\]|\\.)*")')


def pair(key: str, value: str) -> str:
    """``key="value"`` para el detalle de un suceso."""
    quoted = json.dumps(str(value), ensure_ascii=False)
    return f"{key}=" + quoted.replace("=", "\\u003d")


def value_of(detail: str | None, key: str) -> str:
    """El valor de ``key`` (escrito con :func:`pair`) en ``detail``, o ``""`` si no está."""
    for found in _PAIR.finditer(detail or ""):
        if found.group(1) == key:
            try:
                return str(json.loads(found.group(2)))
            except ValueError:
                return ""
    return ""


def split_target(target: str | None) -> tuple[str, str]:
    """``(dirección, ruta)`` del *target* de un suceso, ``<dirección>:/<ruta>`` (o ``(clave, ruta)`` del ``target_key`` de
    un enlace); ``("", "")`` si no es una ruta (el nombre de una cuenta, de un ajuste…)."""
    address, sep, rel = str(target or "").partition(":/")
    return (address, rel) if sep else ("", "")


def parent_target(target: str | None) -> str:
    """``<dirección>:/<carpeta>``: la carpeta en la que está lo de ``target``."""
    address, rel = split_target(target)
    return f"{address}:/{rel.rpartition('/')[0]}"


def marks(detail: str | None) -> str:
    """``detail`` sin los valores escritos con :func:`pair`: solo sus marcas."""
    return " ".join(_PAIR.sub("", detail or "").split())
