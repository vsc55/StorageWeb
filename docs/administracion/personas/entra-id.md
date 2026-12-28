# Microsoft Entra ID (SSO)

Un Microsoft Entra ID es uno de los proveedores [OAuth2 / OpenID Connect](oidc.md): se da de alta en *Seguridad → Inicio
de sesión → Añadir SSO* con la plantilla **Microsoft Entra ID** (su *ID del tenant* y, si ya la tienes, su
aplicación) y tiene su pestaña con todo lo de aquí. Puede haber **varios a la vez**, uno por tenant. Su clave es
`oidc-<uid>` (un UUID que recibe al darlo de alta y que no cambia aunque cambies su nombre): es el origen de sus cuentas
y está en su dirección de vuelta. En esta página, *su tarjeta* es su pestaña y `<campo>` un campo de su elemento de
`auth.oidc.providers`.


## Registro automático (recomendado)

Al darlo de alta (*Añadir SSO → Microsoft Entra ID*, con **Regístrala por mí**), **Añadir y registrar en Entra ID** lo da de alta y crea su aplicación; con uno ya dado de alta sin aplicación, **Registrar en Entra ID** en su pestaña. En los dos casos:

1. Elige el nombre y las opciones: App Roles `StorageWeb.Admin`, `StorageWeb.User` y `StorageWeb.None`, claim de grupos y si solo pueden entrar los usuarios asignados.
2. Pulsa *Iniciar sesión con Microsoft y registrar*. Abre `microsoft.com/devicelogin` en cualquier dispositivo, escribe el código e inicia sesión con una cuenta que pueda registrar aplicaciones (Administrador de aplicaciones o Administrador global).
3. StorageWeb crea con Microsoft Graph la aplicación (solo para tu organización, dirección de vuelta, permisos `openid profile email User.Read`), un secreto de los meses que digas en el asistente (24 de forma predeterminada, lo que ofrece el portal; por la API pueden ser más, y menos si las directivas de tu tenant lo piden; se guardan en su `secret_months` para los secretos de después), la aplicación empresarial y el consentimiento de administrador. Si se crean los App Roles, te asigna `StorageWeb.Admin` y mapea cada uno a su rol: `StorageWeb.Admin` → Administrador, `StorageWeb.User` → Usuario y `StorageWeb.None` → Sin permisos (sin pisar un mapeo que ya tuvieras para ellos). Asignando uno de ellos a una persona o a un grupo en *Aplicaciones empresariales → la aplicación → Usuarios y grupos*, decides su rol al entrar; si trae varios, gana el de más permisos (Administrador, luego un rol propio, luego Usuario y, solo si no trae otro, Sin permisos).
4. Guarda el tenant, el cliente y el secreto en los ajustes y te lleva a la tarjeta de Entra ID (*Seguridad → Inicio de sesión*) con la conexión ya probada. Un secreto recién creado tarda un minuto en valer en Microsoft: mientras, la prueba sale como «activándose» y se repite sola. Cuando esté bien, marca **Activado** y guarda.

Requisitos y detalles:

- La dirección de vuelta sale de la **dirección pública** (*Red y HTTPS*); Entra ID solo acepta HTTPS (o `localhost`).
- El inicio de sesión usa el flujo de código de dispositivo con el cliente público de Microsoft *Microsoft Graph Command Line Tools* (el de `Connect-MgGraph`), con los permisos delegados `Application.ReadWrite.All`, `DelegatedPermissionGrant.ReadWrite.All` y `AppRoleAssignment.ReadWrite.All`. La primera vez Microsoft puede pedir que lo autorices. StorageWeb no guarda ese token.
- El consentimiento de administrador y la asignación del rol son de mejor esfuerzo: si fallan, la aplicación ya funciona y la tarjeta de Entra ID muestra el aviso y el enlace al portal.
- Apunta la caducidad del secreto: la tarjeta la muestra al terminar (y siempre en su cabecera).

Si prefieres hacerlo a mano, sigue los pasos de abajo.

## Caducidad y renovación del secreto

El registro automático y *Renovar secreto* guardan la fecha de caducidad del secreto (su `secret_expires_at`); no se escribe a mano: si registraste la aplicación a mano o pegaste otro secreto, *Reparar la aplicación* la lee de Entra ID (reconoce el secreto por sus tres primeros caracteres). Desde 30 días antes (su `secret_warn_days`), los administradores ven un aviso en todas las páginas.

