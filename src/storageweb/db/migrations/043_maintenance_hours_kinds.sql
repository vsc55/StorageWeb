-- maintenance_hours.figures, con la clase de cada cifra en su clave («fixed:changed», «warn:outside», «bad:mismatch»):
-- una misma cifra puede ser de arreglo en una ejecución y solo de información en otra (los archivos puestos al día
-- del buscador, si no hay ninguno), así que la clase va con cada suma. Se vuelven a calcular del historial.
UPDATE maintenance_hours SET figures = COALESCE((
    SELECT json_group_object(k, total) FROM (
        SELECT json_extract(f.value, '$.kind') || ':' || json_extract(f.value, '$.key') AS k,
               SUM(json_extract(f.value, '$.value')) AS total
        FROM maintenance_runs r, json_each(r.result, '$.figures') f
        WHERE r.task = maintenance_hours.task AND json_valid(r.result)
          AND strftime('%Y-%m-%dT%H:00:00+00:00', r.started) = maintenance_hours.hour
          AND json_extract(f.value, '$.kind') IN ('fixed', 'warn', 'bad') AND json_extract(f.value, '$.value') > 0
        GROUP BY k)), '{}');
