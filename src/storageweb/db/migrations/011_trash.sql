-- 011: papelera (core/trash.py).
--
-- trash: lo borrado de cada carpeta de StorageWeb. Borrar mueve el archivo o la carpeta (con todo) a
-- «.sw-trash/<uid>/<nombre>» dentro de esa misma carpeta (personal o compartida), que nunca se lista ni se puede
-- abrir. Sin claves ajenas a propósito: la fila sobrevive a la cuenta (la papelera de una carpeta personal de alguien
-- que ya no está la sigue viendo un administrador). Dónde está de verdad: location + base (la ubicación y la ruta de
-- la carpeta de StorageWeb cuando se borró), así se encuentra aunque la cuenta o la carpeta compartida ya no exista.
--   root: «home» (owner_id/owner: de quién) o el nombre de la carpeta compartida (owner_id NULL).
--   rel: dónde estaba; name: su nombre; size: lo que ocupaba (carpetas: la suma, quizá «al menos»).
--   state: trash (en la papelera) | purged (eliminado para siempre: por quien tiene el permiso, la limpieza, o
--   borrado sin papelera; la fila queda para que «Recientes» no enseñe lo que ya no existe y se purga con la
--   retención de la auditoría). Restaurar borra la fila.
--   purge_reason: user (quien la ve), days, size (límites), missing (ya no estaba: alguien lo borró a mano),
--   direct (se borró sin papelera: desactivada en esa carpeta).
CREATE TABLE trash (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,
    root          TEXT NOT NULL,
    owner_id      INTEGER,
    owner         TEXT,
    location      TEXT NOT NULL DEFAULT '',
    base          TEXT NOT NULL,
    rel           TEXT NOT NULL,
    name          TEXT NOT NULL,
    is_dir        INTEGER NOT NULL DEFAULT 0,
    size          INTEGER NOT NULL DEFAULT 0,
    deleted_at    TEXT NOT NULL,
    deleted_by    TEXT,
    deleted_by_id INTEGER,
    via           TEXT,
    state         TEXT NOT NULL DEFAULT 'trash' CHECK (state IN ('trash', 'purged')),
    purged_at     TEXT,
    purged_by     TEXT,
    purge_reason  TEXT
);
CREATE INDEX idx_trash_place ON trash(location, base, state);
CREATE INDEX idx_trash_root ON trash(root, owner_id, state);
CREATE INDEX idx_trash_deleted ON trash(state, deleted_at);

-- trash_favorites: las estrellas de lo que está en la papelera (de todos los usuarios), apartadas hasta que se
-- restaura (vuelven, aunque sea con otro nombre) o se elimina (se van). sub: la ruta dentro de lo borrado ('' = ello).
CREATE TABLE trash_favorites (
    trash_id   INTEGER NOT NULL REFERENCES trash(id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root       TEXT NOT NULL,
    sub        TEXT NOT NULL,
    is_dir     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_trash_favorites ON trash_favorites(trash_id);

-- Cada carpeta compartida puede no tener papelera (1 = la tiene, si trash.enabled)
ALTER TABLE shares ADD COLUMN trash INTEGER NOT NULL DEFAULT 1;
