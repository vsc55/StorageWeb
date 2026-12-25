-- 001: esquema de StorageWeb.
--
-- Las migraciones siguientes (002, 003…) solo añaden cambios sobre este esquema; una migración ya publicada no se
-- edita nunca (ver docs/arquitectura/decisiones/0007-migraciones.md).
--
-- Quién y cuándo, en todas las tablas: created_at (al crear la fila; si no se dice, ahora) y updated_at (el último
-- cambio; NULL = nunca, salvo en las que lo rellenan ya al crear). Las que crea o cambia una persona llevan además
-- created_by/created_by_id y updated_by/updated_by_id: el id es la relación con su cuenta (el nombre puede cambiar: el
-- UPN de Entra ID u otro proveedor) y el nombre, el de entonces (sirve si la cuenta ya no existe, y para el SIEM y los
-- CSV); NULL/«system» o «cli» = StorageWeb o la línea de órdenes. Todo *_by_id es clave ajena a users(id) con ON DELETE
-- SET NULL: borrar una cuenta deja el nombre. Las del sistema (las escribe StorageWeb solo: el índice del Buscador, los
-- intentos fallidos, los resúmenes) solo las fechas. finder_text (FTS5), nada.
--
-- Cada cosa, con un solo nombre en todas las tablas (docs/desarrollo/NAMING_CONVENTIONS.md):
-- * Los momentos: at es el de un suceso y <qué>_at, los demás; <qué>_until y <qué>_since, hasta o desde cuándo dura algo.
--   Texto ISO 8601 en UTC. Una excepción, a propósito: login_failures.at son segundos con decimales, porque el freno de
--   los intentos fallidos cuenta esperas de un segundo. mtime es la fecha de un archivo tal como la da el almacenamiento
--   (segundos). Las tablas de sucesos llevan at (cuándo pasó) y además created_at (cuándo se guardó la fila).
-- * Las referencias: <entidad>_id (el id interno, solo dentro de la base) o <entidad>_uid (el UUID público).
-- * Las carpetas de StorageWeb: root_key es la clave guardada, «home» (la carpeta personal de cada uno) o el uid de la
--   compartida, nunca su dirección (address), que se puede cambiar y solo está en shares (ADR 0024). rel es la ruta de un
--   archivo o carpeta dentro de ella.
-- * label es el nombre que una persona le pone a algo; name, el de un archivo; note, el texto libre que escribe alguien;
--   reason, un motivo de una lista cerrada; <qué>_fold, un texto sin mayúsculas ni tildes, para buscar.
-- * Las tablas, en plural de lo que es una fila; los índices, idx_<tabla>_<columnas>.
--
-- NULL = no hay valor: un texto opcional no se guarda vacío ('') en ninguna tabla. Vacío solo es un valor donde dice algo:
-- una lista sin elementos (users.effective_groups, users.external_groups, roles.permissions; ip_rules.services: vacío = en
-- todos), una ruta que es la propia carpeta (rel), un archivo sin extensión (ext), el disco del servidor (location_uid),
-- el motivo de metrics_reads (parte de su clave) y lo que el índice del Buscador aún no ha calculado.
-- Las listas dentro de un texto son de dos formas: de claves cortas, separadas por comas (las cuatro de arriba); de lo
-- demás, JSON (users.home_widgets, users.notification_choices, users.ui_prefs…).

-- --------------------------------------------------------------------------- cuentas

-- Usuarios de cualquier método de inicio de sesión (local, pam, oidc-<uid>… se descubren: ver providers/).
-- * uid: identificador público (UUID v4) de las direcciones y los formularios de la administración; id es la clave
--   interna de las relaciones y no sale nunca en una dirección.
-- * (source, external_id): la identidad en su proveedor (oid de Entra ID); el nombre puede cambiar (UPN nuevo).
-- * role: admin, user, none o la clave de un rol propio (tabla roles, core/roles.py). Sin decirlo, none: un olvido da menos
--   permisos, no más.
-- * external_groups: los grupos tal como los da el proveedor (claims de Entra ID, grupos del sistema).
-- * effective_groups: esos y los uid de sus grupos activos: los que dan carpetas, rol y cuota.
-- * home_quota_mb: cuota de su carpeta personal (NULL = la de sus grupos o la predeterminada; 0 = sin cuota).
-- * disabled_reason: NULL = desactivada a mano; 'directory' = la desactivó la revisión contra su proveedor (se
--   reactiva sola cuando el proveedor la vuelve a dejar entrar); 'blocked' = bloqueada un tiempo (Seguridad → Bloqueos →
--   Cuentas): hasta blocked_until (NULL = hasta desbloquearla; pasada esa hora se activa sola: core/accounts/blocks), con
--   su motivo (blocked_note, lo que se le dice al intentar entrar), desde cuándo (blocked_at) y por quién (blocked_by).
--   Activarla o desactivarla a mano lo borra.
-- * home_widgets: el Inicio de cada persona (core/home.py): las piezas que eligió y su orden, una lista JSON de claves
--   («["dev","space","shares"]»). NULL = las predeterminadas (cambian solas si se añaden piezas nuevas).
-- * notification_choices: los avisos personales que quiere o no, y por qué canales (JSON); NULL o sin la clave = lo
--   predeterminado.
-- * telegram_chat_id: su chat de Telegram, para sus avisos personales. Lo pone «Vincular Telegram» de Mi perfil →
--   Notificaciones (la persona pulsa Iniciar en el bot); NULL = sin vincular.
-- * ui_prefs: cómo quiere ver las cosas de la web (core/people.ui_pref/set_ui_pref), un objeto JSON por clave: las columnas
--   del explorador (core/browse.py), el historial de búsquedas (core/finder/history.py)… NULL = todo lo predeterminado.
CREATE TABLE users (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    uid                  TEXT NOT NULL UNIQUE,
    username             TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name         TEXT,
    email                TEXT,
    source               TEXT NOT NULL CHECK (source <> ''),
    external_id          TEXT,
    role                 TEXT NOT NULL DEFAULT 'none' CHECK (role <> ''),
    password_hash        TEXT,
    external_groups      TEXT NOT NULL DEFAULT '',
    effective_groups     TEXT NOT NULL DEFAULT '',
    home_path            TEXT,
    home_quota_mb        INTEGER,
    enabled              INTEGER NOT NULL DEFAULT 1,
    disabled_reason      TEXT,
    blocked_until        TEXT,
    blocked_note         TEXT,
    blocked_at           TEXT,
    blocked_by           TEXT,
    blocked_by_id        INTEGER REFERENCES users(id) ON DELETE SET NULL,
    locale               TEXT,
    theme                TEXT,
    last_login_at        TEXT,
    home_widgets         TEXT,
    notification_choices TEXT,
    telegram_chat_id     TEXT,
    ui_prefs             TEXT,
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at           TEXT,
    created_by           TEXT,
    created_by_id        INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by           TEXT,
    updated_by_id        INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX idx_users_external ON users(source, external_id) WHERE external_id IS NOT NULL;
CREATE INDEX idx_users_blocked ON users(disabled_reason, blocked_until) WHERE disabled_reason IS NOT NULL;

-- Grupos: locales (miembros a mano) o de un método que trae grupos (Entra ID con Object ID o App Role, PAM…). Se
-- nombran por su uid en todas partes (carpetas compartidas, cuotas por grupo, users.effective_groups, config.json);
-- label es solo lo que se ve.
-- * builtin = 1: el grupo de serie «Administradores», con un uid fijo del rango reservado (storageweb/uids.py); sus
--   miembros son los usuarios con rol admin, que no se guardan en user_groups (el rol manda). Solo se cambian su nombre
--   visible (vacío = el de serie, traducido al idioma de cada uno) y su descripción (NULL = la de serie).
-- * home_quota_mb: cuota de la carpeta personal de sus miembros (NULL = el grupo no da cuota; 0 = sin cuota).
-- * role: el rol que reciben sus miembros, sumado al suyo (core/roles.py; nunca admin).
-- * enabled = 0: desactivado: se conserva entero (miembros, rol, cuota, acceso a carpetas) pero no da nada mientras lo
--   esté (core/groups.refresh_user lo quita de users.effective_groups). El de serie, siempre activo.
CREATE TABLE groups (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,
    label         TEXT NOT NULL,
    description   TEXT,
    source        TEXT NOT NULL DEFAULT 'local' CHECK (source <> ''),
    external_id   TEXT,
    builtin       INTEGER NOT NULL DEFAULT 0,
    home_quota_mb INTEGER,
    role          TEXT,
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX idx_groups_external ON groups(source, external_id) WHERE external_id IS NOT NULL;

-- Pertenencias: 'manual' (la pone un admin) o 'sync' (llega al iniciar sesión; solo esas se reemplazan).
CREATE TABLE user_groups (
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    group_id      INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    origin        TEXT NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'sync')),
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (user_id, group_id)
);
CREATE INDEX idx_user_groups_group ON user_groups(group_id);

