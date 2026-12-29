-- one_time_values: lo que vale una sola vez y unos minutos (el código de /connect, un inicio de sesión a medias, los
-- códigos de recuperación hasta que se enseñan…), para que lo gastado en un proceso no valga en otro. Lo que lo nombra
-- va como hash (key_hash) y lo que hay que recuperar, cifrado (value_enc). Sin value_enc es solo una marca: ya se usó.
CREATE TABLE one_time_values (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,
    key_hash   TEXT NOT NULL,
    user_id    INTEGER REFERENCES users(id) ON DELETE CASCADE,
    value_enc  TEXT,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    UNIQUE (kind, key_hash)
);
CREATE INDEX idx_one_time_values_expires_at ON one_time_values(expires_at);
CREATE INDEX idx_one_time_values_user_id ON one_time_values(user_id);
