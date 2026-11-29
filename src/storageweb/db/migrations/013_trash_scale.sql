-- 013: la papelera con muchos elementos (core/trash.py).
--
-- trash.folder: dónde está dentro de «.sw-trash». Lo nuevo se reparte por los dos primeros caracteres del uid
--   («ab/<uid>»: nunca millones de carpetas en un mismo sitio); lo de antes de esta migración sigue en «<uid>».
-- trash.ext: el tipo de la columna Tipo, para ordenar por él (la extensión en mayúsculas; '' en carpetas, sin
--   extensión o con una muy larga: core/trash.kind_of).
-- trash.fold: el nombre para buscar (sin acentos ni mayúsculas, text.fold; lo de antes, en minúsculas).
-- trash.size_complete: 0 = «size» es «al menos»: al borrar se mide con un tiempo máximo y lo que falta lo termina la
--   tarea trash_measure.
-- trash_places: lo que hay en la papelera de cada sitio (location + base, como trash): cuántos, cuánto ocupan y
--   cuántos están sin terminar de medir. Lo mantienen los disparadores de abajo en la misma transacción que cada
--   cambio de trash, así el límite de tamaño, las barras y el aviso del Resumen no recorren la tabla.
ALTER TABLE trash ADD COLUMN folder TEXT NOT NULL DEFAULT '';
ALTER TABLE trash ADD COLUMN ext TEXT NOT NULL DEFAULT '';
ALTER TABLE trash ADD COLUMN fold TEXT NOT NULL DEFAULT '';
ALTER TABLE trash ADD COLUMN size_complete INTEGER NOT NULL DEFAULT 1;

-- La extensión: rtrim(name, <todo lo que no es un punto>) deja el nombre hasta su último punto
UPDATE trash SET folder = uid, fold = lower(name),
    ext = CASE WHEN is_dir = 0 AND length(rtrim(name, replace(name, '.', ''))) > 1
                    AND length(name) - length(rtrim(name, replace(name, '.', ''))) BETWEEN 1 AND 8
               THEN upper(substr(name, length(rtrim(name, replace(name, '.', ''))) + 1)) ELSE '' END;

DROP INDEX idx_trash_place;
DROP INDEX idx_trash_root;
-- Lo más antiguo de un sitio (límite de tamaño) y la comprobación diaria por trozos del uid
CREATE INDEX idx_trash_place ON trash(location, base, state, deleted_at, id);
CREATE INDEX idx_trash_place_uid ON trash(location, base, uid);
-- La página: carpetas primero y por nombre, de todo (un administrador), de una carpeta o lo que borró cada uno
CREATE INDEX idx_trash_list ON trash(state, is_dir DESC, fold, id);
CREATE INDEX idx_trash_root ON trash(root, owner_id, state, is_dir DESC, fold, id);
CREATE INDEX idx_trash_by ON trash(deleted_by_id, root, state);
-- «Recientes»: lo borrado en una ruta o en una de sus carpetas
CREATE INDEX idx_trash_rel ON trash(root, owner_id, rel);
-- Lo que falta por medir y lo eliminado que ya pasó la retención de la auditoría
CREATE INDEX idx_trash_partial ON trash(size_complete) WHERE size_complete = 0;
CREATE INDEX idx_trash_purged ON trash(purged_at) WHERE state = 'purged';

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
INSERT INTO trash_places (location, base, root, owner_id, owner, items, size, partial)
    SELECT location, base, MAX(root), MAX(owner_id), MAX(owner), COUNT(*), SUM(size), SUM(size_complete = 0)
    FROM trash WHERE state = 'trash' GROUP BY location, base;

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
