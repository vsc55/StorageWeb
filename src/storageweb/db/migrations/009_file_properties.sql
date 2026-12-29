-- file_properties: lo que un programa le apunta a un archivo o a una carpeta por la unidad de red (PROPPATCH de WebDAV):
-- Windows, sus fechas y sus atributos. Una fila por archivo. place_key es el sitio de verdad, como en file_locks. props,
-- en JSON: {"{espacio de nombres}nombre": "el XML de la propiedad"}. version, cómo era el archivo al apuntarlo: si ha
-- cambiado, la fecha que apuntó Windows ya no vale.
CREATE TABLE file_properties (
    id         INTEGER PRIMARY KEY,
    place_key  TEXT NOT NULL UNIQUE,
    props      TEXT NOT NULL,
    version    TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
