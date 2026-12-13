-- Un resumen por tarea de mantenimiento y hora (Sistema → Mantenimiento → Ahora): cuántas veces se ejecutó, cuántas
-- con cambios, con avisos o fallidas, cuántas a mano, el tiempo y la suma de cada cifra que no es solo información
-- (figures: {clave: suma}). maintenance_runs guarda las últimas ejecuciones enteras de cada tarea (unas horas para las
-- que van cada pocos minutos); esto, todas, en poco sitio, los últimos 90 días. hour = la hora en UTC
-- («2026-12-13T19:00:00+00:00»).
CREATE TABLE maintenance_hours (
    task     TEXT NOT NULL,
    hour     TEXT NOT NULL,
    runs     INTEGER NOT NULL DEFAULT 0,
    fixed    INTEGER NOT NULL DEFAULT 0,
    warn     INTEGER NOT NULL DEFAULT 0,
    failed   INTEGER NOT NULL DEFAULT 0,
    by_hand  INTEGER NOT NULL DEFAULT 0,
    seconds  REAL NOT NULL DEFAULT 0,
    figures  TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (task, hour)
);
CREATE INDEX idx_maintenance_hours_hour ON maintenance_hours(hour);

-- Lo que ya hay en el historial, con la misma clasificación que core/maintenance.outcome: fallida (un error), con
-- avisos (cancelada o alguna cifra de aviso), con cambios (alguna cifra de arreglo) o en orden
INSERT INTO maintenance_hours (task, hour, runs, fixed, warn, failed, by_hand, seconds)
SELECT task, hour, COUNT(*), SUM(outcome = 'fixed'), SUM(outcome = 'warn'), SUM(outcome = 'failed'), SUM(by_hand),
       SUM(seconds)
FROM (SELECT task, by_hand, seconds, strftime('%Y-%m-%dT%H:00:00+00:00', started) AS hour,
             CASE WHEN COALESCE(json_extract(result, '$.error'), '') <> '' THEN 'failed'
                  WHEN COALESCE(json_extract(result, '$.cancelled'), 0)
                       OR EXISTS (SELECT 1 FROM json_each(result, '$.figures') f
                                  WHERE json_extract(f.value, '$.kind') IN ('warn', 'bad')
                                    AND json_extract(f.value, '$.value') > 0) THEN 'warn'
                  WHEN EXISTS (SELECT 1 FROM json_each(result, '$.figures') f
                               WHERE json_extract(f.value, '$.kind') = 'fixed'
                                 AND json_extract(f.value, '$.value') > 0) THEN 'fixed'
                  ELSE 'ok' END AS outcome
      FROM maintenance_runs WHERE json_valid(result))
GROUP BY task, hour;

UPDATE maintenance_hours SET figures = COALESCE((
    SELECT json_group_object(k, total) FROM (
        SELECT json_extract(f.value, '$.key') AS k, SUM(json_extract(f.value, '$.value')) AS total
        FROM maintenance_runs r, json_each(r.result, '$.figures') f
        WHERE r.task = maintenance_hours.task AND json_valid(r.result)
          AND strftime('%Y-%m-%dT%H:00:00+00:00', r.started) = maintenance_hours.hour
          AND json_extract(f.value, '$.kind') IN ('fixed', 'warn', 'bad') AND json_extract(f.value, '$.value') > 0
        GROUP BY k)), '{}');
