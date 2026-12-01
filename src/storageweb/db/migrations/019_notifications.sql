-- 019: notificaciones (core/notify/): la cola de lo que hay que enviar por correo, Microsoft Teams o webhook, que es
-- también su historial (Sistema → Notificaciones). Una fila por suceso y canal:
-- * audience: 'admin' (a los destinatarios del canal) o 'user' (aviso personal a user_id, solo por correo).
-- * event: la clave del tipo de aviso (core/notify/events.py); payload: lo que hace falta para escribirlo (JSON).
-- * ref: lo que identifica el suceso para no repetirlo (el enlace que caduca, el aviso del Resumen…), o NULL.
-- * state: pending (por enviar o por reintentar desde next_try), sent, failed (agotó los intentos) o skipped (no se
--   envió: el canal se apagó, la persona no tiene correo o ya no lo quiere); error: el último fallo.
-- Los avisos que llegan juntos al mismo destino salen en un solo mensaje. Se borran solas a los 30 días.
CREATE TABLE notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    event      TEXT NOT NULL,
    channel    TEXT NOT NULL,
    audience   TEXT NOT NULL CHECK (audience IN ('admin', 'user')),
    user_id    INTEGER REFERENCES users(id) ON DELETE CASCADE,
    ref        TEXT,
    payload    TEXT NOT NULL DEFAULT '{}',
    state      TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'sent', 'failed', 'skipped')),
    tries      INTEGER NOT NULL DEFAULT 0,
    next_try   TEXT,
    sent_at    TEXT,
    recipient  TEXT,
    error      TEXT
);
CREATE INDEX idx_notifications_pending ON notifications(state, next_try) WHERE state = 'pending';
CREATE INDEX idx_notifications_ref ON notifications(event, ref, created_at) WHERE ref IS NOT NULL;
CREATE INDEX idx_notifications_created ON notifications(created_at);

-- Los avisos personales que cada persona quiere o no («{"link_upload": false}»); NULL o sin la clave = el de serie
ALTER TABLE users ADD COLUMN notify TEXT;
