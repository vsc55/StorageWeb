-- 014: lo que el servidor propone y exige a la extensión de VS Code se llama así (proposed, required) y los servidores que
-- se pueden usar junto a este son identificadores (allowed_server_ids). Lo guardado se pasa a los nombres de ahora.

UPDATE settings_values SET field = 'vscode.proposed' WHERE field = 'vscode.defaults';
UPDATE settings_values SET field = 'vscode.required' WHERE field = 'vscode.locked';
UPDATE settings_values SET field = 'vscode.allowed_server_ids' WHERE field = 'vscode.allowed_servers';
-- json() quita los espacios, y dentro de un texto las comillas van escapadas (\"): «"clave":» solo puede ser una clave
UPDATE settings_values SET value = replace(replace(json(value), '"defaults":', '"proposed":'), '"locked":', '"required":')
 WHERE field = 'vscode.groups' AND json_valid(value);

-- La auditoría
UPDATE audit_log SET detail = 'fields=vscode.proposed' WHERE action = 'settings_field_reset' AND detail = 'fields=vscode.defaults';
UPDATE audit_log SET detail = 'fields=vscode.required' WHERE action = 'settings_field_reset' AND detail = 'fields=vscode.locked';
UPDATE audit_log SET detail = 'fields=vscode.allowed_server_ids'
 WHERE action = 'settings_field_reset' AND detail = 'fields=vscode.allowed_servers';
