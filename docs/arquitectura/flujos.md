# Flujos

## Inicio de sesión con usuario y contraseña

```mermaid
flowchart TD
    A[POST /login] --> B{¿Tiene que esperar?<br/>IP bloqueada o cuenta frenada}
    B -- sí --> X[login_throttled o login_blocked<br/>sin mirar la contraseña]
    B -- no --> C{¿Existe la cuenta?}
    C -- sí --> D{¿Su método usa contraseña<br/>y está encendido?}
    D -- no: Entra ID, OIDC, SAML, de servicio --> KO[login_failed<br/>tiempo constante]
    D -- sí: local, PAM, LDAP --> V[El método comprueba la contraseña]
    C -- no --> P[Cada método encendido que crea cuentas:<br/>PAM, LDAP]
    P -- ninguno la reconoce --> KO
    P -- uno la reconoce --> N[Crear la cuenta]
    V -- no vale --> KO
    V -- vale --> E{¿Cuenta activa?}
    N --> E
    E -- no --> Z[Se le dice por qué<br/>no cuenta como intento]
    E -- sí --> R[Actualizar rol y grupos<br/>según el método]
    R --> M{¿Hace falta el<br/>segundo paso?}
    M -- sí --> F[Código, passkey o activarla ahora]
    M -- no --> OK[Sesión + login]
    F -- correcto --> OK
```

Cuando el usuario no existe o no tiene contraseña, se calcula igualmente un hash ficticio. Así el tiempo de respuesta no revela qué usuarios existen.

Con LDAP, «comprobar la contraseña» son dos conexiones: StorageWeb busca a la persona con la cuenta de servicio y después se identifica como ella con lo que escribió (sin cuenta de servicio, solo lo segundo). Una contraseña vacía nunca se envía, porque muchos directorios la dan por buena.

## Verificación en dos pasos

```mermaid
sequenceDiagram
    participant N as Navegador
    participant S as StorageWeb
    participant B as Base de datos
    N->>S: POST /login (usuario y contraseña correctos)
    S->>S: ¿Tiene segundo paso, o se le exige?
    S-->>N: 302 a /login/mfa (aún sin sesión)
    Note over N,S: Nota en la cookie firmada, vale 5 minutos
    N->>S: POST /login/mfa con el código o la passkey
    S->>B: Comprobar y gastar el código
    alt No vale
        S->>B: mfa_failed, cuenta como un intento fallido
        S-->>N: Vuelve a pedirlo, con la misma espera que una contraseña
    else Vale
        S->>B: Fila nueva en sessions y suceso login
        S-->>N: 302 a la página pedida, con sesión
    end
```

- **Hasta el segundo paso no hay sesión.** La nota de la cookie solo dice quién puso bien su contraseña, y no abre nada.
- **Si se le exige y no tiene ninguno**, va a `/login/mfa/enroll`: lo configura ahí mismo y entra. Encender la exigencia no deja fuera a nadie.
- **La cuenta se vuelve a leer al terminar.** Si alguien la desactivó mientras tanto, no entra.
- Vale para las cuentas con contraseña: locales, PAM y LDAP. Con Entra ID, OpenID Connect y SAML, el segundo paso es cosa del proveedor.

Cómo se configura, en [Verificación en dos pasos](../administracion/seguridad/verificacion.md).

## Inicio de sesión con Entra ID (`oauth2`)

```mermaid
sequenceDiagram
    participant N as Navegador
    participant S as StorageWeb
    participant E as Entra ID
    N->>S: GET /auth/oidc-contoso/login
    S->>S: state, nonce, code_verifier (PKCE) → sesión
    S-->>N: 302 a /authorize?client_id…&code_challenge…
    N->>E: Usuario se autentica (MFA, etc.)
    E-->>N: 302 a /auth/oidc-contoso/callback?code&state
    N->>S: GET /auth/oidc-contoso/callback
    S->>S: Comprobar state y antigüedad (≤ 10 min)
    S->>E: POST /token (code, code_verifier, client_secret)
    E-->>S: id_token
    S->>S: Validar aud, azp, iss, exp, nbf, nonce, tid
    S->>S: allowed_groups (token) → buscar por oid → vincular, crear o rechazar → rol (role_mappings, token)
    S->>S: grupos del token → pertenencias sincronizadas → lista efectiva (sin los grupos desactivados)
    S-->>N: 302 a la página pedida, con sesión
```

