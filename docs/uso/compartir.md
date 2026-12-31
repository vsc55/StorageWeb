# Compartir con un enlace

Un enlace da un archivo o una carpeta a alguien **sin cuenta**: abre la dirección en su navegador y descarga. También
sirve al revés: con un **buzón**, esa persona te envía archivos a ti.

Hace falta el permiso *Compartir con enlaces*, que da el administrador, y poder **descargar** de esa carpeta (o
**subir**, para un buzón).

## Crear un enlace

1. Elige un archivo o una carpeta en el explorador.
2. Pulsa **Compartir enlace**, en la barra de selección o en el panel de detalle.
3. Rellena lo que necesites y pulsa **Crear enlace**.
4. Copia la dirección y envíala. Si le has puesto contraseña, dásela **por otro medio**: quien intercepte el correo
   tendría las dos cosas.

![Compartir enlace: qué pueden hacer, cuándo caduca, contraseña y descargas](../img/uso/compartir.webp)

| Campo | Qué hace |
|---|---|
| **Qué pueden hacer** | *Ver y descargar* o, en una carpeta, *Solo subir (buzón)* |
| **Caduca** | De 1 día a 1 año, hasta donde deje el administrador. De forma predeterminada son 7 días, y 30 como mucho. *Nunca* solo sale si no hay un máximo |
| **Contraseña** | Opcional, de 8 caracteres o más. El administrador puede exigirla |
| **Límite de descargas** | Cuántas veces se puede descargar, de 1 a 100 000. Un buzón no lo tiene |
| **Mensaje** | Hasta 200 caracteres. Lo ve quien abre el enlace |

!!! warning "Un enlace vale para cualquiera que lo tenga"
    Quien recibe la dirección se la puede pasar a otra persona. Para algo delicado, pon contraseña, una caducidad corta
    y un límite de descargas. Si quieres que solo entre alguien concreto, necesita una cuenta: pídesela al administrador.

## Qué ve quien lo abre

Una página con lo compartido, quién lo comparte, tu mensaje y cuánto tiempo y cuántas descargas quedan, si tienen
límite. No necesita cuenta.

- **De un archivo:** *Descargar* y, si StorageWeb la tiene calculada, su **huella SHA-256**, para comprobar que lo
  descargado es el mismo archivo.
- **De una carpeta:** su contenido, con sus subcarpetas, y *Descargar todo (ZIP)*. Si tiene muchos elementos se ven los
  primeros; el ZIP los lleva todos.

