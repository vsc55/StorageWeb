# Intentos fallidos y bloqueo de IPs

## Intentos fallidos

*Seguridad → Reglas de bloqueo*, pestaña *Inicios de sesión fallidos*. Cuentan las contraseñas equivocadas, los códigos de la verificación en dos pasos y las contraseñas de los enlaces; la unidad de red lleva su propia cuenta (una unidad mal configurada que reintenta sola no bloquea la web).

- **Por IP** (`security.max_login_failures`, 5 de serie): con esos fallos desde una misma dirección, queda bloqueada `security.lockout_minutes` (15 de serie) para cualquier cuenta.
- **Por cuenta** (`security.account_lockout_failures`, 20 de serie), desde cualquier IP: **no se bloquea a la primera**. Los primeros fallos no hacen esperar (`security.account_free_failures`, 2 de serie); desde el siguiente, cada uno obliga a esperar **el doble** que el anterior antes de poder intentarlo otra vez, empezando por 1 segundo, hasta la espera más larga (`security.account_max_wait_seconds`, 60 de serie), y al llegar al límite se bloquea `security.lockout_minutes`. Con los valores de serie:

    | Fallos de la cuenta | 1–2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 y siguientes | El límite (20) |
    |---|---|---|---|---|---|---|---|---|---|
    | Espera antes del siguiente intento | — | 1 s | 2 s | 4 s | 8 s | 16 s | 32 s | 1 min | Bloqueada 15 min |

    Lo que llega antes de tiempo se rechaza **sin mirar la contraseña** (ni la buena entra) y **no cuenta** como fallo: la persona ve *inténtalo de nuevo en N segundos* y en la auditoría queda `login_wait` (aviso). Acertar borra la cuenta de fallos. La espera no la hace el servidor (no deja un hilo parado): rechaza al momento.

!!! note "Por qué la cuenta espera en vez de bloquearse"
    Si una cuenta se bloquease a los 5 fallos, **cualquiera, desde cualquier sitio, podría dejar fuera a una persona** (por ejemplo, a un administrador) mandando 5 contraseñas malas a su nombre cada 15 minutos. Con las esperas, quien prueba contraseñas de una cuenta desde muchas IPs va como mucho a un intento por cada espera más larga (uno por minuto, de serie), y bloquearla a propósito le cuesta unos 12 minutos de intentos seguidos. Subir la espera más larga frena más a quien adivina; bajar el límite deja bloquearla antes. Desde una sola IP, el límite por IP lo para mucho antes.

El bloqueo está en memoria: un reinicio del servicio lo vacía. Si ves a todo el mundo bloqueado a la vez, mira [Solución de problemas](../../operacion/solucion-problemas.md).

## Bloqueo de IPs

*Seguridad → Reglas de bloqueo* e *IPs bloqueadas*:

- **Automático:** con `security.ipban_threshold` infracciones (contraseña errónea, CSRF no válido, token de API no válido) en `ipban_window_minutes`, la IP queda bloqueada `ipban_minutes` (0 = hasta que la quites). Las direcciones de loopback nunca se bloquean: sin `server.behind_proxy`, todo el tráfico de un proxy local llega como 127.0.0.1. Una IPv4 que llega como IPv6 (`::ffff:203.0.113.7`, un servidor que escucha en `::` con doble pila) cuenta como su IPv4: los bloqueos, la lista blanca, las redes permitidas y la auditoría la ven igual.
- **Manual:** bloquea una IP o una red CIDR, con duración. No puedes bloquear la dirección que estás usando.
- **Lista blanca:** redes que nunca se bloquean (la oficina, la VPN).
- **Rescate** si te bloqueas: `sudo storageweb-admin ip-unban --all` (o `ip-unban <ip>`); `ip-list` muestra las reglas.

![Seguridad → IPs bloqueadas: una red bloqueada y la lista blanca de la oficina](../../img/admin/ips.webp)
