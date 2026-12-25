"""Lo que comparten las herramientas de desarrollo: el blueprint (``/_dev/…``, solo desde el propio equipo), los
límites y el estado en memoria (las últimas peticiones, la bandeja de correo, lo instalado para deshacerlo).
"""
from __future__ import annotations

from collections import deque
import itertools
from pathlib import Path
import threading

from flask import Blueprint, g, has_request_context, jsonify, request


REQUESTS_KEPT = 60                    # peticiones que se recuerdan


MAX_SQL = 400                # consultas que se apuntan por petición


SLOW_SQL_MS = 20             # una consulta lenta


REPEATED = 3                 # la misma consulta tantas veces: repetida


SECRET_KEYS = {"session_id"}       # el identificador de la sesión (cerrarla es borrar su fila: quien lo tenga, la usa)


# Lo que se tapa en el panel, por las palabras del nombre de la clave (enteras: «mfa_proof», «csrf_token»,
# «new_secret:entra»), a cualquier nivel. «key» sola no (es el identificador de algo: la clave de una comprobación);
# con otra palabra que la hace secreta, sí («api_key», «secret_key», «secretsKey»)
SECRET_WORDS = {"csrf", "token", "tokens", "secret", "secrets", "password", "passwd", "pwd", "code", "nonce",
                "verifier", "state", "proof", "otp", "cookie", "credential", "credentials", "hash", "challenge"}


KEY_OWNERS = {"api", "private", "access", "encryption", "signing", "client", "session", "auth"}


# Las consultas a estas tablas llevan en sus parámetros el identificador de una sesión: se tapan en el panel
MASKED_TABLES = ("sessions",)


PACKAGE = Path(__file__).resolve().parents[2]          # src/storageweb (este archivo está en web/devtools/)


OUTBOX_KEPT = 50


CONSOLE_ROWS = 200           # la consola SQL: filas que devuelve


CONSOLE_SECONDS = 3          # … y lo que puede tardar


PROFILE_ROWS = 40            # el perfil: funciones de StorageWeb (y otras tantas del resto)


CONTEXT_KEYS_SHOWN = 80            # el contexto de una plantilla: variables que se enseñan


JSON_ITEMS = 60              # un valor con forma (sesión, contexto): elementos por nivel…


JSON_DEPTH = 5               # … y niveles


UNMASK_SECONDS = 15 * 60     # ver lo tapado: lo que dura el desbloqueo


UNLOCK_TRIES = 5             # códigos mal escritos seguidos antes de esperar…


UNLOCK_WAIT_SECONDS = 60             # … tantos segundos


_recent: deque = deque(maxlen=REQUESTS_KEPT)


_outbox: deque = deque(maxlen=OUTBOX_KEPT)


_ids = itertools.count(1)


_lock = threading.Lock()


_state = {"capture": True, "delay_ms": 0, "status": 0, "times": 0}


_installed: dict = {}         # lo que se cambió al instalar, para deshacerlo (uninstall, los tests)


# Vulnerabilidades simuladas: ``on`` las pone en cada comprobación; ``saved``, el último resultado real antes de
# ponérselas a mano (para quitarlas)
_adv_sim: dict = {"on": False, "saved": None}


_profiling = threading.Lock()  # un perfil a la vez (el perfilador de Python es uno por proceso)


# Ver lo tapado: el código que se escribe en la terminal al arrancar (quien lo lee está delante del servidor)
_unlock = {"code": "", "fails": 0, "until": 0.0}


bp = Blueprint("devtools", __name__)


def _notes() -> dict | None:
    return g.get("sw_dev") if has_request_context() else None


@bp.before_request
def _only_here():
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return jsonify(error="solo desde el propio equipo"), 403
    return None
