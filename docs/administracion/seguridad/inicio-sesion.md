# Inicio de sesión

*Seguridad → Inicio de sesión* reúne cómo entra la gente: los **métodos de inicio de sesión** (usuarios locales,
cuentas del sistema con PAM, directorios LDAP, Microsoft Entra ID y los proveedores OAuth2 / OpenID Connect y SAML 2.0 que des de alta), la
**verificación en dos pasos** y las passkeys. Arriba, una banda dice cuántos métodos de inicio de sesión hay encendidos,
los inicios de sesión y los intentos fallidos de las últimas 24 horas, cuántas cuentas con contraseña tienen la
verificación en dos pasos y, si está cerca de caducar, el secreto de Entra ID; se pone naranja con el secreto a punto de
caducar o si no hay ningún método de inicio de sesión encendido. Debajo, las pestañas: *Ahora*, *Verificación en dos pasos*
y, agrupadas bajo **Métodos de inicio de sesión**, *Todos* y una por cada método (con un punto verde si está encendido y en orden,
naranja si tiene algo que mirar); al final, aparte, *Probar*: una cuenta (usuario y contraseña) o un proveedor
(SSO, un inicio de sesión de prueba con él).

## Ahora

![Seguridad → Inicio de sesión, pestaña Ahora: cifras, inicios de sesión por día y método y los últimos](../../img/admin/inicio-sesion.webp)

Solo datos, de la [auditoría](auditoria.md), del **periodo** elegido arriba (24 horas, 7 días, 30 días o todo, como en
*Bloqueos*; se recuerda y cambiarlo renueva solo esta pestaña; a su izquierda, **Actualizar** vuelve a pedir los datos):

- **Cuatro cifras:** inicios de sesión e intentos fallidos en el periodo, cuántas cuentas con contraseña tienen la verificación en dos
  pasos y cuántas passkeys hay.
- **Inicios de sesión**, en columnas apiladas por método, y los intentos fallidos: por horas en 24 horas, por días en 7 y 30
  días y, con todo, por días o, si hay mucho, por semanas.
- **Cómo entra la gente:** cuántas personas entraron con cada método en el periodo (y cuántas solo con una
  passkey, sin contraseña).
- **Últimos inicios de sesión**, a la derecha del gráfico y de *Cómo entra la gente*: una línea de tiempo por día (*Hoy*, *Ayer*, la fecha): quién, cuándo, por dónde y desde qué
  dirección, con un icono por tipo (entrar, con una passkey, un fallo, una dirección bloqueada). Los inicios de sesión
  con un método de contraseña (local, PAM, LDAP) dicen si pasaron la verificación en dos pasos o no; las de Entra ID
  también, por lo que dice Microsoft al entrar (su claim `amr`, que incluye desde junio de 2026), y si no lo dice, que
  esa la decide Microsoft. Los fallos seguidos de la misma cuenta desde la misma dirección (cada uno a menos de media
  hora del siguiente) son una sola línea con cuántos y de cuándo a cuándo, y debajo cómo acabó: la dirección
  bloqueada (con enlace a [Bloqueos](intentos.md)), la cuenta frenada o que entró después. *Verlos en la auditoría*
  lleva al registro filtrado.

## Métodos de inicio de sesión

![Seguridad → Inicio de sesión, pestaña Métodos de inicio de sesión → Todos: una fila por método y la página de inicio de sesión](../../img/admin/inicio-sesion-formas.webp)

