"""Verificación en dos pasos en la web: el paso intermedio del inicio de sesión y la tarjeta de *Mi perfil*.

**Un inicio de sesión que debe el segundo factor no es una sesión.** No hay fila en ``sessions`` ni ``uid`` en la
cookie: solo una nota firmada (``mfa_pending``) con quién está a medio entrar, a dónde iba y hasta cuándo. Hasta que
el código (o la passkey) verifica, la petición es anónima por no tener sesión, y ninguna guarda tiene que acordarse de
nada. Al verificar se vuelve a leer la cuenta (entre la contraseña y el código pudo desactivarse) y se abre la sesión.

Los intentos fallidos cuentan en el mismo limitador que las contraseñas, y la contraseña correcta NO lo reinicia
mientras falte el código: si no, quien tenga la contraseña podría probar códigos sin fin volviendo a escribirla.

**Passkeys.** Las ceremonias van por JSON (``static/js/auth/passkeys.js`` las traduce a ``navigator.credentials``): el
servidor emite un challenge, lo guarda en la cookie firmada con su propósito, la cuenta y su caducidad, y lo gasta al
primer intento, valga o no: lo quita de la cookie y lo apunta como gastado en el servidor
(:func:`core.mfa.spend_challenge`), porque reenviar la cookie de antes devolvería el challenge. El RP ID y el origen salen de ``network.public_url`` (:func:`core.mfa.passkey_scope`),
nunca de la petición.

**Cambiar los factores pide demostrar que eres tú** (un código o una passkey), no solo la sesión: quien la tenga abierta
en un equipo ajeno no puede quitarlos, añadir su propia passkey ni llevarse códigos nuevos. La prueba vale 5 minutos
(``mfa_proof`` en la cookie) para no pedirla en cada botón.
"""
from __future__ import annotations

# Un módulo por parte, todas en el mismo blueprint ``mfa`` (las rutas se registran al importarlas):
# common (el blueprint y las piezas de las passkeys), login (el paso del código al entrar), passwordless (entrar solo
# con una passkey) y profile (Mi perfil)
from . import passwordless  # noqa: F401
from .common import HOLD_SECONDS, PROOF_SECONDS, bp, passkeys_available
from .login import hold
from .profile import proof_ok

__all__ = ["HOLD_SECONDS", "PROOF_SECONDS", "bp", "hold", "passkeys_available", "proof_ok"]
