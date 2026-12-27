-- Los tokens de API por recoger (core/token_offers.py): un administrador decide el nombre, el alcance y la caducidad, y su
-- dueño lo recoge en Mi perfil. Aquí no hay ningún secreto: se genera al recogerlo, y entonces la fila se borra.
-- * expires_at: cuándo caducará el token (NULL = nunca); expiry_locked: su dueño no podrá cambiarlo al rotarlo.
-- * note: lo que el administrador le dice a su dueño.
-- * collect_until: hasta cuándo se puede recoger; pasado, la tarea token_cleanup lo retira.
CREATE TABLE api_token_offers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label           TEXT NOT NULL CHECK (label <> ''),
    scope           TEXT NOT NULL CHECK (scope IN ('read', 'write')),
    expires_at      TEXT,
    expiry_locked   INTEGER NOT NULL DEFAULT 0 CHECK (expiry_locked IN (0, 1)),
    note            TEXT,
    collect_until   TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at      TEXT,
    created_by      TEXT,
    created_by_id   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by      TEXT,
    updated_by_id   INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_api_token_offers_user ON api_token_offers(user_id);