OpenID Connect y SAML siguen el mismo camino con su proveedor; en SAML, lo que vuelve es una respuesta firmada en un `POST`, sin `code` ni `/token`.

Reglas del alta (`complete_sso` y `login_sso`, en `core/accounts/sso.py`), para cualquier proveedor. Donde dice `oid`, en OpenID Connect es el `sub` y en SAML, el *NameID*:

1. Si existe un usuario con ese `oid`, entra con esa cuenta. Si el proveedor manda otro nombre, la cuenta se renombra; si la había desactivado la revisión del directorio, se activa otra vez; si la desactivó un administrador, no entra.
2. Si no, pero existe un usuario de ese mismo proveedor con ese nombre y sin `oid` (dado de alta por un admin), se le vincula ese `oid`.
3. Si existe un usuario de otro origen con ese nombre, se **rechaza** el login.
4. Si no existe ninguno, se crea el usuario cuando `auto_provision` está activo; si no, se rechaza.
5. El rol se calcula con `resolve_role`, a partir de `role_mappings`, `default_role` y `sync_role_on_login`.
6. Los grupos del token se guardan (`users.external_groups`) y `core.groups.sync_user` deja a la persona como miembro
   sincronizado de los grupos dados de alta con ese identificador, también de los desactivados. La lista efectiva
   (`users.effective_groups`, de la que salen carpetas, rol de grupo y cuota) no incluye los desactivados.

`allowed_groups` y `role_mappings` (pasos de arriba y 5) miran los grupos del token, no los de StorageWeb: un grupo
desactivado en StorageWeb no cambia quién entra ni el rol propio de la persona.

## Conectar una aplicación

La extensión de VS Code consigue su token de API sin que nadie lo copie a mano, por uno de estos dos caminos ([ADR 0016](decisiones/0016-conectar-aplicaciones-con-el-navegador.md)).

**Con el navegador** (`/connect/<aplicación>`):

```mermaid
sequenceDiagram
    participant V as VS Code
    participant N as Navegador
    participant S as StorageWeb
    V->>V: Inventa un verifier secreto
    V->>N: Abre /connect/vscode?challenge&state&redirect_uri
    N->>S: GET /connect/vscode
    S-->>N: Iniciar sesión (si no la hay) y preguntar si se permite
    N->>S: POST Permitir, con alcance y caducidad
    S-->>N: Vuelve a vscode://… con un código (5 minutos, un solo uso)
    N->>V: Código y state
    V->>S: POST /connect/token (código y verifier)
    S->>S: SHA-256 del verifier = challenge
    S-->>V: Token de API
```

**Con la cuenta de Windows** (`/connect/desktop`, con Entra ID, también por SAML, y la opción encendida):

```mermaid
sequenceDiagram
    participant V as VS Code
    participant M as Microsoft
    participant S as StorageWeb
    V->>S: GET /connect/desktop
    S-->>V: Tenant y permiso que hay que pedir
    V->>M: Token para la cuenta de Windows
    M-->>V: Token de acceso
    V->>S: POST /connect/desktop (token de acceso y equipo)
    S->>M: Claves de firma (se guardan un día)
    S->>S: Comprobar firma, tenant, aplicación y caducidad
    S->>S: Las mismas reglas del alta que en la web
    S-->>V: Token de API (90 días como mucho)
```

- El código se gasta al primer intento, acierte o no. Un canje fallido cuenta como infracción para el bloqueo de direcciones.
- Los códigos pendientes están en la base de datos, como hash: aunque el servicio se reinicie, siguen valiendo sus 5 minutos.
- El token es como cualquier otro: se ve y se revoca en *Mi perfil* y en *Personas → Sesiones y tokens*, y le afectan los límites de la administración (caducidad máxima, solo lectura, cuántos por persona).

## Subida por partes

