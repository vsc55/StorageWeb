# La CLI va en otro proceso (fixture ``cli`` de tests/conftest.py y tests.helpers.run_cli): funciona tanto con el
# paquete instalado (pip install -e .) como sin instalar
import sqlite3
from pathlib import Path

import pytest

from storageweb.db import connect, connection
from storageweb.settings import ConfigError
from storageweb.settings.runtime import prepare_database
from tests.helpers import run_cli
from tests.other_engine import only_sqlite


def test_user_lifecycle(cli, make_app):
    cli("user-create", "ana", "--password", "contraseña-larga", "--display-name", "Ana", "--groups", "RRHH, IT")
    out = cli("user-list").stdout
    assert "ana" in out and "IT,RRHH" in out and " none " in out          # los grupos, con su nombre; el rol de las nuevas

    assert cli("user-create", "ana", "--password", "contraseña-larga", ok=False).returncode != 0
    cli("user-update", "ana", "--disable")
    assert " no " in cli("user-list").stdout
    cli("user-update", "ana", "--enable", "--home-path", "/datos/ana")
    assert "/datos/ana" in cli("user-list").stdout
    cli("user-password", "ana", "--password", "otra-contraseña")
    cli("user-delete", "ana")
    assert "ana" not in cli("user-list").stdout


def test_password_too_short(cli):
    res = cli("user-create", "ana", "--password", "corta", ok=False)
    assert res.returncode != 0 and "al menos" in res.stderr


def test_unknown_user(cli):
    assert cli("user-delete", "nadie", ok=False).returncode != 0


def test_created_user_can_login(cli, write_config):
    from storageweb import create_app
    from tests.helpers import login

    cli("user-create", "ana", "--password", "contraseña-larga")
    app = create_app(str(write_config()))
    client = app.test_client()
    assert login(client, "ana", "contraseña-larga").status_code == 302


def test_check_config_and_audit(cli):
    assert "Configuración válida" in cli("config-check").stdout
    cli("audit-list", "--limit", "5")


@only_sqlite
def test_a_database_of_another_version_stops_everything_and_says_what_to_do(cli, tmp_path):
    """Con la de la 0.9.0 (sin ``state``) o la de una versión más nueva no arranca ni el servidor ni una orden: el motivo,
    sin traza, y el archivo como estaba."""
    db = tmp_path / "data" / "storageweb.db"
    db.parent.mkdir(exist_ok=True)

    def refused(text):
        before = db.read_bytes()
        for command in ("config-check", "db-init", "serve"):
            res = cli(command, ok=False)
            assert res.returncode == 2 and text in res.stderr and str(db) in res.stderr and "Traceback" not in res.stderr
        assert db.read_bytes() == before

    conn = connect(str(db))
    conn.executescript("CREATE TABLE settings (x INTEGER); PRAGMA user_version = 30;")
    conn.close()
    refused("es de una versión anterior de StorageWeb y no se puede actualizar")

    db.unlink()                                      # lo que dice el aviso: sin ella, arranca con una nueva
    cli("db-init")
    conn = connect(str(db))
    conn.execute("PRAGMA user_version = 999")
    conn.close()
    refused("es de una versión más nueva de StorageWeb (esquema 999")


@only_sqlite
def test_a_database_that_cannot_be_locked_says_so(cli, tmp_path, monkeypatch):
    """Lo que pasa en un disco SMB, o si otro programa la tiene cogida: el motivo, sin traza."""
    db = tmp_path / "data" / "storageweb.db"
    db.parent.mkdir(exist_ok=True)
    monkeypatch.setattr(connection, "WAIT_SECONDS", 0.1)
    holder = sqlite3.connect(str(db))
    holder.execute("CREATE TABLE other (x INTEGER)")
    holder.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(ConfigError, match="Si está en un disco de red"):
            prepare_database({"database": str(db)})
    finally:
        holder.close()


def test_bad_config(tmp_path):
    bad = tmp_path / "config.json"
    bad.write_text("{malo", encoding="utf-8")
    assert run_cli(bad, "user-list").returncode != 0


def test_password_stdin_and_user_exists(cli, write_config):
    cfg = write_config()
    assert run_cli(cfg, "user-exists", "eva").returncode == 1
    run_cli(cfg, "user-create", "eva", "--role", "admin", "--password-stdin", input="contraseña-por-stdin\n", ok=True)
    assert run_cli(cfg, "user-exists", "eva").returncode == 0

    from storageweb import create_app
    from tests.helpers import login
    app = create_app(str(cfg))
    assert login(app.test_client(), "eva", "contraseña-por-stdin").status_code == 302


