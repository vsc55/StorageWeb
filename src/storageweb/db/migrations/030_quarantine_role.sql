-- Integridad: el rol de serie «Analista de cuarentena», con el permiso nuevo «quarantine» (descargar lo que está en
-- cuarentena, para analizarlo). Un administrador no lo tiene por serlo (core/permissions.BY_ROLE_ONLY): se le da
-- poniendo este rol a un grupo suyo. Es un rol propio más: se puede cambiar o borrar. Si ya había uno con esa
-- clave, se deja como estaba.
INSERT OR IGNORE INTO roles (key, label, description, permissions, created_at, updated_at)
VALUES ('quarantine', 'Analista de cuarentena',
        'Para administradores: descargar lo que Integridad tiene en cuarentena, para analizarlo (cada descarga queda en la auditoría). Se da con un grupo.',
        'quarantine', strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'), strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'));
