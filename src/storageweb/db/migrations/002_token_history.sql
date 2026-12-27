-- foreign_keys: off
-- El histórico de los tokens de API: revocar uno o que caduque ya no borra su fila.
-- * revoked_*: cuándo, quién (su nombre y su cuenta) y por qué (revoke_reason: owner, su dueño; admin; rotated, sustituido
--   al renovarlo; reconnected, sustituido al volver a conectarse la aplicación; account_deleted). revoke_note: el motivo
--   que escribió esa persona.
-- * expired_at: cuándo dejó de valer por su fecha o por la política de días (lo apunta la tarea token_cleanup, que también
--   borra los terminados hace más de security.api_token_keep_days días). Uno terminado no vuelve a valer.
-- * user_id pasa a poder quedar vacío: al eliminar la cuenta, sus tokens se revocan y siguen aquí con el nombre y el uid
--   que tenía (username, user_uid).
CREATE TABLE api_tokens_new (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER REFERENCES users(id) ON DELETE SET NULL,
    username        TEXT NOT NULL,
    user_uid        TEXT NOT NULL,
    label           TEXT NOT NULL,
    token_hash      TEXT NOT NULL UNIQUE,
    prefix          TEXT NOT NULL,
    scope           TEXT NOT NULL DEFAULT 'read' CHECK (scope IN ('read', 'write', 'admin')),
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    last_used_at    TEXT,
    last_ip         TEXT,
    last_user_agent TEXT,
    expires_at      TEXT,
    expired_at      TEXT,
    revoked_at      TEXT,
    revoked_by      TEXT,
    revoked_by_id   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    revoke_reason   TEXT CHECK (revoke_reason IN ('owner', 'admin', 'rotated', 'reconnected', 'account_deleted')),
    revoke_note     TEXT,
    updated_at      TEXT,
    created_by      TEXT,
    created_by_id   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by      TEXT,
    updated_by_id   INTEGER REFERENCES users(id) ON DELETE SET NULL
);
INSERT INTO api_tokens_new (id, user_id, username, user_uid, label, token_hash, prefix, scope, created_at, last_used_at,
                            last_ip, last_user_agent, expires_at, updated_at, created_by, created_by_id, updated_by,
                            updated_by_id)
    SELECT t.id, t.user_id, u.username, u.uid, t.label, t.token_hash, t.prefix, t.scope, t.created_at, t.last_used_at,
           t.last_ip, t.last_user_agent, t.expires_at, t.updated_at, t.created_by, t.created_by_id, t.updated_by,
           t.updated_by_id
    FROM api_tokens t JOIN users u ON u.id = t.user_id;
DROP TABLE api_tokens;
ALTER TABLE api_tokens_new RENAME TO api_tokens;
CREATE INDEX idx_api_tokens_user ON api_tokens(user_id);
