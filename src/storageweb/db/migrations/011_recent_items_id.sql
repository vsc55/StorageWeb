-- foreign_keys: off
-- recent_items, con su id: lo del mismo segundo se ordena por él, lo último que se tocó primero. Antes se ordenaba por el
-- número de fila interno de SQLite, que otros motores no tienen. Los que ya hay lo reciben por orden de uso.
CREATE TABLE recent_items_new (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root_key      TEXT NOT NULL,
    rel           TEXT NOT NULL,
    rel_fold      TEXT NOT NULL DEFAULT '',
    action        TEXT NOT NULL,
    last_used_at  TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    UNIQUE (user_id, root_key, rel)
);
INSERT INTO recent_items_new (user_id, root_key, rel, rel_fold, action, last_used_at, created_at, updated_at, created_by,
                              created_by_id, updated_by, updated_by_id)
    SELECT user_id, root_key, rel, rel_fold, action, last_used_at, created_at, updated_at, created_by, created_by_id,
           updated_by, updated_by_id
    FROM recent_items ORDER BY last_used_at, rowid;
DROP TABLE recent_items;
ALTER TABLE recent_items_new RENAME TO recent_items;
CREATE INDEX idx_recent_items_user_last_used_at ON recent_items(user_id, last_used_at DESC, id DESC);
CREATE INDEX idx_recent_items_root_rel ON recent_items(root_key, rel);
CREATE INDEX idx_recent_items_last_used_at ON recent_items(last_used_at);
