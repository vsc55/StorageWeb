-- pending_operations: lo que se está moviendo, sustituyendo o borrando en este momento (core/files/operations.py). Se
-- apunta antes de tocar el almacenamiento y se borra al terminar: una fila que sigue ahí al arrancar es de un servidor
-- que se cortó a mitad, y con ella se mira en qué quedó y se termina. action: move, copy (encima de algo) o delete.
-- root_key y rel, lo que se mueve, se copia o se borra; new_root_key y new_rel, a dónde (NULL al borrar); incoming_rel y
-- aside_rel, con qué nombres se prepara lo nuevo y se aparta lo de antes mientras se sustituye (NULL si no se sustituye).
CREATE TABLE pending_operations (
    id           INTEGER PRIMARY KEY,
    action       TEXT NOT NULL CHECK (action IN ('move', 'copy', 'delete')),
    user_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    root_key     TEXT NOT NULL,
    rel          TEXT NOT NULL,
    new_root_key TEXT,
    new_rel      TEXT,
    incoming_rel TEXT,
    aside_rel    TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at   TEXT
);
CREATE INDEX idx_pending_operations_user_id ON pending_operations(user_id);
