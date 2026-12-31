# Preguntas frecuentes y mensajes

Los mensajes que puedes encontrarte al usar StorageWeb, qué significan y qué hacer. Busca el tuyo con Ctrl+F.

Si administras el servidor, lo que tiene que ver con él (no arranca, el proxy, los permisos del disco) está en
[Solución de problemas](../operacion/solucion-problemas.md).

## Lo que más se pregunta

**¿Quién ve mis archivos?**
: En *Mi carpeta*, solo tú desde la web. Quien administra el servidor tiene acceso a su disco. En una carpeta compartida,
  todas las personas que entran en ella.

**¿Se puede recuperar algo eliminado?**
: Sí, si esa carpeta tiene papelera: se guarda 30 días de forma predeterminada. Ver
  [Recuperar algo que eliminé](ejemplos.md#recuperar-algo-que-elimine).

**¿Se guardan las versiones anteriores de un archivo?**
: No. Al guardar en el editor o desde la unidad de red, la versión anterior se pierde. Al **subir** desde la web no se
  sustituye nada: el nuevo se guarda como `nombre (1).ext`.

**No veo un botón (Subir, Renombrar, Compartir enlace…).**
: Tu rol no tiene ese permiso, o la carpeta es de solo lectura. Pídeselo a un administrador.

**No veo una carpeta que otra persona sí ve.**
: No te han dado acceso. Dile a un administrador el nombre de la carpeta y quién la ve.

**Se ha cortado una subida grande. ¿Empiezo de cero?**
: No. Vuelve a soltar el **mismo archivo en la misma carpeta** y sigue donde iba. Lo que se deja a medias se borra tras
  24 horas sin moverse, de forma predeterminada.

**He perdido el móvil y no puedo pasar la verificación en dos pasos.**
: Usa uno de los códigos de recuperación que guardaste. Si no los tienes, pide a un administrador que te la quite.

## Iniciar sesión

| Mensaje | Por qué | Qué hacer |
|---|---|---|
| «Usuario o contraseña incorrectos.» | Uno de los dos no es correcto. No dice cuál, para no dar pistas | Revisa las mayúsculas y el usuario. Si tu organización usa Microsoft, prueba con su botón |
| «Demasiados intentos fallidos: inténtalo de nuevo en … segundos.» | Has fallado unas cuantas veces seguidas | Espera esos segundos |
| «Demasiados intentos fallidos. Espera unos minutos.» | Has seguido fallando | Espera un cuarto de hora, o pide a un administrador que quite el bloqueo |
| «Tu cuenta está desactivada.» | Un administrador la ha desactivado, o ya no estás en el directorio de tu organización | Habla con un administrador. Tus archivos siguen ahí |
| «Tu cuenta no está dada de alta en la aplicación.» | Tu cuenta de Microsoft (o de otro proveedor) es buena, pero aquí hay que darla de alta antes | Pide el alta a un administrador |
| «Ya existe una cuenta con ese nombre.» | Otra cuenta de StorageWeb, de otro origen, usa tu nombre de usuario | Díselo a un administrador: tiene que decidir cuál es la tuya |
| «La sesión de inicio ha caducado.» | Pasó demasiado tiempo entre pulsar el botón y volver del proveedor | Empieza otra vez desde la página de inicio de sesión |
| «El inicio de sesión esperó demasiado el código.» | Tardaste en escribir el código de la verificación | Inicia sesión otra vez y ten la aplicación abierta |
| «Tu sesión ha terminado. Vuelve a entrar.» | Caducó, la cerraste en otro equipo o un administrador la cerró | Entra otra vez: vuelves a la misma página |
| «Token CSRF no válido. Recarga la página e inténtalo de nuevo.» | La página llevaba abierta desde otra sesión | Recárgala y repite lo que hacías |
| «Tu dirección IP está bloqueada.» | Desde tu red ha habido muchos intentos fallidos, o la han bloqueado a mano | Habla con un administrador y dile desde dónde te conectas |

Para que no se repita: cambia la contraseña también en los programas que la guarden. Uno con la contraseña vieja lo sigue
intentando solo. Mejor aún, dales un [token](cuenta.md#sesiones-y-tokens-de-api).

## Subir y guardar

| Mensaje | Por qué | Qué hacer |
|---|---|---|
| «No hay cuota suficiente en «…»» | La carpeta llegaría a su límite. El mensaje dice cuánto queda y cuánto hace falta | [Haz sitio](ejemplos.md#hacer-sitio-cuando-se-llena-la-cuota) o pide más cuota |
| «El archivo supera el máximo permitido (… MB)» | Hay un tamaño máximo por archivo | Comprímelo o pártelo, o pide que lo suban |
| «No hay espacio suficiente en el servidor para este archivo» | Se está llenando el disco del servidor, no tu cuota | Avisa a un administrador |
| «La subida ya no existe; vuelve a empezar» | Estuvo parada demasiado tiempo y se borró | Sube el archivo otra vez |
| «Demasiadas subidas a medias: termina o cancela alguna antes.» | Tienes 20 a medias | Termínalas o descártalas con la pieza *Subidas a medias* de tu [Inicio](inicio.md#las-piezas) |
| «Ahora mismo hay demasiadas operaciones lentas», «El servidor está recibiendo demasiados archivos ahora mismo» o «Demasiado que guardar a la vez» | Mucha gente usa el servidor en este momento | Espera unos segundos y repítelo. Si pasa a menudo, dilo a un administrador |
| «Nombre de archivo no válido» o «Nombre reservado en Windows» | El nombre son solo puntos o espacios, o es uno que se guarda el sistema, como `CON` o `NUL`. Un carácter que no se admite (`:`, `?`, `*`…) no da error: se cambia por `_` | Cámbialo en tu equipo y vuelve a subirlo |
| «Este archivo no se puede editar aquí: es demasiado grande, no es texto o no está en UTF-8.» | El editor es solo para textos normales | Descárgalo, edítalo en tu equipo y súbelo |
| «Alguien cambió este archivo desde que lo abriste» | Otra persona guardó mientras escribías. Lo tuyo no se ha perdido | Compara las dos versiones antes de guardar: [cómo hacerlo](ejemplos.md#trabajar-varios-en-una-carpeta) |

## Abrir, mover y eliminar

| Mensaje | Por qué | Qué hacer |
|---|---|---|
| «No tienes permiso para: …» | Tu rol no deja hacer eso ahí | Pídeselo a un administrador, con el texto entero del mensaje |
| «Esta carpeta es de solo lectura.» | Se puede ver y descargar, nada más | Copia lo que necesites a *Mi carpeta* y trabaja allí |
| «Este archivo está en cuarentena» | Cambió fuera de StorageWeb y nadie lo puede abrir hasta que se revise | Pide a un administrador que lo revise en *Seguridad → Integridad* |
| «La carpeta configurada no existe en el servidor.» o «El servicio no tiene permisos para leer esta carpeta.» | Es un problema del servidor, no tuyo | Avisa a un administrador, con el nombre de la carpeta |
| «… está en uso por … hasta las …, desde la unidad de red.» | Esa persona lo tiene abierto con Word, Excel u otro programa | Espera a que lo cierre, o pídeselo. Si ya nadie lo tiene abierto: [qué hacer](unidad-de-red.md#que-se-puede-hacer) |
| «La ubicación … no responde» o «… está tardando demasiado en contestar» | La carpeta está en otro servidor, y ahora no contesta. No se ha borrado nada | Prueba en unos minutos. Si sigue, avisa a un administrador |
| «Ya existe un elemento con ese nombre.» | Hay otro igual en esa carpeta | Elige otro nombre |
| «… no se puede mover ni copiar dentro de sí misma.» | El destino está dentro de la carpeta que mueves | Elige otro destino |
| «… tiene dentro elementos ocultos para todos…» | Lleva archivos que el administrador oculta | **Copia** la carpeta en vez de moverla: los ocultos no se copian |
| «Ya tienes 3 trabajos en marcha: espera a que termine alguno.» | Es el máximo a la vez por persona | Espera, o cancela alguno en la línea de abajo a la izquierda |
| «Demasiados elementos a la vez (como mucho 10000).» | Has elegido demasiados | Hazlo en varias tandas, o elige la carpeta que los contiene |

### Restaurar de la papelera

| Mensaje | Por qué | Qué hacer |
|---|---|---|
| «… ya no está en la papelera.» | Ya se restauró, o se eliminó para siempre | Búscalo en su carpeta |
| «Ya hay un elemento llamado … ahí.» | Se creó otro con ese nombre después | Elige *Conservar los dos* o *Reemplazar* |
| «La carpeta … ya no está donde estaba cuando se eliminó esto» | El administrador cambió la carpeta compartida de sitio | *Restaurar en otra carpeta…* |
| «La carpeta … ya no existe y no puedes crear carpetas aquí» | Habría que volver a crearla y no tienes ese permiso | *Restaurar en otra carpeta…* |
| «No puedes subir archivos aquí, así que no se puede restaurar aquí.» | Restaurar es escribir en la carpeta | *Restaurar en otra carpeta…*, o pídeselo a un administrador |

## Enlaces para compartir

**Lo ve quien abre tu enlace:**

| Mensaje | Por qué | Qué hacer |
|---|---|---|
| «Este enlace no está disponible» | Ha caducado, se agotaron las descargas, se revocó, se eliminó lo compartido o la dirección está mal copiada | Míralo en *Mi perfil → Enlaces para compartir*: allí sí dice cuál es. [Cómo hacer que vuelva a valer](compartir.md#cambiarlo-ampliarlo-o-revocarlo) |
| «Este archivo no está disponible ahora», con la referencia `Q423` | El archivo está en cuarentena | Pide a un administrador que lo revise |
| «Contraseña incorrecta.» | No es la del enlace | Ponle otra con **Cambiar** y envíasela |

**Los ves tú al crearlo:**

| Mensaje | Por qué | Qué hacer |
|---|---|---|
| «No puedes compartir con enlaces en esta carpeta.» | Te falta el permiso *Compartir con enlaces* | Pídeselo a un administrador |
| «Los enlaces para compartir están apagados.» o «Los buzones están apagados.» | Lo ha decidido el administrador para todos | Pídele otra forma de enviarlo |
| «Los enlaces para compartir necesitan contraseña.» | El administrador la exige | Pon una de 8 caracteres o más |
| «Un enlace puede durar como mucho … días.» | Hay un máximo | Elige menos. Siempre puedes ampliarlo después |

## Tokens, unidad de red y programas

| Mensaje | Por qué | Qué hacer |
|---|---|---|
| Windows o el programa piden usuario y contraseña **una y otra vez** | Usas tu contraseña y no se admite, o el token no es correcto | Usa un token como contraseña. Ver [Unidad de red](unidad-de-red.md) |
| «Token de API no válido o caducado.» | Caducó, se revocó o está mal copiado | Míralo en *Mi perfil → Tokens de API*. Crea otro y ponlo en el programa |
| «Un administrador desactivó este token de API.» | Está en pausa | Pregunta a un administrador: el motivo sale en *Mi perfil → Tokens de API* |
| «Este token de API solo puede leer.» | Es de solo lectura y el programa quiere escribir | Crea uno de lectura y escritura |
| «Ya tienes … tokens, lo más que se permite» | Hay un máximo por persona | Revoca uno que no uses |
| «Solo se pueden crear tokens de lectura» | Lo ha decidido el administrador | Pídeselo si necesitas escribir |
| «WebDAV no está disponible desde esta dirección.» | La unidad de red solo vale desde ciertas redes | Conéctate desde la red de tu organización, o por su VPN |
| «WebDAV es de solo lectura.» | Lo ha decidido el administrador para todos | Sube los archivos desde la web |

¿Haces un programa? El motivo de cada error está en [Códigos de error](../referencia/codigos-de-error.md).

## Algo ha fallado y no está aquí

Con «Algo ha fallado» el problema es del servidor. Vuelve a probar en unos minutos. Si sigue, dile a un administrador:

- qué hacías y en qué carpeta;
- el **texto entero** del mensaje;
- la **hora** a la que pasó: con ella encuentra los detalles en el [registro](../operacion/registros.md).
