-- El índice de Buscar, en su propio archivo al lado de la base de datos (db/connection.py; ADR 0031): lo que se va
-- escribiendo en él no hace esperar a lo demás, y se puede rehacer entero. Sus migraciones van aparte de las otras.

-- Un «sitio» (place) es un almacenamiento tal como lo distingue changes.folder_key: «tipo|descripción» (el disco
-- del servidor con su ruta, una ubicación con su dirección). Así una carpeta compartida a la que llegan varias
-- personas, o la carpeta personal de cada una, está una sola vez, y lo que cambia por StorageWeb se sabe dónde va.

-- Las carpetas de cada sitio y cuándo se listaron por última vez (listed_at NULL = nunca). dirty = 1: algo cambió en ella
-- por StorageWeb y hay que volver a listarla (esas y las nunca listadas van primero). Al listar una se apuntan sus
-- subcarpetas: así se recorre todo, poco a poco, y se retoma donde se quedó.
CREATE TABLE finder_folders (
    place      TEXT NOT NULL,
    rel        TEXT NOT NULL,  -- '' = la raíz del sitio
    listed_at  TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    dirty      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (place, rel)
);
CREATE INDEX idx_finder_folders_listed ON finder_folders(listed_at, place);
CREATE INDEX idx_finder_folders_dirty ON finder_folders(place) WHERE dirty = 1;

-- Lo que hay en cada carpeta: lo que se busca sin abrir nada (nombre, extensión, tamaño, fecha, si es carpeta).
-- text_state: '' = el texto aún no se ha leído, 'done' = leído (en finder_text), 'none' = no tiene (no es de un tipo
-- con texto o no se pudo leer), 'skip' = no se guarda (el sitio no lo permite o el índice no lleva texto).
CREATE TABLE finder_files (
    id          INTEGER PRIMARY KEY,
    place       TEXT NOT NULL,
    rel         TEXT NOT NULL,
    parent      TEXT NOT NULL,
    name        TEXT NOT NULL,
    name_fold   TEXT NOT NULL,  -- el nombre sin mayúsculas ni tildes
    ext         TEXT NOT NULL DEFAULT '',
    is_dir      INTEGER NOT NULL DEFAULT 0,
    size        INTEGER NOT NULL DEFAULT 0,
    mtime       REAL,
    text_state  TEXT NOT NULL DEFAULT '',
    -- huellas y duplicados en el índice del Buscador (core/finder/index.py y core/finder/duplicates.py).
    --
    -- Cada archivo guarda lo que su almacenamiento da gratis al listar (core/backends: Entry) y lo que calcula la tarea:
    -- etag        la marca de cambio (S3, Azure, WebDAV): si es la misma, no ha cambiado aunque cambie la fecha
    -- storage_id  un id que sobrevive a mover o renombrar (inodo del disco, File ID de SMB, «unique» de FTP, oc:fileid)
    -- head_hash   SHA-256 de los primeros 64 KB: solo de los que comparten tamaño con otro (un primer filtro barato)
    -- hash        la huella del contenido; hash_kind dice cuál: «sha256» (la calcula StorageWeb, se compara con todas),
    --             o la del servicio («md5» de Azure o WebDAV, «sha1» de WebDAV, «s3-etag» de S3: solo con las de su tipo)
    -- gone_at     cuándo dejó de estar: se guarda un rato (finder.gone_keep_hours) por si aparece en otro sitio
    --             (movido o renombrado): entonces se aprovecha lo leído, sin leerlo otra vez
    etag        TEXT NOT NULL DEFAULT '',
    storage_id  TEXT NOT NULL DEFAULT '',
    head_hash   TEXT NOT NULL DEFAULT '',
    hash        TEXT NOT NULL DEFAULT '',
    hash_kind   TEXT NOT NULL DEFAULT '',
    gone_at     TEXT,
    -- Seguridad → Integridad (core/integrity.py, core/finder/integrity.py). Lo cambiado fuera de StorageWeb y la
    -- comprobación de que cada archivo sigue siendo el que era (su huella, hash).
    -- La última vez que un archivo se leyó entero y su huella coincidía (la tarea «Verificar integridad»; al calcular la
    -- huella, también): una vuelta completa comprueba los que hace más de integrity.cycle_days que no se comprueban.
    verified_at TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at  TEXT,
    UNIQUE (place, rel)
);
CREATE INDEX idx_finder_files_parent ON finder_files(place, parent);
CREATE INDEX idx_finder_files_text ON finder_files(text_state, place);
CREATE INDEX idx_finder_files_storage_id ON finder_files(place, storage_id) WHERE storage_id != '';
CREATE INDEX idx_finder_files_hash ON finder_files(hash_kind, hash) WHERE hash != '';
CREATE INDEX idx_finder_files_size ON finder_files(size) WHERE is_dir = 0;
CREATE INDEX idx_finder_files_gone ON finder_files(gone_at) WHERE gone_at IS NOT NULL;
CREATE INDEX idx_finder_files_verified ON finder_files(verified_at) WHERE hash_kind = 'sha256';

-- El texto de dentro (rowid = finder_files.id): «body» sin mayúsculas ni tildes, para buscar (trigramas: vale
-- cualquier trozo de 3 letras o más), y «raw» tal cual, para enseñar el trozo que coincide.
CREATE VIRTUAL TABLE finder_text USING fts5(body, raw UNINDEXED, tokenize = 'trigram');

-- Lo movido o renombrado que el índice reconoció (sin leerlo otra vez), de rel a new_rel: la historia de un archivo en el
-- explorador (lo hecho desde StorageWeb ya está en la auditoría, con quién) y la cifra «Movidos sin releer» de Sistema →
-- Buscador.
CREATE TABLE finder_moves (
    id         INTEGER PRIMARY KEY,
    place      TEXT NOT NULL,
    rel        TEXT NOT NULL,
    new_rel    TEXT NOT NULL,
    at         TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
CREATE INDEX idx_finder_moves_to ON finder_moves(place, new_rel);
CREATE INDEX idx_finder_moves_at ON finder_moves(at);
