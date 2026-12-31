"""Lo que vale una sola vez (``core/one_time.py``): una vez entre todos los procesos, sin que se pueda leer en la base
de datos, y sin que reviva al restaurar una copia."""
from __future__ import annotations

import base64
import os
import subprocess
import sys
import tarfile
import time
from datetime import timedelta
from pathlib import Path

import pytest

from storageweb import clock
from storageweb.core import backups, connect, mfa, one_time, tokens
from storageweb.db import connect as open_db
from storageweb.db.repositories import api_tokens, users
from storageweb.db.repositories import one_time_values as repo
from storageweb.web.context import get_db, runtime, settings
from tests.helpers import add_user
from tests.other_engine import only_sqlite

THING = one_time.Kind("connect_code", 300)
NAMES = [f"codigo-{n}" for n in range(40)]
PROCESSES = 4
ROOT = Path(__file__).resolve().parents[3]

# Lo que hace cada proceso: abre la misma base de datos, espera a los demás e imprime lo que ha conseguido
WORKER = """
import sys
from storageweb.core import connect, one_time
from storageweb.db import connect as open_db
from storageweb.db.repositories import users
from storageweb.settings import load_config, secretbox
from tests.integration.auth.test_one_time import NAMES, THING
what, config, key = sys.argv[1], sys.argv[2], secretbox.parse_key(sys.argv[3])
conn = open_db(load_config(config)["database"])
print("ready", flush=True)
sys.stdin.readline()
if what == "take":
    got = [name for name in NAMES if one_time.take(conn, key, THING, name)]
elif what == "first":
    got = [name for name in NAMES if one_time.first_use(conn, THING, name, issued_ts=float(sys.argv[4]),
                                                        until_ts=float(sys.argv[4]) + 300)]
else:
    ana = users.get_by_username(conn, "ana")
    got = [connect.desktop_token(conn, key, ana, "vscode", "PC", proof="de Microsoft")[0] for _time in range(5)]
print(*got)
"""


def together(encryption_key: bytes, what: str, *more) -> list[list[str]]:
    """Cuatro procesos haciendo lo mismo a la vez: lo que ha conseguido cada uno."""
    key = base64.urlsafe_b64encode(encryption_key).decode()
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)])}
    started = [subprocess.Popen([sys.executable, "-c", WORKER, what, settings()["_config_path"], key, *map(str, more)],
                                cwd=ROOT, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True) for _number in range(PROCESSES)]
    for process in started:
        assert process.stdout.readline() == "ready\n", process.stderr.read()
    for process in started:
        process.stdin.write("\n")
        process.stdin.flush()
    said = [process.communicate(timeout=60) for process in started]
    assert [process.returncode for process in started] == [0] * PROCESSES, said
    return [out.split() for out, _error in said]


@pytest.fixture
def here(app):
    with app.app_context():
        yield get_db(), runtime().encryption_key


# --------------------------------------------------------------------------- entre procesos

def test_only_one_process_gets_each(here):
    conn, key = here
    for name in NAMES:
        one_time.keep(conn, key, THING, name, {"for": name})
    got = together(key, "take")
    assert sorted(sum(got, [])) == sorted(NAMES), "cada uno, una vez y solo una"
    assert repo.count(conn, THING.name) == 0


def test_only_the_first_use_counts_between_processes(here):
    assert sorted(sum(together(here[1], "first", time.time()), [])) == sorted(NAMES)


def test_the_same_microsoft_token_gives_one_token_between_processes(app, here):
    """Veinte canjes del mismo a la vez: solo queda vivo un token de API."""
    conn, key = here
    add_user(app, "ana")
    given = sum(together(key, "desktop"), [])
    assert len(set(given)) == 5 * PROCESSES
    alive = {token["prefix"] for token in api_tokens.list_all(conn) if tokens.working(token, 0, clock.now_iso())}
    assert len(alive) == 1 and alive <= {tokens.prefix_of(plain) for plain in given}


# --------------------------------------------------------------------------- lo que se guarda

def test_the_database_does_not_say_it(here, caplog):
    conn, key = here
    caplog.set_level("DEBUG")
    one_time.keep(conn, key, THING, "el-codigo", {"codes": ["abcd-efgh"]}, user_id=None)
    row = dict(repo.get(conn, THING.name, one_time.sha256_hex("el-codigo")))
    assert "el-codigo" not in str(row) and "abcd" not in str(row)
    # Cambiar la fila, o su caducidad, no sirve: el valor es de esa fila
    later = clock.iso_in(days=30)
    conn.execute("UPDATE one_time_values SET expires_at = ?", (later,))
    conn.commit()
    assert one_time.peek(conn, key, THING, "el-codigo") is None
    conn.execute("UPDATE one_time_values SET expires_at = ?, key_hash = ?",
                 (row["expires_at"], one_time.sha256_hex("otro")))
    conn.commit()
    assert one_time.peek(conn, key, THING, "otro") is None
    assert "el-codigo" not in caplog.text and "abcd" not in caplog.text


