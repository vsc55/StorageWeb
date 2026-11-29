-- 012: «Recientes» con su propia tabla (core/recent.py), en vez de sacarlo de la auditoría: se puede buscar, ir por
-- páginas, quitar un elemento o vaciarla sin tocar la auditoría, y no depende de audit.min_level.
--
-- recent: lo último que cada persona abrió, descargó, subió o editó desde la web (no la unidad de red ni con tokens),
--   una fila por archivo con la última vez. root: «home» (su carpeta personal) o la compartida; rel: la ruta;
--   fold: la ruta sin acentos ni mayúsculas, para buscar (text.fold); action: download | upload | edit.
--   Renombrar o mover la arrastra; eliminar para siempre la quita; quitarla de la lista no toca nada más.
CREATE TABLE recent (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root    TEXT NOT NULL,
    rel     TEXT NOT NULL,
    fold    TEXT NOT NULL DEFAULT '',
    action  TEXT NOT NULL,
    ts      TEXT NOT NULL,
    PRIMARY KEY (user_id, root, rel)
);
-- La página: lo de una persona, lo más nuevo primero
CREATE INDEX idx_recent_user_ts ON recent(user_id, ts DESC);
-- Renombrar, mover o eliminar algo de una carpeta: lo de todos en esa ruta
CREATE INDEX idx_recent_rel ON recent(root, rel);

-- Lo que ya había, de la auditoría (lo mismo que enseñaba «Recientes»: la última vez de cada archivo). fold, aquí en
-- minúsculas (sin quitar acentos: SQLite no sabe); lo que se apunte desde ahora, como text.fold
INSERT OR IGNORE INTO recent (user_id, root, rel, fold, action, ts)
    SELECT u.id, substr(a.target, 1, instr(a.target, ':/') - 1), substr(a.target, instr(a.target, ':/') + 2),
           lower(substr(a.target, instr(a.target, ':/') + 2)), a.action, MAX(a.ts)
    FROM audit_log a JOIN users u ON u.username = a.username
    WHERE a.action IN ('download', 'upload', 'edit') AND instr(a.target, ':/') > 1
      AND length(a.target) > instr(a.target, ':/') + 1
      AND (a.detail IS NULL OR (a.detail NOT LIKE 'webdav%' AND a.detail NOT LIKE '%token=%'
                                AND a.detail NOT IN ('zip', 'trash')))
    GROUP BY u.id, a.target;
