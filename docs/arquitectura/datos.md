# Datos

## Base de datos (SQLite)

Un único archivo (`storageweb.db`) en modo WAL. El esquema se crea y evoluciona con [migraciones versionadas](decisiones/0007-migraciones.md) en `src/storageweb/db/migrations/`.

```mermaid
erDiagram
    users {
        int id PK
        text username UK "NOCASE"
        text source "método de inicio de sesión: local | pam | entra…"
        text role "admin | user"
        text password_hash "solo local"
        text external_id "oid de Entra"
        text groups "lista efectiva (csv)"
        text external_groups "del proveedor (csv)"
        text home_path "opcional"
        text locale "es | en | NULL"
        text theme "system | light | dark | NULL"
        int enabled
        text created_at
        text last_login_at
    }
    groups {
        int id PK
        text uid UK "lo usan las carpetas"
        text label
        text description
        text source "local o un método que trae grupos: entra | pam…"
        text external_id "Object ID, App Role o grupo del sistema"
        int builtin "1 = de serie (admins)"
        text created_at
    }
    user_groups {
        int user_id PK
        int group_id PK
        text origin "manual | sync"
        text created_at
    }
    users ||--o{ user_groups : ""
    groups ||--o{ user_groups : ""
    audit_log {
        int id PK
        text at
        text username
        text action
        text target
        text ip
        text detail
        text level
    }
    settings_values {
        text profile PK "default"
        text field PK "auth.oidc.providers"
        text value "JSON"
        int is_secret
        text updated_at
        text updated_by
    }
    settings_profiles {
        text name PK
        int revision
        text updated_at
        text updated_by
    }
    settings_profiles ||--o{ settings_values : ""
    shares {
        text profile PK
        text uid PK
        text address
        text label
        text location_uid
        text path
        int read_only
        int quota_mb
        int trash_enabled
        int position
    }
    share_access {
        text profile PK
        text share_uid PK
        text kind PK "all | user | group"
        text ref PK
        text access_level "read | write"
    }
    shares ||--o{ share_access : ""
    locations {
        text profile PK
        text uid PK
        text label
        text type
        int position
    }
    location_options {
        text profile PK
        text location_uid PK
        text name PK
        text value "JSON simple"
        int is_secret
    }
    locations ||--o{ location_options : ""
    state {
        text key PK "state:maintenance"
        text value "JSON"
        int revision
        text updated_at
        text updated_by
    }
    mfa_factors {
        int user_id PK
        text method "totp"
        text secret "semilla cifrada (enc:v1:)"
        int confirmed "0 = alta a medias"
        int last_step "antirreplay"
    }
    mfa_recovery_codes {
        int id PK
        int user_id
        text code_hash "nunca el código"
        text used_at
    }
    users ||--o| mfa_factors : ""
    users ||--o{ mfa_recovery_codes : ""
    uploads {
        text id PK
        int user_id
        text root_key
        text dir_rel
        text staging_dir
        text name
        int size
        text created_at
        text updated_at
    }
```

| Tabla | Uso |
|---|---|
| `users` | Cuentas. `uid` es su identificador público (UUID v4): el que va en las direcciones y los formularios de la administración; `id` es la clave interna de las relaciones. `source` es la clave de su método de inicio de sesión (cualquiera registrado: no hay un `CHECK` con la lista). `(source, external_id)` es único: una cuenta de Entra por `oid`. `username` no distingue mayúsculas. `effective_groups` es la lista que da carpetas, rol y cuota: `external_groups` (lo que dice el proveedor) más los `uid` de sus grupos, sin los desactivados. `role` es `none` si no se dice otro. |
| `groups` | Grupos dados de alta. Como los usuarios, `uid` es su identificador público. `(source, external_id)` es único. `home_quota_mb` es la cuota de la carpeta personal de sus miembros. `builtin = 1` marca el grupo de serie `admins`, cuyos miembros son los usuarios con rol admin. Ver la [decisión 0011](decisiones/0011-grupos-gestionados.md). |
| `user_groups` | Pertenencias. Al iniciar sesión solo se reemplazan las `sync`; las `manual` se conservan. |
| `audit_log` | Registro de sucesos, cada uno con su nivel (`level`: `debug`, `info`, `warning`, `error` o `critical`); ver la [referencia de auditoría](../referencia/auditoria.md). |
| `settings_values` | Ajustes guardados desde la web: una fila por perfil (`settings_profile`) y campo, con su valor en JSON (los secretos, cifrados), y quién y cuándo lo cambió. Solo lo que difiere de los predeterminados. Ver la [decisión 0017](decisiones/0017-ajustes-web-por-campo.md). |
| `settings_profiles` | Un perfil por fila; `revision` sube en cada guardado para invalidar la caché de los ajustes efectivos. |
| `shares`, `share_access` | Carpetas compartidas creadas desde la web (por perfil) y quién entra en cada una: todos, un usuario o un grupo, con lectura o escritura. Las de `config.json` no están aquí: se leen del archivo y se ven de solo lectura. Ver la [decisión 0018](decisiones/0018-carpetas-y-ubicaciones-como-entidades.md). |
| `locations`, `location_options` | Ubicaciones de almacenamiento remoto creadas desde la web y sus opciones (dependen del tipo); los secretos, cifrados. |
| `state` | Estado interno como documentos JSON: cuándo corrió cada tarea de mantenimiento (`state:maintenance`), permisos del último inicio de sesión de cada método SSO… |
| `mfa_factors`, `mfa_recovery_codes` | Verificación en dos pasos: la semilla TOTP de cada cuenta, **cifrada** con la clave de cifrado (se vuelve a cifrar al rotarla o al restaurar una copia de otro servidor), si el alta está confirmada y el último paso aceptado (un código no vale dos veces); y el hash de sus códigos de recuperación, de un solo uso (de la cuenta: sirven con cualquier factor). |
| `mfa_passkeys` | Passkeys de cada cuenta: id de la credencial (único), clave pública COSE tal como llegó, algoritmo fijado al registrar, último contador de firmas, nombre, AAGUID, alta y último uso. |
| `favorites` | Favoritos del explorador: carpeta de StorageWeb (`home` es la personal de cada usuario) y ruta, por usuario. Se actualizan al renombrar, mover o borrar desde StorageWeb (web o unidad de red). *Recientes* tiene la suya (`recent_items`), una fila por persona y archivo. |
| `uploads` | Subidas por partes en curso. El progreso **no** se guarda aquí: es el tamaño del `.part`. |

