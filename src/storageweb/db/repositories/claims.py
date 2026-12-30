"""Repositorio de lo que alguien tiene reservado cuando sirven varios procesos (``claims``): su única puerta es
core/claims. Está en el archivo que comparten (``db/shared.py``), y ``conn`` es de él."""
from __future__ import annotations

from ..types import Connection



def claim(conn: Connection, claim_key: str, process_id: str) -> bool:
    """La reserva. ``False`` si la tiene alguien."""
    if is_claimed(conn, claim_key):
        return False                 # lo normal al esperar: sin escribir nada
    claimed = conn.execute("INSERT OR IGNORE INTO claims (claim_key, process_id) VALUES (?, ?)",
                           (claim_key, process_id)).rowcount
    conn.commit()
    return bool(claimed)


def release(conn: Connection, claim_key: str) -> None:
    conn.execute("DELETE FROM claims WHERE claim_key = ?", (claim_key,))
    conn.commit()


def is_claimed(conn: Connection, claim_key: str) -> bool:
    return conn.execute("SELECT 1 FROM claims WHERE claim_key = ?", (claim_key,)).fetchone() is not None


def is_claimed_inside(conn: Connection, claim_key: str) -> bool:
    """Si hay alguna de dentro: las que empiezan por ella y ``/`` (``0`` es el carácter que va detrás)."""
    return conn.execute("SELECT 1 FROM claims WHERE claim_key > ? AND claim_key < ? LIMIT 1",
                        (f"{claim_key}/", f"{claim_key}0")).fetchone() is not None
