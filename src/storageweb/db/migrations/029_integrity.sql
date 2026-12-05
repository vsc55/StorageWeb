-- 029: Seguridad → Integridad (core/integrity.py, core/finder/integrity.py). Lo cambiado fuera de StorageWeb y la
-- comprobación de que cada archivo sigue siendo el que era (su huella, search_files.hash).

-- La última vez que un archivo se leyó entero y su huella coincidía (la tarea «Verificar integridad»; al calcular la
-- huella, también): una vuelta completa comprueba los que hace más de integrity.cycle_days que no se comprueban.
ALTER TABLE search_files ADD COLUMN verified_at TEXT;
CREATE INDEX idx_search_files_verified ON search_files (verified_at) WHERE hash_kind = 'sha256';

-- Lo que hay que revisar, un caso por fila:
-- kind      modified = cambió fuera de StorageWeb; mismatch = mismo tamaño y fecha, otro contenido (disco o
--           manipulación); mass = muchos cambios fuera de StorageWeb en poco tiempo (posible ransomware)
-- root/label la carpeta de StorageWeb cuando se vio (nombre y nombre visible), rel la ruta (mass: vacía)
-- before_*  como estaba (lo último comprobado bien); after_* como está; count/detail: de mass, cuántos y un JSON
--           (extensiones nuevas, unos nombres, desde/hasta)
-- state     open | accepted («Es correcto»: closed_*)
CREATE TABLE integrity_events (
    id            INTEGER PRIMARY KEY,
    kind          TEXT NOT NULL,
    place         TEXT NOT NULL,
    root          TEXT NOT NULL DEFAULT '',
    label         TEXT NOT NULL DEFAULT '',
    rel           TEXT NOT NULL DEFAULT '',
    seen_at       TEXT NOT NULL,
    changed_at    TEXT,
    before_size   INTEGER,
    before_mtime  REAL,
    before_hash   TEXT NOT NULL DEFAULT '',
    before_at     TEXT,
    after_size    INTEGER,
    after_mtime   REAL,
    after_hash    TEXT NOT NULL DEFAULT '',
    count         INTEGER NOT NULL DEFAULT 0,
    detail        TEXT NOT NULL DEFAULT '',
    state         TEXT NOT NULL DEFAULT 'open',
    closed_at     TEXT,
    closed_by     TEXT,
    closed_by_id  INTEGER
);
CREATE INDEX idx_integrity_events_state ON integrity_events (state, seen_at);
CREATE INDEX idx_integrity_events_file ON integrity_events (place, rel);

-- Lo cambiado fuera de StorageWeb y lo comprobado, contado por trozos de 10 minutos (bucket: «2026-12-05T02:40», UTC;
-- de lo cambiado, cuándo cambió) y tipo (modified, created, removed, verified, mismatch): la pestaña Evolución y el
-- aviso de cambio masivo. Se guardan integrity.ACTIVITY_DAYS.
CREATE TABLE integrity_activity (
    place   TEXT NOT NULL,
    bucket  TEXT NOT NULL,
    what    TEXT NOT NULL,
    n       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (place, bucket, what)
);
CREATE INDEX idx_integrity_activity_bucket ON integrity_activity (bucket);
