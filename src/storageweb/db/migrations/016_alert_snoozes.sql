-- 016: avisos del Resumen que cada administrador ha pospuesto (core/alerts.py, vista «Pendientes»): hasta cuándo no
-- los ve. Por clave de aviso (``alert(..., key, ...)``); los urgentes (danger) no se posponen.
CREATE TABLE alert_snoozes (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key     TEXT NOT NULL,
    until   TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
