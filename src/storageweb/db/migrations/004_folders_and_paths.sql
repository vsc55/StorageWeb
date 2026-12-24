-- 004: la carpeta de StorageWeb y las rutas se llaman igual en todas las tablas.
--
-- root_key es la clave guardada de una carpeta: «home» (la personal) o el uid de la compartida. Su dirección (address,
-- la de las URL) solo está en shares: se puede cambiar, y por eso no se guarda en ningún otro sitio. rel es la ruta de
-- un archivo o carpeta dentro de ella, y field el nombre con puntos de un ajuste («storage.hidden»), que no es una ruta.
-- Los índices y los disparadores que usan estas columnas los actualiza SQLite al renombrarlas.

ALTER TABLE uploads RENAME COLUMN root TO root_key;
ALTER TABLE uploads RENAME COLUMN dir_path TO staging_dir;
ALTER TABLE favorites RENAME COLUMN root TO root_key;
ALTER TABLE recent RENAME COLUMN root TO root_key;
ALTER TABLE share_links RENAME COLUMN root TO root_key;
ALTER TABLE trash RENAME COLUMN root TO root_key;
ALTER TABLE trash_favorites RENAME COLUMN root TO root_key;
ALTER TABLE trash_places RENAME COLUMN root TO root_key;
ALTER TABLE integrity_events RENAME COLUMN root TO root_key;
ALTER TABLE integrity_events RENAME COLUMN label TO root_label;
-- «<clave de la carpeta>:/<ruta>»: no es el target de la auditoría, que lleva la dirección
ALTER TABLE share_link_events RENAME COLUMN target TO target_key;
ALTER TABLE share_link_events RENAME COLUMN path TO rel;
ALTER TABLE settings_values RENAME COLUMN path TO field;
-- Lo que se movió dentro de un sitio: de rel a new_rel
ALTER TABLE search_moves RENAME COLUMN rel_from TO rel;
ALTER TABLE search_moves RENAME COLUMN rel_to TO new_rel;

-- Lo guardado en JSON: el historial de búsquedas de cada persona (buscar también en el contenido)
UPDATE users SET ui = json_set(ui, '$.search_history', (
    SELECT json_group_array(json(CASE WHEN json_type(h.value, '$.inside') IS NULL THEN h.value
           ELSE json_set(json_remove(h.value, '$.inside'), '$.search_content',
                         json(CASE json_type(h.value, '$.inside') WHEN 'true' THEN 'true' ELSE 'false' END)) END))
      FROM json_each(users.ui, '$.search_history') AS h))
 WHERE json_valid(ui) AND json_type(ui, '$.search_history') = 'array';
