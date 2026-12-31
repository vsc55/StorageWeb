"""Lo que se cambia a partir de lo que hay (``state:maintenance``, el identificador del servidor): muchos a la vez, y
quedan todos los cambios."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.core import maintenance, server_id
from storageweb.db.connection import connect, migrate

WORKERS = 8


@pytest.fixture
def each(tmp_path):
    """``each(fn)``: ``fn(conn, n)`` en ocho hilos a la vez, cada uno con su conexión."""
    path = str(tmp_path / "storageweb.db")
    first = connect(path)
    migrate(first)

    def run(fn) -> list:
        together = threading.Barrier(WORKERS)

        def one(n):
            conn = connect(path)
            try:
                together.wait()
                return fn(conn, n)
            finally:
                conn.close()
        with ThreadPoolExecutor(WORKERS) as pool:
            return list(pool.map(one, range(WORKERS)))
    run.conn = first
    yield run
    first.close()


def test_two_hundred_changes_leave_two_hundred(each):
    def add(conn, n):
        for i in range(25):
            maintenance.change_state(conn, "prueba", lambda before, item=f"{n}-{i}": [*(before or []), item])
    each(add)
    assert len(set(maintenance.state(each.conn)["prueba"])) == 200


def test_different_values_do_not_lose_each_other(each):
    def put(conn, n):
        for i in range(25):
            maintenance.put_state(conn, f"clave-{n}-{i}", i)
    each(put)
    assert len(maintenance.state(each.conn)) == 200


def test_tasks_that_end_at_once_are_all_noted(each):
    def end(conn, n):
        run = maintenance.Run(f"tarea-{n}")
        run.figure("done", n, "Hechos")
        maintenance._finish(conn, run, {"maintenance": {}})
    each(end)
    state = maintenance.state(each.conn)
    assert len(state[maintenance.RESULTS_KEY]) == WORKERS and all(state[f"tarea-{n}"] for n in range(WORKERS))


def test_the_same_value_is_not_written_again(each):
    maintenance.put_state(each.conn, "prueba", {"a": 1})
    before = each.conn.total_changes
    assert maintenance.change_state(each.conn, "prueba", lambda value: value) == {"a": 1}
    assert each.conn.total_changes == before


def test_the_server_gets_one_id(each):
    assert len(set(each(lambda conn, _n: server_id.server_id(conn, {})))) == 1