@only_sqlite
def test_it_is_gone_from_the_file_once_used(here):
    """Ni en el espacio libre: una copia de seguridad se lo llevaría, con la clave."""
    conn, key = here
    one_time.keep(conn, key, THING, "a", {"codes": ["x" * 200]})
    sealed = repo.get(conn, THING.name, one_time.sha256_hex("a"))["value_enc"].encode()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert sealed in Path(settings()["database"]).read_bytes()
    assert one_time.take(conn, key, THING, "a").value == {"codes": ["x" * 200]}
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert sealed not in Path(settings()["database"]).read_bytes()


def test_it_expires_even_if_nobody_cleans(here):
    conn, key = here
    one_time.keep(conn, key, THING, "a", {"n": 1}, user_id=None)
    clock.set_offset(timedelta(seconds=THING.seconds + 1))
    try:
        assert repo.count(conn, THING.name) == 1, "la tarea no ha pasado"
        assert one_time.peek(conn, key, THING, "a") is None and one_time.take(conn, key, THING, "a") is None
        one_time.keep(conn, key, THING, "b", {"n": 2})
        clock.set_offset(timedelta(seconds=2 * THING.seconds + 2))
        assert repo.delete_expired(conn, clock.now_iso()) == 1
    finally:
        clock.set_offset(timedelta(0))


def test_nobody_fills_the_place_of_the_rest(app, here):
    conn, key = here
    ana, luis = add_user(app, "ana"), add_user(app, "luis")
    few = one_time.Kind("connect_code", 300, most=8, each=3)
    one_time.keep(conn, key, few, "luis", {}, user_id=luis)
    for n in range(20):
        one_time.keep(conn, key, few, f"ana-{n}", {}, user_id=ana)
    assert one_time.peek(conn, key, few, "luis") and not one_time.peek(conn, key, few, "ana-16")
    assert repo.count(conn, few.name) == 4
    for n in range(20):
        one_time.keep(conn, key, few, f"nadie-{n}", {})
    assert repo.count(conn, few.name) == 8, "en total, los últimos"
    users.delete(conn, ana)
    assert repo.of_user(conn, few.name, ana, clock.now_iso()) == []


# --------------------------------------------------------------------------- las copias de seguridad

def test_a_backup_does_not_take_them(here):
    conn, key = here
    one_time.keep(conn, key, THING, "a", {"codes": ["abcd-efgh"]})
    sealed = repo.get(conn, THING.name, one_time.sha256_hex("a"))["value_enc"].encode()
    with tarfile.open(backups.create_backup(settings(), by_hand=True)) as tar:
        for member in tar.getmembers():
            assert not member.isfile() or sealed not in tar.extractfile(member).read(), member.name
    assert one_time.peek(conn, key, THING, "a"), "aquí sigue"


def test_restoring_a_backup_brings_nothing_back(here):
    """Ni lo que estaba guardado, ni lo que ya se había gastado: la marca se pierde con la base de datos de antes."""
    conn, key = here
    made = backups.create_backup(settings(), by_hand=True)
    one_time.keep(conn, key, THING, "a", {})
    until = time.time() + mfa.CHALLENGE_SECONDS
    assert mfa.spend_challenge(conn, "reto", until) and not mfa.spend_challenge(conn, "reto", until)
    path = settings()["database"]
    backups.restore_backup(lambda: open_db(path), settings(), made.name, by="ana")
    again = open_db(path)
    try:
        assert one_time.take(again, key, THING, "a") is None
        assert not mfa.spend_challenge(again, "reto", until), "dado antes de restaurar"
        clock.set_offset(timedelta(seconds=2))
        assert mfa.spend_challenge(again, "otro", time.time() + 2 + mfa.CHALLENGE_SECONDS), "los nuevos, sí"
    finally:
        clock.set_offset(timedelta(0))
        again.close()


def test_the_kinds_of_the_program():
    """Cada clase, con su nombre: dos iguales se pisarían."""
    from storageweb.core.accounts import sso
    from storageweb.core.mfa import passkeys
    from storageweb.web.views import auth
    from storageweb.web.views.mfa import common
    from storageweb.web.views.settings import auth as auth_page, device_flow
    kinds = [connect.CODE, connect.DESKTOP_TOKEN, passkeys.SPENT_CHALLENGE, common.NEW_CODES, sso.USED_ANSWER,
             auth.SSO_FLOW, auth.SSO_TEST_FLOW, auth_page.SSO_RESULT, device_flow.FLOW]
    assert len({kind.name for kind in kinds}) == len(kinds)
