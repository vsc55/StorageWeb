"""Los nombres con los que el resto de StorageWeb usa la base de datos: la conexión, una fila y los errores. Hoy son los
de SQLite. Fuera de ``db/`` nadie nombra ``sqlite3``: así, otro motor solo se añade aquí (ADR 0026)."""
from __future__ import annotations

import sqlite3

Connection = sqlite3.Connection
Cursor = sqlite3.Cursor
Row = sqlite3.Row

DatabaseError = sqlite3.Error                       # cualquier fallo de la base de datos
IntegrityError = sqlite3.IntegrityError             # un valor repetido o que apunta a algo que ya no está