Solo se puede descargar: la vista previa de StorageWeb es para quien tiene cuenta. El fondo y el texto los elige el
administrador ([Apariencia](../administracion/sistema/apariencia.md#enlaces-para-compartir)).

![Lo que ve quien abre el enlace de un archivo: de quién es, Descargar, el tiempo y las descargas que le quedan, el mensaje y la huella](../img/uso/enlace-archivo.webp)

![Lo que ve quien abre el enlace de una carpeta: quién la comparte, el contenido y Descargar todo](../img/uso/enlace.webp)

Con contraseña, la página la pide antes de enseñar lo compartido: solo se ve de quién es y cuánto le queda. La correcta vale **una hora** en ese navegador. Tras varios
fallos seguidos dice «Demasiados intentos fallidos. Espera unos minutos.».

### Cómo se cuentan las descargas

Cada archivo descargado cuenta **una**, y cada ZIP, también una. En una carpeta con límite 2, dos personas que se bajen
un archivo cada una lo agotan. Para una carpeta, pon un límite holgado o no pongas ninguno.

## Recibir archivos: el buzón

Con *Solo subir (buzón)*, quien abre el enlace envía archivos a tu carpeta.

- **No ve nada de lo que hay**, ni siquiera lo que acaba de subir.
- **Nunca sustituye nada**: si ya hay un `dni.pdf`, el suyo se guarda como `dni (1).pdf`.
- Lo que llega cuenta para la **cuota** de la carpeta. Si no cabe, no se guarda y se le dice.
- La página dice cuánto se puede enviar de una vez. Para algo más grande, que lo envíe en varias veces; si es un solo
  archivo, habla con el administrador.

Puedes recibir una notificación cada vez que llega algo: *Archivos recibidos en un buzón*, en
[*Mi perfil → Notificaciones*](cuenta.md#notificaciones). Hay un ejemplo entero en
[Recibir documentos de alguien de fuera](ejemplos.md#recibir-documentos-de-alguien-sin-cuenta).

## Tus enlaces

Están en dos sitios:

- **Mi perfil → Enlaces para compartir**: todos los tuyos, con el color de su estado. El icono de enlace enseña la
  dirección para copiarla y la **✕** lo revoca.
- **En el explorador**, la columna **Compartido** (se añade con *Columnas*) dice cuántos enlaces activos tiene cada
  cosa. Al pulsarla se abre la ventana de sus enlaces.

En esa ventana tienes las visitas y descargas de los últimos 14 días y tres pestañas: **Activos**, **Caducados** y
**Revocados**. Si a un enlace le quedan 7 días o menos, lleva una raya a la izquierda: amarilla y punteada, naranja y
discontinua con 5 o menos, y roja y continua con 2 o menos.

Al pulsar un enlace ves lo último que ha pasado: quién lo abrió, desde dónde, cada descarga y las contraseñas
equivocadas. Lo demás está en su **Actividad**, que se descarga en CSV.

## Cambiarlo, ampliarlo o revocarlo

| Quieres… | Haz esto | Qué pasa |
|---|---|---|
| Cambiar cuándo caduca, el límite, la contraseña o el mensaje | **Cambiar** | La dirección es la misma. La caducidad cuenta desde hoy |
| Que uno caducado vuelva a valer | **Ampliar** | Funciona otra vez, con la misma dirección |
| Que uno sin descargas vuelva a valer | **Cambiar** y sube el límite | Funciona otra vez |
| Enseñarlo en persona | **Código QR** | Se ve en pantalla y se puede descargar |
| Que deje de funcionar | **Revocar** | Deja de funcionar al momento y **no se puede deshacer**: habría que crear otro, con otra dirección |

Si alguien está descargando cuando lo revocas o caduca, la descarga se corta en medio minuto como mucho. Lo que ya se
haya descargado no se puede recuperar.

StorageWeb puede avisarte **dos días antes** de que uno caduque. Los que caducaron o revocaste salen de la lista a los
30 días, de forma predeterminada.

## Cuándo deja de funcionar

El enlace funciona con **tus permisos de ahora**, no con los que tenías al crearlo:

| Qué pasa | El enlace |
|---|---|
| Renombras o mueves lo compartido desde StorageWeb | Sigue funcionando |
| Lo cambias, también con Word o Excel desde la [unidad de red](unidad-de-red.md) | Sigue funcionando, y da lo último que se guardó |
| Lo eliminas | Queda **revocado**, aunque lo restaures después de la papelera |
| Pierdes el acceso a la carpeta o el permiso de compartir | Deja de funcionar mientras no lo tengas |
| El administrador desactiva tu cuenta | Deja de funcionar. Vuelve al activarla |
| El archivo queda [bloqueado](archivos.md#la-pantalla) para revisarlo | No se descarga hasta que lo revisen, y mientras tanto tampoco se puede compartir |

Quien lo abre ve «Este enlace no está disponible», **sin el motivo**: no se le dice si ha caducado, si lo has revocado o
si nunca existió. Tú sí lo ves, en *Mi perfil → Enlaces para compartir*. Con un archivo bloqueado, la página dice que no
está disponible ahora y da la referencia `Q423`.

## Más

- Qué puede decidir el administrador, y cómo se protegen: [Enlaces para compartir](../administracion/acceso/enlaces.md).
- Crearlos desde un programa: [la API](api.md#enlaces-para-compartir).
