-- 002: las lecturas de /metrics (Sistema → Monitorización, pestaña Ahora).
--
-- Cada lectura, sumada por hora (hour: la hora en UTC, en punto, «2026-12-19T14:00:00+00:00»), dirección y cómo
-- entró (way: token, network —una red de metrics.allowed_networks—, local —el propio servidor, sin token ni redes— o
-- refused; reason, solo en las rechazadas: bad_token o not_allowed). reads = cuántas; seconds y bytes = lo que se
-- tardó en responder y lo que se envió, sumados; agent = el User-Agent de la última (recortado); last_at = cuándo
-- llegó la última. Nunca el token. Del sistema: solo las fechas. Se guardan metrics.reads_days días
-- (core/monitoring/reads.py).
CREATE TABLE metrics_reads (
    hour     TEXT NOT NULL,
    ip       TEXT NOT NULL,
    way      TEXT NOT NULL,
    reason   TEXT NOT NULL DEFAULT '',
    reads    INTEGER NOT NULL DEFAULT 0,
    seconds  REAL NOT NULL DEFAULT 0,
    bytes    INTEGER NOT NULL DEFAULT 0,
    agent    TEXT NOT NULL DEFAULT '',
    last_at  TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    PRIMARY KEY (hour, ip, way, reason)
);
