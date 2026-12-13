"""Las tareas de mantenimiento (core/maintenance.py, sin Flask): limpiar la auditoría y compactar, y lo que hace
``run_due`` (limpiezas y copias automáticas)."""
import json

import pytest

from storageweb.core import audit, backups, maintenance, sessions
from storageweb.settings import load_config
from tests.helpers import config_file, db_user


@pytest.fixture
def cfg(tmp_path):
    return load_config(config_file(tmp_path, {"data_dir": str(tmp_path / "data")}))


def test_purge_and_vacuum(db_conn, tmp_path):
    db_conn.execute("INSERT INTO audit_log (ts, action) VALUES ('2000-01-01T00:00:00+00:00', 'viejo')")
    audit.log(db_conn, "nuevo")
    assert audit.purge_older(db_conn, 0) == 0
    assert audit.purge_older(db_conn, 30) == 1
    assert [r["action"] for r in audit.recent(db_conn, 5)] == ["nuevo"]
    database = db_conn.execute("PRAGMA database_list").fetchone()["file"]
    before, after = maintenance.vacuum(db_conn, database)
    assert before > 0 and after > 0
    stats = maintenance.db_stats(db_conn, database)
    assert stats["tables"]["audit_log"] == 1 and stats["size"] > 0


def test_run_due_cleans_and_backs_up(db_conn, tmp_path):
    database = db_conn.execute("PRAGMA database_list").fetchone()["file"]
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"data_dir": str(tmp_path / "d"), "database": database,
                             "maintenance": {"audit_retention_days": 10, "backup_keep": 2,
                                             "schedule": {"dependency_check": 0, "backup": 60}}}),  # (sale a internet)
                 encoding="utf-8")
    cfg = load_config(p)
    user = db_user(db_conn)
    sessions.create(db_conn, "viejo", user["id"], None, None)
    db_conn.execute("UPDATE sessions SET last_seen = '2000-01-01T00:00:00+00:00'")
    db_conn.execute("INSERT INTO audit_log (ts, action) VALUES ('2000-01-01T00:00:00+00:00', 'viejo')")
    db_conn.commit()
    done = maintenance.run_due(db_conn, cfg)
    # Más las de cada día que no dependen de nada (espacio del almacenamiento, miniaturas de serie encendidas,
    # enlaces caducados, papelera)
    assert done == ["cleanup", "upload_cleanup", "ipban_prune", "account_unblock", "audit_purge", "backup", "quota_measure",
                    "storage_usage", "thumbnail_cleanup", "link_cleanup", "trash_cleanup", "trash_check", "trash_measure"]
    assert sessions.get(db_conn, "viejo") is None and len(backups.list_backups(cfg)) == 1
    assert maintenance.run_due(db_conn, cfg) == []                    # nada pendiente hasta la próxima
    name = backups.list_backups(cfg)[0]["name"]
    assert backups.backup_path(cfg, name) is not None
    for bad in ("../x", "/etc/passwd", ".hidden", "no-existe.tar.gz"):
        assert backups.backup_path(cfg, bad) is None