```mermaid
sequenceDiagram
    participant N as Navegador (files/upload.js)
    participant S as API /api/uploads
    participant D as Disco
    N->>S: POST {address, path, name, size, subpath?}
    S->>S: Permiso, nombre, tamaño máx., cuota, espacio libre, ¿en uso?
    S->>D: crear .sw-upload-<id>.part vacío
    S-->>N: 201 {upload_id, chunk_size, received}
    loop cada parte (≤ 32 MB)
        N->>S: PUT /<id>?offset=N (binario)
        S->>S: ¿offset == tamaño del .part? (si no → 409 {received})
        S->>D: añadir al .part
        S-->>N: {received}
    end
    N->>S: POST /<id>/complete
    S->>S: Apartar el sitio en la cuota y reservar el nombre
    S->>D: llevar el .part al disco (durability)
    S->>D: rename atómico al nombre final (sin sobrescribir)
    S-->>N: {name}
```

- **Reanudación:** el progreso real es el tamaño del `.part` en disco. Tras un corte, el navegador consulta `GET /<id>` y sigue desde `received`. El id se guarda en `localStorage` para continuar incluso tras recargar la página.
- **Reintentos:** ante errores de red o 5xx, el navegador reintenta con espera exponencial, hasta 8 veces.
- **Dos a la vez no se pisan.** Una parte que llega dos veces se añade una. Si dos terminan con el mismo nombre, la segunda se guarda como `nombre (1).ext`.
- **La cuota** se mira al empezar, contando lo que ya se está subiendo a la carpeta, y se aparta de verdad al terminar: muchas subidas a la vez no la pasan.
- **Permisos:** se vuelven a comprobar **en cada parte**. Si un admin quita el permiso a mitad de la subida, se corta.
- **Limpieza:** las subidas sin actividad durante `uploads.keep_unused_hours` (predeterminado: 24 h) se eliminan al iniciar otra y con la tarea de mantenimiento *Subidas a medias* (cada hora).

## Subida de una vez

Lo que llega entero en una petición: el formulario sin JavaScript, la unidad de red (`PUT`) y la API. Con más de 1 MB, se comprueba antes de recibirlo.

```mermaid
sequenceDiagram
    participant C as Cliente
    participant W as Waitress
    participant A as Aplicación
    participant D as Disco
    C->>W: Cabeceras, y empieza a mandar el archivo
    W->>A: La misma petición, sin el cuerpo
    A->>A: Quién es, permiso, tamaño, cuota y sitio en el disco
    alt No puede
        A-->>C: 401, 403, 413, 423, 503 o 507, sin recibir el archivo
    else Puede
        W->>D: Recibe el cuerpo en data_dir/uploads
        W->>A: La petición entera
        A->>A: Comprobar todo otra vez, con el destino reservado
        A->>D: Copia junto al destino, llevada al disco, y rename
        A-->>C: 201 o 204
    end
```