*Todos* es una lista con **una fila por método** y las mismas columnas para todos: si está **activado** (el
interruptor es el de su pestaña: se guarda con *Guardar*), sus **cuentas**, sus **inicios de sesión** de 7 días, la
**última vez** (en pantallas anchas; quién, al pasar el ratón), su **estado** (*En orden*, *Desactivado*, *No disponible
aquí* —como PAM en Windows, con el porqué al pasar el ratón—, o lo que tenga que mirar: de Entra ID, el secreto a punto
de caducar) y *Configurar*, que abre su pestaña. Van en dos grupos: primero
**con un proveedor (SSO)**, luego **con usuario y contraseña**. Debajo de los de SSO, **Añadir SSO** abre la pestaña
para dar de alta otro proveedor [OAuth2 / OpenID Connect](#oauth2-openid-connect) o [SAML](#saml-20); debajo de los de
usuario y contraseña, **LDAP / AD**, la de dar de alta un [directorio LDAP](#ldap). **El orden se cambia arrastrando** cada fila por su asa dentro de su grupo (o, con el foco en el asa,
Alt+↑/↓) y se guarda con *Guardar* (`security.login_order`): es el de los botones de los proveedores en la página
de inicio de sesión. ↺ vuelve al predeterminado. Debajo, **la página de inicio de sesión** tal como la ve la gente: los botones de lo encendido y
*Entrar con una passkey* si está permitido.

## Probar

La pestaña *Probar* empieza por **¿Qué quieres probar?**: **Una cuenta** (usuario y contraseña) o **Un proveedor
(SSO)** (un inicio de sesión de prueba con él). Debajo, el formulario de la elegida en una fila y, más abajo, sus resultados.
Cada resultado es una franja con el veredicto (pulsarla lo pliega; los de antes llegan plegados) y sus pestañas:
**Resumen**, **Grupos** (cada uno con lo que da: un rol, poder entrar, o si no está dado de alta en StorageWeb) y, según
la prueba, **Cómo lo decidió** o **Claims** (lo que mandó el proveedor y para qué se usa cada cosa).

### Probar una cuenta

![Seguridad → Inicio de sesión, pestaña Probar → Una cuenta: qué pasaría si esa persona entrara ahora](../../img/admin/inicio-sesion-probar.webp)

Dice **qué pasaría si una persona entrara ahora** con un usuario y una contraseña, sin entrar ni crear nada. *Con*:

- **Como en la página de inicio de sesión**: el mismo camino que ella. Si la cuenta existe, se comprueba con su método; si no,
  se prueban en su orden los métodos encendidos que crean cuentas al entrar (PAM y LDAP sí; las locales no: las crea un
  administrador).
- **Un método concreto** de los que se pueden probar (los de usuario y contraseña que funcionan en este servidor:
  locales, PAM y LDAP), también apagado: así se prueba antes de encenderla. Las de un proveedor (Entra ID)
  no están: su contraseña la pide el proveedor; se prueban en [Probar SSO](#probar-sso).

Si entraría: **con qué método**, si la cuenta **existe o se crearía**, **con qué rol** y de dónde sale (sus grupos, el
de las cuentas nuevas o el de la cuenta), **sus grupos** y si le **pediría la verificación en dos pasos** (la tiene, se
la haría poner por la política o no). Si no, **por qué**: no existe, contraseña incorrecta, fuera de los grupos
permitidos, cuenta desactivada, una cuenta de Entra ID (solo entra con su botón), su método está apagado… Debajo,
**cómo lo decidió**, paso a paso, y las pruebas anteriores de esta visita. Cada método que se puede probar tiene en su
cabecera un botón *Probar* (como el de cada proveedor) que abre esta pestaña con ella elegida.

Un usuario o una contraseña que no valen cuentan como un intento en el [freno de intentos](intentos.md), y cada prueba
queda en la auditoría (`login_tested`, con `method=` y `result=`; nunca la contraseña).

### Probar SSO

![Seguridad → Inicio de sesión, Probar → SSO: el proveedor, pedir la cuenta otra vez y entrar con él](../../img/admin/inicio-sesion-probar-sso.webp)

Un **inicio de sesión de prueba con un proveedor** (OpenID Connect, Entra ID, SAML), también apagado: así se prueba antes de
encenderlo. Elige el proveedor y pulsa *Entrar con el proveedor*: se abre una **ventana aparte** (si el proveedor falla
o se queda en su página de error, esta sigue como estaba) con su página de inicio de sesión; al volver, la ventana se
cierra y el resultado sale a la derecha, sin recargar. Si el navegador no deja abrirla, se hace en la misma pestaña.
Nadie entra ni se crea ni se cambia nada (la cuenta, sus grupos, su rol, *Diagnóstico*).

- **Pedir la cuenta otra vez** (marcado de forma predeterminada): el proveedor pregunta la cuenta en vez de usar la sesión que ya
  tengas abierta allí (OpenID Connect `prompt=login`, SAML `ForceAuthn`; Entra ID siempre deja elegirla). Para probar
  a otra persona, entra con la suya.
- La dirección de vuelta de StorageWeb tiene que estar registrada en el proveedor, como para entrar.

Si entraría, el *Resumen* dice si la cuenta **existe o se crearía**, su correo, **con qué rol** y de dónde sale, si el
proveedor pidió la verificación en dos pasos y **qué cambiaría al entrar**: se crearía, se vincularía (una creada a
mano), se renombraría (el proveedor trae otro nombre), se reactivaría (la desactivó el directorio), su rol, su correo o
su nombre; o «Nada: la cuenta ya está al día». Si no, **por qué**: la respuesta no vale
(la firma, el emisor…), fuera de los grupos permitidos o de otro tenant, ya hay una cuenta con ese nombre de otro
método, no crea cuentas al entrar, la cuenta está desactivada… En *Claims*, **lo que mandó el proveedor** (sus claims o
atributos) y para qué se usa cada uno, como en su pestaña *Diagnóstico*. Cada proveedor tiene en su cabecera un botón *Probar* que abre esta pestaña con él elegido. Las cinco
últimas pruebas de cada administrador se quedan debajo durante una hora (solo las suyas).

Queda en la auditoría (`login_tested`, con `method=`, `flow=sso`, `result=ok` o `failed`, `reason=` si falló y la cuenta que trajo el proveedor).

## Verificación en dos pasos

Quién tiene que usarla (*Nadie*, *Administradores* o *Todos*, en botones), las passkeys y una fila por persona con
contraseña (las 50 primeras; el resto, en *Personas → Usuarios*). Todo, en [Verificación en dos pasos](verificacion.md).

## Usuarios locales

![Seguridad → Inicio de sesión, pestaña Local: cifras, sus contraseñas, cómo entran y sus cuentas](../../img/admin/inicio-sesion-local.webp)

El interruptor de las cuentas con usuario y contraseña guardados en StorageWeb, sus cifras (cuentas, inicios de sesión,
intentos fallidos y cuántas no tienen la verificación en dos pasos), un resumen de solo lectura de las reglas de sus
contraseñas (se cambian en [Contraseñas](contrasenas.md)), cómo entran (con contraseña o solo con una passkey)
y sus cuentas, con su rol, su último acceso y su verificación. Si están encendidos y hay cuentas, avisa de a quién
dejaría fuera apagarlos (y cuántos administradores entre ellos).

## PAM

![Seguridad → Inicio de sesión, pestaña Sistema (PAM): sus cifras, la configuración y quién entra y con qué rol](../../img/admin/inicio-sesion-pam.webp)

Las cuentas de Linux del propio servidor (ver [PAM](../personas/pam.md)): el interruptor, sus cifras, la
configuración (el servicio PAM y la carpeta personal del sistema) y **quién entra y con qué rol**, en la misma tabla que
la de Entra ID: un grupo del sistema por fila, con cuántas cuentas tiene, *Puede entrar* y *Rol* (cualquiera:
Administrador, Usuario, Sin permisos o uno propio; si alguien está en varios, gana Administrador, luego uno propio,
luego Usuario). Arriba, si entra *Cualquier cuenta* del servidor o *Solo los marcados*; debajo, un buscador de los
grupos del sistema. En **Las cuentas nuevas y el rol**, el rol de quien no está en ningún grupo con rol y *Volver a
mirar el rol en cada inicio de sesión* (apagado, se respeta el que se ponga a mano en *Personas*). *Probar*, en su cabecera, abre [Probar una cuenta](#probar-una-cuenta) con PAM
elegido. En un servidor Windows la pestaña solo dice que no está disponible (para
verla al desarrollar en Windows, la píldora DEV la simula: ver [Desarrollo](../../desarrollo/index.md)).

## Microsoft Entra ID

![Seguridad → Inicio de sesión, pestaña Entra ID: la aplicación, el secreto y quién entra](../../img/admin/inicio-sesion-entra.webp)

Cada Microsoft Entra ID se da de alta en **Añadir SSO** con su plantilla (puede haber varios, uno por tenant) y
tiene su pestaña: la cabecera, con el interruptor para encenderlo, y pestañas dentro: **Estado** (la aplicación en Entra ID —ID del tenant, ID de cliente y Client secret, para crearla a mano, la dirección de vuelta y la última
prueba, con sus detalles—; el secreto con lo que le queda y sus plazos; quién entra; y los botones *Registrar en Entra
ID*, *Probar conexión*, *Reparar la aplicación*, *Abrir en Entra ID* y *Renovar secreto*),
**Usuarios y roles** (crear la cuenta al entrar, la tabla de grupos y App Roles con *Puede entrar* y *Rol*, el rol de
quien no está en ninguna fila y volver a mirarlo en cada inicio de sesión), **VS Code** (entrar con la cuenta de Windows) y
**Avanzado** (su nombre, la implementación, el texto del botón, entrar directamente con Microsoft, cerrar también su
sesión, el tiempo de espera y quitar el dominio; al final, *Eliminar el proveedor*) y **Diagnóstico**. El claim del
nombre y los permisos adicionales solo se cambian en `config.json` o con una variable de entorno.
Todo, en [Microsoft Entra ID](../personas/entra-id.md).

## OAuth2 / OpenID Connect

![Seguridad → Inicio de sesión, pestaña de un proveedor OIDC: la aplicación en el proveedor, lo que dice y quién entra](../../img/admin/inicio-sesion-oidc.webp)

Cada proveedor OAuth2 / OpenID Connect dado de alta (Microsoft Entra ID, Google, Keycloak, authentik, Okta, Auth0,
GitLab u otro) es un método de inicio de sesión más, con **su pestaña** bajo *Métodos de inicio de sesión*: la cabecera (su inicial y el interruptor) y
**Estado** (la aplicación en el proveedor, *Probar conexión*, lo que dice su descubrimiento y quién entra), **Usuarios
y roles** (los claims y la tabla común de grupos y roles) y **Avanzado** (con *Eliminar el proveedor* al final) y **Diagnóstico**. La última pestaña del grupo, **Añadir
SSO**, da de alta otro con una plantilla, la dirección de vuelta para registrar en el proveedor y *Probar el
descubrimiento*.

![Seguridad → Inicio de sesión, Añadir SSO: las plantillas y sus datos](../../img/admin/inicio-sesion-oidc-nuevo.webp)

Un **Microsoft Entra ID** tiene la suya, la de [Entra ID](#microsoft-entra-id), con sus asistentes.

Todo, en [OAuth2 / OpenID Connect](../personas/oidc.md).

## SAML 2.0

![Seguridad → Inicio de sesión, pestaña de un proveedor SAML: el proveedor, su certificado y StorageWeb en él](../../img/admin/inicio-sesion-saml.webp)

Cada proveedor SAML 2.0 (AD FS, Okta, Google Workspace…) se da de alta en **Añadir SSO**, la misma pestaña que
los OpenID Connect, eligiendo *SAML 2.0* en *Cómo se conecta* (AD FS solo admite SAML), con sus metadatos (su dirección o
el archivo). Su pestaña: **Estado** (el proveedor y lo que dicen sus metadatos, *Releer los metadatos* y *Subir los metadatos*, su
certificado de firma con lo que le queda, el Entity ID y la dirección de vuelta de StorageWeb y quién entra), **Usuarios
y roles** (de qué atributos salen el nombre, el correo y los grupos, y la tabla común de grupos y roles), **Avanzado** y
**Diagnóstico** (lo que mandó en el último inicio de sesión). Todo, en [SAML 2.0](../personas/saml.md).

## LDAP

![Seguridad → Inicio de sesión, pestaña de un directorio LDAP: el servidor, la cuenta de servicio y quién entra](../../img/admin/inicio-sesion-ldap.webp)

Cada directorio LDAP o Active Directory (varios a la vez) se da de alta en **LDAP / AD**, con su plantilla (Active
Directory, OpenLDAP, FreeIPA u otro), su servidor, su cifrado, su DN base y su cuenta de servicio (escrita en su
pestaña o una [credencial guardada](credenciales.md): con ella, su contraseña y, si *Cuenta de servicio* está vacía, su
usuario salen de la credencial); *Probar conexión*
lo prueba antes de añadirlo. Se entra con usuario y contraseña, en la misma página que las cuentas locales. Su
pestaña: **Conexión** (con *Probar conexión* y quién entra), **Personas**, **Grupos y roles** (de dónde salen sus
grupos, los anidados y la tabla común de grupos y roles), **Avanzado** y **Diagnóstico**. Todo, en [LDAP y Active
Directory](../personas/ldap.md).
