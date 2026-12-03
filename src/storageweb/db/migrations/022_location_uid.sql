-- Las ubicaciones se identifican por un uid (un UUID), no por un nombre escrito a mano: la columna «name» pasa a
-- «uid», y las que ya había reciben uno aleatorio. Sus referencias guardadas desde la web (carpetas compartidas,
-- carpeta personal, copia fuera) cambian con él; sus opciones, por la clave ajena (ON UPDATE CASCADE). Los modos
-- (mantenimiento, solo lectura) iban por nombre: se quitan. Lo demás que iba por nombre (la última prueba, el
-- espacio) se rehace solo, y lo que no se encuentre se olvida.

CREATE TEMP TABLE location_uids AS
    SELECT profile, name AS old,
           lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-'
                 || substr('89ab', 1 + abs(random()) % 4, 1) || substr(hex(randomblob(2)), 2) || '-'
                 || hex(randomblob(6))) AS new
    FROM locations;

UPDATE shares SET location = (SELECT m.new FROM location_uids m WHERE m.profile = shares.profile AND m.old = shares.location)
    WHERE EXISTS (SELECT 1 FROM location_uids m WHERE m.profile = shares.profile AND m.old = shares.location);

UPDATE settings_values SET value = (SELECT json_quote(m.new) FROM location_uids m
                                     WHERE m.profile = settings_values.profile AND json_quote(m.old) = settings_values.value)
    WHERE path IN ('storage.home_location', 'maintenance.offsite_location')
      AND EXISTS (SELECT 1 FROM location_uids m
                   WHERE m.profile = settings_values.profile AND json_quote(m.old) = settings_values.value);

UPDATE locations SET name = (SELECT m.new FROM location_uids m WHERE m.profile = locations.profile AND m.old = locations.name);

ALTER TABLE locations RENAME COLUMN name TO uid;

DELETE FROM settings WHERE key = 'state:location_modes';

DROP TABLE location_uids;
