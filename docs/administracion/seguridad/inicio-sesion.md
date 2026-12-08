# Inicio de sesión

*Seguridad → Inicio de sesión* reúne cómo entra la gente: las **formas de entrar** (usuarios locales, cuentas del
sistema con PAM y Microsoft Entra ID), la **verificación en dos pasos** y las llaves de acceso. Arriba, una banda dice
de cuántas formas se entra, las entradas y las fallidas de las últimas 24 horas, cuántas cuentas con contraseña tienen
la verificación en dos pasos y, si está cerca de caducar, el secreto de Entra ID; se pone naranja con el secreto a punto
de caducar o si no hay ninguna forma de entrar encendida. Debajo, las pestañas: *Ahora*, *Verificación en dos pasos*
y, agrupadas bajo **Formas de entrar**, *Todas* y una por cada forma (con un punto verde si está encendida y en orden,
naranja si tiene algo que mirar), incluidas las que llegarán, atenuadas; al final, aparte, *Probar una cuenta*.

## Ahora

![Seguridad → Inicio de sesión, pestaña Ahora: cifras, entradas por día y forma de entrar y las últimas entradas](../../img/admin/inicio-sesion.webp)

Solo datos, de la [auditoría](auditoria.md):

- **Cuatro cifras:** entradas (24 horas y 14 días), fallidas, cuántas cuentas con contraseña tienen la verificación en
  dos pasos y cuántas llaves de acceso hay.
- **Entradas por día** de los últimos 7, 14 o 30 días, en columnas apiladas por forma de entrar, y las fallidas.
- **Cómo entra la gente:** cuántas personas entraron por cada forma en los últimos 30 días (y cuántas solo con una llave
  de acceso, sin contraseña).
- **Últimas entradas**, una línea de tiempo por día (*Hoy*, *Ayer*, la fecha): quién, cuándo, por dónde y desde qué
  dirección, con un icono por tipo (entrar, con una llave de acceso, un fallo, una dirección bloqueada). Las entradas
  por un método de contraseña (local, PAM) dicen si pasaron la verificación en dos pasos o no; las de Entra ID
  también, por lo que dice Microsoft al entrar (su claim `amr`, que incluye desde junio de 2026), y si no lo dice, que
  esa la decide Microsoft. Los fallos seguidos de la misma cuenta desde la misma dirección (cada uno a menos de media
  hora del siguiente) son una sola línea con cuántos y de cuándo a cuándo, y debajo cómo acabó: la dirección
  bloqueada (con enlace a [Bloqueos](intentos.md)), la cuenta frenada o que entró después. *Verlas en la auditoría*
  lleva al registro filtrado.

## Formas de entrar

![Seguridad → Inicio de sesión, pestaña Formas de entrar → Todas: una fila por forma y la página de entrada](../../img/admin/inicio-sesion-formas.webp)

*Todas* es una lista con **una fila por forma de entrar** y las mismas columnas para todas: si está **activada** (el
interruptor es el de su pestaña: se guarda con *Guardar*), sus **cuentas**, sus **entradas** de 14 días, la
**última** (en pantallas anchas; quién, al pasar el ratón), su **estado** (*En orden*, *Desactivada*, *No disponible
aquí* —como PAM en Windows, con el porqué al pasar el ratón—, o lo que tenga que mirar: de Entra ID, el secreto a punto
de caducar) y *Configurar*, que abre su pestaña. Van en dos grupos: primero
**con un proveedor (SSO)**, luego **con usuario y contraseña**. Las que llegarán (LDAP, SAML) salen en su grupo como
*Próximamente*. **El orden se cambia arrastrando** cada fila por su asa dentro de su grupo (o, con el foco en el asa,
Alt+↑/↓) y se guarda con *Guardar* (`security.login_order`): es el de los botones de los proveedores en la página de
entrada, y una que llegará puede ponerse ya en su sitio. ↺ vuelve al de serie. Debajo, **la página de entrada** tal como la ve la gente: los botones de lo encendido y
*Entrar con una passkey* si está permitido.

## Probar una cuenta

![Seguridad → Inicio de sesión, pestaña Probar una cuenta: qué pasaría si esa persona entrara ahora](../../img/admin/inicio-sesion-probar.webp)

Dice **qué pasaría si una persona entrara ahora** con un usuario y una contraseña, sin entrar ni crear nada. *Con*:

- **Como en la página de entrada**: el mismo camino que ella. Si la cuenta existe, se comprueba con su forma; si no,
  se prueban en su orden las formas encendidas que crean cuentas al entrar (PAM sí; las locales no: las crea un
  administrador).
- **Una forma concreta** de las que se pueden probar (las de usuario y contraseña que funcionan en este servidor:
  locales, PAM; LDAP cuando llegue), también apagada: así se prueba antes de encenderla. Las de un proveedor (Entra ID)
  no están: su contraseña la pide el proveedor.

