-- El índice de Buscar pasa a su propio archivo (migrations/finder/; ADR 0031). Lo que había se copia allí justo antes de
-- esta migración (db/connection._copy_finder): las huellas de Integridad no se pierden.
DROP TABLE finder_text;
DROP TABLE finder_moves;
DROP TABLE finder_files;
DROP TABLE finder_folders;