- **Se mira dos veces a propósito.** Entre la primera y la segunda puede haber cambiado el permiso, la cuota o el propio archivo.
- **Todas las formas de guardar acaban igual**, también el editor y los buzones: nadie ve un archivo a medias, y de dos cambios sobre la misma versión solo entra uno.
- Cómo se para Waitress tras las cabeceras, en [Procesos y concurrencia](index.md#procesos-y-concurrencia).

## Descarga

```mermaid
flowchart TD
    A[Petición] --> B{¿Puede descargar?}
    B -- no --> X[403 o 404]
    B -- sí --> C{¿De dónde sale?}
    C -- un archivo del disco --> D[La aplicación lo abre<br/>y suelta el hilo]
    D --> E[Waitress lo manda<br/>desde su bucle]
    E --> F{Cada 30 segundos:<br/>¿sigue pudiendo?}
    F -- sí --> E
    F -- no --> Y[Se corta y se apunta]
    C -- un ZIP o una ubicación remota --> G{¿Hay sitio?<br/>server.slow_threads}
    G -- no --> Z[503 con Retry-After]
    G -- sí --> H[Se manda desde el hilo,<br/>con la misma vigilancia]
```

Ni una ni otra retienen la conexión con la base de datos mientras se mandan.

## Un documento abierto por la unidad de red

Así guardan Word y Excel a través de la unidad de Windows:

```mermaid
sequenceDiagram
    participant O as Word o Excel
    participant S as StorageWeb
    participant P as Otra persona
    O->>S: LOCK informe.docx
    S-->>O: 200 con el token del bloqueo
    P->>S: Cambiarlo (unidad de red, web o API)
    S-->>P: 423, en uso por quién y hasta cuándo
    O->>S: PUT de un archivo nuevo, con otro nombre
    O->>S: UNLOCK, y MOVE de informe.docx a un .tmp
    S->>S: Apunta 10 minutos de qué documento era
    O->>S: MOVE del nuevo a informe.docx
    O->>S: DELETE del .tmp
    S->>S: Era un guardado: los enlaces, los favoritos y Recientes siguen en informe.docx
    O->>S: LOCK otra vez y, al cerrar, UNLOCK
```

- **El bloqueo es de todos los caminos** (`core/files/locks.py`, tabla `file_locks`): se mira al escribir, con el destino ya reservado. Descargar sí se puede.
- **Caduca** si nadie lo renueva (`security.webdav_lock_minutes`), y quien lo tiene o un administrador puede soltarlo antes.
- **Al guardar queda libre unas décimas,** porque Windows suelta el bloqueo mientras cambia un archivo por otro.
- **Si el `.tmp` se borra sin que haya otro documento en su sitio**, es un borrado como los demás y va a la papelera (`core/files/saving.py`).

Por qué es así, en el [ADR 0028](decisiones/0028-bloqueos-de-webdav.md).

## Una operación en una ubicación remota

```mermaid
flowchart TD
    A[Ver, leer o guardar<br/>en una ubicación] --> B{¿Está cortada?}
    B -- sí --> X[503 al momento,<br/>sin preguntarle]
    B -- no --> C{¿Hay sitio?<br/>el suyo y el de todas}
    C -- no, tras 5 segundos --> Y[503: hay demasiado en marcha]
    C -- sí --> D[Se le pide, con su tiempo<br/>máximo para cada cosa]
    D -- contesta, aunque sea que no --> E[Fallos seguidos: 0]
    D -- no contesta --> F[Un fallo más, y 503]
    F --> G{¿Tres seguidos?}
    G -- sí --> H[Se corta 30 segundos]
    H --> I[Pasa una sola, a ver si ha vuelto]
    I --> D
```

Lo decide `core/backends/gate.py`. «No existe» y «sin permiso» son respuestas: no cuentan como fallo. Una ubicación caída nunca se contesta con un 404, que para un programa que sincroniza es «se ha borrado». Los tiempos y los límites se cambian en general o en cada una: [Si una no responde](../administracion/sistema/ubicaciones.md#si-una-no-responde).

## Ajustes web

```mermaid
flowchart LR
    F[Formulario de una sección<br/>/admin/settings/auth] --> M[merge sobre los<br/>ajustes efectivos]
    M --> V{normalize<br/>predeterminados < borrador<br/>< config.json < entorno}
    V -- error --> R[400 con el borrador y<br/>el error junto al campo]
    V -- ok --> D[diff con los predeterminados<br/>sin los campos bloqueados]
    D --> P[RuntimeSettings.save<br/>revision += 1]
    P --> C[Cada petición:<br/>¿revision cambió? → recalcular]
```

Los campos que fijan `config.json` o el entorno no se guardan: la web los muestra bloqueados. La revisión se lee en cada petición, una consulta trivial. Por eso todos los hilos aplican los cambios al momento, sin reiniciar y sin mensajes entre procesos.

## Notificaciones

```mermaid
flowchart TD
    A[Suceso de la auditoría] --> Q{¿Alguna notificación<br/>lo escucha?}
    R[Avisos del Resumen, enlaces que caducan<br/>tarea Notificaciones, cada 5 minutos] --> C
    Q -- sí --> C[(Cola: tabla notifications<br/>una fila por canal)]
    Q -- no --> F[Nada]
    C --> H[Hilo que envía<br/>junta lo del mismo destino, 30 s]
    H --> E{¿Llega?}
    E -- sí --> OK[sent, en el historial]
    E -- no --> T{¿Quedan reintentos?<br/>1, 5, 15 min, 1 h y 3 h}
    T -- sí --> C
    T -- no --> KO[failed, en el historial]
```

- **Apuntar no conecta con nadie:** es una escritura en la base de datos dentro de la misma petición. Un servidor de correo lento no frena la web.
- **La cola sobrevive a un reinicio.** Lo que apunta `storageweb-admin` lo envía el servicio; con [varios procesos](#varios-procesos), uno solo.
- **Lo personal se vuelve a mirar al enviar:** si la persona ya no quiere esa notificación, quitó su correo o tiene la cuenta desactivada, queda como omitida.

Los canales y lo que recibe cada uno, en [Integraciones](integraciones.md#notificaciones).

## Restaurar una copia desde la web

```mermaid
sequenceDiagram
    participant A as Administrador
    participant S as StorageWeb
    participant B as Base de datos
    A->>S: Restaurar
    S->>S: Comprobar que la copia vale para esta versión
    S->>S: Modo mantenimiento, en todos los procesos
    Note over S: Las demás peticiones reciben 503. /healthz sigue con 200
    S->>S: Cancelar lo que hay en segundo plano y esperar a lo que está en marcha
    alt Algo sigue en marcha a los 30 segundos
        S-->>A: No se ha restaurado nada: vuelve a intentarlo
    else Todo parado
        S->>B: Copia de lo actual
        S->>B: Sustituir los datos y el índice de Buscar
        S->>B: Migraciones pendientes
        S->>B: Cifrar los secretos con la clave de este servidor
        S->>B: Anular lo que vale una sola vez
        S->>B: Cerrar todas las sesiones y apuntar backup_restored
        S-->>A: Hecho (sigue dentro si es administrador en la copia)
    end
    S->>S: Fin del modo mantenimiento
```

No cambia `config.json` ni `secret_key`. La copia de lo actual queda en la lista, para volver atrás. Con el servicio parado se usa `storageweb-admin backup-restore`, que sí puede recuperar esos dos archivos: ver [Recuperar el servidor](../operacion/recuperacion.md).

## Mantenimiento programado

```mermaid
flowchart TD
    S[serve / servicio de Windows] --> H[hilo storageweb-scheduler<br/>web/background.start_scheduler]
    H --> G{¿Tiene el turno?<br/>con un proceso, siempre}
    G -- no --> H
    G -- sí, cada maintenance.scheduler_seconds --> P[Terminar lo que cortó<br/>una caída]
    P --> R[core/maintenance.run_due]
    R --> T{por cada tarea:<br/>activa, toca y<br/>no está en marcha}
    T -- sí --> X[run_task: la tarea cuenta<br/>lo que encontró en un Run]
    X --> E[state:maintenance, maintenance_runs<br/>y la auditoría]
    W[Ejecutar ahora: POST /jobs] --> J[core/jobs: espera su turno<br/>server.jobs_at_once] --> X
```

Las tareas se registran solas (`@maintenance.task` en el módulo de `core` de cada una) con su intervalo predeterminado
(`minutes`, que cambia `maintenance.schedule`) o el de un ajuste de otra página (`every`), y lo que necesitan activado
(`needs`). No se ejecuta nada desde las peticiones: solo el programador y *Ejecutar ahora*. Cada una se reserva mientras
se hace (`core/claims.py`), así que no se repite aunque la pidan dos procesos. Cómo funciona con detalle
y lo que ve el administrador, en [Tareas de mantenimiento](../administracion/sistema/mantenimiento.md).

## Varios procesos

Con `server.processes` mayor que uno. De serie hay uno, y entonces nada de esto existe.

```mermaid
flowchart TB
    C[Peticiones] --> O([Un puerto para todos])
    V[Quien los vigila<br/>cli/supervisor.py] -. abre .-> O
    V -. arranca, repone y para .-> P1 & P2 & P3
    O --> P1[Proceso 1]
    O --> P2[Proceso 2]
    O --> P3[Proceso 3]
    P1 & P2 & P3 --> B[(Base de datos)]
    P1 & P2 & P3 <--> A[(storageweb-shared.db<br/>trabajos, cuotas, límites, turnos)]
```

1. **Arrancar.** El primero va solo: aplica las migraciones y dice si la configuración no vale. Cuando atiende, arrancan los demás.
2. **Repartirse el trabajo.** Las peticiones las coge el que esté libre. Las tareas y las notificaciones las hace uno, con un turno que pasa a otro si no lo renueva en 15 segundos.
3. **Si uno muere,** se devuelve lo que tenía apartado (sitio en las cuotas, reservas, turnos) y entra otro. Un trabajo a medias hay que pedirlo otra vez.
4. **Parar.** La orden llega a todos y cada uno acaba lo que tiene, hasta `server.stop_seconds`. Si muere quien los vigila, paran solos.

Lo que uno ve de los demás puede tener medio segundo de retraso. Por qué es así, en el [ADR 0030](decisiones/0030-varios-procesos.md).
