-- Los intentos fallidos que frenan direcciones y cuentas (core/throttle.LoginThrottle), en la base de datos y no en
-- memoria: un reinicio ya no los olvida. Una fila por fallo y contador: «<entrada>:ip:<dirección>» o
-- «<entrada>:user:<cuenta>» (entrada vacía = la web; «dav:», la unidad de red; «link:», los enlaces con contraseña)
-- y cuándo (segundos desde 1970, UTC). Solo cuentan los de la última ventana de bloqueo; los más viejos se borran solos.
CREATE TABLE login_failures (
    id  INTEGER PRIMARY KEY,
    key TEXT NOT NULL,
    at  REAL NOT NULL
);
CREATE INDEX idx_login_failures_key ON login_failures (key, at);
CREATE INDEX idx_login_failures_at ON login_failures (at);
