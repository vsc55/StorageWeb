-- 028: huellas y duplicados en el índice de Buscar (core/finder/index.py y core/finder/duplicates.py).
--
-- Cada archivo guarda lo que su almacenamiento da gratis al listar (core/backends: Entry) y lo que calcula la tarea:
-- etag      la marca de cambio (S3, Azure, WebDAV): si es la misma, no ha cambiado aunque cambie la fecha
-- file_id   un id que sobrevive a mover o renombrar (inodo del disco, File ID de SMB, «unique» de FTP, oc:fileid)
-- head      SHA-256 de los primeros 64 KB: solo de los que comparten tamaño con otro (un primer filtro barato)
-- hash      la huella del contenido; hash_kind dice cuál: «sha256» (la calcula StorageWeb, se compara con todas),
--           o la del servicio («md5» de Azure o WebDAV, «sha1» de WebDAV, «s3-etag» de S3: solo con las de su tipo)
-- gone_at   cuándo dejó de estar: se guarda un rato (core/finder/index.GONE_HOURS) por si aparece en otro sitio
--           (movido o renombrado): entonces se aprovecha lo leído, sin leerlo otra vez
ALTER TABLE search_files ADD COLUMN etag TEXT NOT NULL DEFAULT '';
ALTER TABLE search_files ADD COLUMN file_id TEXT NOT NULL DEFAULT '';
ALTER TABLE search_files ADD COLUMN head TEXT NOT NULL DEFAULT '';
ALTER TABLE search_files ADD COLUMN hash TEXT NOT NULL DEFAULT '';
ALTER TABLE search_files ADD COLUMN hash_kind TEXT NOT NULL DEFAULT '';
ALTER TABLE search_files ADD COLUMN gone_at TEXT;
CREATE INDEX idx_search_files_file_id ON search_files (place, file_id) WHERE file_id != '';
CREATE INDEX idx_search_files_hash ON search_files (hash_kind, hash) WHERE hash != '';
CREATE INDEX idx_search_files_size ON search_files (size) WHERE is_dir = 0;
CREATE INDEX idx_search_files_gone ON search_files (gone_at) WHERE gone_at IS NOT NULL;

-- Lo movido o renombrado que el índice reconoció (sin leerlo otra vez): la historia de un archivo en el explorador
-- (lo hecho desde StorageWeb ya está en la auditoría, con quién) y la cifra «Movidos sin releer» de Sistema → Buscador.
CREATE TABLE search_moves (
    id       INTEGER PRIMARY KEY,
    place    TEXT NOT NULL,
    rel_from TEXT NOT NULL,
    rel_to   TEXT NOT NULL,
    at       TEXT NOT NULL
);
CREATE INDEX idx_search_moves_to ON search_moves (place, rel_to);
CREATE INDEX idx_search_moves_at ON search_moves (at);
