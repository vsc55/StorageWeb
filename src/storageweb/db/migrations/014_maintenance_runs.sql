-- 014: el historial de las tareas de mantenimiento (Sistema → Mantenimiento, «Historial» de cada tarea): una fila por
-- ejecución, la programada y la de «Ejecutar ahora», con quién, cuándo, cuánto tardó y lo que encontró (``result``:
-- las cifras, las notas y el error en JSON, sin traducir; core/maintenance.py). Se guardan las últimas de cada tarea
-- (db/repositories/maintenance_runs.py, KEEP).
CREATE TABLE maintenance_runs (
    id       INTEGER PRIMARY KEY,
    task     TEXT NOT NULL,
    started  TEXT NOT NULL,
    finished TEXT NOT NULL,
    seconds  REAL NOT NULL DEFAULT 0,
    by_user  TEXT NOT NULL DEFAULT 'system',
    by_hand  INTEGER NOT NULL DEFAULT 0,
    result   TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX idx_maintenance_runs_task ON maintenance_runs(task, id DESC);
