"""Las tareas de mantenimiento (core/maintenance.py, sin Flask): limpiar la auditoría y compactar, y lo que hace
``run_due`` (limpiezas y copias automáticas)."""
import json

import pytest

from storageweb.core import audit, backups, maintenance, sessions
from storageweb.core import database as db_core
from storageweb.settings import load_config
from tests.helpers import config_file, db_user


@pytest.fixture
def cfg(tmp_path):
    return load_config(config_file(tmp_path, {"data_dir": str(tmp_path / "data")}))


def test_purge_and_vacuum(db_conn, tmp_path):
    db_conn.execute("INSERT INTO audit_log (at, action) VALUES ('2000-01-01T00:00:00+00:00', 'viejo')")
    audit.log(db_conn, "nuevo")
    assert audit.delete_before_days(db_conn, 0) == 0
    assert audit.delete_before_days(db_conn, 30) == 1
    assert [r["action"] for r in audit.recent(db_conn, 5)] == ["nuevo"]
    before, after = db_core.vacuum(db_conn)
    assert before > 0 and after > 0
    found = db_core.overview(db_conn, {"timezone": "UTC"}, None, None)
    audit_part = next(p for p in found["parts"]["rows"] if p["key"] == "audit")
    assert found["size"] > 0 and "1 entrada" in audit_part["hint"] and found["schema_version"] > 0
    assert found["integrity"] is None and db_core.check_integrity(db_conn, "ana")["ok"]
    assert db_core.overview(db_conn, {"timezone": "UTC"}, None, None)["integrity"]["checked_by"] == "ana"


def test_database_size_history_and_growth(db_conn):
    """Un tamaño por día (la tarea Espacio de almacenamiento); la gráfica, con la media por día."""
    from datetime import date
    db_core.note_size(db_conn, {"timezone": "UTC"})
    db_core.note_size(db_conn, {"timezone": "UTC"})            # el mismo día: uno solo
    state = maintenance.state(db_conn)
    assert len(state[db_core.SIZE_KEY]) == 1
    grown = db_core.growth({db_core.SIZE_KEY: [{"date": "2026-12-01", "size": 1000}, {"date": "2026-12-11", "size": 3000}]},
                           date(2026, 12, 11))
    assert grown["per_day"] == 200 and grown["bars"][-1]["today"] and grown["bars"][-1]["percent"] == 100


def test_run_due_cleans_and_backs_up(db_conn, tmp_path):
    database = db_conn.execute("PRAGMA database_list").fetchone()["file"]
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"data_dir": str(tmp_path / "d"), "database": database,
                             "maintenance": {"audit_keep_days": 10, "backup_keep_count": 2,
                                             "schedule": {"vulnerability_check": 0, "backup": 60}}}),  # (sale a internet)
                 encoding="utf-8")
    cfg = load_config(p)
    user = db_user(db_conn)
    sessions.create(db_conn, "viejo", user["id"], None, None)
    db_conn.execute("UPDATE sessions SET last_seen_at = '2000-01-01T00:00:00+00:00'")
    db_conn.execute("INSERT INTO audit_log (at, action) VALUES ('2000-01-01T00:00:00+00:00', 'viejo')")
    db_conn.commit()
    done = maintenance.run_due(db_conn, cfg)
    # Más las de cada día que no dependen de nada (espacio del almacenamiento, miniaturas de serie encendidas,
    # enlaces caducados, papelera)
    assert done == ["session_cleanup", "token_cleanup", "upload_cleanup", "recent_cleanup",
                    "property_cleanup", "ip_ban_cleanup", "one_time_cleanup", "account_unblock", "audit_cleanup",
                    "backup", "quota_measure", "storage_usage", "thumbnail_cleanup",
                    "link_cleanup", "trash_cleanup", "trash_check", "trash_measure"]
    assert sessions.get(db_conn, "viejo") is None and len(backups.list_backups(cfg)) == 1
    assert maintenance.run_due(db_conn, cfg) == []                    # nada pendiente hasta la próxima
    name = backups.list_backups(cfg)[0]["name"]
    assert backups.backup_path(cfg, name) is not None
    for bad in ("../x", "/etc/passwd", ".hidden", "no-existe.tar.gz"):
        assert backups.backup_path(cfg, bad) is None


def test_outcome_of_a_run():
    assert maintenance.outcome({"error": "x"}) == "failed"
    assert maintenance.outcome({"cancelled": True}) == "warn"
    assert maintenance.outcome({"figures": [{"key": "a", "value": 2, "kind": "bad"}]}) == "warn"
    assert maintenance.outcome({"figures": [{"key": "a", "value": 2, "kind": "fixed"}]}) == "fixed"
    assert maintenance.outcome({"figures": [{"key": "a", "value": 0, "kind": "fixed"}]}) == "ok"
    assert maintenance.outcome(None) == "ok"


