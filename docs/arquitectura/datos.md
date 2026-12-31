# Datos

## Base de datos

De serie, SQLite. Con [PostgreSQL, MySQL o MariaDB](../instalacion/base-de-datos.md) las tablas son las mismas y están en el servidor; el índice de *Buscar* sigue en su archivo ([ADR 0026](decisiones/0026-otros-motores-de-base-de-datos.md)).

Con SQLite son dos archivos en modo WAL: `storageweb.db`, con todo, y `storageweb-finder.db`, solo con el índice de *Buscar* (las tablas `finder_*`). Van aparte para que nadie espere a que la tarea acabe de escribir en el índice ([ADR 0031](decisiones/0031-indice-en-su-archivo.md)). El esquema se crea y evoluciona con [migraciones versionadas](decisiones/0007-migraciones.md) en `src/storageweb/db/migrations/`; las del índice, en `finder/`, con su propia cuenta.

Qué tablas hay, qué es cada columna, cuánto dura una fila y qué se elimina con qué está en la [referencia de la base de datos](../referencia/base-de-datos.md), que se genera del propio esquema. Aquí, cómo está pensado.

**Por temas:**

| Tema | Cómo funciona | Por qué es así |
|---|---|---|
| Cuentas y grupos | El `uid` (UUID) es lo que sale en las direcciones y los formularios; el `id` solo relaciona tablas. Al iniciar sesión se reemplazan las pertenencias `sync`; las `manual` se conservan. `users.effective_groups` ya lleva sumado todo lo que da carpetas, rol y cuota | [0011](decisiones/0011-grupos-gestionados.md), [0023](decisiones/0023-grupos-por-uid.md) |
| Ajustes | Una fila por perfil (`settings_profile`) y campo, solo de lo que no tiene su valor predeterminado. `settings_profiles.revision` sube en cada guardado, y así cada proceso sabe que tiene que volver a leerlos | [0017](decisiones/0017-ajustes-web-por-campo.md) |
| Carpetas y ubicaciones | Son filas, no un ajuste con una lista. Las de `config.json` no están: se leen del archivo y no se cambian desde la web | [0018](decisiones/0018-carpetas-y-ubicaciones-como-entidades.md), [0022](decisiones/0022-ubicaciones-con-uid.md), [0024](decisiones/0024-carpetas-compartidas-por-uid.md) |
| Secretos | Los de los ajustes, las ubicaciones y la semilla de la verificación en dos pasos van cifrados con la [clave de cifrado](../administracion/seguridad/secretos.md). El token de un enlace para compartir también va cifrado, para que su dueño pueda volver a copiarlo. De las contraseñas, los tokens de API y los códigos de recuperación solo se guarda el hash | [0005](decisiones/0005-ajustes-web-sqlite.md) |
| Lo que apunta a un archivo | Favoritos, recientes, enlaces, papelera e Integridad guardan la carpeta (`root_key`) y la ruta de dentro (`rel`), nunca la dirección: se actualizan al mover o renombrar **desde StorageWeb**, también por la unidad de red | [0024](decisiones/0024-carpetas-compartidas-por-uid.md) |
| Subidas por partes | Lo recibido no se guarda en la tabla: es el tamaño del archivo `.part` | [0006](decisiones/0006-subidas-por-partes.md) |

**Nombres:** una tabla se llama en plural de lo que es una fila (`trash_items`, `recent_items`, `mfa_recovery_codes`; las de relación o de conjunto, por lo que son: `user_groups`, `audit_log`, `state`) y un índice, `idx_<tabla>_<columnas>`.

**Sin valor es `NULL`:** un texto opcional (una nota, una descripción, un motivo, un detalle) no se guarda vacío. Un texto vacío solo está donde dice algo: una lista sin elementos, la propia carpeta en `rel`, un archivo sin extensión, el disco del servidor en `location_uid`, el motivo de `metrics_reads` (parte de su clave) y lo que el índice de Buscar aún no ha calculado. Los tests lo comprueban en cada base de datos que abren (`tests/empty_texts.py`) y en el esquema (`tests/unit/test_migrations.py`).

**Listas dentro de un texto:** las de claves cortas van separadas por comas (`users.effective_groups`, `users.external_groups`, `roles.permissions` e `ip_rules.services`, donde vacío es «en todos»); lo demás es JSON (`users.home_widgets`, `users.notification_choices`, `users.ui_prefs`, `notifications.payload`…).

