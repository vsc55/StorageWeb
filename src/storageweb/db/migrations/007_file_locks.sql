-- file_locks: los archivos y carpetas que alguien tiene abiertos por la unidad de red (LOCK de WebDAV, ADR 0028).
-- place_key es el sitio de verdad (tipo de almacenamiento y ruta completa): dos carpetas compartidas que llevan al mismo
-- archivo comparten su bloqueo. root_key y rel, por dónde se pidió. shared: lo pueden tener varios a la vez. whole: con
-- todo lo que haya dentro.
CREATE TABLE file_locks (
    id           INTEGER PRIMARY KEY,
    uid          TEXT NOT NULL UNIQUE,
    place_key    TEXT NOT NULL,
    root_key     TEXT NOT NULL,
    rel          TEXT NOT NULL,
    shared       INTEGER NOT NULL DEFAULT 0,
    whole        INTEGER NOT NULL DEFAULT 0,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    client_owner TEXT,
    expires_at   TEXT NOT NULL,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at   TEXT
);
CREATE INDEX idx_file_locks_place_key ON file_locks(place_key);
CREATE INDEX idx_file_locks_user_id ON file_locks(user_id);
CREATE INDEX idx_file_locks_expires_at ON file_locks(expires_at);

-- El sitio de verdad de lo que está en marcha: nadie bloquea lo que se está moviendo o borrando.
ALTER TABLE pending_operations ADD COLUMN place_key TEXT;
ALTER TABLE pending_operations ADD COLUMN new_place_key TEXT;
