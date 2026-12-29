-- Lo que los procesos tienen que ver unos de otros. Se hace de nuevo en cada arranque: aquí solo hay cosas de ahora.
-- processes: los que están sirviendo.
CREATE TABLE processes (
    id           TEXT PRIMARY KEY,
    os_pid       INTEGER NOT NULL,
    is_restoring INTEGER NOT NULL DEFAULT 0,
    is_paused    INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at   TEXT
);

-- background_work: los trabajos y las búsquedas de cada proceso, para seguirlos y cancelarlos desde otro.
CREATE TABLE background_work (
    id               TEXT PRIMARY KEY,
    kind             TEXT NOT NULL,
    process_id       TEXT NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
    user_id          INTEGER NOT NULL,
    is_running       INTEGER NOT NULL DEFAULT 1,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    value            TEXT NOT NULL,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at       TEXT
);
CREATE INDEX idx_background_work_user_id ON background_work(user_id, kind);
CREATE INDEX idx_background_work_process_id ON background_work(process_id);

-- search_results: lo que lleva encontrado cada búsqueda.
CREATE TABLE search_results (
    work_id    TEXT NOT NULL REFERENCES background_work(id) ON DELETE CASCADE,
    position   INTEGER NOT NULL,
    value      TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    PRIMARY KEY (work_id, position)
) WITHOUT ROWID;

-- change_marks: lo que ha cambiado, para las páginas que se ponen al día solas. Cada cambio da un id nuevo y mayor.
CREATE TABLE change_marks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    watch_id   TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
CREATE INDEX idx_change_marks_created_at ON change_marks(created_at);

-- place_claims: los sitios donde alguien está guardando, moviendo o borrando ahora mismo.
CREATE TABLE place_claims (
    place_key  TEXT PRIMARY KEY,
    process_id TEXT NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
) WITHOUT ROWID;
CREATE INDEX idx_place_claims_process_id ON place_claims(process_id);

-- folder_usage: lo que ocupa cada carpeta con cuota. Los *_mono son del reloj del equipo, el mismo en todos los procesos.
CREATE TABLE folder_usage (
    folder_key    TEXT PRIMARY KEY,
    used_bytes    INTEGER NOT NULL,
    size_complete INTEGER NOT NULL,
    is_stale      INTEGER NOT NULL DEFAULT 0,
    is_unknown    INTEGER NOT NULL DEFAULT 0,
    measured_mono REAL NOT NULL,
    measured_at   TEXT NOT NULL,
    retry_mono    REAL NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT
) WITHOUT ROWID;

-- quota_reservations: lo que se está guardando ahora en cada una, que ya cuenta.
CREATE TABLE quota_reservations (
    id         TEXT PRIMARY KEY,
    folder_key TEXT NOT NULL,
    process_id TEXT NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
    held_bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
) WITHOUT ROWID;
CREATE INDEX idx_quota_reservations_folder_key ON quota_reservations(folder_key);
CREATE INDEX idx_quota_reservations_process_id ON quota_reservations(process_id);

-- quota_measures: las medidas en marcha, con lo que se escribe y se borra mientras tanto.
CREATE TABLE quota_measures (
    id            TEXT PRIMARY KEY,
    folder_key    TEXT NOT NULL,
    process_id    TEXT NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
    added_bytes   INTEGER NOT NULL DEFAULT 0,
    removed_bytes INTEGER NOT NULL DEFAULT 0,
    is_doubtful   INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT
) WITHOUT ROWID;
CREATE INDEX idx_quota_measures_folder_key ON quota_measures(folder_key);
CREATE INDEX idx_quota_measures_process_id ON quota_measures(process_id);
