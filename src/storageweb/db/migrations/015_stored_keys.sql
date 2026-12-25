-- 015: las claves de lo que se guarda como JSON se llaman como en el resto del código: la disposición del explorador
-- (visible_columns, details_open), el historial de búsquedas (result_count), lo que mandan las notificaciones de la auditoría
-- (audit_row), la última comprobación de las bibliotecas (published_version) y la cuenta de Microsoft 365 (tenant_id).

-- json() quita los espacios, y dentro de un texto las comillas van escapadas (\"): «"clave":» solo puede ser una clave
UPDATE users SET ui_prefs = replace(replace(replace(json(ui_prefs), '"shown":', '"visible_columns":'), '"details":', '"details_open":'),
                                    '"found":', '"result_count":')
 WHERE ui_prefs IS NOT NULL AND json_valid(ui_prefs);
UPDATE notifications SET payload = replace(json(payload), '"event":{', '"audit_row":{') WHERE json_valid(payload);
UPDATE settings SET value = replace(json(value), '"newest":', '"published_version":')
 WHERE key = 'state:maintenance' AND json_valid(value);
UPDATE settings SET value = replace(json(value), '"tenant":', '"tenant_id":') WHERE key = 'state:m365_account' AND json_valid(value);
