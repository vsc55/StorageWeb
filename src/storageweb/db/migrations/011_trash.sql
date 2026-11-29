-- 011: papelera (core/trash.py, db/repositories/trash.py).
--
-- trash: lo borrado de cada carpeta de StorageWeb. Borrar mueve el archivo o la carpeta (con todo) a
-- «.sw-trash/<folder>/<nombre>» dentro de esa misma carpeta (personal o compartida), que nunca se lista ni se puede
-- abrir. Sin claves ajenas a propósito: la fila sobrevive a la cuenta (la papelera de una carpeta personal de alguien
-- que ya no está la sigue viendo un administrador). Dónde está de verdad: location + base (la ubicación y la ruta de
-- la carpeta de StorageWeb cuando se borró), así se encuentra aunque la cuenta o la carpeta compartida ya no exista.
--   root: «home» (owner_id/owner: de quién) o el nombre de la carpeta compartida (owner_id NULL).
--   rel: dónde estaba; name: su nombre; size: lo que ocupaba (carpetas: la suma, quizá «al menos»).
--   state: trash (en la papelera) | purged (eliminado para siempre: por quien tiene el permiso, la limpieza, o
--   borrado sin papelera; la fila queda para que «Recientes» no enseñe lo que ya no existe y se purga con la
--   retención de la auditoría). Restaurar borra la fila.
--   purge_reason: user (quien la ve), days, size (límites), missing (ya no estaba: alguien lo borró a mano),
--   direct (se borró sin papelera: desactivada en esa carpeta), forever (eliminado para siempre sin pasar por ella).
--   batch: el identificador de la tarea de «Eliminar» con varios elegidos (core/jobs.py) que lo mandó a la papelera;
--   NULL = se borró solo (un elemento desde la web, la unidad de red, VS Code). Para un futuro «deshacer este borrado».
--   folder: dónde está dentro de «.sw-trash»: repartido por los dos primeros caracteres del uid («ab/<uid>»: nunca
--   millones de carpetas en un mismo sitio).
--   ext: el tipo de la columna Tipo, para ordenar por él (la extensión en mayúsculas; '' en carpetas, sin extensión o
--   con una muy larga: core/trash.kind_of).
--   fold: el nombre para buscar (sin acentos ni mayúsculas, text.fold).
--   size_complete: 0 = «size» es «al menos»: al borrar se mide con un tiempo máximo y lo que falta lo termina la
--   tarea trash_measure.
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
    purge_reason  TEXT,
    batch         TEXT,
    folder        TEXT NOT NULL DEFAULT '',
    ext           TEXT NOT NULL DEFAULT '',
    fold          TEXT NOT NULL DEFAULT '',
    size_complete INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX idx_trash_deleted ON trash(state, deleted_at);
CREATE INDEX idx_trash_batch ON trash(batch);
-- Lo más antiguo de un sitio (límite de tamaño) y la comprobación diaria por trozos del uid
CREATE INDEX idx_trash_place ON trash(location, base, state, deleted_at, id);
CREATE INDEX idx_trash_place_uid ON trash(location, base, uid);
-- La página (db/repositories/trash.page) pide las carpetas y los archivos por separado (is_dir fijo: cada índice sirve
-- en los dos sentidos), de todo (un administrador) y de una carpeta, por nombre, tamaño, fecha y tipo. Por las demás
-- columnas («dónde estaba», «lo borró») se lee lo de esa carpeta (o todo) y se ordena.
CREATE INDEX idx_trash_list ON trash(state, is_dir DESC, fold, id);
CREATE INDEX idx_trash_root ON trash(root, owner_id, state, is_dir DESC, fold, id);
CREATE INDEX idx_trash_size ON trash(state, is_dir, size, id);
CREATE INDEX idx_trash_date ON trash(state, is_dir, deleted_at, id);
CREATE INDEX idx_trash_type ON trash(state, is_dir, ext, fold, id);
CREATE INDEX idx_trash_root_size ON trash(root, owner_id, state, is_dir, size, id);
CREATE INDEX idx_trash_root_date ON trash(root, owner_id, state, is_dir, deleted_at, id);
CREATE INDEX idx_trash_root_type ON trash(root, owner_id, state, is_dir, ext, fold, id);
-- Lo que cada uno borró en las compartidas: con lo que ocupa dentro, para contarlo sin leer las filas (el filtro de
-- carpetas de la página)
CREATE INDEX idx_trash_by ON trash(deleted_by_id, root, state, is_dir, size, size_complete);
-- «Recientes»: lo borrado en una ruta o en una de sus carpetas
CREATE INDEX idx_trash_rel ON trash(root, owner_id, rel);
-- Lo que falta por medir y lo eliminado que ya pasó la retención de la auditoría
CREATE INDEX idx_trash_partial ON trash(size_complete) WHERE size_complete = 0;
CREATE INDEX idx_trash_purged ON trash(purged_at) WHERE state = 'purged';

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

-- trash_places: lo que hay en la papelera de cada sitio (location + base, como trash): cuántos, cuánto ocupan y
-- cuántos están sin terminar de medir. Lo mantienen los disparadores de abajo en la misma transacción que cada cambio
-- de trash, así el límite de tamaño, las barras y el aviso del Resumen no recorren la tabla.
CREATE TABLE trash_places (
    location TEXT NOT NULL,
    base     TEXT NOT NULL,
    root     TEXT NOT NULL,
    owner_id INTEGER,
    owner    TEXT,
    items    INTEGER NOT NULL DEFAULT 0,
    size     INTEGER NOT NULL DEFAULT 0,
    partial  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (location, base)
);

CREATE TRIGGER trash_places_insert AFTER INSERT ON trash WHEN NEW.state = 'trash'
BEGIN
    INSERT INTO trash_places (location, base, root, owner_id, owner, items, size, partial)
        VALUES (NEW.location, NEW.base, NEW.root, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0)
        ON CONFLICT (location, base) DO UPDATE SET items = items + 1, size = size + excluded.size,
            partial = partial + excluded.partial, root = excluded.root, owner_id = excluded.owner_id,
            owner = excluded.owner;
END;

CREATE TRIGGER trash_places_delete AFTER DELETE ON trash WHEN OLD.state = 'trash'
BEGIN
    UPDATE trash_places SET items = items - 1, size = size - OLD.size, partial = partial - (OLD.size_complete = 0)
        WHERE location = OLD.location AND base = OLD.base;
    DELETE FROM trash_places WHERE location = OLD.location AND base = OLD.base AND items <= 0;
END;

CREATE TRIGGER trash_places_update AFTER UPDATE OF state, size, size_complete ON trash
BEGIN
    UPDATE trash_places SET items = items - 1, size = size - OLD.size, partial = partial - (OLD.size_complete = 0)
        WHERE OLD.state = 'trash' AND location = OLD.location AND base = OLD.base;
    INSERT INTO trash_places (location, base, root, owner_id, owner, items, size, partial)
        SELECT NEW.location, NEW.base, NEW.root, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0
        WHERE NEW.state = 'trash'
        ON CONFLICT (location, base) DO UPDATE SET items = items + 1, size = size + excluded.size,
            partial = partial + excluded.partial;
    DELETE FROM trash_places WHERE location = OLD.location AND base = OLD.base AND items <= 0;
END;

-- Cada carpeta compartida puede no tener papelera (1 = la tiene, si trash.enabled)
ALTER TABLE shares ADD COLUMN trash INTEGER NOT NULL DEFAULT 1;
