"""El detalle de un suceso de la auditoría: siempre pares ``clave=valor`` separados por espacios
(``size=1024 via=webdav token="portátil"``).

:func:`detail_of` lo escribe y :func:`detail_pairs` lo lee (o :func:`value_of`, una clave): nadie más parte un detalle
por su cuenta. Los nombres, las rutas y los textos (:data:`TEXT_KEYS`) van siempre entre comillas, como en JSON y con los
``=`` escapados: lo que lleve dentro el nombre de un archivo no se confunde con otra clave, ni aquí ni en una consulta
SQL que busque ``via=webdav``. Los códigos y los números, sin ellas. Qué dice cada clave está en
docs/referencia/auditoria.md."""
from __future__ import annotations

import json
import re

TEXT_KEYS = frozenset({"to", "from", "name", "path", "label", "note", "error", "query", "token", "where", "location",
                       "used_by", "access"})
_BARE = re.compile(r'[^\s"=]+')                      # lo que puede ir sin comillas
_PAIR = re.compile(r'(?:^|(?<= ))(\w+)=("(?:[^"\\]|\\.)*"|[^\s"]\S*)')


def pair(key: str, value) -> str:
    """``key=valor``: entre comillas si es un texto (:data:`TEXT_KEYS`) o no puede ir sin ellas."""
    if value is True or value is False:
        text = "yes" if value else "no"
    elif isinstance(value, (list, tuple, set, frozenset)):
        text = ",".join(str(v) for v in value)
    else:
        text = str(value)
    if key not in TEXT_KEYS and _BARE.fullmatch(text):
        return f"{key}={text}"
    return f"{key}=" + json.dumps(text, ensure_ascii=False).replace("=", "\\u003d")


def detail_of(**pairs) -> str | None:
    """El detalle con esas claves, en ese orden: ``detail_of(size=12, to="docs:/a.txt")``. Lo que es ``None`` o ``""`` no
    se escribe; una lista va con comas, un sí o no como ``yes``/``no``, y una clave que es palabra de Python lleva ``_`` al
    final (``from_=``). Sin ninguna, ``None``."""
    return " ".join(pair(k.rstrip("_"), v) for k, v in pairs.items()
                    if v is not None and v != "" and v != [] and v != ()) or None


def detail_pairs(detail: str | None) -> dict[str, str]:
    """Las claves de un detalle con su valor, en orden. Lo que no es un par (nada lo escribe así) no sale."""
    found = {}
    for key, value in _PAIR.findall(detail or ""):
        if value.startswith('"'):
            try:
                value = str(json.loads(value))
            except ValueError:
                continue
        found.setdefault(key, value)
    return found


def value_of(detail: str | None, key: str) -> str:
    """El valor de ``key`` en ``detail``, o ``""`` si no está."""
    return detail_pairs(detail).get(key, "")


def number_of(detail: str | None, key: str) -> int:
    """El número de ``key`` en ``detail`` (``size``, ``count``…); 0 si no está o no lo es."""
    value = value_of(detail, key)
    return int(value) if value.isascii() and value.isdigit() else 0


def split_target(target: str | None) -> tuple[str, str]:
    """``(dirección, ruta)`` del *target* de un suceso, ``<dirección>:/<ruta>`` (o ``(clave, ruta)`` del ``target_key`` de
    un enlace); ``("", "")`` si no es una ruta (el nombre de una cuenta, de un ajuste…)."""
    address, sep, rel = str(target or "").partition(":/")
    return (address, rel) if sep else ("", "")


def parent_target(target: str | None) -> str:
    """``<dirección>:/<carpeta>``: la carpeta en la que está lo de ``target``."""
    address, rel = split_target(target)
    return f"{address}:/{rel.rpartition('/')[0]}"
