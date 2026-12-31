"""Los nombres con los que el resto de StorageWeb usa la base de datos: la conexión, una fila y los errores. Son los de
SQLite, y la conexión con un servidor (``postgresql.py``) se comporta igual. Fuera de ``db/`` nadie nombra ``sqlite3``
(ADR 0026)."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator

Connection = sqlite3.Connection
Cursor = sqlite3.Cursor
Row = sqlite3.Row

DatabaseError = sqlite3.Error                       # cualquier fallo de la base de datos
IntegrityError = sqlite3.IntegrityError             # un valor repetido o que apunta a algo que ya no está


class ServerRow:
    """Una fila de un servidor. Se lee como la de ``sqlite3``: por nombre, por posición o entera."""

    __slots__ = ("_places", "_values")

    def __init__(self, places: dict[str, int], values: tuple):
        self._places, self._values = places, values

    def keys(self) -> list[str]:
        return list(self._places)

    def __getitem__(self, key):
        if isinstance(key, str):
            try:
                return self._values[self._places[key]]
            except KeyError:
                raise IndexError("No item with that key") from None
        return self._values[key]

    def __iter__(self) -> Iterator:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __eq__(self, other) -> bool:
        if not isinstance(other, ServerRow):
            return NotImplemented
        return self.keys() == other.keys() and self._values == other._values

    def __hash__(self) -> int:
        return hash((tuple(self._places), self._values))

    def __repr__(self) -> str:
        return f"<Row {self.keys()}>"        # sin los valores: puede acabar en el registro


ROWS = (Row, ServerRow)                             # para saber si algo es una fila
