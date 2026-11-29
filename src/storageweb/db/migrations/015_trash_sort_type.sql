-- 015: ordenar la papelera por tipo sin recorrerla (db/repositories/trash.page), de todo y de una carpeta, como la
-- 014 con el tamaño y la fecha (con un millón de filas en una carpeta: de 4,6 s a milisegundos).
CREATE INDEX idx_trash_type ON trash(state, is_dir, ext, fold, id);
CREATE INDEX idx_trash_root_type ON trash(root, owner_id, state, is_dir, ext, fold, id);
