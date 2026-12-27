# Sesiones y tokens de API

*Personas → Sesiones y tokens* enseña quién ha iniciado sesión y todos los tokens de API. Arriba, en una franja: cuántas sesiones hay, de cuántas personas, cuántas son de administradores y cuántos tokens; y **Cerrar todas menos la mía**. Tiene tres pestañas, que se ponen al día solas:

- **Ahora** (solo datos, del periodo que elijas): quién está conectado, los tokens de las cuentas de servicio con su último uso, cuántas sesiones se iniciaron y cuántos tokens se crearon, con qué navegador y la última actividad. *Por revisar* cuenta los tokens que nadie usa y los que caducan pronto.
- **Sesiones**: las abiertas. *Conectada ahora* es la que ha pedido algo en los últimos 5 minutos; de las demás se ve hace cuánto. Al pulsar un nombre se abre su ficha: con qué método inició sesión y si pasó la verificación en dos pasos (mientras la auditoría guarde esa entrada), cuándo terminará y por qué, y las otras sesiones de esa persona.
- **Tokens**: los de API, con el filtro de para qué son (programas, VS Code o unidad de red). Al pulsar uno se abre su ficha: desde qué direcciones se usa, todo lo que hizo en los últimos 30 días, las carpetas que más toca, cuándo se creó o se rotó y lo último que hizo, junto: «Subió 12 archivos en…» y sus nombres. Solo salen los que valen; con **Mostrar revocados y caducados** salen también [los que terminaron](#el-historico-de-los-tokens).

*Sesiones* y *Tokens* se ven seguidas o **por persona**, y tienen buscador.

![Personas → Sesiones y tokens → Ahora: quién está conectado, las sesiones iniciadas y la última actividad](../../img/admin/sesiones-ahora.webp)

## Cerrar sesiones y revocar tokens

- En *Sesiones* puedes cerrar una, las que marques, todas las de una persona o las que nadie usa desde hace más de un tiempo (cada opción dice cuántas son). La tuya nunca entra en las que se cierran juntas: se cierra con *Salir*. Desde el servidor: `storageweb-admin sessions-close <usuario>` o `--all`.
- En *Tokens*, *Revocar* hace que el token deje de valer al momento y para siempre. Puedes escribir el **motivo** (hasta 500 caracteres): se guarda en el histórico y, aparte, en la auditoría. Su dueño también lo ve, en *Mi perfil → Tokens de API*.

![Personas → Sesiones y tokens → Sesiones: las abiertas, con la ficha de una](../../img/admin/sesiones.webp)

![Personas → Sesiones y tokens → Tokens: los de API, por persona](../../img/admin/sesiones-tokens.webp)

## Dar un token

**Nuevo token**, en *Tokens*, da un token sin que cada persona tenga que crear el suyo. También está en la pestaña *Seguridad* de la ficha de un usuario. Eliges el nombre, el alcance (lectura o lectura y escritura), para quién es y, a la derecha, cuándo caduca: cada plazo dice hasta qué día vale.

![Personas → Sesiones y tokens → Tokens → Nuevo token: para una persona o para una cuenta de servicio](../../img/admin/sesiones-nuevo-token.webp)

### Para una persona

Preparas el token y su dueño lo **recoge**: le sale un aviso en su *Inicio* y en *Mi perfil → Tokens de API*, y le llega una notificación si las tiene activadas. El secreto se genera en ese momento y solo lo ve esa persona; tú no lo ves nunca.

- Tiene **7 días** para recogerlo. Mientras tanto sale arriba, en *Por recoger*, y puedes **retirarlo**. Pasado el plazo se retira solo.
- Su dueño también puede decir que no lo quiere.
- Puedes dejarle un mensaje (hasta 500 caracteres) y [fijar la caducidad](#cambiar-la-caducidad-de-un-token).
- Si al recogerlo la política ha cambiado (los tokens están desactivados o `security.api_token_max_days` es más corto), se aplica la de ahora.

### Para una cuenta de servicio

Una **cuenta de servicio** es la de un programa o un aparato: «Copias nocturnas», «Escáner de la oficina». No tiene contraseña y no puede iniciar sesión en la web: solo funciona con sus tokens. Así, lo que hace sale en la auditoría con su nombre y no con el de una persona, y sigue funcionando si esa persona se va.

La cuenta es el programa; el token, su llave. Una cuenta puede tener varios tokens, uno por aparato («NAS del despacho», «Servidor de la oficina»): si uno se filtra, revocas ese y los demás siguen funcionando.

- La creas en la misma ventana, con *Cuenta de servicio nueva…*, o eliges una que ya exista. Si todavía no hay ninguna, se crea con el primer token.
- Su nombre de usuario sale del nombre que le pones («Copias nocturnas» → `copias-nocturnas`) y **no se puede repetir**: es el mismo para personas y cuentas de servicio. Una persona con ese usuario no se podría dar de alta ni entrar por primera vez con su proveedor.
- El **secreto lo ves tú, una sola vez**, al crear el token. Cópialo antes de cerrar la ventana.
- Llega a donde le den su rol y sus grupos, como cualquier usuario: añádela al grupo que tenga la carpeta que necesita.
- No puede ser de administración: ni el rol Administrador, ni su grupo, ni un token de administración.
- Está en *Personas → Usuarios* con el origen *Cuenta de servicio*. Al desactivarla dejan de funcionar todos sus tokens.

Desde la API: `POST /api/v1/admin/tokens`, y `GET` y `DELETE` en `/api/v1/admin/tokens/offers` para los que están por recoger. En la auditoría quedan `api_token_offered`, `api_token_offer_withdrawn` y `api_token_created`.

## Desactivar un token un tiempo

En la flecha de al lado del reloj, **Desactivar** deja un token en pausa: no vale, pero no se pierde. Sigue en la lista, como *Desactivado* y con quién lo hizo, cuándo y el motivo. **Activar**, en el mismo sitio, hace que vuelva a valer con el **mismo secreto**: no hay que cambiar nada en el programa que lo usa. Las dos preguntan el motivo, que es opcional y queda en la auditoría y en el historial del token.

- Es inmediato: también corta una descarga en marcha. El programa recibe `401` con `X-StorageWeb-Reason: token_disabled`, la extensión de VS Code lo dice tal cual, y sus reintentos no cuentan para bloquear la IP.
- Su fecha de caducidad no se mueve: si llega mientras está en pausa, caduca.
- Su dueño lo ve en *Mi perfil → Tokens de API*. No puede activarlo ni rotarlo, pero sí revocarlo o, si la política lo permite, crear otro. Para cortarle el paso del todo, [desactiva la cuenta](usuarios.md#desactivar-en-lugar-de-eliminar).
- No sale en los avisos de tokens sin usar ni en los que caducan pronto.
- Desde la API: `PATCH /api/v1/admin/tokens/{id}` con `{"enabled": false}`. En la auditoría, `api_token_disabled` y `api_token_enabled`.

## Cambiar la caducidad de un token

El reloj de cada fila de *Tokens* cambia cuándo caduca: dentro de 30, 90 o 365 días, en una fecha (vale hasta que acaba ese día) o nunca. El secreto es el mismo, así que quien lo usa no nota nada.

En la flecha de al lado, **Ampliar** lo hace sin abrir la ventana: suma 30, 90 o 365 días a la fecha que ya tiene, y cada opción dice hasta qué día valdría. La última, **Nunca**, le quita la caducidad. Si el token no caduca nunca, son para **ponerle caducidad**: 30, 90 o 365 días desde hoy. No salen las que `security.api_token_max_days` no permite.

- **Su dueño no puede cambiarla**: normalmente, al **rotar** un token el plazo empieza otra vez; con esto, se queda la fecha que pusiste. En *Mi perfil* sale «fijada por un administrador» y en esta lista, un candado. Su dueño sí puede revocarlo y, si la política lo permite, crear otro: para limitar todos, usa `security.api_token_max_days`.
- Nunca pasa de lo que permite `security.api_token_max_days`, contado desde que se creó el token (los de administración, 30 días). La ventana dice hasta qué día puedes llegar.
- Solo se puede con los que valen: uno caducado o revocado no vuelve.
- El motivo, si lo escribes, queda en la auditoría (`api_token_expiry_changed`) y en la ficha del token. Su dueño ve el cambio en *Mi perfil → Mi actividad*.

## El histórico de los tokens

Un token que deja de valer no se borra: se queda en el histórico, con su fila en violeta si se revocó o en rojo si caducó, y sin nada que revocar. Su ficha dice **cuándo** terminó, **por qué** y lo que hizo mientras valía:

| Cómo terminó | Quién lo apunta |
|---|---|
| Lo revocó su dueño o un administrador, con su motivo si lo escribió | Quien lo revocó |
| Caducó, por su fecha o por `security.api_token_max_days` | El servidor (`api_token_expired`) |
| Se sustituyó: al rotarlo, o al volver a conectarse la aplicación | El servidor |
| Se eliminó la cuenta de su dueño | El servidor; conserva el nombre de la cuenta |

- Un token terminado **no vuelve a valer**: no se puede rotar ni recuperar, tampoco si después subes `security.api_token_max_days`.
- Desactivar una cuenta no revoca sus tokens: no entran mientras está desactivada y vuelven a valer al activarla.
- Las cifras de la página, el *Resumen* y los avisos cuentan solo los que valen.
- Se guardan `security.api_token_keep_days` días desde que terminaron (365; 0 = siempre), en [*Sistema → Mantenimiento → Cuánto se guarda*](../sistema/mantenimiento.md#cuanto-se-guarda). La auditoría tiene su propia copia del motivo y su propio plazo.

## Cómo funcionan

- Cada usuario ve las suyas en *Mi perfil → Seguridad* y puede cerrar las demás. Cambiar la contraseña cierra las otras sesiones.
- Cada persona crea los suyos en *Mi perfil → Tokens de API*, y un administrador puede [darlos](#dar-un-token). Cada token tiene un **alcance**: *solo lectura* (listar y descargar), *lectura y escritura* (además, lo que permita su rol: subir, crear, renombrar, eliminar, enlaces, papelera) o *administración* (la API de administración; solo para administradores, con `security.admin_tokens_enabled`, y 30 días como mucho). Ninguno sirve para entrar en la web ni para cambiar el perfil. Se desactivan para todos con `security.api_tokens_enabled = false` (también se desactiva entonces *conectar aplicaciones desde el navegador*, `/connect`, con el que la extensión de VS Code consigue su token). Cada aplicación conectada así deja en la auditoría `app_authorized` y `api_token_created`. Con `security.api_token_max_days` (*Seguridad → [API y WebDAV](../seguridad/aplicaciones.md)*) los tokens duran como mucho esos días: no se pueden crear sin caducidad ni más largos, al rotarlos o conectar una aplicación se recortan, y los que ya existían dejan de valer al cumplir ese tiempo desde que se crearon. El *Resumen* avisa de los tokens que siguen valiendo pero nadie usa desde hace más de 90 días: es mejor revocarlos. Cada usuario puede **rotar** sus tokens (secreto nuevo, el anterior deja de valer; `api_token_rotated`); el administrador puede cambiar su caducidad y revocarlos, pero nunca ve el secreto del token de una persona.

Lo que puede hacer un programa con un token, con ejemplos, en [Programas y scripts (API)](../../uso/api.md); cada operación, en la [referencia de la API](../../referencia/api.md).

```bash
TOKEN=sw_…
API=https://files.midominio.com/api/v1
curl -H "Authorization: Bearer $TOKEN" "$API/files/home/"                       # la carpeta, en JSON
curl -H "Authorization: Bearer $TOKEN" -o informe.pdf "$API/content/home/informe.pdf"
curl -H "Authorization: Bearer $TOKEN" -F files=@informe.pdf "$API/files/home/"  # alcance de escritura
```