-- El grupo de serie (nombre y descripción sin escribir: los de serie, traducidos)
INSERT INTO groups (uid, label, source, builtin) VALUES ('00000000-0000-5000-8000-000000000001', '', 'local', 1);

-- --------------------------------------------------------------------------- sesiones, tokens y bloqueos

-- Sesiones iniciadas. La cookie firmada lleva el id; si la fila no existe, la sesión está cerrada.
-- provider_sid: la sesión del proveedor SSO (claim «sid» de Entra ID): su cierre de sesión de canal frontal cierra
-- las sesiones de StorageWeb que la usan.
CREATE TABLE sessions (
    id            TEXT PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider_sid  TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    last_seen_at  TEXT NOT NULL,
    ip            TEXT,
    user_agent    TEXT,
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_sessions_user ON sessions(user_id);
CREATE INDEX idx_sessions_provider_sid ON sessions(provider_sid);

-- Tokens de API personales («sw_…»): solo se guarda su hash SHA-256. scope: read, write o admin (la API de
-- administración /api/v1/admin, core/tokens.py).
CREATE TABLE api_tokens (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label           TEXT NOT NULL,
    token_hash      TEXT NOT NULL UNIQUE,
    prefix          TEXT NOT NULL,
    scope           TEXT NOT NULL DEFAULT 'read' CHECK (scope IN ('read', 'write', 'admin')),
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    last_used_at    TEXT,
    last_ip         TEXT,
    expires_at      TEXT,
    -- Aplicaciones y API → Ahora: con qué programa se usó cada token la última vez (su User-Agent, recortado): «Con qué
    -- se conectan» (el Explorador de Windows, el Finder, rclone…) sin guardar cada petición.
    last_user_agent TEXT,
    updated_at      TEXT,
    created_by      TEXT,
    created_by_id   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by      TEXT,
    updated_by_id   INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_api_tokens_user ON api_tokens(user_id);

-- Reglas de IP: 'ban' (bloqueada) o 'allow' (nunca se bloquea). network = IP o red CIDR normalizada.
-- * services: en cuáles vale un bloqueo (web, webdav, api, links; core/blocking/services), separados por comas; vacío =
--   en todos (también los automáticos).
-- * reviewed_*: un bloqueo automático está por revisar (el punto de la pestaña y la cifra de Ahora) hasta que un
--   administrador lo marca como visto; si se renueva (la misma red otra vez), vuelve a estarlo. Los puestos a mano, nunca.
CREATE TABLE ip_rules (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    kind           TEXT NOT NULL CHECK (kind IN ('ban', 'allow')),
    network        TEXT NOT NULL,
    note           TEXT,
    automatic      INTEGER NOT NULL DEFAULT 0,
    services       TEXT NOT NULL DEFAULT '',
    expires_at     TEXT,
    reviewed_at    TEXT,
    reviewed_by    TEXT,
    reviewed_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at     TEXT,
    created_by     TEXT,
    created_by_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by     TEXT,
    updated_by_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    UNIQUE (kind, network)
);

-- Infracciones recientes por IP (intentos fallidos, CSRF, tokens no válidos) para el bloqueo automático.
CREATE TABLE ip_offenses (
    ip         TEXT NOT NULL,
    at         TEXT NOT NULL,
    kind       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
CREATE INDEX idx_ip_offenses_ip_at ON ip_offenses(ip, at);

-- --------------------------------------------------------------------------- ajustes guardados desde la web

-- Un juego de ajustes por perfil (settings_profile en config.json; «default» si no). revision sube en cada
-- guardado y la caché de los ajustes efectivos la compara.
CREATE TABLE settings_profiles (
    name          TEXT PRIMARY KEY,
    revision      INTEGER NOT NULL DEFAULT 0,
    updated_at    TEXT,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- Un campo de los ajustes (settings/fields/) con valor distinto del predeterminado en un perfil: la diferencia mínima.
-- Las listas y algunos diccionarios (role_mappings) son un único campo, como cuando se fijan en config.json.
CREATE TABLE settings_values (
    profile       TEXT NOT NULL,
    field         TEXT NOT NULL,               -- «auth.oidc.providers», «storage.hidden_patterns»…
    value         TEXT NOT NULL,               -- JSON; los secretos, cifrados («enc:v1:…»)
    is_secret     INTEGER NOT NULL DEFAULT 0,  -- 1 si lleva algún secreto cifrado
    updated_at    TEXT NOT NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, field)
);

-- Carpetas compartidas creadas desde la web (las de config.json no están aquí: se leen de allí, de solo lectura).
-- Cada una es su uid (ADR 0024): lo que guarda todo lo que la nombra (favoritos, recientes, enlaces, papelera…). Su
-- address es solo su dirección (/f/<address>/, WebDAV, la API), legible y que se puede cambiar sin romper nada
-- guardado; al crearla se saca de su label.
CREATE TABLE shares (
    profile       TEXT NOT NULL,
    uid           TEXT NOT NULL,               -- su identidad (UUID)
    address       TEXT NOT NULL,               -- su dirección: se puede cambiar
    label         TEXT NOT NULL,
    location_uid  TEXT NOT NULL DEFAULT '',    -- '' = el disco del servidor; si no, el uid de una ubicación
    path          TEXT NOT NULL,               -- ruta absoluta en el disco, o dentro de la ubicación
    read_only     INTEGER NOT NULL DEFAULT 0,
    quota_mb      INTEGER NOT NULL DEFAULT 0,  -- 0 = sin cuota
    position      INTEGER NOT NULL DEFAULT 0,  -- orden en la lista
    trash_enabled INTEGER NOT NULL DEFAULT 1,  -- 1 = tiene papelera (si trash.enabled)
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at    TEXT NOT NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, uid),
    UNIQUE (profile, address COLLATE NOCASE)
);

-- Quién entra en cada carpeta: todos (kind = all, ref = '*'), una persona o un grupo, con lectura o escritura. La
-- persona y el grupo, por su uid (nunca por su nombre: cambia, el uid no).
CREATE TABLE share_access (
    profile       TEXT NOT NULL,
    share_uid     TEXT NOT NULL,  -- el uid de la carpeta
    kind          TEXT NOT NULL CHECK (kind IN ('all', 'user', 'group')),
    ref           TEXT NOT NULL,  -- '*' (all), el uid de la persona (user) o el del grupo (group)
    access_level  TEXT NOT NULL CHECK (access_level IN ('read', 'write')),
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, share_uid, kind, ref),
    FOREIGN KEY (profile, share_uid) REFERENCES shares(profile, uid) ON DELETE CASCADE
);
CREATE INDEX idx_share_access_ref ON share_access(kind, ref);

-- Ubicaciones de almacenamiento externo (S3, SMB, SFTP…) creadas desde la web.
CREATE TABLE locations (
    profile       TEXT NOT NULL,
    uid           TEXT NOT NULL,
    label         TEXT NOT NULL,
    type          TEXT NOT NULL,
    position      INTEGER NOT NULL DEFAULT 0,
    updated_at    TEXT NOT NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, uid)
);