Las demás tablas (papelera, enlaces y su historial, notificaciones, índice de Buscar, Integridad, mantenimiento…) están, cada una con sus columnas explicadas, en `src/storageweb/db/migrations/`: `001_initial.sql` crea el esquema y las siguientes lo cambian (la 002 a la 005, los tokens de API). `PRAGMA user_version` guarda la versión del esquema.

**Nombres:** una tabla se llama en plural de lo que es una fila (`trash_items`, `recent_items`, `mfa_recovery_codes`; las de relación o de conjunto, por lo que son: `user_groups`, `audit_log`, `state`) y un índice, `idx_<tabla>_<columnas>`.

**Sin valor es `NULL`:** un texto opcional (una nota, una descripción, un motivo, un detalle) no se guarda vacío. Un texto vacío solo está donde dice algo: una lista sin elementos, la propia carpeta en `rel`, un archivo sin extensión, el disco del servidor en `location_uid`, el motivo de `metrics_reads` (parte de su clave) y lo que el índice de Buscar aún no ha calculado. Los tests lo comprueban en cada base de datos que abren (`tests/empty_texts.py`) y en el esquema (`tests/unit/test_migrations.py`).

**Listas dentro de un texto:** las de claves cortas van separadas por comas (`users.effective_groups`, `users.external_groups`, `roles.permissions` e `ip_rules.services`, donde vacío es «en todos»); lo demás es JSON (`users.home_widgets`, `users.notification_choices`, `users.ui_prefs`, `notifications.payload`…).

**Quién y cuándo, en todas las tablas:** `created_at` (al crear la fila) y `updated_at` (el último cambio; vacío si nunca cambió). Las que crea o cambia una persona llevan además `created_by`/`created_by_id` y `updated_by`/`updated_by_id`: el `id` es la relación con su cuenta (clave ajena a `users(id)` con `ON DELETE SET NULL`: el nombre puede cambiar, p. ej. si Entra ID renombra a alguien) y el nombre es el de entonces (sirve si la cuenta ya no existe, y para el SIEM y los CSV); `system` o `cli` con el `id` vacío = StorageWeb o la línea de comandos. Las tablas que solo escribe StorageWeb (el índice de Buscar, los intentos fallidos, los resúmenes por hora…) llevan solo las fechas. Los repositorios las rellenan en el mismo `INSERT`/`UPDATE` (quién actúa lo dice el contexto: la persona de la petición, quien lanzó un trabajo en segundo plano, la línea de comandos), y una prueba (`tests/unit/test_authorship.py`) comprueba que ninguna escritura se las salta.

Cada sesión es una fila de `sessions` (navegador, IP, última actividad) y la cookie, firmada con `secret_key`, solo lleva su id, el del usuario y el token CSRF: cerrar una sesión es borrar su fila. Si cambias `secret_key`, las cookies dejan de valer y se cierran todas. Un inicio de sesión que espera el código del segundo paso **no** es una sesión: solo una nota en la cookie que caduca a los 5 minutos.

## Sistema de archivos

```
<home_template>/<usuario>/       carpeta personal (se crea en el primer acceso)
<share.path>/                    cada carpeta compartida
  .sw-upload-<id>.part           subida en curso (oculta en el listado)
  .sw-trash/<ab>/<uid>/<nombre>  la papelera de esa carpeta (no existe para nadie)

<data_dir>/
  storageweb.db                  la base de datos (con -wal y -shm mientras el servicio está en marcha)
  secret_key                     firma las cookies de sesión
  encryption.key                 cifra los secretos (si no viene de STORAGEWEB_ENCRYPTION_KEY)
  backups/                       copias de seguridad, cada una con su ficha .json
  uploads/                       subidas en curso hacia una ubicación remota
  branding/                      logo y fotos propias
  common_passwords.txt           lista propia de contraseñas comunes
  thumbnails/                    caché de miniaturas
  cache/templates/               plantillas compiladas
  vsix/                          extensión de VS Code que se ofrece para descargar
  logs/                          registro del servicio, solo en Windows
```

Las copias de seguridad llevan la base de datos, `config.json`, `secret_key` y `encryption.key`; **no** llevan los archivos de los usuarios, `branding/` ni `common_passwords.txt` ([Copias de seguridad](../administracion/sistema/copias.md)).

- **Propietario:** todo se escribe con el usuario del servicio. Con `UMask=0007` y el bit setgid (`2770`) en las carpetas creadas por los paquetes, los archivos quedan legibles por el grupo `storageweb`.
- **Nombres de carpeta:** el nombre de usuario se sanea para usarlo como carpeta (`safe_username_for_path`): minúsculas y solo `[a-z0-9._@-]`.
- **Escrituras atómicas:** las subidas se escriben en el `.part` y se renombran al terminar, así que un archivo a medias nunca aparece con su nombre final.