**Quién y cuándo, en todas las tablas:** `created_at` (al crear la fila) y `updated_at` (el último cambio; vacío si nunca cambió). Las que crea o cambia una persona llevan además `created_by`/`created_by_id` y `updated_by`/`updated_by_id`: el `id` es la relación con su cuenta (clave ajena a `users(id)` con `ON DELETE SET NULL`: el nombre puede cambiar, p. ej. si Entra ID renombra a alguien) y el nombre es el de entonces (sirve si la cuenta ya no existe, y para el SIEM y los CSV); `system` o `cli` con el `id` vacío = StorageWeb o la línea de comandos. Las tablas que solo escribe StorageWeb (el índice de Buscar, los intentos fallidos, los resúmenes por hora…) llevan solo las fechas. Los repositorios las rellenan en el mismo `INSERT`/`UPDATE` (quién actúa lo dice el contexto: la persona de la petición, quien lanzó un trabajo en segundo plano, la línea de comandos), y una prueba (`tests/unit/test_authorship.py`) comprueba que ninguna escritura se las salta.

Cada sesión es una fila de `sessions` (navegador, IP, última actividad) y la cookie, firmada con `secret_key`, solo lleva su id, el del usuario y el token CSRF: cerrar una sesión es borrar su fila. Si cambias `secret_key`, las cookies dejan de valer y se cierran todas. Un inicio de sesión que espera el código del segundo paso **no** es una sesión: solo una nota en la cookie que caduca a los 5 minutos.

## Sistema de archivos

```text
<home_template>/<usuario>/       carpeta personal (se crea en el primer acceso)
<share.path>/                    cada carpeta compartida
  .sw-upload-<id>.part           subida en curso (oculta en el listado)
  .sw-trash/<ab>/<uid>/<nombre>  la papelera de esa carpeta (no existe para nadie)

<data_dir>/
  storageweb.db                  la base de datos (con -wal y -shm mientras el servicio está en marcha)
  storageweb-finder.db           el índice de Buscar (también con -wal y -shm)
  storageweb-shared.db           lo que se cuentan los procesos, solo si hay varios
  secret_key                     firma las cookies de sesión
  encryption.key                 cifra los secretos (si no viene de STORAGEWEB_ENCRYPTION_KEY)
  backups/                       copias de seguridad, cada una con su ficha .json
  uploads/                       lo que se está recibiendo, y las subidas en curso hacia una ubicación remota
  branding/                      logo y fotos propias
  common_passwords.txt           lista propia de contraseñas comunes
  thumbnails/                    caché de miniaturas
  cache/templates/               plantillas compiladas
  vsix/                          extensión de VS Code que se ofrece para descargar
  logs/                          registro del servicio, solo en Windows
```

Las copias de seguridad llevan la base de datos, el índice de *Buscar*, `config.json`, `secret_key` y `encryption.key`; **no** llevan los archivos de los usuarios, `branding/` ni `common_passwords.txt` ([Copias de seguridad](../administracion/sistema/copias.md)).

- **Propietario:** todo se escribe con el usuario del servicio. Con `UMask=0007` y el bit setgid (`2770`) en las carpetas creadas por los paquetes, los archivos quedan legibles por el grupo `storageweb`.
- **Nombres de carpeta:** el nombre de usuario se sanea para usarlo como carpeta (`safe_username_for_path`): minúsculas y solo `[a-z0-9._@-]`.
- **Escrituras atómicas:** las subidas se escriben en el `.part` y se renombran al terminar, así que un archivo a medias nunca aparece con su nombre final. Los de un servidor que se cortó los borra la tarea *Subidas a medias*, si ya no se pueden seguir.
- **Lo que se confirma está en el disco** ([ADR 0027](decisiones/0027-lo-confirmado-no-se-pierde.md)): el archivo se lleva al disco antes de ponerle su nombre, y la base de datos hace lo mismo con cada cambio. Se puede relajar con [`durability`](../referencia/configuracion.md).
- **Mover, sustituir y borrar se apunta antes** (`pending_operations`) y se quita al terminar. Si el servidor se corta a mitad, minutos después de volver se mira en qué quedó: los enlaces, los favoritos y *Recientes* siguen a lo que sí se movió, y lo que se había apartado para sustituirlo vuelve a su sitio.