-- Opciones de cada ubicación: dependen de su tipo (las declara su backend), así que van como nombre → valor.
CREATE TABLE location_options (
    profile       TEXT NOT NULL,
    location_uid  TEXT NOT NULL,
    name          TEXT NOT NULL,
    value         TEXT NOT NULL,  -- JSON de un valor simple; los secretos, cifrados («enc:v1:…»)
    is_secret     INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, location_uid, name),
    FOREIGN KEY (profile, location_uid) REFERENCES locations(profile, uid) ON DELETE CASCADE ON UPDATE CASCADE
);

-- Estado interno como documentos JSON, con claves «state:<qué>» (core/state.py): cuándo corrió cada tarea de
-- mantenimiento, el último inicio de sesión de cada método SSO, los servicios cerrados… Los ajustes están en
-- settings_values.
CREATE TABLE state (
    key           TEXT PRIMARY KEY,
    value         TEXT NOT NULL,
    revision      INTEGER NOT NULL DEFAULT 1,
    updated_at    TEXT NOT NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- --------------------------------------------------------------------------- operación

-- Registro de eventos (docs/referencia/auditoria.md).
CREATE TABLE audit_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    at            TEXT NOT NULL,
    username      TEXT,
    action        TEXT NOT NULL,
    target        TEXT,
    ip            TEXT,
    detail        TEXT,
    -- nivel de cada evento de la auditoría (storageweb/audit_levels.py): debug, info, warning, error o critical.
    level         TEXT NOT NULL DEFAULT 'info',
    -- quién hizo algo, por su cuenta y no solo por su nombre (core/people.py lo enseña con su nombre visible). El
    -- nombre de una cuenta puede cambiar (el UPN de Entra ID: accounts.rename_account) y una cuenta borrada deja su
    -- nombre libre para otra: junto al nombre de entonces (que sirve si la cuenta ya no existe, y para el SIEM y los
    -- CSV), cada fila guarda a qué cuenta se refiere, por su uid (lo que sale de la base: CSV, SIEM, API). Se rellena
    -- al escribir (cuando el nombre aún es de esa cuenta), nunca al leer. user_uid = quien lo hizo; target_uid = la
    -- persona a la que se refiere la acción (la cuenta cambiada, el miembro añadido a un grupo, el dueño del enlace).
    user_uid      TEXT,
    target_uid    TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_audit_log_at ON audit_log(at);
-- «Mi actividad» (Mi perfil) y el filtro por persona de la auditoría: por quién lo hizo, por sobre quién se hizo (lo de un
-- administrador sobre una cuenta), por su nombre y por su cuenta, y por acción (las descargas de sus enlaces, que lleva
-- el detalle), siempre de lo más nuevo a lo más viejo: un índice para cada vía, para que SQLite las junte (OR) sin
-- recorrer la tabla entera.
CREATE INDEX idx_audit_log_username_at ON audit_log(username, at);
CREATE INDEX idx_audit_log_user_uid_at ON audit_log(user_uid, at);
CREATE INDEX idx_audit_log_target_at ON audit_log(target, at);
CREATE INDEX idx_audit_log_target_uid_at ON audit_log(target_uid, at);
CREATE INDEX idx_audit_log_action_at ON audit_log(action, at);
-- La página de auditoría filtra por nivel (de uno hacia arriba) y ordena por id
CREATE INDEX idx_audit_log_level ON audit_log(level, id);
-- Seguridad → Auditoría → Resumen: las columnas por nivel (at, level) y «Desde dónde» (at, ip) de un periodo, sin leer
-- la tabla fila a fila: con decenas de miles de entradas, de ~550 ms a la mitad.
CREATE INDEX idx_audit_log_at_level_ip ON audit_log(at, level, ip);

-- Subidas por partes en curso (el progreso real es el tamaño del fichero .part de staging_dir). Al borrar la cuenta se van
-- con ella (los ficheros los quita antes core/uploads.discard_for_user).
CREATE TABLE uploads (
    id            TEXT PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root_key      TEXT NOT NULL,
    dir_rel       TEXT NOT NULL,
    staging_dir   TEXT NOT NULL,
    name          TEXT NOT NULL,
    size          INTEGER NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT NOT NULL,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_uploads_updated ON uploads(updated_at);
CREATE INDEX idx_uploads_user ON uploads(user_id);

-- --------------------------------------------------------------------------- verificación en dos pasos

-- mfa_factors: el segundo factor de una cuenta (uno por cuenta; hoy solo TOTP).
-- * secret: la semilla, cifrada con la clave de cifrado (enc:v1:, como los secretos de los ajustes). Se vuelve a
--   cifrar al restaurar una copia de otro servidor y con encryption-key-rotate (secretbox.rekey).
-- * confirmed: 0 mientras el alta está a medias (aún no se ha comprobado un código de la aplicación). Un alta a
--   medias no es un factor: nada lo pide ni lo acepta.
-- * last_step: el último paso de 30 s aceptado (antirreplay): un código no vale dos veces.
CREATE TABLE mfa_factors (
    user_id       INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    method        TEXT NOT NULL DEFAULT 'totp',
    secret        TEXT NOT NULL,
    confirmed     INTEGER NOT NULL DEFAULT 0,
    last_step     INTEGER NOT NULL DEFAULT -1,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT NOT NULL,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- mfa_recovery_codes: los códigos de recuperación de una cuenta, de un solo uso. Solo su hash (como una contraseña); el
-- código en claro se enseña una sola vez, al generarlo.
CREATE TABLE mfa_recovery_codes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash     TEXT NOT NULL,
    used_at       TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_mfa_recovery_codes_user ON mfa_recovery_codes(user_id);

-- mfa_passkeys: passkeys (WebAuthn) como segundo paso, junto al TOTP de mfa_factors (core/mfa/webauthn.py).
--
-- Una cuenta puede tener varias (el portátil con Windows Hello, el móvil, una llave de seguridad), cada una con su
-- nombre (label). Las claves son públicas: no se cifran.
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
    label         TEXT NOT NULL,
    aaguid        TEXT,
    last_used_at  TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_mfa_passkeys_user ON mfa_passkeys(user_id);

-- --------------------------------------------------------------------------- favoritos

-- favorites: carpetas o archivos que cada usuario marca con la estrella (root_key, «home» = la personal de ese usuario).
-- Si se renombra, mueve o borra algo desde StorageWeb (web o unidad de red), sus favoritos se actualizan
-- (core/favorites.py).
CREATE TABLE favorites (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root_key      TEXT NOT NULL,
    rel           TEXT NOT NULL,
    is_dir        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    UNIQUE (user_id, root_key, rel)
);
CREATE INDEX idx_favorites_root ON favorites(root_key, rel);

-- --------------------------------------------------------------------------- enlaces para compartir

-- enlaces para compartir un archivo o una carpeta con gente de fuera (core/links/, /s/<token>).
--
-- share_links: cada enlace de una persona (owner_id) a root_key:/rel («home» = su carpeta personal).
-- El token solo se guarda como SHA-256 (token_hash, para encontrarlo) y cifrado con la clave de cifrado (token_enc, para
-- que su dueño pueda volver a copiar el enlace): con la base de datos sola no se abre ninguno.
-- mode: download (ver y descargar) o upload (buzón: solo subir, sin ver lo que hay). Sigue al archivo si se renombra
-- o se mueve desde StorageWeb y se borra con él (como los favoritos). Al abrirlo cuentan los permisos de AHORA de
-- quien lo creó: si los pierde o se desactiva su cuenta, el enlace deja de funcionar.
CREATE TABLE share_links (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,
    owner_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash    TEXT NOT NULL UNIQUE,
    token_enc     TEXT NOT NULL,
    root_key      TEXT NOT NULL,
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
    -- Revocar un enlace no borra su fila: queda marcado (revoked_at, revoked_by y por qué: owner, admin o deleted
    -- cuando se borró lo compartido) y deja de funcionar. La limpieza (tarea link_cleanup) borra los revocados o
    -- caducados hace más de links.keep_days días, pero no su historial.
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
CREATE INDEX idx_share_links_owner ON share_links(owner_id);
CREATE INDEX idx_share_links_root ON share_links(root_key, rel);

-- share_link_events: cada cosa que pasa con un enlace, con su fecha, la IP y el navegador. Sin clave ajena a
-- share_links ni al dueño, a propósito: el historial se conserva aunque el enlace o la cuenta se borren (lleva su uid, su
-- dueño y lo que compartía en ese momento). event: created, updated, opened, password_failed, unlocked, download, zip,
-- upload, refused, revoked. target_key: «<clave de la carpeta>:/<ruta>» (con él se rehace un enlace ya borrado; no es el
-- target de la auditoría, que lleva la dirección). Se purga pasados links.history_keep_days días (0 = lo mismo que la
-- auditoría, maintenance.audit_keep_days).
CREATE TABLE share_link_events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    link_uid      TEXT NOT NULL,
    owner         TEXT,
    target_key    TEXT,
    event         TEXT NOT NULL,
    rel           TEXT,
    ip            TEXT,
    user_agent    TEXT,
    detail        TEXT,
    at            TEXT NOT NULL,
    -- el dueño de cada suceso, por su cuenta y no solo por su nombre: el historial de un enlace ya borrado se enseña
    -- a su dueño, y comparando el nombre una cuenta nueva con el de otra ya eliminada vería el de la anterior (IPs,
    -- navegadores, rutas).
    owner_id      INTEGER,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_share_link_events_link ON share_link_events(link_uid, at);
CREATE INDEX idx_share_link_events_at ON share_link_events(at);
CREATE INDEX idx_share_link_events_owner ON share_link_events(owner_id, at);

-- --------------------------------------------------------------------------- roles

-- roles propios (core/roles.py): conjuntos con nombre de permisos sobre archivos, que se asignan a personas
-- (users.role) y a grupos (groups.role: el rol que reciben sus miembros, sumado al suyo).
--
-- roles: los creados desde la web. Los de serie no están aquí: «admin» (todo, también la administración), «user»
-- (sus permisos son el ajuste permissions.user) y «none» (ninguno). permissions = los permisos separados por comas
-- (core/permissions.PERMISSIONS).
CREATE TABLE roles (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    key           TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (key NOT IN ('admin', 'user') AND key <> ''),
    label         TEXT NOT NULL,
    description   TEXT,
    permissions   TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT NOT NULL,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- El rol «Analista de cuarentena», con el permiso «download_quarantined» (descargar lo que Integridad tiene en
-- cuarentena, para analizarlo). Un administrador no lo tiene por serlo (core/permissions.BY_ROLE_ONLY): se le da
-- poniendo este rol a un grupo suyo. Es un rol propio más: se puede cambiar o borrar.
INSERT INTO roles (key, label, description, permissions, updated_at)
VALUES ('quarantine', 'Analista de cuarentena',
        'Para administradores: descargar lo que Integridad tiene en cuarentena, para analizarlo (cada descarga queda en la auditoría). Se da con un grupo.',
        'download_quarantined', strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'));

-- --------------------------------------------------------------------------- papelera

-- trash_items: lo borrado de cada carpeta de StorageWeb. Borrar mueve el archivo o la carpeta (con todo) a
-- «.sw-trash/<stored_rel>/<nombre>» dentro de esa misma carpeta (personal o compartida), que nunca se lista ni se puede
-- abrir. Sin claves ajenas a propósito: la fila sobrevive a la cuenta (la papelera de una carpeta personal de alguien
-- que ya no está la sigue viendo un administrador). Dónde está de verdad: location_uid + base (la ubicación y la ruta de
-- la carpeta de StorageWeb cuando se borró), así se encuentra aunque la cuenta o la carpeta compartida ya no exista.
--   root_key: «home» (owner_id/owner: de quién) o el uid de la carpeta compartida (owner_id NULL).
--   rel: dónde estaba; name: su nombre; size: lo que ocupaba (carpetas: la suma, quizá «al menos»).
--   state: trash (en la papelera) | purged (eliminado para siempre: por quien tiene el permiso, la limpieza, o
--   borrado sin papelera; la fila queda para que «Recientes» no enseñe lo que ya no existe y se purga con la
--   retención de la auditoría). Restaurar borra la fila.
--   purge_reason: user (quien la ve), days, size (límites), missing (ya no estaba: alguien lo borró a mano),
--   direct (se borró sin papelera: desactivada en esa carpeta), forever (eliminado para siempre sin pasar por ella).
--   job_id: el trabajo de «Eliminar» con varios elegidos (core/jobs/) que lo mandó a la papelera; NULL = se borró solo
--   (un elemento desde la web, la unidad de red, VS Code). Para un futuro «deshacer este borrado».
--   stored_rel: dónde está dentro de «.sw-trash»: repartido por los dos primeros caracteres del uid («ab/<uid>»: nunca
--   millones de carpetas en un mismo sitio).
--   ext: el tipo de la columna Tipo, para ordenar por él (la extensión en mayúsculas; '' en carpetas, sin extensión o
--   con una muy larga: core/trash.kind_of).
--   size_complete: 0 = «size» es «al menos»: al borrar se mide con un tiempo máximo y lo que falta lo termina la
--   tarea trash_measure.
CREATE TABLE trash_items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,
    root_key      TEXT NOT NULL,
    owner_id      INTEGER,
    owner         TEXT,
    location_uid  TEXT NOT NULL DEFAULT '',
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
    job_id        TEXT,
    stored_rel    TEXT NOT NULL DEFAULT '',
    ext           TEXT NOT NULL DEFAULT '',
    name_fold     TEXT NOT NULL DEFAULT '',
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
-- La página (db/repositories/trash.page) pide las carpetas y los archivos por separado (is_dir fijo: cada índice sirve
-- en los dos sentidos), de todo (un administrador) y de una carpeta, por nombre, tamaño, fecha y tipo. Por las demás
-- columnas («dónde estaba», «lo borró») se lee lo de esa carpeta (o todo) y se ordena.
CREATE INDEX idx_trash_items_name ON trash_items(state, is_dir DESC, name_fold, id);
CREATE INDEX idx_trash_items_size ON trash_items(state, is_dir, size, id);
CREATE INDEX idx_trash_items_deleted_at ON trash_items(state, is_dir, deleted_at, id);
CREATE INDEX idx_trash_items_ext ON trash_items(state, is_dir, ext, name_fold, id);
CREATE INDEX idx_trash_items_root_name ON trash_items(root_key, owner_id, state, is_dir DESC, name_fold, id);
CREATE INDEX idx_trash_items_root_size ON trash_items(root_key, owner_id, state, is_dir, size, id);
CREATE INDEX idx_trash_items_root_deleted_at ON trash_items(root_key, owner_id, state, is_dir, deleted_at, id);
CREATE INDEX idx_trash_items_root_ext ON trash_items(root_key, owner_id, state, is_dir, ext, name_fold, id);
-- «Recientes»: lo borrado en una ruta o en una de sus carpetas
CREATE INDEX idx_trash_items_root_rel ON trash_items(root_key, owner_id, rel);
-- Lo que cada uno borró en las compartidas: con lo que ocupa dentro, para contarlo sin leer las filas (el filtro de
-- carpetas de la página)
CREATE INDEX idx_trash_items_deleted_by ON trash_items(deleted_by_id, root_key, state, is_dir, size, size_complete);
-- Lo más antiguo, de todo y de un sitio (los límites de días y de tamaño), y la comprobación diaria por trozos del uid
CREATE INDEX idx_trash_items_state_deleted_at ON trash_items(state, deleted_at);
CREATE INDEX idx_trash_items_place_deleted_at ON trash_items(location_uid, base, state, deleted_at, id);
CREATE INDEX idx_trash_items_place_uid ON trash_items(location_uid, base, uid);
CREATE INDEX idx_trash_items_job ON trash_items(job_id);
-- Lo que falta por medir y lo eliminado que ya pasó la retención de la auditoría
CREATE INDEX idx_trash_items_size_complete ON trash_items(size_complete) WHERE size_complete = 0;
CREATE INDEX idx_trash_items_purged_at ON trash_items(purged_at) WHERE state = 'purged';

-- trash_favorites: las estrellas de lo que está en la papelera (de todos los usuarios), apartadas hasta que se
-- restaura (vuelven, aunque sea con otro nombre) o se elimina (se van). sub: la ruta dentro de lo borrado ('' = ello).
CREATE TABLE trash_favorites (
    trash_id      INTEGER NOT NULL REFERENCES trash_items(id) ON DELETE CASCADE,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root_key      TEXT NOT NULL,
    sub           TEXT NOT NULL,
    is_dir        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_trash_favorites_trash ON trash_favorites(trash_id);

-- trash_usage: lo que hay en la papelera de cada sitio (location_uid + base, como trash_items): cuántos, cuánto ocupan y
-- cuántos están sin terminar de medir. Lo mantienen los disparadores de abajo en la misma transacción que cada cambio
-- de trash_items (entra, sale, cambia de estado o de tamaño), así el límite de tamaño, las barras y el aviso del Resumen
-- no recorren la tabla.
CREATE TABLE trash_usage (
    location_uid  TEXT NOT NULL,
    base          TEXT NOT NULL,
    root_key      TEXT NOT NULL,
    owner_id      INTEGER,
    owner         TEXT,
    items         INTEGER NOT NULL DEFAULT 0,
    size          INTEGER NOT NULL DEFAULT 0,
    partial_items INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    PRIMARY KEY (location_uid, base)
);

CREATE TRIGGER trash_usage_insert AFTER INSERT ON trash_items WHEN NEW.state = 'trash'
BEGIN
    INSERT INTO trash_usage (location_uid, base, root_key, owner_id, owner, items, size, partial_items)
    VALUES (NEW.location_uid, NEW.base, NEW.root_key, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0)
    ON CONFLICT (location_uid, base) DO UPDATE SET items = items + 1, size = size + excluded.size,
        partial_items = partial_items + excluded.partial_items, root_key = excluded.root_key,
        owner_id = excluded.owner_id, owner = excluded.owner;
END;

CREATE TRIGGER trash_usage_delete AFTER DELETE ON trash_items WHEN OLD.state = 'trash'
BEGIN
    UPDATE trash_usage SET items = items - 1, size = size - OLD.size,
        partial_items = partial_items - (OLD.size_complete = 0)
     WHERE location_uid = OLD.location_uid AND base = OLD.base;
    DELETE FROM trash_usage WHERE location_uid = OLD.location_uid AND base = OLD.base AND items <= 0;
END;

CREATE TRIGGER trash_usage_update AFTER UPDATE OF state, size, size_complete ON trash_items
BEGIN
    UPDATE trash_usage SET items = items - 1, size = size - OLD.size,
        partial_items = partial_items - (OLD.size_complete = 0)
     WHERE OLD.state = 'trash' AND location_uid = OLD.location_uid AND base = OLD.base;
    INSERT INTO trash_usage (location_uid, base, root_key, owner_id, owner, items, size, partial_items)
    SELECT NEW.location_uid, NEW.base, NEW.root_key, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0
     WHERE NEW.state = 'trash'
    ON CONFLICT (location_uid, base) DO UPDATE SET items = items + 1, size = size + excluded.size,
        partial_items = partial_items + excluded.partial_items;
    DELETE FROM trash_usage WHERE location_uid = OLD.location_uid AND base = OLD.base AND items <= 0;
END;

-- --------------------------------------------------------------------------- recientes

-- «Recientes» con su propia tabla (core/recent.py), no sacado de la auditoría: se puede buscar, ir por páginas, quitar
-- un elemento o vaciarla sin tocar la auditoría, y no depende de audit.min_level.
--
-- recent_items: lo último que cada persona abrió, descargó, subió o editó desde la web (no la unidad de red ni con
--   tokens), una fila por archivo con la última vez. rel_fold: la ruta, para buscar; action: download | upload | edit.
--   Renombrar o mover la arrastra; eliminar para siempre la quita; quitarla de la lista no toca nada más. La tarea
--   diaria recent_cleanup borra lo de hace más de storage.recent_keep_days días.
CREATE TABLE recent_items (
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root_key      TEXT NOT NULL,
    rel           TEXT NOT NULL,
    rel_fold      TEXT NOT NULL DEFAULT '',
    action        TEXT NOT NULL,
    last_used_at  TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (user_id, root_key, rel)
);
-- La página: lo de una persona, lo más nuevo primero
CREATE INDEX idx_recent_items_user_last_used_at ON recent_items(user_id, last_used_at DESC);
-- Renombrar, mover o eliminar algo de una carpeta: lo de todos en esa ruta
CREATE INDEX idx_recent_items_root_rel ON recent_items(root_key, rel);
-- Lo antiguo: lo que borra la tarea diaria y lo que cuenta *Mantenimiento → Cuánto se guarda*, por la fecha, sin recorrer
-- la tabla entera
CREATE INDEX idx_recent_items_last_used_at ON recent_items(last_used_at);

-- --------------------------------------------------------------------------- mantenimiento

-- el historial de las tareas de mantenimiento (Sistema → Mantenimiento, «Historial» de cada tarea): una fila por
-- ejecución, la programada y la de «Ejecutar ahora», con quién, cuándo, cuánto tardó y lo que encontró (result:
-- las cifras, las notas y el error en JSON, sin traducir; core/maintenance.py). Se guardan las últimas de cada tarea
-- (maintenance.max_history_runs; 0 = todas).
CREATE TABLE maintenance_runs (
    id               INTEGER PRIMARY KEY,
    task             TEXT NOT NULL,
    started_at       TEXT NOT NULL,
    finished_at      TEXT NOT NULL,
    duration_seconds REAL NOT NULL DEFAULT 0,
    created_by       TEXT NOT NULL DEFAULT 'system',
    by_hand          INTEGER NOT NULL DEFAULT 0,
    result           TEXT NOT NULL DEFAULT '{}',
    created_by_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at       TEXT,
    updated_by       TEXT,
    updated_by_id    INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_maintenance_runs_task ON maintenance_runs(task, id DESC);

-- Un resumen por tarea de mantenimiento y hora (Sistema → Mantenimiento → Ahora): cuántas veces se ejecutó, cuántas
-- con cambios, con advertencias o fallidas, cuántas a mano, el tiempo y la suma de cada cifra que no es solo información
-- (figures: {clave: suma}). maintenance_runs guarda las últimas ejecuciones enteras de cada tarea (unas horas para las
-- que van cada pocos minutos); esto, todas, en poco sitio, los últimos maintenance.summary_keep_days días. hour = la hora
-- en UTC («2026-12-13T19:00:00+00:00»).
CREATE TABLE maintenance_hours (
    task             TEXT NOT NULL,
    hour             TEXT NOT NULL,
    runs             INTEGER NOT NULL DEFAULT 0,
    fixed            INTEGER NOT NULL DEFAULT 0,
    warn             INTEGER NOT NULL DEFAULT 0,
    failed           INTEGER NOT NULL DEFAULT 0,
    manual_runs      INTEGER NOT NULL DEFAULT 0,
    duration_seconds REAL NOT NULL DEFAULT 0,
    figures          TEXT NOT NULL DEFAULT '{}',
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at       TEXT,
    PRIMARY KEY (task, hour)
);
CREATE INDEX idx_maintenance_hours_hour ON maintenance_hours(hour);

-- --------------------------------------------------------------------------- avisos pospuestos

-- avisos del Resumen que cada administrador ha pospuesto (core/alerts.py, vista «Pendientes»): hasta cuándo no
-- los ve. Por clave de aviso (alert(..., key, ...)); los urgentes (bad) no se posponen.
CREATE TABLE alert_snoozes (
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key           TEXT NOT NULL,
    snoozed_until TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (user_id, key)
);

-- --------------------------------------------------------------------------- notificaciones

-- notificaciones (core/notifications/): la cola de lo que hay que enviar por correo, Microsoft Teams, Telegram o webhook,
-- que es también su historial (Sistema → Notificaciones). Una fila por suceso y canal:
-- * audience: 'admin' (a los destinatarios del canal) o 'user' (notificación personal a user_id).
-- * event: la clave del tipo de notificación (core/notifications/events.py); payload: lo que hace falta para escribirla
--   (JSON).
-- * dedupe_key: lo que identifica el suceso para no repetirlo («quota:<uid>», «link:<uid>», el aviso del Resumen…), o NULL.
-- * state: pending (por enviar o por reintentar desde next_try_at), sent, failed (agotó los intentos) o skipped (no se
--   envió: el canal se apagó, la persona no tiene correo o ya no lo quiere); error: el último fallo.
-- Las que llegan juntas al mismo destino salen en un solo mensaje. Se borran pasados notifications.history_keep_days días.
CREATE TABLE notifications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    event       TEXT NOT NULL,
    channel     TEXT NOT NULL,
    audience    TEXT NOT NULL CHECK (audience IN ('admin', 'user')),
    user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
    dedupe_key  TEXT,
    payload     TEXT NOT NULL DEFAULT '{}',
    state       TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'sent', 'failed', 'skipped')),
    tries       INTEGER NOT NULL DEFAULT 0,
    next_try_at TEXT,
    sent_at     TEXT,
    recipient   TEXT,
    error       TEXT,
    updated_at  TEXT
);
CREATE INDEX idx_notifications_pending ON notifications(state, next_try_at) WHERE state = 'pending';
CREATE INDEX idx_notifications_dedupe_key ON notifications(event, dedupe_key, created_at) WHERE dedupe_key IS NOT NULL;
CREATE INDEX idx_notifications_created ON notifications(created_at);

-- --------------------------------------------------------------------------- índice del Buscador

-- el índice del Buscador (finder.engine = «index»; core/finder/index.py). Lo rellena la tarea de mantenimiento
-- «finder_index» carpeta a carpeta; se puede vaciar entero sin perder nada (se rehace).
--
-- Un «sitio» (place) es un almacenamiento tal como lo distingue changes.folder_key: «tipo|descripción» (el disco
-- del servidor con su ruta, una ubicación con su dirección). Así una carpeta compartida a la que llegan varias
-- personas, o la carpeta personal de cada una, está una sola vez, y lo que cambia por StorageWeb se sabe dónde va.

-- Las carpetas de cada sitio y cuándo se listaron por última vez (listed_at NULL = nunca). dirty = 1: algo cambió en ella
-- por StorageWeb y hay que volver a listarla (esas y las nunca listadas van primero). Al listar una se apuntan sus
-- subcarpetas: así se recorre todo, poco a poco, y se retoma donde se quedó.
CREATE TABLE finder_folders (
    place      TEXT NOT NULL,
    rel        TEXT NOT NULL,  -- '' = la raíz del sitio
    listed_at  TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    dirty      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (place, rel)
);
CREATE INDEX idx_finder_folders_listed ON finder_folders(listed_at, place);
CREATE INDEX idx_finder_folders_dirty ON finder_folders(place) WHERE dirty = 1;

-- Lo que hay en cada carpeta: lo que se busca sin abrir nada (nombre, extensión, tamaño, fecha, si es carpeta).
-- text_state: '' = el texto aún no se ha leído, 'done' = leído (en finder_text), 'none' = no tiene (no es de un tipo
-- con texto o no se pudo leer), 'skip' = no se guarda (el sitio no lo permite o el índice no lleva texto).
CREATE TABLE finder_files (
    id          INTEGER PRIMARY KEY,
    place       TEXT NOT NULL,
    rel         TEXT NOT NULL,
    parent      TEXT NOT NULL,
    name        TEXT NOT NULL,
    name_fold   TEXT NOT NULL,  -- el nombre sin mayúsculas ni tildes
    ext         TEXT NOT NULL DEFAULT '',
    is_dir      INTEGER NOT NULL DEFAULT 0,
    size        INTEGER NOT NULL DEFAULT 0,
    mtime       REAL,
    text_state  TEXT NOT NULL DEFAULT '',
    -- huellas y duplicados en el índice del Buscador (core/finder/index.py y core/finder/duplicates.py).
    --
    -- Cada archivo guarda lo que su almacenamiento da gratis al listar (core/backends: Entry) y lo que calcula la tarea:
    -- etag        la marca de cambio (S3, Azure, WebDAV): si es la misma, no ha cambiado aunque cambie la fecha
    -- storage_id  un id que sobrevive a mover o renombrar (inodo del disco, File ID de SMB, «unique» de FTP, oc:fileid)
    -- head_hash   SHA-256 de los primeros 64 KB: solo de los que comparten tamaño con otro (un primer filtro barato)
    -- hash        la huella del contenido; hash_kind dice cuál: «sha256» (la calcula StorageWeb, se compara con todas),
    --             o la del servicio («md5» de Azure o WebDAV, «sha1» de WebDAV, «s3-etag» de S3: solo con las de su tipo)
    -- gone_at     cuándo dejó de estar: se guarda un rato (finder.gone_keep_hours) por si aparece en otro sitio
    --             (movido o renombrado): entonces se aprovecha lo leído, sin leerlo otra vez
    etag        TEXT NOT NULL DEFAULT '',
    storage_id  TEXT NOT NULL DEFAULT '',
    head_hash   TEXT NOT NULL DEFAULT '',
    hash        TEXT NOT NULL DEFAULT '',
    hash_kind   TEXT NOT NULL DEFAULT '',
    gone_at     TEXT,
    -- Seguridad → Integridad (core/integrity.py, core/finder/integrity.py). Lo cambiado fuera de StorageWeb y la
    -- comprobación de que cada archivo sigue siendo el que era (su huella, hash).
    -- La última vez que un archivo se leyó entero y su huella coincidía (la tarea «Verificar integridad»; al calcular la
    -- huella, también): una vuelta completa comprueba los que hace más de integrity.cycle_days que no se comprueban.
    verified_at TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at  TEXT,
    UNIQUE (place, rel)
);
CREATE INDEX idx_finder_files_parent ON finder_files(place, parent);
CREATE INDEX idx_finder_files_text ON finder_files(text_state, place);
CREATE INDEX idx_finder_files_storage_id ON finder_files(place, storage_id) WHERE storage_id != '';
CREATE INDEX idx_finder_files_hash ON finder_files(hash_kind, hash) WHERE hash != '';
CREATE INDEX idx_finder_files_size ON finder_files(size) WHERE is_dir = 0;
CREATE INDEX idx_finder_files_gone ON finder_files(gone_at) WHERE gone_at IS NOT NULL;
CREATE INDEX idx_finder_files_verified ON finder_files(verified_at) WHERE hash_kind = 'sha256';

-- El texto de dentro (rowid = finder_files.id): «body» sin mayúsculas ni tildes, para buscar (trigramas: vale
-- cualquier trozo de 3 letras o más), y «raw» tal cual, para enseñar el trozo que coincide.
CREATE VIRTUAL TABLE finder_text USING fts5(body, raw UNINDEXED, tokenize = 'trigram');

-- Lo movido o renombrado que el índice reconoció (sin leerlo otra vez), de rel a new_rel: la historia de un archivo en el
-- explorador (lo hecho desde StorageWeb ya está en la auditoría, con quién) y la cifra «Movidos sin releer» de Sistema →
-- Buscador.
CREATE TABLE finder_moves (
    id         INTEGER PRIMARY KEY,
    place      TEXT NOT NULL,
    rel        TEXT NOT NULL,
    new_rel    TEXT NOT NULL,
    at         TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
CREATE INDEX idx_finder_moves_to ON finder_moves(place, new_rel);
CREATE INDEX idx_finder_moves_at ON finder_moves(at);

-- --------------------------------------------------------------------------- integridad

-- Lo que hay que revisar, un caso por fila:
-- kind        modified = cambió fuera de StorageWeb; created = apareció fuera de StorageWeb; mismatch = mismo tamaño y
--             fecha, otro contenido (disco o manipulación); mass = muchos cambios fuera de StorageWeb en poco tiempo
--             (posible ransomware); review = puesto en cuarentena a mano
-- root_*, rel la carpeta de StorageWeb (su clave) y su nombre visible cuando se vio, y la ruta (mass: vacía, es la carpeta)
-- before_*    como estaba (lo último comprobado bien); after_* como está
-- count       de mass, cuántos; detail: de mass, un JSON (desde y hasta cuándo, extensiones, muestra y cuántos por trozo);
--             de review, quién lo puso
-- state       open | closed, con closed_reason: accepted («Es correcto») o gone (el archivo ya no está)
CREATE TABLE integrity_events (
    id                 INTEGER PRIMARY KEY,
    kind               TEXT NOT NULL,
    place              TEXT NOT NULL,
    root_key           TEXT NOT NULL,
    root_label         TEXT NOT NULL,
    rel                TEXT NOT NULL,
    seen_at            TEXT NOT NULL,
    changed_at         TEXT,
    before_size        INTEGER,
    before_mtime       REAL,
    before_hash        TEXT,
    before_verified_at TEXT,
    after_size         INTEGER,
    after_mtime        REAL,
    after_hash         TEXT,
    count              INTEGER NOT NULL DEFAULT 0,
    detail             TEXT,
    state              TEXT NOT NULL DEFAULT 'open',
    closed_reason      TEXT,
    closed_at          TEXT,
    closed_by          TEXT,
    closed_by_id       INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at         TEXT,
    created_by         TEXT,
    created_by_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by         TEXT,
    updated_by_id      INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX idx_integrity_events_state ON integrity_events(state, seen_at);
CREATE INDEX idx_integrity_events_file ON integrity_events(place, rel);

-- Lo cambiado fuera de StorageWeb y lo comprobado, contado por trozos de 10 minutos (bucket: «2026-12-05T02:40», UTC;
-- de lo cambiado, cuándo cambió) y tipo (kind: modified, created, removed, verified, mismatch): la pestaña Evolución y el
-- aviso de cambio masivo. Se guardan integrity.activity_keep_days días.
CREATE TABLE integrity_activity (
    place      TEXT NOT NULL,
    bucket     TEXT NOT NULL,
    kind       TEXT NOT NULL,
    count      INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    PRIMARY KEY (place, bucket, kind)
);
CREATE INDEX idx_integrity_activity_bucket ON integrity_activity(bucket);

-- --------------------------------------------------------------------------- vulnerabilidades

-- El historial de las comprobaciones, para la pestaña Estado (cómo ha ido y qué ha pasado). Una fila por comprobación:
-- sus cifras y, en data (JSON), qué bibliotecas estaban instaladas en qué versión, cuáles listas para actualizar,
-- esperando al plazo o con vulnerabilidades (core/advisories/history.py). Se borra lo más viejo que
-- vulnerabilities.history_keep_days.
CREATE TABLE advisory_checks (
    id         INTEGER PRIMARY KEY,
    at         TEXT    NOT NULL,            -- cuándo acabó (ISO, UTC)
    packages   INTEGER NOT NULL DEFAULT 0,
    vulnerable INTEGER NOT NULL DEFAULT 0,  -- bibliotecas con vulnerabilidades
    advisories INTEGER NOT NULL DEFAULT 0,  -- vulnerabilidades (avisos) en total
    ready      INTEGER NOT NULL DEFAULT 0,  -- listas para actualizar (cumplían el plazo al comprobar)
    wait       INTEGER NOT NULL DEFAULT 0,  -- con una versión nueva que aún no lo cumplía
    data       TEXT    NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
CREATE INDEX idx_advisory_checks_at ON advisory_checks(at);

-- --------------------------------------------------------------------------- intentos fallidos

-- Los intentos fallidos que frenan direcciones y cuentas (core/throttle.LoginThrottle), en la base de datos y no en
-- memoria: un reinicio ya no los olvida. Una fila por fallo y contador: «<entrada>:ip:<dirección>» o
-- «<entrada>:user:<cuenta>» (sin entrada = la web; «webdav:», la unidad de red; «links:», los enlaces con contraseña)
-- y cuándo (segundos desde 1970, UTC). Solo cuentan los de la última ventana de bloqueo; los más viejos se borran solos.
CREATE TABLE login_failures (
    id         INTEGER PRIMARY KEY,
    key        TEXT NOT NULL,
    at         REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT
);
CREATE INDEX idx_login_failures_key ON login_failures(key, at);
CREATE INDEX idx_login_failures_at ON login_failures(at);

-- --------------------------------------------------------------------------- lecturas de /metrics

-- metrics_reads: las lecturas de /metrics (Sistema → Monitorización, pestaña Ahora). Cada lectura, sumada por hora
-- (hour: la hora en UTC, en punto, «2026-12-19T14:00:00+00:00»), dirección y cómo entró (access_method: token, network
-- —una red de metrics.allowed_networks—, local —el propio servidor, sin token ni redes— o refused; reason, solo en las
-- rechazadas: token_invalid o network_not_allowed; vacío = se dejó leer). reads = cuántas; duration_seconds y bytes = lo
-- que se tardó en responder y lo que se envió, sumados; user_agent = el de la última (recortado); last_at = cuándo llegó
-- la última. Nunca el token. Del sistema: solo las fechas. Se guardan metrics.reads_keep_days días
-- (core/monitoring/reads.py).
CREATE TABLE metrics_reads (
    hour             TEXT NOT NULL,
    ip               TEXT NOT NULL,
    access_method    TEXT NOT NULL,
    reason           TEXT NOT NULL DEFAULT '',
    reads            INTEGER NOT NULL DEFAULT 0,
    duration_seconds REAL NOT NULL DEFAULT 0,
    bytes            INTEGER NOT NULL DEFAULT 0,
    user_agent       TEXT,
    last_at          TEXT NOT NULL,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at       TEXT,
    PRIMARY KEY (hour, ip, access_method, reason)
);
