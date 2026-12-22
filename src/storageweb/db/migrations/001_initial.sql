-- 001: esquema de StorageWeb.
--
-- Las migraciones siguientes (002, 003…) solo añaden cambios sobre este esquema; una migración ya publicada no se
-- edita nunca (ver docs/arquitectura/decisiones/0007-migraciones.md).
--
-- La «raíz» que guardan varias tablas (root: favoritos, recientes, enlaces, papelera, subidas, Integridad) es su
-- clave: «home» (la carpeta personal de cada uno) o el uid de la carpeta compartida, nunca su nombre (ADR 0024).
--
-- Quién y cuándo, en todas las tablas: created_at (al crear la fila; de serie, ahora) y updated_at (el último cambio;
-- NULL = nunca). Las que crea o cambia una persona llevan además created_by/created_by_id y updated_by/updated_by_id:
-- el id es la relación con su cuenta (el nombre puede cambiar: el UPN de Entra ID u otro proveedor) y el nombre, el de
-- entonces (sirve si la cuenta ya no existe, y para el SIEM y los CSV); NULL/«system» o «cli» = StorageWeb o la línea
-- de órdenes. Todo *_by_id es clave ajena a users(id) con ON DELETE SET NULL: borrar una cuenta deja el nombre. Las del
-- sistema (las escribe StorageWeb solo: el índice de Buscar, los intentos fallidos, los resúmenes) solo las fechas.
-- search_text (FTS5), nada.

-- --------------------------------------------------------------------------- cuentas

-- Usuarios de cualquier método de inicio de sesión (local, pam, entra… se descubren: ver providers/).
-- * uid: identificador público (UUID v4) de las direcciones y los formularios de la administración; id es la clave
--   interna de las relaciones y no sale nunca en una dirección.
-- * (source, external_id): la identidad en su proveedor (oid de Entra ID); el nombre puede cambiar (UPN nuevo).
-- * role: admin, user, none o la clave de un rol propio (tabla roles, core/roles.py).
-- * external_groups: los grupos tal como los da el proveedor (claims de Entra ID, grupos del sistema).
-- * groups: la lista efectiva (external_groups + los uid de sus grupos activos), la que usan las carpetas compartidas.
-- * quota_mb: cuota de su carpeta personal (NULL = la de sus grupos o la de por defecto; 0 = sin cuota).
-- * disabled_reason: NULL = desactivada a mano; 'directory' = la desactivó la revisión contra su proveedor (se
--   reactiva sola cuando el proveedor la vuelve a dejar entrar); 'blocked' = bloqueada un tiempo (abajo).
CREATE TABLE users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    uid             TEXT NOT NULL UNIQUE,
    username        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name    TEXT,
    email           TEXT,
    source          TEXT NOT NULL CHECK (source <> ''),
    external_id     TEXT,
    role            TEXT NOT NULL DEFAULT 'user' CHECK (role <> ''),
    password_hash   TEXT,
    external_groups TEXT NOT NULL DEFAULT '',
    groups          TEXT NOT NULL DEFAULT '',
    home_path       TEXT,
    quota_mb        INTEGER,
    enabled         INTEGER NOT NULL DEFAULT 1,
    disabled_reason TEXT,
    locale          TEXT,
    theme           TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    last_login      TEXT,
    -- el Inicio de cada persona (core/home.py): las piezas que eligió y su orden, como lista JSON de claves
    -- («["dev","space","shares"]»). NULL = las de serie (cambian solas si se añaden piezas nuevas).
    home_widgets    TEXT,
    -- Los avisos personales que cada persona quiere o no («{"link_upload": false}»); NULL o sin la clave = el de serie
    notify          TEXT,
    -- el chat de Telegram de cada persona (su número), para sus avisos personales por Telegram. Lo pone el enlace
    -- «Vincular Telegram» de Mi perfil → Notificaciones (la persona pulsa Iniciar en el bot); vacío = sin vincular.
    telegram_chat   TEXT,
    -- cómo quiere ver cada persona las tablas de la web (core/people.ui/set_ui): un objeto JSON por clave, p. ej.
    -- «{"browse": {"columns": [["size", 110], ["added_by", 0]], "details": false}}» (el explorador de archivos:
    -- core/files.browse_layout). NULL = todo de serie.
    ui              TEXT,
    -- Una cuenta bloqueada un tiempo (Seguridad → Bloqueos → Bloqueadas): desactivada con disabled_reason = 'blocked',
    -- hasta disabled_until (NULL = hasta desbloquearla; pasada esa hora se activa sola: core/accounts/blocks), con su
    -- motivo (disabled_note, lo que se le dice al intentar entrar) y desde cuándo (disabled_at). Activarla o desactivarla
    -- a mano lo borra.
    disabled_until  TEXT,
    disabled_note   TEXT,
    disabled_at     TEXT,
    -- Quién bloqueó una cuenta (Seguridad → Bloqueos → Cuentas, columna «Puesta por»): su cuenta; NULL = la CLI o una
    -- cuenta que ya no está. Se borra con el bloqueo, como disabled_until/disabled_note/disabled_at.
    disabled_by_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at      TEXT,
    created_by      TEXT,
    created_by_id   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by      TEXT,
    updated_by_id   INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX idx_users_external ON users(source, external_id) WHERE external_id IS NOT NULL;
CREATE INDEX idx_users_blocked ON users (disabled_reason, disabled_until) WHERE disabled_reason IS NOT NULL;

-- Grupos: locales (miembros a mano) o de un método que trae grupos (Entra ID con Object ID o App Role, PAM…). Se
-- nombran por su uid en todas partes (carpetas compartidas, cuotas por grupo, users.groups, config.json); label es
-- solo lo que se ve.
-- * builtin = 1: el grupo de serie «admins», con un uid fijo del rango reservado (core/identity); sus miembros son los
--   usuarios con rol admin, que no se guardan en user_groups (el rol manda). Solo se cambian su nombre visible y su
--   descripción: vacíos = lo de serie, traducido al idioma de cada uno (core/groups.label/description).
-- * home_quota_mb: cuota de la carpeta personal de sus miembros (NULL = el grupo no da cuota; 0 = sin cuota).
-- * role: el rol que reciben sus miembros, sumado al suyo (core/roles.py; nunca admin).
-- * enabled = 0: desactivado: se conserva entero (miembros, rol, cuota, acceso a carpetas) pero no da nada mientras lo
--   esté (core/groups.refresh_user lo quita de users.groups). El de serie, siempre activo.
CREATE TABLE groups (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,
    label         TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT 'local' CHECK (source <> ''),
    external_id   TEXT,
    builtin       INTEGER NOT NULL DEFAULT 0,
    home_quota_mb INTEGER,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    role          TEXT,
    enabled       INTEGER NOT NULL DEFAULT 1,
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX idx_groups_external ON groups(source, external_id) WHERE external_id IS NOT NULL;

-- Pertenencias: 'manual' (la pone un admin) o 'sync' (llega al iniciar sesión; solo esas se reemplazan).
CREATE TABLE user_groups (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    origin   TEXT NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'sync')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (user_id, group_id)
);
CREATE INDEX idx_user_groups_group ON user_groups(group_id);