Si entraría: **por qué forma**, si la cuenta **existe o se crearía**, **con qué rol** y de dónde sale (sus grupos, el
de las cuentas nuevas o el de la cuenta), **sus grupos** y si le **pediría la verificación en dos pasos** (la tiene, se
la haría poner por la política o no). Si no, **por qué**: no existe, contraseña incorrecta, fuera de los grupos
permitidos, cuenta deshabilitada, una cuenta de Entra ID (solo entra con su botón), su forma está apagada… Debajo,
**cómo lo decidió**, paso a paso, y las pruebas anteriores de esta visita. Cada forma que se puede probar tiene en su
cabecera un enlace *Probar una cuenta* que abre esta pestaña con ella elegida.

Un usuario o una contraseña que no valen cuentan como un intento en el [freno de entradas](intentos.md), y cada prueba
queda en la auditoría (`login_tested`, con la forma y el resultado; nunca la contraseña).

## Verificación en dos pasos

Quién debe usarla (*Nadie*, *Administradores* o *Todos*, en botones), las llaves de acceso y una fila por persona con
contraseña. Todo, en [Verificación en dos pasos](verificacion.md).

## Usuarios locales

![Seguridad → Inicio de sesión, pestaña Local: cifras, sus contraseñas, cómo entran y sus cuentas](../../img/admin/inicio-sesion-local.webp)

El interruptor de las cuentas con usuario y contraseña guardados en StorageWeb, sus cifras (cuentas, entradas,
fallidas y cuántas no tienen la verificación en dos pasos), un resumen de solo lectura de las reglas de sus
contraseñas (se cambian en [Contraseñas](contrasenas.md)), cómo entran (con contraseña o solo con una llave de acceso)
y sus cuentas, con su rol, su último acceso y su verificación. Si están encendidos y hay cuentas, avisa de a quién
dejaría fuera apagarlos (y cuántos administradores entre ellos).

## PAM

![Seguridad → Inicio de sesión, pestaña Sistema (PAM): sus cifras, la configuración y quién entra y con qué rol](../../img/admin/inicio-sesion-pam.webp)

Las cuentas de Linux o macOS del propio servidor (ver [PAM](../personas/pam.md)): el interruptor, sus cifras, la
configuración (el servicio PAM y la carpeta personal del sistema) y **quién entra y con qué rol**, en la misma tabla que
la de Entra ID: un grupo del sistema por fila, con cuántas cuentas tiene, *Puede entrar* y *Rol* (cualquiera:
Administrador, Usuario, Sin permisos o uno propio; si alguien está en varios, gana Administrador, luego uno propio,
luego Usuario). Arriba, si entra *Cualquier cuenta* del servidor o *Solo los marcados*; debajo, un buscador de los
grupos del sistema. En **Las cuentas nuevas y el rol**, el rol de quien no está en ningún grupo con rol y *Volver a
mirar el rol en cada entrada* (desactivado, se respeta el que se ponga a mano en *Personas*). *Probar una cuenta*, en su cabecera, abre [Probar una cuenta](#probar-una-cuenta) con PAM
elegido. En un servidor Windows la pestaña solo dice que no está disponible (para
verla al desarrollar en Windows, la píldora DEV la simula: ver [Desarrollo](../../desarrollo/index.md)).

## Microsoft Entra ID

![Seguridad → Inicio de sesión, pestaña Entra ID: la aplicación, el secreto y quién entra](../../img/admin/inicio-sesion-entra.webp)

La cabecera, con el interruptor para encenderlo, y pestañas dentro: **Estado** (la aplicación en Entra ID —Tenant ID, Client ID y Client secret, para crearla a mano, la dirección de vuelta y la última
prueba, con sus detalles—; el secreto con lo que le queda y sus plazos; quién entra; y los botones *Registrar en Entra
ID*, *Probar conexión*, *Reparar la aplicación*, *Abrir en Entra ID*, *Renovar secreto* y *Desvincular la aplicación*),
**Usuarios y roles** (crear la cuenta al entrar, la tabla de grupos y App Roles con *Puede entrar* y *Rol*, el rol de
quien no está en ninguna fila y volver a mirarlo en cada entrada), **VS Code** (entrar con la cuenta de Windows) y
**Avanzado** (la implementación, el texto del botón, entrar directamente con Microsoft, cerrar también su sesión, el
claim del nombre, quitar el dominio, el tiempo de espera, los permisos adicionales y otros endpoints).
Todo, en [Microsoft Entra ID](../personas/entra-id.md).

## LDAP y SAML

Entrar con las cuentas de un directorio LDAP o de Active Directory, y con proveedores SAML (Okta, Google Workspace,
AD FS…): próximamente (ver la [hoja de ruta](../../proyecto/hoja-de-ruta.md)). Tienen ya su fila y su pestaña, atenuadas.