def test_backup_and_restore_cli(cli, write_config, tmp_path):
    write_config()
    cli("user-create", "ana", "--password", "contraseña-larga")
    out = cli("backup-create", "--folder", str(tmp_path / "copias"), "--keep", "3").stdout.strip()
    assert out.endswith(".tar.gz") and Path(out).exists()
    assert "-manual-" not in out                                 # con --keep cuenta como automática
    assert "esquema" in cli("backup-list", "--folder", str(tmp_path / "copias")).stdout
    cli("user-delete", "ana")
    assert cli("backup-restore", out, ok=False).returncode == 1  # sin --force no reemplaza
    assert "Restaurada" in cli("backup-restore", out, "--force").stdout
    assert "ana" in cli("user-list").stdout
    audit_out = cli("audit-list", "--limit", "5").stdout
    assert "backup_restored" in audit_out


def test_settings_reset_cli(cli, write_config):
    from storageweb import create_app
    from storageweb.web.context import get_db, runtime, settings

    cfg = write_config()
    app = create_app(str(cfg))
    with app.test_request_context():
        new = {"app_name": "Roto"}
        runtime().save(get_db(), new, "root")
    with app.test_request_context():
        assert settings()["app_name"] == "Roto"
    assert "descartados" in cli("settings-reset").stdout
    with app.test_request_context():
        assert settings()["app_name"] == "StorageWeb"


def test_own_home_inside_the_allowed_folders(write_config, tmp_path):
    """``user-create --home`` y ``user-update --home`` miran ``storage.allowed_folders`` (Sistema → Carpetas del servidor)."""
    cfg = write_config({"storage": {"allowed_folders": [str(tmp_path / "data")]}})

    def run(*args):
        return run_cli(cfg, *args)
    outside = str(tmp_path / "fuera" / "ana")
    res = run("user-create", "ana", "--password", "contraseña-larga", "--home-path", outside)
    assert res.returncode != 0 and "permitidas" in res.stderr
    assert run("user-create", "ana", "--password", "contraseña-larga").returncode == 0
    res = run("user-update", "ana", "--home-path", outside)
    assert res.returncode != 0 and "permitidas" in res.stderr
    assert run("user-update", "ana", "--home-path", str(tmp_path / "data" / "ana")).returncode == 0


def test_user_commands_go_through_the_core(cli):
    """Los comandos de usuarios hacen lo mismo que la web (core/accounts): cambiar la contraseña o desactivar cierran
    las sesiones y todo queda en la auditoría como «cli». Es la vía de rescate: deja quitar el rol al último
    administrador (en la web no se puede)."""
    cli("user-create", "jefa", "--password", "contraseña-larga", "--role", "admin")
    cli("user-update", "jefa", "--role", "user")                   # el último administrador: aquí sí
    assert " user " in cli("user-list").stdout
    cli("user-password", "jefa", "--password", "otra-contraseña")
    cli("user-update", "jefa", "--disable")
    cli("user-delete", "jefa")
    log = cli("audit-list").stdout
    for action in ("user_created", "user_updated", "password_reset_by_admin", "user_disabled", "user_deleted"):
        assert action in log, action


def test_a_backup_is_by_hand_unless_scheduled(cli, write_config, tmp_path):
    """Tal cual, es una copia hecha a mano y no elimina nada; con --scheduled, automática y con la retención de los ajustes."""
    keep = {f"backup_keep_{step}": 0 for step in ("daily_count", "weekly_count", "monthly_count", "yearly_count")}
    write_config({"maintenance": {"backup_keep_count": 1, **keep}})
    folder = tmp_path / "data" / "backups"
    first, by_hand = (cli("backup-create", *args).stdout.strip() for args in (["--scheduled"], []))
    assert Path(by_hand).name.startswith("storageweb-backup-manual-") and Path(first).exists()
    last = cli("backup-create", "--scheduled").stdout.strip()
    assert {p.name for p in folder.glob("*.tar.gz")} == {Path(by_hand).name, Path(last).name}
    created = [line for line in cli("audit-list").stdout.splitlines() if "backup_created" in line]
    assert len(created) == 3
    assert "trigger=auto" in created[0] and "removed_count=1" in created[0] and "trigger=cli" in created[1]
    assert cli("backup-create", "--keep", "0", ok=False).returncode != 0
