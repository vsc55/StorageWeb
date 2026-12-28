# La administración

La barra lateral tiene el [*Inicio*](../uso/inicio.md) de cada persona, *Archivos*, *Buscar*, *Recientes* y *Papelera* y, para los administradores, el **Resumen** y cuatro zonas. Cada zona tiene un submenú a la izquierda (arriba en pantallas estrechas), con un icono por página; **‹** junto al nombre de la zona lo **pliega** a solo el icono y un nombre corto debajo (unos 90 px, para que la página tenga más sitio) y lo vuelve a desplegar. Se recuerda en tu cuenta, para todas las zonas. **Esta documentación sigue el mismo orden**, y las pantallas de la administración llevan un botón **Ayuda** arriba a la derecha que abre su página.

El **Resumen** es lo primero que ve un administrador. El número rojo de la barra lateral cuenta los avisos que necesitan atención (secreto de Entra ID a punto de caducar, carpetas que no existen, copias automáticas que no se hacen, problemas de red…), y una línea encima de cada vista dice cuáles son; sin ninguno, si queda alguna sugerencia para cuando tengas un rato. Qué significa cada aviso y qué hacer está en [Avisos del Resumen](../referencia/avisos.md). Tiene **seis vistas**, que se eligen arriba; la que eliges se recuerda:

