-- 014: ordenar la papelera por tamaño o por fecha sin recorrerla (db/repositories/trash.page).
--
-- La página pide las carpetas y los archivos por separado (is_dir = 1, luego 0): con is_dir fijo, cada índice sirve en
-- los dos sentidos. Por nombre ya estaban (idx_trash_list, idx_trash_root); estos son tamaño y fecha, de todo (un
-- administrador) y de una carpeta. Por las demás columnas se lee lo de esa carpeta (o todo) y se ordena.
CREATE INDEX idx_trash_size ON trash(state, is_dir, size, id);
CREATE INDEX idx_trash_date ON trash(state, is_dir, deleted_at, id);
CREATE INDEX idx_trash_root_size ON trash(root, owner_id, state, is_dir, size, id);
CREATE INDEX idx_trash_root_date ON trash(root, owner_id, state, is_dir, deleted_at, id);

-- Lo que cada uno borró en las compartidas: con lo que ocupa dentro, para contarlo sin leer las filas (el filtro de
-- carpetas de la página)
DROP INDEX idx_trash_by;
CREATE INDEX idx_trash_by ON trash(deleted_by_id, root, state, is_dir, size, size_complete);