*Renovar secreto* inicia sesión con Microsoft (el mismo código de dispositivo, en un modal sobre la tarjeta, sin salir de la página) y crea un secreto nuevo en la aplicación existente, que se guarda solo. El anterior sigue funcionando hasta su caducidad; puedes borrarlo después en el portal.

## Nombres de los grupos

Los grupos de Entra ID dados de alta toman de Entra ID su **nombre y descripción** (al darlos de alta, al iniciar sesión sus miembros, en la revisión periódica y al abrir su ficha), así que en StorageWeb se ven pero no se editan.

Para mostrar los grupos de Entra ID con su nombre en lugar del Object ID (en *Grupos*, en la ficha de los usuarios, en el buscador al dar de alta un grupo y en la tabla de grupos y App Roles de los ajustes de Entra ID, donde además basta con escribir parte del nombre de un grupo para añadirlo), la aplicación necesita el permiso de aplicación `Group.Read.All` con consentimiento de administrador. El registro automático lo concede (opción marcada de forma predeterminada). Para una aplicación existente, *Probar conexión* avisa si falta y ofrece **Reparar automáticamente** (abajo). Sin el permiso todo funciona igual, solo que se ven los Object IDs.

## Cuentas al día con Entra ID

```mermaid
stateDiagram-v2
    state "Activa" as ACT
    state "Desactivada por Entra ID" as DIR
    state "Desactivada a mano" as MAN
    [*] --> ACT: primer inicio de sesión
    ACT --> DIR: borrada, desactivada o fuera de<br/>los grupos permitidos en Entra ID
    DIR --> ACT: Entra ID la vuelve a dejar entrar
    ACT --> MAN: un admin la desactiva
    DIR --> MAN: un admin la desactiva
    MAN --> ACT: solo la reactiva un admin
```

Un usuario de Entra ID puede seguir entrando sin pasar por Microsoft mientras tenga una **sesión abierta** (hasta `session.idle_hours`) o un **token de API** (la extensión de VS Code, la unidad de red, scripts), que puede no caducar. Por eso StorageWeb revisa periódicamente esas cuentas contra Entra ID con la tarea *Revisar las cuentas*, que se programa en *Sistema → Mantenimiento → Programación* como las demás ([Tareas de mantenimiento](../sistema/mantenimiento.md)) (`maintenance.schedule.directory_sync`, cada hora de forma predeterminada; *Nunca* = solo al iniciar sesión):

- si la cuenta **se ha borrado o desactivado** en Entra ID, o ya **no está en los grupos permitidos** (`allowed_groups`), se desactiva en StorageWeb y se cierran sus sesiones; sus tokens dejan de valer mientras tanto. En su ficha se indica que la desactivó Entra ID;
- si Entra ID la **vuelve a dejar entrar**, se activa sola (en la revisión o en cuanto inicie sesión). Una cuenta desactivada **a mano** por un admin no se reactiva nunca sola;
- sus **grupos** y su **rol** (`role_mappings`) se actualizan como en un inicio de sesión. Los App Roles solo llegan en el token, así que se conservan los del último inicio de sesión;
- el **nombre y la descripción** de los grupos dados de alta se toman de Entra ID.

Solo se consultan las cuentas que pueden entrar sin Microsoft (con sesión o token vigente) y las que desactivó la propia revisión: las demás se ponen al día cuando inician sesión. Si Microsoft no responde, no se toca nada. Necesita los permisos de aplicación `User.Read.All` y `Group.Read.All` (los concede el registro automático y *Reparar la aplicación*). Los cambios quedan en la auditoría (`user_disabled`, `user_enabled`, `role_changed`, `directory_synced`).

### Usuarios con más de 200 grupos

Si alguien está en tantos grupos que no caben en el token, Microsoft no los manda (solo una referencia). StorageWeb los lee entonces de Microsoft Graph (`User.Read.All`). Si no puede, conserva los que tenía del inicio de sesión anterior; y si hay `allowed_groups`, no le deja entrar porque no puede comprobarlo («No se pudieron leer tus grupos…»).

### Cerrar sesión en Microsoft

Cuando alguien cierra sesión en Microsoft (en Office, en el portal…), Entra ID avisa a cada aplicación cargando su **URL de cierre de sesión de canal frontal** en un marco invisible. La de StorageWeb es `https://<tu-servidor>/auth/oidc-<uid>/frontchannel-logout`: cierra las sesiones de StorageWeb iniciadas con esa sesión de Microsoft (el claim `sid` del token). El registro automático la pone y pide el claim `sid`; en una aplicación existente lo hace *Reparar la aplicación*, y *Probar conexión* avisa si el token del último inicio de sesión no traía `sid`. Queda como `logout` con `method=oidc-<uid> flow=frontchannel`.

