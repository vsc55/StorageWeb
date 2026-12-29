"""Verificación en dos pasos (app de códigos TOTP y passkeys): alta, comprobación, códigos de recuperación y
política. Sin Flask.

Basado en el de ServiceSentry (mismo autor). Las piezas:

* :mod:`.totp`: la aritmética del RFC 6238; :mod:`.qr`: el código QR, escrito aquí (ISO/IEC 18004).
* :mod:`.webauthn` (con :mod:`.cbor` y :mod:`.cose`): las ceremonias de las passkeys.
* **qué** pasa (dar de alta, comprobar un código o una passkey, gastar uno de recuperación) y **a quién** se le pide,
  un módulo por tema: :mod:`.policy` (a quién), :mod:`.app` (la app de códigos), :mod:`.passkeys` (las passkeys y
  entrar solo con una) y :mod:`.recovery` (los códigos de recuperación y la baja); este, solo reexporta. Reciben una
  conexión y la clave de cifrado y devuelven datos: todo lo importante («un código vale una vez», «un código de
  recuperación se gasta», «un alta a medias no protege nada») se prueba sin aplicación ni navegador.

Las reglas de fondo:

* **Una cuenta puede tener la app de códigos, una o varias passkeys, o las dos**; cualquiera completa el segundo
  paso. Los códigos de recuperación son **de la cuenta**: sirven con cualquier factor, se generan con el primero y se
  borran con el último.
* **Un alta no da nada hasta que se demuestra.** Empezar la de la app guarda una fila sin confirmar, para dibujar el
  QR con la misma semilla que se comprobará; una passkey se guarda solo tras verificar su registro firmado.
* **Solo los métodos con contraseña** (cuentas locales, PAM). Quien entra con un proveedor SSO (Microsoft Entra ID)
  pasa por el segundo factor de ese proveedor; pedirle otro sería repetir lo mismo.
* **Una cuenta con factor lo usa siempre**, diga lo que diga la política: apagarla no puede dejar de pedir en silencio
  lo que alguien configuró. La política solo decide a quién se le **exige** tenerlo (y quien lo debe y no lo tiene lo
  configura al entrar, nunca se queda fuera).
* **La semilla se guarda cifrada** con la clave de cifrado (como los demás secretos), de los códigos de
  recuperación solo el hash y de las passkeys solo la clave pública.
* **Nada dice por qué falló.** Un código equivocado y uno ya gastado contestan igual; el porqué va a la auditoría.
"""
from __future__ import annotations
from .policy import (  # noqa: F401
    applies,
    enrolled,
    enrolled_ids,
    has_totp,
    needed,
    required,
    status,
    status_of,
)
from .app import (  # noqa: F401
    enroll_begin,
    enroll_confirm,
    pending_setup,
    verify,
)
from .passkeys import (  # noqa: F401
    assertion_options,
    CHALLENGE_SECONDS,
    clean_label,
    new_challenge,
    passkey_label,
    MAX_PASSKEY_LABEL_CHARS,
    passkey_owner,
    passkey_scope,
    PasskeyError,
    passwordless_allowed,
    passwordless_on,
    passwordless_options,
    register_passkey,
    registration_options,
    delete_passkey,
    rename_passkey,
    spend_challenge,
    verify_passkey,
    verify_passwordless,
)
from .recovery import (  # noqa: F401
    _new_recovery,
    disable,
    RECOVERY_COUNT,
    recovery_regenerate,
    delete_totp,
)
