-- 026: cómo quiere ver cada persona las tablas de la web (core/people.ui/set_ui): un objeto JSON por clave, p. ej.
-- «{"browse": {"columns": [["size", 110], ["added_by", 0]], "details": false}}» (el explorador de archivos:
-- core/files.browse_layout). NULL = todo de serie.
ALTER TABLE users ADD COLUMN ui TEXT;
