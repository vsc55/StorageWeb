-- Lo que los procesos tienen que ver unos de otros. Se hace de nuevo en cada arranque: aquí solo hay cosas de ahora.
-- processes: los que están sirviendo.
CREATE TABLE processes (
    id           TEXT PRIMARY KEY,
    os_pid       INTEGER NOT NULL,
    is_restoring INTEGER NOT NULL DEFAULT 0,
    is_paused    INTEGER NOT NULL DEFAULT 0,
    in_use       TEXT NOT NULL DEFAULT '{}',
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
CREATE TABLE process_counters (
    name       TEXT NOT NULL,
    labels     TEXT NOT NULL,
    process_id TEXT NOT NULL,
    value      REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    PRIMARY KEY (name, labels, process_id)
) WITHOUT ROWID;
CREATE TABLE change_marks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    watch_id   TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
CREATE INDEX idx_change_marks_created_at ON change_marks(created_at);

-- claims: lo que alguien está haciendo ahora mismo y no puede hacer nadie más a la vez.
CREATE TABLE claims (
    claim_key  TEXT PRIMARY KEY,
    process_id TEXT NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
) WITHOUT ROWID;
CREATE INDEX idx_claims_process_id ON claims(process_id);

-- process_turns: quién hace lo que hace uno solo. Sin renovarlo a tiempo, pasa a otro. Los *_mono son del reloj del
-- equipo, el mismo en todos los procesos.
CREATE TABLE process_turns (
    name         TEXT PRIMARY KEY,
    process_id   TEXT NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
    expires_mono REAL NOT NULL,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at   TEXT
) WITHOUT ROWID;
CREATE INDEX idx_process_turns_process_id ON process_turns(process_id);

-- shown_values: cómo va lo que hay una vez para todos, para enseñarlo desde cualquiera.
CREATE TABLE shown_values (
    name       TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);

-- written_paths: lo que ha escrito StorageWeb, para que el índice lo repase y no parezca cambiado por fuera.
CREATE TABLE written_paths (
    place        TEXT NOT NULL,
    rel          TEXT NOT NULL,
    is_pending   INTEGER NOT NULL DEFAULT 1,
    written_mono REAL NOT NULL,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at   TEXT,
    PRIMARY KEY (place, rel)
) WITHOUT ROWID;
CREATE INDEX idx_written_paths_is_pending ON written_paths(is_pending, place);

-- seats: los sitios ocupados de lo que tiene un límite entre todos los procesos, y los que esperan.
CREATE TABLE seats (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    who        TEXT NOT NULL,
    process_id TEXT NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
    is_waiting INTEGER NOT NULL DEFAULT 0,
    since_mono REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
) WITHOUT ROWID;
CREATE INDEX idx_seats_name ON seats(name);
CREATE INDEX idx_seats_process_id ON seats(process_id);

-- folder_usage: lo que ocupa cada carpeta con cuota.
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