### Correo y cambios de UPN

- El **correo** de las cuentas de la organización solo llega en el token si la aplicación pide el claim opcional `email` (sin él, Microsoft solo manda el de los invitados y StorageWeb usa el UPN). El registro automático y *Reparar la aplicación* lo añaden. El nombre y el correo se actualizan en cada inicio de sesión y no se editan en StorageWeb.
- La cuenta se identifica por el **origen + identificador de Entra ID** (`oid`), no por el nombre. Si cambia el **UPN** (`juan@contoso.com` → `juan.perez@contoso.com`), al iniciar sesión la cuenta se **renombra**: su carpeta personal se renombra en el disco del servidor (si la nueva no existe; si existe, o está en una ubicación remota, la cuenta conserva la antigua como ruta propia) y conserva sus carpetas compartidas, que se refieren a la cuenta por su identificador, no por su nombre. Si el nombre nuevo ya es de otra cuenta, no se cambia. Queda como `user_renamed` (o `user_rename_failed`).

### Ver lo que manda Microsoft

En la pestaña *Diagnóstico* del proveedor, *Guardar lo que manda en cada inicio de sesión* guarda los claims del último
inicio de sesión, para ver de cuál sale cada cosa. Es la misma que la de [OpenID Connect](oidc.md).

## Dirección de vuelta (Redirect URI)

Es `/auth/oidc-<uid>/callback` (su clave) en la **dirección pública** (`network.public_url`, *Sistema → Red y HTTPS*) o, si no está configurada, en la dirección con la que entra el navegador (su host y puerto). **No se guarda ni se configura**: se calcula en cada petición, así que si cambias la dirección pública, la sigue. La tarjeta de Entra ID la muestra para copiarla. Entra ID solo acepta las que tenga registradas: el registro automático registra la actual y *Reparar la aplicación* añade la nueva si cambia. Sin dirección pública, cada nombre con el que se entre al servidor tendría que estar registrado; por eso el diagnóstico de red avisa.

## Implementaciones

| `sso_library` | Descripción |
|---|---|
| `oauth2` (predeterminado) | Authorization Code + PKCE, implementado con la biblioteca estándar de Python. No hace descubrimiento por red: las URLs se calculan a partir del tenant. Solo contacta con Microsoft al canjear el código durante el login. Con `authorize_url`, `token_url` e `issuer` sirve para cualquier proveedor OpenID Connect o nube soberana. |
| `msal` | Biblioteca oficial de Microsoft. Descubre la autoridad por red en cada login. Necesita el extra opcional `msal`: va en la imagen Docker y en el entorno de desarrollo; en una instalación con pip, `pip install "storageweb[msal]"`. Sin él, *Avanzado → Implementación* no deja elegirla, y un Entra ID encendido que la use sale como *No disponible aquí*. |

Los motivos de esta elección están en el [ADR 0003](../../arquitectura/decisiones/0003-oauth2-propio.md). Si el servidor sale a Internet por un proxy, define `HTTPS_PROXY` en el servicio, por ejemplo con `systemctl edit storageweb` y una línea `Environment=HTTPS_PROXY=http://proxy:3128`.

## 1. Registrar la aplicación

1. En **Entra admin center → Identity → Applications → App registrations → New registration**:
   - nombre: `StorageWeb`;
   - tipo de cuenta: *Solo este directorio organizativo*;
   - Redirect URI: plataforma **Web**, `https://files.midominio.com/auth/oidc-<uid>/callback` (la que enseña su pestaña).
2. En **Certificates & secrets → New client secret**, copia el *Value*. Anota también su fecha de caducidad.
3. En **API permissions**, deja `Microsoft Graph → User.Read`, que viene de forma predeterminada.
4. Elige cómo restringir el acceso o asignar roles:
   - **App Roles (recomendado):** en *App roles*, crea `StorageWeb.Admin`, `StorageWeb.User` y `StorageWeb.None` (o deja que lo haga *Reparar la aplicación*). Asígnalos en *Enterprise applications → StorageWeb → Users and groups*.
   - **Grupos:** en *Token configuration → Add groups claim → Security groups*, marca la opción *Groups assigned to the application* para no superar el límite de 200 grupos del token.
5. Opcional: en *Enterprise applications → StorageWeb → Properties*, pon *Assignment required* = **Sí**. Así solo pueden entrar los usuarios asignados.

