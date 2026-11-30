-- foreign_keys: off
-- 015: tokens de API de alcance «admin» (la API de administración /api/v1/admin, core/tokens.py). SQLite no cambia un
-- CHECK: la tabla se reconstruye igual (mismas columnas, mismo orden, mismo índice) con el alcance nuevo.
CREATE TABLE api_tokens_new (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE,
    prefix       TEXT NOT NULL,
    scope        TEXT NOT NULL DEFAULT 'read' CHECK (scope IN ('read', 'write', 'admin')),
    created_at   TEXT NOT NULL,
    last_used_at TEXT,
    last_ip      TEXT,
    expires_at   TEXT
);
INSERT INTO api_tokens_new SELECT id, user_id, name, token_hash, prefix, scope, created_at, last_used_at, last_ip,
                                  expires_at FROM api_tokens;
DROP TABLE api_tokens;
ALTER TABLE api_tokens_new RENAME TO api_tokens;
CREATE INDEX idx_api_tokens_user ON api_tokens(user_id);