def test_every_run_counts_in_its_hour_and_now_adds_them_up(db_conn):
    """Todas las ejecuciones (también las que no dejan nada en el historial) suman en su hora, con la clase de cada
    cifra en su clave; Ahora las cuenta por periodo, con lo que hizo y lo que quedó para revisar."""
    import dataclasses
    from storageweb.core import maintenance_now
    cfg = {"timezone": "UTC"}
    base = maintenance.find_task("session_cleanup")

    def fixes(conn, cfg, run):
        run.figure("sessions", 3, "Expired sessions closed", "fixed")

    def quiet(conn, cfg, run):
        run.figure("sessions", 0, "Expired sessions closed", "info")

    def warns(conn, cfg, run):
        run.figure("odd", 2, "Odd things", "warn")

    for fn in (fixes, quiet, quiet, warns):
        maintenance.run_task(db_conn, cfg, dataclasses.replace(base, run=fn))
    hours = maintenance.hours_since(db_conn, None)
    assert len(hours) == 1 and hours[0]["runs"] == 4 and hours[0]["fixed"] == 1 and hours[0]["warn"] == 1
    assert hours[0]["figures"] == {"fixed:sessions": 3, "warn:odd": 2}
    found = maintenance_now.overview(db_conn, cfg, "24h")
    assert found["totals"]["run_count"] == 4 and found["totals"]["done_count"] == 3 and found["totals"]["warn"] == 1
    assert sum(c["total"] for c in found["columns"]) == 4
    assert [d["value"] for d in found["done"]] == [3]
    assert found["review"][0]["name"] == "session_cleanup" and found["review"][0]["figures"] == ["2 · Odd things"]
    assert found["grid"][0]["name"] == "session_cleanup" and found["grid"][0]["cells"][-1]["outcome"] == "warn"


def test_history_runs_and_summary_days_settings(db_conn):
    """maintenance.max_history_runs: las ejecuciones enteras que se guardan de cada tarea (0 = todas);
    maintenance.summary_keep_days: los días del resumen por hora (0 = siempre)."""
    import dataclasses
    base = maintenance.find_task("session_cleanup")

    def fixes(conn, cfg, run):
        run.figure("sessions", 1, "Expired sessions closed", "fixed")

    for keep, expected in ((2, 2), (0, 5)):
        db_conn.execute("DELETE FROM maintenance_runs")
        cfg = {"timezone": "UTC", "maintenance": {"max_history_runs": keep, "summary_keep_days": 0}}
        for _i in range(5):
            maintenance.run_task(db_conn, cfg, dataclasses.replace(base, run=fixes))
        assert len(maintenance.history(db_conn, "session_cleanup", 50)) == expected
    db_conn.execute("INSERT INTO maintenance_hours (task, hour, runs) VALUES ('session_cleanup', '2000-01-01T00:00:00+00:00', 1)")
    maintenance.run_task(db_conn, {"timezone": "UTC", "maintenance": {"summary_keep_days": 0}}, dataclasses.replace(base, run=fixes))
    assert maintenance.hours_oldest(db_conn).startswith("2000")                 # 0 = siempre
    maintenance.run_task(db_conn, {"timezone": "UTC", "maintenance": {"summary_keep_days": 30}}, dataclasses.replace(base, run=fixes))
    assert not maintenance.hours_oldest(db_conn).startswith("2000")


def test_retention_settings_reach_their_code(db_conn, tmp_path):
    """Los topes que eran fijos, de los ajustes: el historial de búsquedas, la historia de espacio y de tamaño, las
    medidas del explorador y los envíos de notificaciones."""
    from storageweb.core.finder import history as search_history
    from storageweb.core.locations import space
    from storageweb.core.notifications import tasks as notify_tasks
    items = [{"q": f"q{i}", "at": "2026-01-01T00:00:00+00:00"} for i in range(30)]
    assert len(search_history._clean(items, 5)) == 5 and len(search_history._clean(items)) == 30
    days = [{"date": f"2026-01-{d:02d}", "used": d} for d in range(1, 31)]
    assert len(space.keep_days(days, {"maintenance": {"space_history_keep_days": 7}})) == 7
    assert len(space.keep_days(days, {"maintenance": {"space_history_keep_days": 0}})) == 30
    for _i in range(3):
        db_core.note_size(db_conn, {"timezone": "UTC", "maintenance": {"db_size_keep_days": 1}})
    assert len(maintenance.state(db_conn)[db_core.SIZE_KEY]) == 1
    assert notify_tasks.cleanup_history(db_conn, 0) == 0                  # 0 = no se borra nada


def test_old_recent_entries_leave_the_list(db_conn):
    """*Recientes antiguos*: lo de hace más de ``storage.recent_keep_days`` días sale de los Recientes de todos; lo nuevo
    se queda. Con 0 (siempre), la tarea no tiene nada que hacer (no se ejecuta)."""
    from storageweb.clock import iso_ago, now_iso
    from storageweb.core import maintenance
    from storageweb.db.repositories import recent as repo
    user = db_user(db_conn)
    repo.touch(db_conn, user["id"], "home", "viejo.txt", "viejo.txt", "download", iso_ago(days=400))
    repo.touch(db_conn, user["id"], "home", "nuevo.txt", "nuevo.txt", "download", now_iso())
    task = maintenance.find_task("recent_cleanup")
    assert not task.available({"storage": {"recent_keep_days": 0}})
    run = maintenance.run_task(db_conn, {"storage": {"recent_keep_days": 365}}, task)
    assert {f["key"]: f["value"] for f in run.figures}["removed"] == 1
    left = [r["rel"] for r in db_conn.execute("SELECT rel FROM recent_items").fetchall()]
    assert left == ["nuevo.txt"]
