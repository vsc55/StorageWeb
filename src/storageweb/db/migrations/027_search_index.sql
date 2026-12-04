-- 027: el índice de la página Buscar (storage.search_engine = «index»; core/finder/index.py). Lo rellena la tarea de
-- mantenimiento «search_index» carpeta a carpeta; se puede vaciar entero sin perder nada (se rehace).
--
-- Un «sitio» (place) es un almacenamiento tal como lo distingue changes.folder_key: «tipo|descripción» (el disco
-- del servidor con su ruta, una ubicación con su dirección). Así una carpeta compartida a la que llegan varias
-- personas, o la carpeta personal de cada una, está una sola vez, y lo que cambia por StorageWeb se sabe dónde va.

-- Las carpetas de cada sitio y cuándo se listaron por última vez (NULL = nunca; '0' = algo cambió en ella por
-- StorageWeb: hay que volver a listarla; las dos van primero). Al listar una se apuntan sus subcarpetas: así se
-- recorre todo, poco a poco, y se retoma donde se quedó.
CREATE TABLE search_folders (
    place     TEXT NOT NULL,
    rel       TEXT NOT NULL,                 -- '' = la raíz del sitio
    listed_at TEXT,
    PRIMARY KEY (place, rel)
);
CREATE INDEX idx_search_folders_listed ON search_folders (listed_at, place);

-- Lo que hay en cada carpeta: lo que se busca sin abrir nada (nombre, extensión, tamaño, fecha, si es carpeta).
-- text_state: '' = el texto aún no se ha leído, 'done' = leído (en search_text), 'none' = no tiene (no es de un tipo
-- con texto o no se pudo leer), 'skip' = no se guarda (el sitio no lo permite o el índice no lleva texto).
CREATE TABLE search_files (
    id         INTEGER PRIMARY KEY,
    place      TEXT NOT NULL,
    rel        TEXT NOT NULL,
    parent     TEXT NOT NULL,
    name       TEXT NOT NULL,
    fold       TEXT NOT NULL,                -- el nombre sin mayúsculas ni tildes
    ext        TEXT NOT NULL DEFAULT '',
    is_dir     INTEGER NOT NULL DEFAULT 0,
    size       INTEGER NOT NULL DEFAULT 0,
    mtime      REAL,
    text_state TEXT NOT NULL DEFAULT '',
    UNIQUE (place, rel)
);
CREATE INDEX idx_search_files_parent ON search_files (place, parent);
CREATE INDEX idx_search_files_text ON search_files (text_state, place);

-- El texto de dentro (rowid = search_files.id): «body» sin mayúsculas ni tildes, para buscar (trigramas: vale
-- cualquier trozo de 3 letras o más), y «raw» tal cual, para enseñar el trozo que coincide.
CREATE VIRTUAL TABLE search_text USING fts5(body, raw UNINDEXED, tokenize = 'trigram');