## 2. Configurar StorageWeb

Lo más rápido es **Registrar en Entra ID** (arriba), que crea la aplicación y lo rellena todo. Si la aplicación ya existe, dala de alta con sus datos (*Añadir SSO → Microsoft Entra ID*) o, en su pestaña: copia la dirección de vuelta que muestra, escribe el tenant, el cliente y el secreto (pestaña *Estado*), el alta de usuarios y los mapeos de roles (*Usuarios y roles*), guarda, pulsa **Probar conexión** y, cuando esté bien, marca **Activado** (en la cabecera) y guarda.

![Seguridad → Inicio de sesión: Microsoft Entra ID, pestaña Estado: la aplicación, la última prueba, el secreto y sus botones](../../img/admin/inicio-sesion-entra.webp)

!!! tip "Probar conexión"
    El botón *Probar conexión* comprueba la configuración guardada sin que nadie inicie sesión: que el tenant existe (metadatos OIDC), que la aplicación existe y la dirección de vuelta está registrada (petición a `/authorize` con `prompt=none`) y que el secreto es válido y no ha caducado (token de aplicación con `client_credentials`). Después revisa **los permisos de la API, uno a uno**: cada permiso de aplicación que usa StorageWeb (`Group.Read.All` y `User.Read.All`), si está concedido con consentimiento de administrador y si funciona de verdad; si la aplicación tiene **permisos de más** que StorageWeb no usa, lo avisa (mínimo privilegio); y los **permisos de inicio de sesión** (`openid`, `profile`, `email` y los de su `scopes`, como `User.Read`), según lo que Microsoft concedió en el último inicio de sesión, que StorageWeb apunta cada vez que alguien entra. Si la aplicación la registró o reparó StorageWeb, ya sabe que les dio el consentimiento y salen en verde desde el principio; si no, hasta el primer inicio de sesión salen como pendientes de comprobar. Necesita salida a `login.microsoftonline.com`. Con endpoints propios solo comprueba los metadatos del `issuer`.

!!! tip "Reparar automáticamente"
    Si la prueba encuentra algo que StorageWeb puede arreglar (la dirección de vuelta no está registrada, el secreto no es válido o ha caducado, o la aplicación no puede leer los nombres de los grupos), aparece **Reparar automáticamente** en la tarjeta de Entra ID. Aunque todo parezca bien, el botón **Reparar la aplicación** de la pestaña *Estado* hace lo mismo cuando quieras (por ejemplo, para confirmar el consentimiento de una aplicación que no registró StorageWeb). **Abrir en Entra ID** lleva directamente a la aplicación en el Centro de administración de Entra. *Registrar en Entra ID* solo sale cuando no hay aplicación configurada; para usar otra, cambia su ID del tenant, su ID de cliente y su secreto. Inicias sesión con Microsoft con una cuenta que pueda gestionar aplicaciones (el mismo código de dispositivo que al registrar) y StorageWeb revisa la aplicación y arregla lo que falte, sin tocar lo que ya está bien:

    - añade la dirección de vuelta de StorageWeb y pone la URL de cierre de sesión de canal frontal;
    - añade los App Roles de StorageWeb que falten (`StorageWeb.Admin`, `StorageWeb.User`, `StorageWeb.None`), sin tocar los que ya tiene, y sus mapeos a los roles de StorageWeb si no estaban;
    - añade los claims opcionales `email` y `sid` al id_token;
    - añade los permisos de Microsoft Graph que falten (inicio de sesión, y los de aplicación `Group.Read.All`, `User.Read.All` y `Application.Read.All`, todos de solo lectura) y les da el consentimiento de administrador;
    - crea la aplicación empresarial (*service principal*) si no existe;
    - si el secreto falló, crea uno nuevo y lo guarda (el anterior no se borra).

    Al terminar, un aviso resume lo reparado y lo que no se pudo (cada arreglo es independiente), y la prueba se repite sola. Lo que no se puede reparar (un tenant que no existe, una aplicación que no está en el tenant) sigue como error: para eso, *Registrar en Entra ID*. Queda en la auditoría como `entraid_app_repaired`.