-- El grupo de serie (nombre y descripción vacíos: los de serie, traducidos)
INSERT INTO groups (uid, label, description, source, builtin, created_at)
VALUES ('00000000-0000-5000-8000-000000000001', '', '', 'local', 1, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'));

-- --------------------------------------------------------------------------- sesiones, tokens y bloqueos

-- Sesiones iniciadas. La cookie firmada lleva el id; si la fila no existe, la sesión está cerrada.
-- provider_sid: la sesión del proveedor SSO (claim «sid» de Entra ID): su cierre de sesión de canal frontal cierra
-- las sesiones de StorageWeb que la usan.
CREATE TABLE sessions (
    id           TEXT PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider_sid TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    last_seen    TEXT NOT NULL,
    ip           TEXT,
    user_agent   TEXT,
    updated_at   TEXT,
    created_by   TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by   TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_sessions_user ON sessions(user_id);
CREATE INDEX idx_sessions_provider_sid ON sessions(provider_sid);

-- Tokens de API personales («sw_…»): solo se guarda su hash SHA-256. scope: read, write o admin (la API de
-- administración /api/v1/admin, core/tokens.py).
CREATE TABLE api_tokens (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE,
    prefix       TEXT NOT NULL,
    scope        TEXT NOT NULL DEFAULT 'read' CHECK (scope IN ('read', 'write', 'admin')),
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    last_used_at TEXT,
    last_ip      TEXT,
    expires_at   TEXT,
    -- Aplicaciones y API → Ahora: con qué programa se usó cada token la última vez (su User-Agent, recortado): «Con qué
    -- se conectan» (el Explorador de Windows, el Finder, rclone…) sin guardar cada petición.
    last_agent   TEXT,
    updated_at   TEXT,
    created_by   TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by   TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_api_tokens_user ON api_tokens(user_id);

-- Reglas de IP: 'ban' (bloqueada) o 'allow' (nunca se bloquea). network = IP o red CIDR normalizada.
CREATE TABLE ip_rules (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL CHECK (kind IN ('ban', 'allow')),
    network    TEXT NOT NULL,
    reason     TEXT NOT NULL DEFAULT '',
    automatic  INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by TEXT,
    expires_at TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    -- Seguridad → Bloqueos: un bloqueo automático queda «por revisar» (el punto de la pestaña Bloqueadas, la cifra de
    -- Ahora) hasta que un administrador lo marca como visto: cuándo y quién (su nombre y su cuenta, como created_by).
    -- Los puestos a mano nunca están por revisar. Un bloqueo que se renueva (la misma red otra vez) vuelve a estarlo.
    reviewed_at TEXT,
    reviewed_by TEXT,
    reviewed_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    -- En qué servicios vale un bloqueo de IP: vacío = en todos (también los automáticos); si no, una lista
    -- separada por comas de core/ipban.SERVICES (web, dav —la unidad de red—, api, links —los enlaces públicos—).
    services   TEXT NOT NULL DEFAULT '',
    updated_at TEXT,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    UNIQUE (kind, network)
);

-- Infracciones recientes por IP (intentos fallidos, CSRF, tokens no válidos) para el bloqueo automático.
CREATE TABLE ip_offenses (
    ip   TEXT NOT NULL,
    ts   TEXT NOT NULL,
    kind TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
CREATE INDEX idx_ip_offenses ON ip_offenses(ip, ts);

-- --------------------------------------------------------------------------- ajustes guardados desde la web

-- Un juego de ajustes por perfil (settings_profile en config.json; «default» si no). revision sube en cada
-- guardado y la caché de los ajustes efectivos la compara.
CREATE TABLE settings_profiles (
    name       TEXT PRIMARY KEY,
    revision   INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- Un campo de los ajustes (fields.py) con valor distinto del predeterminado en un perfil: la diferencia mínima.
-- Las listas y algunos diccionarios (role_mappings) son un único campo, como cuando se fijan en config.json.
CREATE TABLE settings_values (
    profile    TEXT NOT NULL,
    path       TEXT NOT NULL,              -- «auth.entra.client_secret», «storage.hidden»…
    value      TEXT NOT NULL,              -- JSON; los secretos, cifrados («enc:v1:…»)
    secret     INTEGER NOT NULL DEFAULT 0, -- 1 si lleva algún secreto cifrado
    updated_at TEXT NOT NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, path)
);

-- Carpetas compartidas creadas desde la web (las de config.json no están aquí: se leen de allí, de solo lectura).
-- Cada una es su uid (ADR 0024): lo que guarda todo lo que la nombra (favoritos, recientes, enlaces, papelera…). Su
-- address es solo su dirección (/f/<address>/, WebDAV, la API), legible y que se puede cambiar sin romper nada
-- guardado; al crearla se saca de su label.
CREATE TABLE shares (
    profile    TEXT NOT NULL,
    uid        TEXT NOT NULL,                -- su identidad (UUID)
    address    TEXT NOT NULL,                -- su dirección: se puede cambiar
    label      TEXT NOT NULL,
    location   TEXT NOT NULL DEFAULT '',     -- '' = el disco del servidor; si no, el uid de una ubicación
    path       TEXT NOT NULL,                -- ruta absoluta en el disco, o dentro de la ubicación
    read_only  INTEGER NOT NULL DEFAULT 0,
    quota_mb   INTEGER NOT NULL DEFAULT 0,   -- 0 = sin cuota
    position   INTEGER NOT NULL DEFAULT 0,   -- orden en la lista
    trash      INTEGER NOT NULL DEFAULT 1,   -- 1 = tiene papelera (si trash.enabled)
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, uid),
    UNIQUE (profile, address COLLATE NOCASE)
);

-- Quién entra en cada carpeta: todos (kind = all, ref = '*'), una persona o un grupo, con lectura o escritura. La
-- persona y el grupo, por su uid (nunca por su nombre: cambia, el uid no).
CREATE TABLE share_access (
    profile TEXT NOT NULL,
    share   TEXT NOT NULL,                   -- el uid de la carpeta
    kind    TEXT NOT NULL CHECK (kind IN ('all', 'user', 'group')),
    ref     TEXT NOT NULL,                   -- '*' (all), el uid de la persona (user) o el del grupo (group)
    level   TEXT NOT NULL CHECK (level IN ('read', 'write')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, share, kind, ref),
    FOREIGN KEY (profile, share) REFERENCES shares(profile, uid) ON DELETE CASCADE
);
CREATE INDEX idx_share_access_ref ON share_access(kind, ref);

-- Ubicaciones de almacenamiento externo (S3, SMB, SFTP…) creadas desde la web.
CREATE TABLE locations (
    profile    TEXT NOT NULL,
    uid       TEXT NOT NULL,
    label      TEXT NOT NULL,
    type       TEXT NOT NULL,
    position   INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, uid)
);

-- Opciones de cada ubicación: dependen de su tipo (las declara su backend), así que van como nombre → valor.
CREATE TABLE location_options (
    profile  TEXT NOT NULL,
    location TEXT NOT NULL,
    name     TEXT NOT NULL,
    value    TEXT NOT NULL,                  -- JSON de un valor simple; los secretos, cifrados («enc:v1:…»)
    secret   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, location, name),
    FOREIGN KEY (profile, location) REFERENCES locations(profile, uid) ON DELETE CASCADE ON UPDATE CASCADE
);

-- Estado interno como documentos JSON: cuándo corrió cada tarea de mantenimiento, permisos del último inicio de
-- sesión de cada método SSO…
CREATE TABLE settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    revision   INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- --------------------------------------------------------------------------- operación

-- Registro de eventos (docs/referencia/auditoria.md).
CREATE TABLE audit_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    username TEXT,
    action   TEXT NOT NULL,
    target   TEXT,
    ip       TEXT,
    detail   TEXT,
    -- nivel de cada evento de la auditoría (storageweb/audit_levels.py): debug, info, warning, error o critical.
    level    TEXT NOT NULL DEFAULT 'info',
    -- quién hizo algo, por su cuenta y no solo por su nombre (core/people.py lo enseña con su nombre visible). El
    -- nombre de una cuenta puede cambiar (el UPN de Entra ID: accounts.rename_account) y una cuenta borrada deja su
    -- nombre libre para otra: junto al nombre de entonces (que sirve si la cuenta ya no existe, y para el SIEM y los
    -- CSV), cada fila guarda a qué cuenta se refiere, por su uid (lo que sale de la base: CSV, SIEM, API). Se rellena
    -- al escribir (cuando el nombre aún es de esa cuenta), nunca al leer. user_uid = quien lo hizo; target_uid = la
    -- persona a la que se refiere la acción (la cuenta cambiada, el miembro añadido a un grupo, el dueño del enlace).
    user_uid TEXT,
    target_uid TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_audit_ts ON audit_log(ts);
-- «Mi actividad» (Mi perfil): cada persona ve lo suyo de la auditoría. La consulta busca por quién lo hizo
-- (username), por sobre quién se hizo (target: lo de un administrador sobre su cuenta) y por acción (las descargas de
-- sus enlaces, que lleva el detalle), siempre de lo más nuevo a lo más viejo: un índice para cada vía, para que SQLite
-- junte las tres (OR) sin recorrer la tabla entera.
CREATE INDEX idx_audit_user_ts ON audit_log(username, ts);
-- La página de auditoría filtra por nivel (de uno hacia arriba) y ordena por id
CREATE INDEX idx_audit_level ON audit_log(level, id);
CREATE INDEX idx_audit_target_ts ON audit_log(target, ts);
CREATE INDEX idx_audit_action_ts ON audit_log(action, ts);
-- «Mi actividad» y el filtro por persona de la auditoría van por estas dos (como las de arriba, por nombre)
CREATE INDEX idx_audit_user_uid_ts ON audit_log(user_uid, ts);
CREATE INDEX idx_audit_target_uid_ts ON audit_log(target_uid, ts);
-- Seguridad → Auditoría → Resumen: las columnas por nivel (ts, level) y «Desde dónde» (ts, ip) de un periodo, sin leer
-- la tabla fila a fila: con decenas de miles de entradas, de ~550 ms a la mitad.
CREATE INDEX idx_audit_ts_level_ip ON audit_log(ts, level, ip);

-- Subidas por partes en curso (el progreso real es el tamaño del fichero .part en disco); root: la clave de la carpeta.
CREATE TABLE uploads (
    id         TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL,
    root       TEXT NOT NULL,
    dir_rel    TEXT NOT NULL,
    dir_path   TEXT NOT NULL,
    filename   TEXT NOT NULL,
    size       INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT NOT NULL,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_uploads_updated ON uploads(updated_at);

-- --------------------------------------------------------------------------- verificación en dos pasos

-- mfa_factors: el segundo factor de una cuenta (uno por cuenta; hoy solo TOTP).
-- * secret: la semilla, cifrada con la clave de los secretos (enc:v1:, como los del resto de ajustes). Se vuelve a
--   cifrar al restaurar una copia de otro servidor y con rotate-secrets-key (secretbox.rekey).
-- * confirmed: 0 mientras el alta está a medias (aún no se ha comprobado un código de la aplicación). Un alta a
--   medias no es un factor: nada lo pide ni lo acepta.
-- * last_step: el último paso de 30 s aceptado (antirreplay): un código no vale dos veces.
CREATE TABLE mfa_factors (
    user_id    INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    method     TEXT NOT NULL DEFAULT 'totp',
    secret     TEXT NOT NULL,
    confirmed  INTEGER NOT NULL DEFAULT 0,
    last_step  INTEGER NOT NULL DEFAULT -1,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT NOT NULL,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- mfa_recovery: los códigos de recuperación de una cuenta, de un solo uso. Solo su hash (como una contraseña); el
-- código en claro se enseña una sola vez, al generarlo.
CREATE TABLE mfa_recovery (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    used_at   TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_mfa_recovery_user ON mfa_recovery(user_id);

-- --------------------------------------------------------------------------- favoritos

-- favorites: carpetas o archivos que cada usuario marca con la estrella. root es la clave de la carpeta de
-- StorageWeb («home» = la personal de ese usuario, o el uid de una compartida) y rel la ruta dentro de ella. Si se renombra,
-- mueve o borra algo desde StorageWeb (web o unidad de red), sus favoritos se actualizan (core/favorites.py).
CREATE TABLE favorites (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root       TEXT NOT NULL,
    rel        TEXT NOT NULL,
    is_dir     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    UNIQUE (user_id, root, rel)
);
CREATE INDEX idx_favorites_root ON favorites(root, rel);

-- --------------------------------------------------------------------------- passkeys

-- passkeys (WebAuthn) como segundo paso, junto al TOTP de mfa_factors (core/mfa/webauthn.py).
--
-- Una cuenta puede tener varias (el portátil con Windows Hello, el móvil, una llave de seguridad), cada una con su
-- nombre. Las claves son públicas: no se cifran.
-- * credential_id: el id de la credencial (base64url), único en todo el servidor.
-- * public_key: la clave COSE tal como llegó (base64url de su CBOR); la vuelve a leer el mismo decodificador.
-- * alg: el algoritmo, fijado AL REGISTRAR (ES256, EdDSA o RS256): una aserción no elige con qué se comprueba.
-- * sign_count: el último contador de firmas visto; si deja de avanzar, la credencial se ha clonado.
CREATE TABLE mfa_passkeys (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    credential_id TEXT NOT NULL UNIQUE,
    public_key    TEXT NOT NULL,
    alg           INTEGER NOT NULL,
    sign_count    INTEGER NOT NULL DEFAULT 0,
    name          TEXT NOT NULL DEFAULT '',
    aaguid        TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    last_used_at  TEXT,
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_mfa_passkeys_user ON mfa_passkeys(user_id);

-- --------------------------------------------------------------------------- enlaces para compartir

-- enlaces para compartir un archivo o una carpeta con gente de fuera (core/links.py, /s/<token>).
--
-- share_links: cada enlace de una persona (user_id) a root:/rel («home» = su carpeta personal; si no, el uid de la
-- compartida).
-- El token solo se guarda como SHA-256 (token_hash, para encontrarlo) y cifrado con la clave de los secretos
-- (token_enc, para que su dueño pueda volver a copiar el enlace): con la base de datos sola no se abre ninguno.
-- mode: download (ver y descargar) o upload (buzón: solo subir, sin ver lo que hay). Sigue al archivo si se renombra
-- o se mueve desde StorageWeb y se borra con él (como los favoritos). Al abrirlo cuentan los permisos de AHORA de
-- quien lo creó: si los pierde o se desactiva su cuenta, el enlace deja de funcionar.
CREATE TABLE share_links (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash    TEXT NOT NULL UNIQUE,
    token_enc     TEXT NOT NULL,
    root          TEXT NOT NULL,
    rel           TEXT NOT NULL,
    is_dir        INTEGER NOT NULL DEFAULT 0,
    mode          TEXT NOT NULL CHECK (mode IN ('download', 'upload')),
    password_hash TEXT,
    expires_at    TEXT,
    max_downloads INTEGER,
    downloads     INTEGER NOT NULL DEFAULT 0,
    uploads       INTEGER NOT NULL DEFAULT 0,
    note          TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    last_used_at  TEXT,
        -- Quitar un enlace no borra su fila: queda marcado (revoked_at, revoked_by y por qué: owner, admin o deleted
    -- cuando se borró lo compartido) y deja de funcionar. La limpieza (tarea link_cleanup) borra los quitados o
    -- caducados hace más de sharing.keep_days días, pero no su historial.
    revoked_at    TEXT,
    revoked_by    TEXT,
    revoke_reason TEXT,
    revoked_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_share_links_user ON share_links(user_id);
CREATE INDEX idx_share_links_root ON share_links(root, rel);

-- --------------------------------------------------------------------------- roles

-- roles propios (core/roles.py): conjuntos con nombre de permisos sobre archivos, que se asignan a personas
-- (users.role) y a grupos (groups.role: el rol que reciben sus miembros, sumado al suyo).
--
-- roles: los creados desde la web. Los de serie no están aquí: «admin» (todo, también la administración) y «user»
-- (sus permisos son el ajuste permissions.user). permissions = los permisos separados por comas (PERMISSIONS).
CREATE TABLE roles (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    key         TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (key NOT IN ('admin', 'user') AND key <> ''),
    label       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    permissions TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at  TEXT NOT NULL,
    created_by  TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by  TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- El rol de serie «Analista de cuarentena», con el permiso «quarantine» (descargar lo que Integridad tiene en
-- cuarentena, para analizarlo). Un administrador no lo tiene por serlo (core/permissions.BY_ROLE_ONLY): se le da
-- poniendo este rol a un grupo suyo. Es un rol propio más: se puede cambiar o borrar.
INSERT INTO roles (key, label, description, permissions, created_at, updated_at)
VALUES ('quarantine', 'Analista de cuarentena',
        'Para administradores: descargar lo que Integridad tiene en cuarentena, para analizarlo (cada descarga queda en la auditoría). Se da con un grupo.',
        'quarantine', strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'), strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'));

-- --------------------------------------------------------------------------- historial de los enlaces

-- share_link_events: cada cosa que pasa con un enlace, con su fecha, la IP y el navegador. Sin clave ajena a
-- share_links a propósito: el historial se conserva aunque el enlace se borre (lleva su uid, su dueño y lo que
-- compartía en ese momento). event: created, opened, password_failed, unlocked, download, zip, upload, refused,
-- revoked. target: «<clave de la carpeta>:/<ruta>» (con él se rehace un enlace ya borrado). Se purga pasados
-- sharing.history_days días (0 = nunca).
CREATE TABLE share_link_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    link_uid    TEXT NOT NULL,
    owner       TEXT,
    target      TEXT,
    event       TEXT NOT NULL,
    path        TEXT,
    ip          TEXT,
    user_agent  TEXT,
    detail      TEXT,
    at          TEXT NOT NULL,
    -- el dueño de cada suceso, por su cuenta y no solo por su nombre: el historial de un enlace ya borrado se enseña
    -- a su dueño, y comparando el nombre una cuenta nueva con el de otra ya eliminada vería el de la anterior (IPs,
    -- navegadores, rutas).
    owner_id    INTEGER,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at  TEXT,
    created_by  TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by  TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_share_link_events_link ON share_link_events(link_uid, at);
CREATE INDEX idx_share_link_events_at ON share_link_events(at);
CREATE INDEX idx_share_link_events_owner ON share_link_events(owner_id, at);

-- --------------------------------------------------------------------------- papelera

-- trash: lo borrado de cada carpeta de StorageWeb. Borrar mueve el archivo o la carpeta (con todo) a
-- «.sw-trash/<folder>/<nombre>» dentro de esa misma carpeta (personal o compartida), que nunca se lista ni se puede
-- abrir. Sin claves ajenas a propósito: la fila sobrevive a la cuenta (la papelera de una carpeta personal de alguien
-- que ya no está la sigue viendo un administrador). Dónde está de verdad: location + base (la ubicación y la ruta de
-- la carpeta de StorageWeb cuando se borró), así se encuentra aunque la cuenta o la carpeta compartida ya no exista.
--   root: «home» (owner_id/owner: de quién) o el uid de la carpeta compartida (owner_id NULL).
--   rel: dónde estaba; name: su nombre; size: lo que ocupaba (carpetas: la suma, quizá «al menos»).
--   state: trash (en la papelera) | purged (eliminado para siempre: por quien tiene el permiso, la limpieza, o
--   borrado sin papelera; la fila queda para que «Recientes» no enseñe lo que ya no existe y se purga con la
--   retención de la auditoría). Restaurar borra la fila.
--   purge_reason: user (quien la ve), days, size (límites), missing (ya no estaba: alguien lo borró a mano),
--   direct (se borró sin papelera: desactivada en esa carpeta), forever (eliminado para siempre sin pasar por ella).
--   batch: el identificador de la tarea de «Eliminar» con varios elegidos (core/jobs.py) que lo mandó a la papelera;
--   NULL = se borró solo (un elemento desde la web, la unidad de red, VS Code). Para un futuro «deshacer este borrado».
--   folder: dónde está dentro de «.sw-trash»: repartido por los dos primeros caracteres del uid («ab/<uid>»: nunca
--   millones de carpetas en un mismo sitio).
--   ext: el tipo de la columna Tipo, para ordenar por él (la extensión en mayúsculas; '' en carpetas, sin extensión o
--   con una muy larga: core/trash.kind_of).
--   fold: el nombre para buscar (sin acentos ni mayúsculas, text.fold).
--   size_complete: 0 = «size» es «al menos»: al borrar se mide con un tiempo máximo y lo que falta lo termina la
--   tarea trash_measure.
CREATE TABLE trash (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,
    root          TEXT NOT NULL,
    owner_id      INTEGER,
    owner         TEXT,
    location      TEXT NOT NULL DEFAULT '',
    base          TEXT NOT NULL,
    rel           TEXT NOT NULL,
    name          TEXT NOT NULL,
    is_dir        INTEGER NOT NULL DEFAULT 0,
    size          INTEGER NOT NULL DEFAULT 0,
    deleted_at    TEXT NOT NULL,
    deleted_by    TEXT,
    deleted_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    via           TEXT,
    state         TEXT NOT NULL DEFAULT 'trash' CHECK (state IN ('trash', 'purged')),
    purged_at     TEXT,
    purged_by     TEXT,
    purge_reason  TEXT,
    batch         TEXT,
    folder        TEXT NOT NULL DEFAULT '',
    ext           TEXT NOT NULL DEFAULT '',
    fold          TEXT NOT NULL DEFAULT '',
    size_complete INTEGER NOT NULL DEFAULT 1,
    -- quién lo eliminó, por su cuenta (NULL: el sistema, la línea de órdenes o una cuenta que ya no existía)
    purged_by_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_trash_deleted ON trash(state, deleted_at);
CREATE INDEX idx_trash_batch ON trash(batch);
-- Lo más antiguo de un sitio (límite de tamaño) y la comprobación diaria por trozos del uid
CREATE INDEX idx_trash_place ON trash(location, base, state, deleted_at, id);
CREATE INDEX idx_trash_place_uid ON trash(location, base, uid);
-- La página (db/repositories/trash.page) pide las carpetas y los archivos por separado (is_dir fijo: cada índice sirve
-- en los dos sentidos), de todo (un administrador) y de una carpeta, por nombre, tamaño, fecha y tipo. Por las demás
-- columnas («dónde estaba», «lo borró») se lee lo de esa carpeta (o todo) y se ordena.
CREATE INDEX idx_trash_list ON trash(state, is_dir DESC, fold, id);
CREATE INDEX idx_trash_root ON trash(root, owner_id, state, is_dir DESC, fold, id);
CREATE INDEX idx_trash_size ON trash(state, is_dir, size, id);
CREATE INDEX idx_trash_date ON trash(state, is_dir, deleted_at, id);
CREATE INDEX idx_trash_type ON trash(state, is_dir, ext, fold, id);
CREATE INDEX idx_trash_root_size ON trash(root, owner_id, state, is_dir, size, id);
CREATE INDEX idx_trash_root_date ON trash(root, owner_id, state, is_dir, deleted_at, id);
CREATE INDEX idx_trash_root_type ON trash(root, owner_id, state, is_dir, ext, fold, id);
-- Lo que cada uno borró en las compartidas: con lo que ocupa dentro, para contarlo sin leer las filas (el filtro de
-- carpetas de la página)
CREATE INDEX idx_trash_by ON trash(deleted_by_id, root, state, is_dir, size, size_complete);
-- «Recientes»: lo borrado en una ruta o en una de sus carpetas
CREATE INDEX idx_trash_rel ON trash(root, owner_id, rel);
-- Lo que falta por medir y lo eliminado que ya pasó la retención de la auditoría
CREATE INDEX idx_trash_partial ON trash(size_complete) WHERE size_complete = 0;
CREATE INDEX idx_trash_purged ON trash(purged_at) WHERE state = 'purged';

-- trash_favorites: las estrellas de lo que está en la papelera (de todos los usuarios), apartadas hasta que se
-- restaura (vuelven, aunque sea con otro nombre) o se elimina (se van). sub: la ruta dentro de lo borrado ('' = ello).
CREATE TABLE trash_favorites (
    trash_id   INTEGER NOT NULL REFERENCES trash(id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root       TEXT NOT NULL,
    sub        TEXT NOT NULL,
    is_dir     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_trash_favorites ON trash_favorites(trash_id);

-- trash_places: lo que hay en la papelera de cada sitio (location + base, como trash): cuántos, cuánto ocupan y
-- cuántos están sin terminar de medir. Lo mantienen los disparadores de abajo en la misma transacción que cada cambio
-- de trash, así el límite de tamaño, las barras y el aviso del Resumen no recorren la tabla.
CREATE TABLE trash_places (
    location TEXT NOT NULL,
    base     TEXT NOT NULL,
    root     TEXT NOT NULL,
    owner_id INTEGER,
    owner    TEXT,
    items    INTEGER NOT NULL DEFAULT 0,
    size     INTEGER NOT NULL DEFAULT 0,
    partial  INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    PRIMARY KEY (location, base)
);

-- trash_places al día con cada cambio de trash (en la misma transacción): entra, sale, cambia de estado o de tamaño
CREATE TRIGGER trash_places_insert AFTER INSERT ON trash WHEN NEW.state = 'trash'
BEGIN
    INSERT INTO trash_places (location, base, root, owner_id, owner, items, size, partial)
        VALUES (NEW.location, NEW.base, NEW.root, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0)
        ON CONFLICT (location, base) DO UPDATE SET items = items + 1, size = size + excluded.size,
            partial = partial + excluded.partial, root = excluded.root, owner_id = excluded.owner_id,
            owner = excluded.owner;
END;

CREATE TRIGGER trash_places_delete AFTER DELETE ON trash WHEN OLD.state = 'trash'
BEGIN
    UPDATE trash_places SET items = items - 1, size = size - OLD.size, partial = partial - (OLD.size_complete = 0)
        WHERE location = OLD.location AND base = OLD.base;
    DELETE FROM trash_places WHERE location = OLD.location AND base = OLD.base AND items <= 0;
END;

CREATE TRIGGER trash_places_update AFTER UPDATE OF state, size, size_complete ON trash
BEGIN
    UPDATE trash_places SET items = items - 1, size = size - OLD.size, partial = partial - (OLD.size_complete = 0)
        WHERE OLD.state = 'trash' AND location = OLD.location AND base = OLD.base;
    INSERT INTO trash_places (location, base, root, owner_id, owner, items, size, partial)
        SELECT NEW.location, NEW.base, NEW.root, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0
        WHERE NEW.state = 'trash'
        ON CONFLICT (location, base) DO UPDATE SET items = items + 1, size = size + excluded.size,
            partial = partial + excluded.partial;
    DELETE FROM trash_places WHERE location = OLD.location AND base = OLD.base AND items <= 0;
END;

-- --------------------------------------------------------------------------- recientes

-- «Recientes» con su propia tabla (core/recent.py), no sacado de la auditoría: se puede buscar, ir por páginas, quitar
-- un elemento o vaciarla sin tocar la auditoría, y no depende de audit.min_level.
--
-- recent: lo último que cada persona abrió, descargó, subió o editó desde la web (no la unidad de red ni con tokens),
--   una fila por archivo con la última vez. root: «home» (su carpeta personal) o el uid de la compartida; rel: la ruta;
--   fold: la ruta sin acentos ni mayúsculas, para buscar (text.fold); action: download | upload | edit.
--   Renombrar o mover la arrastra; eliminar para siempre la quita; quitarla de la lista no toca nada más. La tarea
--   diaria «Recientes antiguos» borra lo de hace más de storage.recent_days días.
CREATE TABLE recent (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root    TEXT NOT NULL,
    rel     TEXT NOT NULL,
    fold    TEXT NOT NULL DEFAULT '',
    action  TEXT NOT NULL,
    ts      TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (user_id, root, rel)
);
-- La página: lo de una persona, lo más nuevo primero
CREATE INDEX idx_recent_user_ts ON recent(user_id, ts DESC);
-- Renombrar, mover o eliminar algo de una carpeta: lo de todos en esa ruta
CREATE INDEX idx_recent_rel ON recent(root, rel);
-- «Recientes» antiguos: la tarea diaria borra lo de hace más de storage.recent_days días (core/recent.py) y
-- *Mantenimiento → Cuánto se guarda* cuenta lo que hay y lo más antiguo; por la fecha, sin recorrer la tabla entera.
CREATE INDEX idx_recent_ts ON recent(ts);

-- --------------------------------------------------------------------------- mantenimiento

-- el historial de las tareas de mantenimiento (Sistema → Mantenimiento, «Historial» de cada tarea): una fila por
-- ejecución, la programada y la de «Ejecutar ahora», con quién, cuándo, cuánto tardó y lo que encontró (``result``:
-- las cifras, las notas y el error en JSON, sin traducir; core/maintenance.py). Se guardan las últimas de cada tarea
-- (maintenance.history_runs; 0 = todas).
CREATE TABLE maintenance_runs (
    id       INTEGER PRIMARY KEY,
    task     TEXT NOT NULL,
    started  TEXT NOT NULL,
    finished TEXT NOT NULL,
    seconds  REAL NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT 'system',
    by_hand  INTEGER NOT NULL DEFAULT 0,
    result   TEXT NOT NULL DEFAULT '{}',
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_maintenance_runs_task ON maintenance_runs(task, id DESC);

-- --------------------------------------------------------------------------- avisos pospuestos

-- avisos del Resumen que cada administrador ha pospuesto (core/alerts.py, vista «Pendientes»): hasta cuándo no
-- los ve. Por clave de aviso (``alert(..., key, ...)``); los urgentes (danger) no se posponen.
CREATE TABLE alert_snoozes (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key     TEXT NOT NULL,
    until   TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (user_id, key)
);

-- --------------------------------------------------------------------------- notificaciones

-- notificaciones (core/notify/): la cola de lo que hay que enviar por correo, Microsoft Teams o webhook, que es
-- también su historial (Sistema → Notificaciones). Una fila por suceso y canal:
-- * audience: 'admin' (a los destinatarios del canal) o 'user' (aviso personal a user_id, solo por correo).
-- * event: la clave del tipo de aviso (core/notify/events.py); payload: lo que hace falta para escribirlo (JSON).
-- * ref: lo que identifica el suceso para no repetirlo (el enlace que caduca, el aviso del Resumen…), o NULL.
-- * state: pending (por enviar o por reintentar desde next_try), sent, failed (agotó los intentos) o skipped (no se
--   envió: el canal se apagó, la persona no tiene correo o ya no lo quiere); error: el último fallo.
-- Los avisos que llegan juntos al mismo destino salen en un solo mensaje. Se borran pasados notifications.history_days días.
CREATE TABLE notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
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
    error      TEXT,
    updated_at TEXT
);
CREATE INDEX idx_notifications_pending ON notifications(state, next_try) WHERE state = 'pending';
CREATE INDEX idx_notifications_ref ON notifications(event, ref, created_at) WHERE ref IS NOT NULL;
CREATE INDEX idx_notifications_created ON notifications(created_at);

-- --------------------------------------------------------------------------- índice de buscar

-- el índice de la página Buscar (storage.search_engine = «index»; core/finder/index.py). Lo rellena la tarea de
-- mantenimiento «search_index» carpeta a carpeta; se puede vaciar entero sin perder nada (se rehace).
--
-- Un «sitio» (place) es un almacenamiento tal como lo distingue changes.folder_key: «tipo|descripción» (el disco
-- del servidor con su ruta, una ubicación con su dirección). Así una carpeta compartida a la que llegan varias
-- personas, o la carpeta personal de cada una, está una sola vez, y lo que cambia por StorageWeb se sabe dónde va.

-- Las carpetas de cada sitio y cuándo se listaron por última vez (NULL = nunca; '0' = algo cambió en ella por
-- StorageWeb: hay que volver a listarla; las dos van primero). Al listar una se apuntan sus subcarpetas: así se
-- recorre todo, poco a poco, y se retoma donde se quedó.
CREATE TABLE search_folders (
    place     TEXT NOT NULL,
    rel       TEXT NOT NULL,                 -- '' = la raíz del sitio
    listed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    PRIMARY KEY (place, rel)
);
CREATE INDEX idx_search_folders_listed ON search_folders (listed_at, place);

-- Lo que hay en cada carpeta: lo que se busca sin abrir nada (nombre, extensión, tamaño, fecha, si es carpeta).
-- text_state: '' = el texto aún no se ha leído, 'done' = leído (en search_text), 'none' = no tiene (no es de un tipo
-- con texto o no se pudo leer), 'skip' = no se guarda (el sitio no lo permite o el índice no lleva texto).
CREATE TABLE search_files (
    id         INTEGER PRIMARY KEY,
    place      TEXT NOT NULL,
    rel        TEXT NOT NULL,
    parent     TEXT NOT NULL,
    name       TEXT NOT NULL,
    fold       TEXT NOT NULL,                -- el nombre sin mayúsculas ni tildes
    ext        TEXT NOT NULL DEFAULT '',
    is_dir     INTEGER NOT NULL DEFAULT 0,
    size       INTEGER NOT NULL DEFAULT 0,
    mtime      REAL,
    text_state TEXT NOT NULL DEFAULT '',
    -- huellas y duplicados en el índice de Buscar (core/finder/index.py y core/finder/duplicates.py).
    --
    -- Cada archivo guarda lo que su almacenamiento da gratis al listar (core/backends: Entry) y lo que calcula la tarea:
    -- etag      la marca de cambio (S3, Azure, WebDAV): si es la misma, no ha cambiado aunque cambie la fecha
    -- file_id   un id que sobrevive a mover o renombrar (inodo del disco, File ID de SMB, «unique» de FTP, oc:fileid)
    -- head      SHA-256 de los primeros 64 KB: solo de los que comparten tamaño con otro (un primer filtro barato)
    -- hash      la huella del contenido; hash_kind dice cuál: «sha256» (la calcula StorageWeb, se compara con todas),
    --           o la del servicio («md5» de Azure o WebDAV, «sha1» de WebDAV, «s3-etag» de S3: solo con las de su tipo)
    -- gone_at   cuándo dejó de estar: se guarda un rato (storage.search_gone_hours) por si aparece en otro sitio
    --           (movido o renombrado): entonces se aprovecha lo leído, sin leerlo otra vez
    etag       TEXT NOT NULL DEFAULT '',
    file_id    TEXT NOT NULL DEFAULT '',
    head       TEXT NOT NULL DEFAULT '',
    hash       TEXT NOT NULL DEFAULT '',
    hash_kind  TEXT NOT NULL DEFAULT '',
    gone_at    TEXT,
    -- Seguridad → Integridad (core/integrity.py, core/finder/integrity.py). Lo cambiado fuera de StorageWeb y la
    -- comprobación de que cada archivo sigue siendo el que era (su huella, search_files.hash).
    -- La última vez que un archivo se leyó entero y su huella coincidía (la tarea «Verificar integridad»; al calcular la
    -- huella, también): una vuelta completa comprueba los que hace más de integrity.cycle_days que no se comprueban.
    verified_at TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    UNIQUE (place, rel)
);
CREATE INDEX idx_search_files_parent ON search_files (place, parent);
CREATE INDEX idx_search_files_text ON search_files (text_state, place);
CREATE INDEX idx_search_files_file_id ON search_files (place, file_id) WHERE file_id != '';
CREATE INDEX idx_search_files_hash ON search_files (hash_kind, hash) WHERE hash != '';
CREATE INDEX idx_search_files_size ON search_files (size) WHERE is_dir = 0;
CREATE INDEX idx_search_files_gone ON search_files (gone_at) WHERE gone_at IS NOT NULL;
CREATE INDEX idx_search_files_verified ON search_files (verified_at) WHERE hash_kind = 'sha256';

-- El texto de dentro (rowid = search_files.id): «body» sin mayúsculas ni tildes, para buscar (trigramas: vale
-- cualquier trozo de 3 letras o más), y «raw» tal cual, para enseñar el trozo que coincide.
CREATE VIRTUAL TABLE search_text USING fts5(body, raw UNINDEXED, tokenize = 'trigram');

-- Lo movido o renombrado que el índice reconoció (sin leerlo otra vez): la historia de un archivo en el explorador
-- (lo hecho desde StorageWeb ya está en la auditoría, con quién) y la cifra «Movidos sin releer» de Sistema → Buscador.
CREATE TABLE search_moves (
    id       INTEGER PRIMARY KEY,
    place    TEXT NOT NULL,
    rel_from TEXT NOT NULL,
    rel_to   TEXT NOT NULL,
    at       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
CREATE INDEX idx_search_moves_to ON search_moves (place, rel_to);
CREATE INDEX idx_search_moves_at ON search_moves (at);

-- --------------------------------------------------------------------------- integridad

-- Lo que hay que revisar, un caso por fila:
-- kind      modified = cambió fuera de StorageWeb; mismatch = mismo tamaño y fecha, otro contenido (disco o
--           manipulación); mass = muchos cambios fuera de StorageWeb en poco tiempo (posible ransomware)
-- root/label la carpeta de StorageWeb (su clave) y su nombre visible cuando se vio, rel la ruta (mass: vacía)
-- before_*  como estaba (lo último comprobado bien); after_* como está; count/detail: de mass, cuántos y un JSON
--           (extensiones nuevas, unos nombres, desde/hasta)
-- state     open | accepted («Es correcto»: closed_*)
CREATE TABLE integrity_events (
    id            INTEGER PRIMARY KEY,
    kind          TEXT NOT NULL,
    place         TEXT NOT NULL,
    root          TEXT NOT NULL DEFAULT '',
    label         TEXT NOT NULL DEFAULT '',
    rel           TEXT NOT NULL DEFAULT '',
    seen_at       TEXT NOT NULL,
    changed_at    TEXT,
    before_size   INTEGER,
    before_mtime  REAL,
    before_hash   TEXT NOT NULL DEFAULT '',
    before_at     TEXT,
    after_size    INTEGER,
    after_mtime   REAL,
    after_hash    TEXT NOT NULL DEFAULT '',
    count         INTEGER NOT NULL DEFAULT 0,
    detail        TEXT NOT NULL DEFAULT '',
    state         TEXT NOT NULL DEFAULT 'open',
    closed_at     TEXT,
    closed_by     TEXT,
    closed_by_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_integrity_events_state ON integrity_events (state, seen_at);
CREATE INDEX idx_integrity_events_file ON integrity_events (place, rel);

-- Lo cambiado fuera de StorageWeb y lo comprobado, contado por trozos de 10 minutos (bucket: «2026-12-05T02:40», UTC;
-- de lo cambiado, cuándo cambió) y tipo (modified, created, removed, verified, mismatch): la pestaña Evolución y el
-- aviso de cambio masivo. Se guardan integrity.activity_days días.
CREATE TABLE integrity_activity (
    place   TEXT NOT NULL,
    bucket  TEXT NOT NULL,
    what    TEXT NOT NULL,
    n       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    PRIMARY KEY (place, bucket, what)
);
CREATE INDEX idx_integrity_activity_bucket ON integrity_activity (bucket);

-- --------------------------------------------------------------------------- vulnerabilidades

-- Vulnerabilidades: el historial de las comprobaciones, para la pestaña Estado (cómo ha ido y qué ha pasado). Una fila
-- por comprobación: sus cifras y, en ``data`` (JSON), qué bibliotecas estaban instaladas en qué versión, cuáles listas
-- para actualizar, esperando al plazo o con vulnerabilidades (core/advisories/history.py). Se borra lo más viejo que
-- ``advisories.history_days``.
CREATE TABLE advisory_checks (
    id          INTEGER PRIMARY KEY,
    at          TEXT    NOT NULL,          -- cuándo acabó (ISO, UTC)
    packages    INTEGER NOT NULL DEFAULT 0,
    vulnerable  INTEGER NOT NULL DEFAULT 0, -- bibliotecas con vulnerabilidades
    advisories  INTEGER NOT NULL DEFAULT 0, -- vulnerabilidades (avisos) en total
    ready       INTEGER NOT NULL DEFAULT 0, -- listas para actualizar (cumplían el plazo al comprobar)
    waiting     INTEGER NOT NULL DEFAULT 0, -- con una versión nueva que aún no lo cumplía
    data        TEXT    NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at  TEXT
);
CREATE INDEX idx_advisory_checks_at ON advisory_checks (at);

-- --------------------------------------------------------------------------- intentos fallidos

-- Los intentos fallidos que frenan direcciones y cuentas (core/throttle.LoginThrottle), en la base de datos y no en
-- memoria: un reinicio ya no los olvida. Una fila por fallo y contador: «<entrada>:ip:<dirección>» o
-- «<entrada>:user:<cuenta>» (entrada vacía = la web; «dav:», la unidad de red; «link:», los enlaces con contraseña)
-- y cuándo (segundos desde 1970, UTC). Solo cuentan los de la última ventana de bloqueo; los más viejos se borran solos.
CREATE TABLE login_failures (
    id  INTEGER PRIMARY KEY,
    key TEXT NOT NULL,
    at  REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
CREATE INDEX idx_login_failures_key ON login_failures (key, at);
CREATE INDEX idx_login_failures_at ON login_failures (at);

-- --------------------------------------------------------------------------- mantenimiento: resumen por hora

-- Un resumen por tarea de mantenimiento y hora (Sistema → Mantenimiento → Ahora): cuántas veces se ejecutó, cuántas
-- con cambios, con avisos o fallidas, cuántas a mano, el tiempo y la suma de cada cifra que no es solo información
-- (figures: {clave: suma}). maintenance_runs guarda las últimas ejecuciones enteras de cada tarea (unas horas para las
-- que van cada pocos minutos); esto, todas, en poco sitio, los últimos maintenance.summary_days días. hour = la hora en UTC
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
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    PRIMARY KEY (task, hour)
);
CREATE INDEX idx_maintenance_hours_hour ON maintenance_hours(hour);

-- --------------------------------------------------------------------------- lecturas de /metrics

-- metrics_reads: las lecturas de /metrics (Sistema → Monitorización, pestaña Ahora). Cada lectura, sumada por hora
-- (hour: la hora en UTC, en punto, «2026-12-19T14:00:00+00:00»), dirección y cómo entró (way: token, network —una red
-- de metrics.allowed_networks—, local —el propio servidor, sin token ni redes— o refused; reason, solo en las
-- rechazadas: bad_token o not_allowed). reads = cuántas; seconds y bytes = lo que se tardó en responder y lo que se
-- envió, sumados; agent = el User-Agent de la última (recortado); last_at = cuándo llegó la última. Nunca el token.
-- Del sistema: solo las fechas. Se guardan metrics.reads_days días (core/monitoring/reads.py).
CREATE TABLE metrics_reads (
    hour     TEXT NOT NULL,
    ip       TEXT NOT NULL,
    way      TEXT NOT NULL,
    reason   TEXT NOT NULL DEFAULT '',
    reads    INTEGER NOT NULL DEFAULT 0,
    seconds  REAL NOT NULL DEFAULT 0,
    bytes    INTEGER NOT NULL DEFAULT 0,
    agent    TEXT NOT NULL DEFAULT '',
    last_at  TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    PRIMARY KEY (hour, ip, way, reason)
);
