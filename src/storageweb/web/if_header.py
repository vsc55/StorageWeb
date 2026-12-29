"""La cabecera ``If`` de WebDAV (RFC 4918, 10.4): lo que un cliente presenta para escribir en algo que tiene bloqueado.

``If: (<urn:uuid:…> ["versión"]) (Not <DAV:no-lock>)`` o, para varias rutas, ``If: <http://…/a.txt> (<urn:uuid:…>)``.
Entre paréntesis, condiciones que se tienen que cumplir todas; con que valga uno de los paréntesis, basta."""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import NamedTuple

from .. import uids

TOKEN_PREFIX = "urn:uuid:"
MAX_CONDITIONS = 200                 # una cabecera con más no la hace ningún programa


class Condition(NamedTuple):
    negated: bool
    kind: str            # token o etag
    value: str           # con sus <> quitados; la versión, con sus comillas


class Clause(NamedTuple):
    """Un paréntesis: ``target`` es la ruta de la que habla (``None``: la de la petición)."""
    target: str | None
    conditions: list[Condition]


class BadIfHeader(ValueError):
    """No se entiende."""


_PART = re.compile(r'\s*(?:(?P<open>\()|(?P<close>\))|(?P<not>[Nn][Oo][Tt](?=[\s<\[]))|<(?P<url>[^<>]*)>|'
                   r'\[\s*(?P<etag>(?:W/)?"[^"]*")\s*\])')


def parse(header: str) -> list[Clause]:
    """Los paréntesis de la cabecera, en orden (vacía, ninguno). :class:`BadIfHeader` si no se entiende."""
    clauses: list[Clause] = []
    text, at, count = header.strip(), 0, 0
    target, current, negated = None, None, False
    while at < len(text):
        found = _PART.match(text, at)
        if found is None:
            raise BadIfHeader(header)
        at = found.end()
        kind = found.lastgroup
        if current is None:                     # fuera de un paréntesis: empieza uno, o se dice de qué ruta son
            if kind == "open":
                current = []
            elif kind == "url":
                target = found["url"]
            else:
                raise BadIfHeader(header)
        elif kind == "not" and not negated:
            negated = True
        elif kind in ("url", "etag"):
            current.append(Condition(negated, "token" if kind == "url" else "etag", found[kind]))
            negated, count = False, count + 1
            if count > MAX_CONDITIONS:
                raise BadIfHeader(header)
        elif kind == "close" and current and not negated:
            clauses.append(Clause(target, current))
            current = None
        else:
            raise BadIfHeader(header)
    if current is not None or (text and not clauses):
        raise BadIfHeader(header)
    return clauses


def uid_of(token: str) -> str | None:
    """El identificador del bloqueo de ``urn:uuid:…``, o ``None`` si no es uno de aquí."""
    uid = token.strip().removeprefix(TOKEN_PREFIX).lower()
    return uid if token.strip().startswith(TOKEN_PREFIX) and uids.is_uuid(uid) else None


def tokens(clauses: list[Clause]) -> set[str]:
    """Los identificadores de todos los bloqueos que se presentan."""
    found = (uid_of(c.value) for clause in clauses for c in clause.conditions if c.kind == "token")
    return {uid for uid in found if uid}


def holds(clauses: list[Clause], state_of: Callable[[str | None], tuple[set[str], str | None]]) -> bool:
    """Si vale alguno de los paréntesis. ``state_of(ruta)`` da los identificadores de los bloqueos que valen para ella y
    su versión (``None`` si no existe)."""
    states: dict[str | None, tuple[set[str], str | None]] = {}

    def met(target: str | None, condition: Condition) -> bool:
        if target not in states:
            states[target] = state_of(target)
        locked, version = states[target]
        value = uid_of(condition.value) in locked if condition.kind == "token" else condition.value == version
        return value is not condition.negated
    return any(all(met(clause.target, condition) for condition in clause.conditions) for clause in clauses)