- **Por zonas** (la predeterminada): una tarjeta por zona con su estado (*En orden*, *Por revisar* si alguna de sus páginas lleva un punto rojo o ámbar en el menú, *Atención* si algo es urgente), lo que más se hace y la actividad reciente. Cada línea de una tarjeta lleva a su página, y las que hay que mirar tienen un punto rojo o ámbar; al pasar el ratón, algunas dan más detalle.
    - *Personas*: cuántas hay y cuántas conectadas (han usado StorageWeb en los últimos 5 minutos), los grupos, las [cuentas de servicio](personas/sesiones.md), los tokens de API que su dueño aún no ha recogido y las cuentas desactivadas.
    - *Acceso*: las tres cuotas más llenas, las carpetas compartidas, los enlaces activos (cuántos caducan esta semana y cuántos no piden contraseña), lo subido hoy y las descargas de hoy.
    - *Seguridad*: las comprobaciones en orden, los intentos fallidos, las IPs bloqueadas, la verificación en dos pasos, las vulnerabilidades, la credencial que antes hay que cambiar, los tokens de API y lo que hay por revisar en [Integridad](seguridad/integridad.md).
    - *Sistema*: el espacio libre del servidor, la última copia y la próxima, las tareas por revisar, los servicios cerrados, si llegan las notificaciones, la papelera y el [índice de búsqueda](sistema/buscador.md#ahora).
    - *Actividad reciente*: en frases («ana subió Proyectos/plan.pdf»). Lo que una persona repite en la misma carpeta en pocos minutos va en una línea («ana subió 14 archivos en Obras»), y lo hecho con un token de API dice con cuál.
- **Pendientes**: cada aviso como algo por hacer, en tres listas: *Ahora* (lo urgente), *Pronto* y *Cuando tengas tiempo*. Cada uno dice de qué zona es y lleva su botón. Lo que no es urgente se puede **posponer** 1, 7 o 30 días: deja de salir para ti (en el número de la barra lateral también) hasta entonces, no para los demás administradores. Al lado, lo que va en segundo plano (el programador, los trabajos en curso, la próxima copia y las tareas por revisar) y lo pospuesto, que se puede volver a enseñar.
- **Tendencias**: la actividad de los últimos 7 o 30 días, sacada de la auditoría y comparada con los días anteriores, si la auditoría llega hasta ellos: los inicios de sesión, lo subido, las descargas (abrir un archivo en el visor no cuenta), las visitas a los enlaces, los intentos fallidos y el espacio usado en el servidor. Se ve de dos maneras, y se recuerda la que eliges:
    - *Una gráfica*: al elegir una cifra, su gráfica en grande, con los días anteriores encima, a rayas.
    - *Todas*: las seis cifras a la vez, cada una con su gráfica.

    Debajo, quién más trabaja con archivos y desde dónde (la web, WebDAV, VS Code, la API o un enlace).
- **Espacio**: dónde están los archivos, cuánto ocupan y cuánto sitio queda. Se ve de tres maneras, y se recuerda la que eliges:
    - *Dónde se guarda*: los discos del servidor que usa StorageWeb y cada [ubicación](sistema/ubicaciones.md), con lo que les queda; cómo crece lo usado en el servidor, las carpetas personales que más ocupan, las cuotas de más llena a menos, las copias de seguridad, la papelera y lo compartido con enlaces.
    - *Cuánto queda*: para cuántos días hay sitio en el servidor si sigue creciendo como la última semana, con la fecha en que se llenaría, y qué se podría eliminar: duplicados, papelera y copias de hace más de 30 días.
    - *Qué lo ocupa*: cómo se reparte el disco del servidor entre las carpetas compartidas, las personales, las copias, los datos de StorageWeb, la papelera y todo lo demás, y las carpetas que más ocupan, estén donde estén.

    Lo que ocupa cada carpeta y el historial los anota una vez al día la tarea [*Espacio del almacenamiento*](sistema/mantenimiento.md): hasta su primera ejecución, esas partes dicen que aún no hay nada medido. A recorrer el disco del servidor dedica como mucho un minuto; si no le da tiempo a todo, lo dice.
- **Seguridad**: qué falta de la lista de comprobación de [*Estado de la seguridad*](seguridad/estado.md), con un botón para cada cosa, y cuatro tarjetas con su estado: los inicios de sesión (los fallidos, las IPs bloqueadas y las sesiones abiertas), las cuentas (la verificación en dos pasos y las contraseñas), los programas (los tokens de API y WebDAV) y la monitorización ([Integridad](seguridad/integridad.md), las vulnerabilidades, la auditoría y el índice de búsqueda).
- **Funciones**: todo lo que se puede encender y apagar entero, por zonas y con su **interruptor**: los métodos de inicio de sesión, los enlaces, las carpetas personales, los tokens de API, WebDAV, la papelera, la vista previa, las notificaciones… Se aplica al momento, con la misma comprobación que en su página de ajustes (*Ajustes* lleva a ella). Al apagar algo, antes pregunta y dice qué deja de funcionar. Lo que no se puede cambiar lleva un **candado** y dice por qué: lo fija `config.json` o el entorno, necesita otra función o es el método con el que entras tú.

Arriba, en todas menos *Pendientes*, una línea dice cuántos avisos necesitan atención y cuál es el más urgente. La página **se pone al día sola** (cada `storage.live_seconds` mientras está a la vista; *Tendencias*, como mucho cada minuto), también el número de la barra lateral.

**Los puntos del menú de la zona** salen de esos mismos avisos: una página lleva un **punto rojo** si tiene alguno
que necesita atención y un **punto ámbar** si hay algo que hacer en ella sin prisa (un aviso informativo). Así
coinciden con lo que la propia página enseña en su banda o en el punto de sus pestañas: lo que pone una página en
rojo es un aviso; lo que la pone en naranja, un informativo con punto. Algunos ejemplos:

- **Rojo**: una ubicación que no conecta en su última prueba, una credencial que no entra donde se usa, una carpeta
  del disco del servidor fuera de las permitidas, un disco del servidor con el 90 % o más usado, una carpeta que pasa de
  su cuota, un método de inicio de sesión encendido que no funciona aquí, un componente
  que falta o el esquema de la base de datos atrasado.
- **Ámbar**: sin dirección pública, el disco del servidor sin carpetas permitidas, la papelera que solo ven los
  administradores, el bloqueo automático apagado, bloqueos por revisar o cuentas bloqueadas, los avisos de bloqueos
  sin canal, tareas de mantenimiento cuya última ejecución salió mal o el programador parado, métricas que nadie lee,
  contraseñas comunes sin comprobar, carpetas cerca de su cuota, miniaturas sin Pillow, cuentas que deben la verificación en dos pasos o lo que
  les falta a las aplicaciones y a VS Code.

Lo que se ve en dos páginas pone el punto en las dos (un servicio cerrado, en *Bloqueos* y en *Mantenimiento*; una
carpeta compartida que no existe, en *Carpetas compartidas*, *Archivos* y, si está en el disco, *Almacenamiento*).
Un aviso pospuesto deja de poner su punto para quien lo pospuso.

Las ubicaciones remotas no se consultan al abrir el Resumen: lo hace una vez al día la tarea [*Espacio del almacenamiento*](sistema/mantenimiento.md), que también guarda el historial del espacio usado. Los discos del servidor sí se miran al momento.

![El menú de la zona plegado: cada página con su icono y un nombre corto](../img/admin/menu-plegado.webp)

| Zona | Páginas de la aplicación | Documentación |
|---|---|---|
| **Personas** | Usuarios · Grupos · Sesiones y tokens | [Usuarios](personas/usuarios.md) · [Grupos](personas/grupos.md) · [Roles y permisos](personas/roles.md) · [Sesiones y tokens](personas/sesiones.md) · [PAM](personas/pam.md) · [Microsoft Entra ID](personas/entra-id.md) · [OpenID Connect](personas/oidc.md) · [SAML](personas/saml.md) · [LDAP](personas/ldap.md) |
| **Acceso** | Carpetas compartidas (Lista · Matriz) · Enlaces para compartir · Roles · Carpetas personales · Cuotas | [Carpetas compartidas](acceso/carpetas.md) · [Enlaces para compartir](acceso/enlaces.md) · [Roles y permisos](personas/roles.md) · [Carpetas personales](acceso/carpetas-personales.md) · [Cuotas](acceso/cuotas.md) |
| **Seguridad** | Estado de la seguridad · Vulnerabilidades · Integridad · Inicio de sesión · Contraseñas · Credenciales · Bloqueos · API y WebDAV · VS Code · Auditoría | [Estado](seguridad/estado.md) · [Inicio de sesión](seguridad/inicio-sesion.md) · [Contraseñas](seguridad/contrasenas.md) · [Verificación en dos pasos](seguridad/verificacion.md) · [Credenciales](seguridad/credenciales.md) · [Intentos fallidos y bloqueo de IPs](seguridad/intentos.md) · [API y WebDAV](seguridad/aplicaciones.md) · [VS Code](seguridad/vscode.md) · [Secretos guardados](seguridad/secretos.md) · [Auditoría y SIEM](seguridad/auditoria.md) · [Vulnerabilidades](seguridad/vulnerabilidades.md) · [Integridad](seguridad/integridad.md) |
| **Sistema** | General · Apariencia · Red y HTTPS · Almacenamiento · Archivos · Buscador · Papelera · Vista previa · Copias de seguridad · Mantenimiento · Monitorización · Notificaciones · Información | [General](sistema/general.md) · [Apariencia](sistema/apariencia.md) · [Red y HTTPS](../instalacion/https.md) · [Almacenamiento y ubicaciones](sistema/ubicaciones.md) · [El disco del servidor](sistema/ubicaciones.md#el-disco-del-servidor) · [Archivos](sistema/archivos.md) · [Buscador](sistema/buscador.md) · [Papelera](sistema/papelera.md) · [Vista previa](sistema/vista-previa.md) · [Copias de seguridad](sistema/copias.md) · [Mantenimiento](sistema/mantenimiento.md) · [Monitorización](sistema/monitorizacion.md) · [Notificaciones](sistema/notificaciones.md) · [Información](../instalacion/configuracion.md) |

La instalación, `config.json` y HTTPS están en [Instalación](../instalacion/index.md); ponerlo en producción y resolver problemas, en [Operación](../operacion/produccion.md).

**Ajustes bloqueados:** lo que está en `config.json` o en una variable de entorno no se cambia desde la web. En el menú de cada zona, junto a la página, un candado dice cuántos ajustes suyos están así; arriba de la página, la lista de esos ajustes (con su variable de entorno o `config.json`) enlaza a cada uno, y el campo sale desactivado, con una raya gris discontinua a la izquierda y un candado que dice de dónde sale.

**Ajustes cambiados:** un campo con un valor distinto del predeterminado lleva una **raya de color a la izquierda** (al pasar el ratón dice cuál es el predeterminado) y, al final de la línea de su título, **↺** para volver al predeterminado: el campo lo toma al momento y se aplica al guardar, como cualquier cambio (*Descartar* lo deshace). Un secreto guardado lleva una papelera en su lugar, que pregunta antes de borrarlo.

**Qué es cada ajuste (ⓘ):** todos los campos llevan **ⓘ** al final de la línea de su título. Abre una ficha con:

- lo que hace (el mismo texto que la [referencia de configuración](../referencia/configuracion.md)) y su ruta (`preview.max_mb`), para copiarla;
- el valor de ahora, el predeterminado, de qué tipo es, qué valores admite (las opciones de un desplegable o los límites de un número) y en qué página está;
- **cómo fijarlo fuera de la web**, en pestañas *config.json*, *Variable de entorno* y *Docker Compose*, con el valor de ahora ya puesto y *Copiar*. Si ya lo fija `config.json` o el entorno, dice cuál y cómo volver a cambiarlo desde la web. Un secreto nunca se enseña: dice cómo cifrarlo con `storageweb secret-encrypt`.

La ficha sale en una ventana centrada; el botón de su cabecera la pasa a un **panel a la derecha**, que se queda abierto al pulsar ⓘ en otro campo. El navegador recuerda cuál prefieres.

**El interruptor de la página:** las páginas de una función que se puede apagar entera (*Enlaces para compartir*, *Carpetas personales*, *Papelera*, *Vista previa* y *Monitorización*) lo llevan en la cabecera, junto a *Ayuda*. Apagado, los demás ajustes de la página salen atenuados y no se pueden cambiar, pero se conservan para cuando se vuelva a encender. Se aplica con *Guardar*, como cualquier ajuste. En el menú de la zona, una página apagada sale en gris con el símbolo de apagado.

**Ajustes sí/no:** se ven como filas con un interruptor, juntas en una lista: el texto y su explicación a la izquierda; ⓘ, ↺ y el interruptor a la derecha. Si uno depende de otro (en *Integridad*, cuántos archivos son muchos necesita el aviso de cambios en masa), con el otro apagado sale atenuado, dice por qué y no se puede cambiar.

En una misma página puede haber ajustes y acciones:

- **Los ajustes se aplican al guardar.** La barra de guardar aparece al cambiar algo y dice cuántos cambios hay; el navegador avisa si sales sin guardar. Si un valor no es válido, el error sale junto al campo y no se guarda nada.
- **Las acciones se aplican al momento** (cerrar sesiones, bloquear una IP, crear una copia, ejecutar una tarea de mantenimiento, descargar la lista de contraseñas comunes…), sin recargar la página: responden con un aviso o, si tardan, con una ventana de progreso.
- Las páginas que solo enseñan llevan **Solo lectura** junto al título: *Estado de la seguridad* e *Información*.

Cada página de ajustes tiene su dirección (`/admin/settings/auth`, `/admin/settings/blocking`…).

![El Resumen en la vista Por zonas: la línea de lo que necesita atención, una tarjeta por zona con su estado, tareas frecuentes y la actividad reciente en frases](../img/admin/resumen.webp)

![El Resumen en la vista Funciones: lo que se puede encender y apagar, por zonas, cada función con su interruptor y el enlace a sus ajustes](../img/admin/resumen-funciones.webp)

## Buscador

**Ctrl+K** (o la tecla `/`) abre el buscador desde cualquier página. Encuentra páginas, ajustes, acciones frecuentes, usuarios, grupos y carpetas compartidas, sin distinguir mayúsculas ni tildes. Un ajuste lleva a su página, abre la pestaña que lo contiene y resalta el campo. Sin JavaScript, el cuadro del Resumen lleva a una página de resultados (`/admin/search?q=…`).

![El buscador (Ctrl+K) con los ajustes de cuotas](../img/admin/buscador.webp)