También se puede fijar en `config.json` o en el entorno, [campo a campo](../../instalacion/configuracion.md#proveedores-de-inicio-de-sesion-oidc-entra-id-saml) por su `uid`, como un elemento de la lista de
proveedores con `"preset": "entraid"` (`STORAGEWEB_AUTH__OIDC__PROVIDERS__<UID>__CLIENT_SECRET=…`, con los guiones del
`uid` escritos `_`; la ⓘ de cada campo da el nombre exacto). Lo fijado queda
bloqueado en su pestaña, y el registro y la renovación del secreto no lo pueden cambiar (un secreto fijado se renueva
donde se fija); lo demás se sigue editando en la web:

```json
"oidc": {"providers": [{
  "uid": "3f6a1c2e-8b4d-4e7a-9c1f-5d2b8e6a0c41", "label": "Entra ID", "preset": "entraid",
  "enabled": true,
  "sso_library": "oauth2",
  "tenant_id": "<Directory (tenant) ID>",
  "client_id": "<Application (client) ID>",
  "client_secret": "<secreto>",
  "allowed_groups": ["StorageWeb.User", "StorageWeb.Admin"],
  "auto_provision": true,
  "default_role": "user",
  "role_mappings": {"StorageWeb.Admin": "admin"},
  "sync_role_on_login": true
}]}
```

Su clave será `oidc-3f6a1c2e-8b4d-4e7a-9c1f-5d2b8e6a0c41` (y su dirección de vuelta
`/auth/oidc-3f6a1c2e-8b4d-4e7a-9c1f-5d2b8e6a0c41/callback`). Lo que no pongas toma lo predeterminado: los
permisos `User.Read`, los App Roles de StorageWeb en `role_mappings`, `oauth2`…

## 3. Alta de usuarios y roles

En la pestaña *Usuarios y roles* de la tarjeta, los grupos permitidos y el mapeo de roles se ven juntos:

- **Quién puede entrar**: *Cualquier usuario del tenant* (`allowed_groups` vacío) o *Solo los marcados*. Con lo
  segundo aparece la columna *Puede entrar* de la tabla, y hay que marcar al menos una fila: sin ninguna no deja
  guardar, porque una lista vacía volvería a dejar entrar a cualquiera.
- Una tabla con una fila por grupo o App Role: su tipo (App Role, grupo de seguridad, de Microsoft 365, o
  *Desconocido* si su Object ID ya no está en el directorio), **Puede entrar** (está en `allowed_groups`) y **Rol** (su
  mapeo en `role_mappings`, o *sin rol propio*). Las filas cambiadas y sin guardar se marcan.
- Un buscador para añadir filas, que ofrece los App Roles de la aplicación (los tres de StorageWeb siempre; los demás
  si la aplicación puede leerlos, permiso `Application.Read.All`), los grupos del directorio cuyo nombre empieza por lo
  escrito (con `Group.Read.All`) o lo escrito tal cual (un Object ID o un App Role que aún no existe). Con *Solo los
  marcados*, lo añadido sale marcado; con *Cualquier usuario*, queda *sin efecto* hasta que le pongas un rol.

Los ajustes siguen siendo los dos de siempre: cada uno con su *modificado* y su *Restablecer* (los de los grupos
permitidos junto a *Quién puede entrar*, los del mapeo bajo la tabla, tras *Rol:*) y bloqueado por separado si viene de
`config.json`. Sin JavaScript se editan como dos campos.

| Ajuste | Efecto |
|---|---|
| `auto_provision: true` | El usuario se crea en su primer inicio de sesión. |
| `auto_provision: false` | Solo entran los usuarios que un admin haya dado de alta antes: importándolos del directorio (*Importar de Entra ID*, abajo) o con origen *Entra ID* y su UPN, desde la web o con `storageweb-admin user-create juan@contoso.com --source oidc-<uid>`. La cuenta se vincula a su identificador de Entra (`oid`) en el primer login. Con los mapeos predeterminados, su rol lo decide Entra al entrar: asígnale su App Role (por ejemplo `StorageWeb.Admin`); el que le pusiste al darla de alta no se conserva. |
| `default_role` | *Rol de quien no está en ninguna fila con rol* (ningún mapeo le da uno): a las cuentas nuevas y, con `sync_role_on_login`, en cada inicio de sesión. Vacío = el rol predeterminado general de StorageWeb (la estrella de *Acceso → Roles*). |
| `role_mappings` | Grupo (Object ID) o App Role → rol. De forma predeterminada, los tres App Roles de StorageWeb (`StorageWeb.Admin` → `admin`, `StorageWeb.User` → `user`, `StorageWeb.None` → `none`): es lo que deja *Restablecer*. Se guarda como lo escribes, sin los espacios de los extremos, y se compara sin mirar mayúsculas (`StorageWeb.User` casa con `storageweb.user`; dos que solo se distinguen por ellas son el mismo y no se guardan). Si coinciden varios, gana `admin`, luego un rol propio, luego `user` y, solo si es lo único, `none`. |
| `sync_role_on_login` | Con mapeos definidos (los hay de forma predeterminada), el rol se recalcula en cada login: Entra manda. Quien no trae ninguno de los grupos o App Roles mapeados queda con `default_role`, aunque un admin le hubiera puesto otro a mano. Para gestionar los roles a mano en StorageWeb, desactívalo (el rol solo se asigna al crear el usuario) o vacía el mapeo. |
| `allowed_groups` | Si no está vacío, solo entran los miembros de estos grupos o App Roles. |

### Los grupos en cada inicio de sesión

Los grupos que manda Microsoft en el token (Object IDs y App Roles) se usan en este orden, y cada paso va por su
cuenta:

1. **¿Puede entrar?** Con `allowed_groups`, se mira si alguno de los grupos del token está en la lista. Si no, no
   entra.
2. **Su rol.** `role_mappings` convierte los grupos del token en **el rol propio de la persona** (por ejemplo,
   Administrador); con `sync_role_on_login`, en cada inicio de sesión.
3. **Sus grupos de StorageWeb.** Se guardan los grupos del token y la persona queda como miembro **sincronizado** de
   cada grupo dado de alta en *Personas → Grupos* con ese identificador. Sus carpetas compartidas, el rol de sus
   grupos y su cuota salen de ahí.

Los pasos 1 y 2 miran **el token**, no los grupos de StorageWeb: no hace falta que el grupo esté dado de alta, y
**desactivar** en StorageWeb un grupo con ese identificador no cambia ni quién entra ni el rol que le pone el mapeo.
Desactivarlo solo afecta al paso 3: la persona sigue apareciendo como miembro sincronizado de ese grupo, pero no le
da carpetas, rol ni cuota hasta que se vuelva a activar (y entonces ya está dentro, sin esperar a que vuelva a entrar).
Para que alguien deje de ser administrador por un grupo de Entra ID, quita ese grupo de `role_mappings` o saca a la
persona del grupo en Entra ID.

### Importar personas antes de que entren

![Personas → Usuarios → Importar de Entra ID: la lista con una seleccionada, otra ya importada y el aviso de quien no tiene la aplicación asignada](../../img/admin/importar.webp)

*Personas → Usuarios → **Importar de Entra ID*** (junto a *Nuevo usuario*; con varios directorios, un solo botón *Importar* con cada uno) da de alta a quien elijas **antes de que
entre**, para darle ya carpetas compartidas, grupos y cuota:

- **Buscar:** la lista se forma **mientras escribes** (nombre, UPN o correo; al menos dos letras, hasta 25), sin pulsar
  *Buscar*. **Mostrar todos** trae todo el directorio por orden de nombre y **va cargando al bajar**; nada se lista
  hasta que lo pides. Las tablas se ordenan por columnas.
- **Importar una o varias:** el botón de cada fila, o marca varias (también de búsquedas distintas: la selección se
  conserva) e **Importar las seleccionadas**.
- **La cuenta es la misma que crearía su primer inicio de sesión:** el nombre de usuario sale del mismo dato que
  `username_claim` (en minúsculas y sin el dominio si `strip_domain`), queda vinculada a su identificador de Entra
  (`oid`), el rol sale de `role_mappings` con sus grupos y sus grupos se guardan ya. Cuando la persona entra, lo hace
  en esa cuenta. Al importar, la persona se vuelve a leer del directorio por su identificador (lo que mande el
  navegador no cuenta).
- **Avisos en la lista:** quién ya está importado, quién está desactivado en Entra ID, los nombres que ya usa una
  cuenta de otro origen (no se pueden importar, como no se podrían vincular al entrar) y, si la aplicación empresarial
  tiene **Asignación requerida**, **quién no podrá entrar** porque no está asignado (ni él ni un grupo del que sea
  miembro directo: Entra ID no aplica la asignación a los grupos anidados). A esas personas se las puede importar,
  con el aviso; entrarán cuando las asignes en la aplicación empresarial. Si StorageWeb no puede leer la aplicación,
  lo dice en lugar de callarlo.
- Si hay `allowed_groups` y la persona no está en ellos, no se importa: no podría entrar. Una cuenta de Entra ID dada
  de alta antes a mano (sin identificador) se vincula.

Tiene que estar encendido. Necesita los permisos de aplicación `User.Read.All` (buscar y leer las cuentas) y `Application.Read.All` (saber si la
aplicación exige asignación y a quién está asignada), los dos de solo lectura: el registro automático los concede; si
no, *Reparar la aplicación*. Queda en la auditoría como `user_imported`. Funciona también con `auto_provision`
desactivado: es la forma cómoda de decidir quién entra.

El nombre de usuario es el UPN (`juan@contoso.com`) y su carpeta personal es `homes/juan@contoso.com`. Los grupos del token se guardan en minúsculas y sirven también para dar acceso a carpetas compartidas.

!!! warning "Cuentas con el mismo nombre"
    Una cuenta de Entra **nunca** se vincula automáticamente con un usuario local o PAM del mismo nombre: el login se rechaza para evitar suplantaciones. Si `strip_domain` está activo, `juan@contoso.com` se convierte en `juan`, lo que facilita estas colisiones.

    Con un tenant de **varias organizaciones** (`tenant_id` `organizations` o `common`), el nombre lo pone cada organización, así que alguien de otra podría traer el mismo: entonces una cuenta de Entra dada de alta a mano (sin identificador) **no** se vincula por su nombre en el primer inicio de sesión (se rechaza como un conflicto); impórtala del directorio, que la vincula a su identificador. Y `strip_domain` no se admite con esos tenants: `juan@otra.com` y `juan@contoso.com` serían la misma cuenta `juan`.

## Entrar directamente con Microsoft

Con *Entrar directamente con Microsoft* (su `auto_login`), la página de inicio de sesión no se muestra: `/login` va directamente a Microsoft. En los equipos unidos a Entra ID (Intune), Edge y Chrome ya tienen la sesión de Windows, así que el usuario entra **sin escribir nada** (con el MFA y el acceso condicional de la organización).

- `/login?show_page=1` sigue mostrando la página: para los usuarios locales y para entrar si Microsoft falla.
- Tras **salir**, o si el inicio de sesión con Microsoft falla, se vuelve a la página (`?show_page=1`) en lugar de volver a entrar solo.
- La unidad de red (WebDAV) no puede usar la sesión de Windows: allí se entra con un token ([Unidad de red](../../uso/unidad-de-red.md)).

## Entrar desde VS Code con la cuenta de Windows

Con *Entrar desde VS Code con la cuenta de Windows* (su `desktop_login`, en su pestaña *VS Code*), la
extensión de StorageWeb para VS Code entra **sin navegador** con la cuenta de Windows de los equipos unidos a Entra ID
(Intune): VS Code pide a Windows (el agente de cuentas, WAM) un token de Microsoft para StorageWeb y StorageWeb lo
canjea por un token de API, como el que crea *Iniciar sesión en el navegador*. La primera vez Windows enseña
su selector de cuenta; después es silencioso.

Para activarlo:

1. La aplicación de Entra ID tiene que **exponer su API a VS Code**: la URI `api://<client_id>`, el permiso
   `access_as_user` (tokens v2) y la aplicación de VS Code (`aebc6443-996d-45c2-90f0-388ff96faa56`) como cliente
   autorizado, para que nadie tenga que consentir nada. El **registro automático** lo deja hecho; a una aplicación que
   ya existía se lo añade **Reparar la aplicación**. A mano, en el portal: *Exponer una API*.
2. Enciende el interruptor y guarda.

Las reglas son las del inicio de sesión web: alta automática (`auto_provision`), grupos permitidos, mapeo de roles y
cuentas desactivadas, con una diferencia: una cuenta que desactivó la [revisión del directorio](#cuentas-al-dia-con-entra-id)
**no se reactiva** desde VS Code (el token de Microsoft vale una hora y puede ser de antes); entrando en la web, sí. El
token de Microsoft **se comprueba de verdad**, porque llega de un programa y no del propio
servidor (al contrario que el id_token del inicio de sesión web, [ADR 0004](../../arquitectura/decisiones/0004-firma-id-token.md)):
la firma con las claves públicas del tenant (`/discovery/v2.0/keys?appid=…`, también las propias de la aplicación si las tiene; guardadas un día), algoritmo RS256, que sea para
esta aplicación, solo tokens v2 (`ver` 2.0 y `aud` = el client id: en los v1 el `aud` es la URI pedida, que podría
haber registrado otra aplicación), el emisor y el tenant (`iss`, `tid`; con `organizations`, sin cuentas personales),
la caducidad (`exp`, `nbf`, con 5 minutos de margen), el permiso `access_as_user` y que lo pidió VS Code (`azp`). Un
token que no firmó Microsoft cuenta para el bloqueo de IPs (uno auténtico caducado o de otra organización, no). Si
Microsoft no contesta (o no da claves), se responde 503, sin apuntarlo en la auditoría, y no se vuelve a preguntar
hasta pasado un minuto. Queda en la auditoría como
`app_authorized` (`method=oidc-<uid> flow=desktop`) y `api_token_created` (`flow=connect-desktop`); el token se llama «Visual Studio Code
(<equipo>)», dura **90 días** (volver a entrar no pregunta nada) y se ve y se revoca en *Mi perfil → Tokens de API*.

Solo con la nube pública de Microsoft (sin `authorize_url`/`token_url`/`issuer` propios), con cuentas de trabajo (no
con `tenant_id: consumers`) y con VS Code de escritorio.

El nombre de usuario sale del mismo claim que en la web (`username_claim`), pero del **token de acceso**, que no
lleva los mismos claims opcionales que el id_token: con `preferred_username` (el predeterminado) no hay que hacer nada; con
`upn` o `email`, añádelo también al token de acceso (*Configuración de token → Agregar notificación opcional →
Acceso*). Si falta, no se entra (con otro nombre la cuenta se renombraría) y el error lo dice.

La extensión solo pide a Windows ese permiso (`api://<id>/access_as_user`), sea cual sea lo que conteste el servidor,
así que un servidor que no sea StorageWeb no puede conseguir con ella un token para el correo o los archivos de
Microsoft 365. Tampoco lo ofrece por `http://` (salvo al propio equipo), y recuerda qué aplicación pidió cada servidor
la primera vez: si luego pide otra, pregunta antes. Lo que no puede evitar es que un servidor falso, **la primera
vez**, pida el de *otra* StorageWeb para usarlo allí (como con *Iniciar sesión en el navegador*, donde bastaría con
pulsar *Permitir*): añade solo servidores de confianza.

Autorizar a VS Code en la API también vale para quien use su client id en un engaño con un **código de dispositivo**
(«entra en microsoft.com/devicelogin y escribe este código»): con la opción encendida, ese token entraría en
StorageWeb sin pantalla de permisos. Si no lo usáis, bloquea el flujo de código de dispositivo con Acceso condicional
(*Condiciones → Flujos de autenticación*).

## Comprobaciones de seguridad del login

- `state` (CSRF), `nonce` y PKCE (S256);
- el flujo caduca a los 10 minutos;
- en el id_token: `aud`, `azp`, `iss`, `exp`, `nbf` (con 5 minutos de tolerancia) y `tid`.

Son las mismas con `oauth2` y con `msal`, salvo que el plazo para completar el inicio de sesión lo pone StorageWeb solo con `oauth2`.

La firma del token no se verifica, como permite OIDC cuando el token se obtiene directamente del endpoint por TLS; ver el [ADR 0004](../../arquitectura/decisiones/0004-firma-id-token.md).

## Errores frecuentes

| Mensaje o código | Causa |
|---|---|
| `AADSTS50011` | La dirección de vuelta (Redirect URI) no coincide con la registrada. StorageWeb la calcula siempre (`/auth/oidc-<uid>/callback` en `network.public_url` o, sin ella, en la dirección con la que se entró): configura la dirección pública y pulsa *Reparar la aplicación*, que la añade a la aplicación. |
| `AADSTS7000215` / `invalid_client` | `client_secret` incorrecto o caducado. |
| `AADSTS50105` | *Assignment required* activo y el usuario no tiene asignada la aplicación. |
| «Tu cuenta no tiene permiso…» | El usuario no está en `allowed_groups`. |
| «No se pudieron leer tus grupos…» | Tiene más de 200 grupos y la aplicación no puede leerlos de Microsoft Graph: falta `User.Read.All` (*Reparar la aplicación*). O usa App Roles en `allowed_groups`. |
| «Tu cuenta no está dada de alta…» | `auto_provision` apagado y el usuario no fue creado antes. |
| `invalid_issuer` en el log | Tenant distinto, o `issuer` mal configurado con endpoints propios. |

En el log del servicio aparece el código exacto (`SSO error: ...`). La auditoría registra `login_failed` con `method=oidc-<uid> reason=<código>` si falló el proveedor, o `login_denied` si el inicio de sesión fue correcto pero la cuenta no puede entrar (no está permitida, no está dada de alta, está desactivada o su nombre es de otra).
