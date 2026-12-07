-- Seguridad → Auditoría → Resumen: las columnas por nivel (ts, level) y «Desde dónde» (ts, ip) de un periodo, sin leer
-- la tabla fila a fila: con decenas de miles de entradas, de ~550 ms a la mitad.
CREATE INDEX IF NOT EXISTS idx_audit_ts_level_ip ON audit_log(ts, level, ip);
