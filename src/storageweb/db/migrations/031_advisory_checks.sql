-- Vulnerabilidades: el historial de las comprobaciones, para la pestaña Estado (cómo ha ido y qué ha pasado). Una fila
-- por comprobación: sus cifras y, en ``data`` (JSON), qué bibliotecas estaban instaladas en qué versión, cuáles listas
-- para actualizar, esperando al plazo o con vulnerabilidades (core/advisory_history.py). Se borra lo más viejo que
-- ``advisories.history_days``.
CREATE TABLE advisory_checks (
    id          INTEGER PRIMARY KEY,
    at          TEXT    NOT NULL,          -- cuándo acabó (ISO, UTC)
    packages    INTEGER NOT NULL DEFAULT 0,
    vulnerable  INTEGER NOT NULL DEFAULT 0, -- bibliotecas con vulnerabilidades
    advisories  INTEGER NOT NULL DEFAULT 0, -- vulnerabilidades (avisos) en total
    ready       INTEGER NOT NULL DEFAULT 0, -- listas para actualizar (cumplían el plazo al comprobar)
    waiting     INTEGER NOT NULL DEFAULT 0, -- con una versión nueva que aún no lo cumplía
    data        TEXT    NOT NULL DEFAULT '{}'
);
CREATE INDEX idx_advisory_checks_at ON advisory_checks (at);
