"""Leer la configuración: dónde está config.json, leerlo, cargarla entera (las capas combinadas y validadas) y las
capas con los secretos descifrados (para la ⓘ de cada campo y la CLI).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from ...i18n import _
from ..env import env_config
from ..errors import ConfigError
from .combine import normalize
from .secret_keys import _all_strings


def default_config_path() -> Path:
    """Dónde está ``config.json`` si no se dice: ``STORAGEWEB_CONFIG``; en Linux, ``/etc/storageweb/config.json`` si
    existe; y si no, ``config/config.json`` de la carpeta actual. Puede no existir."""
    env = os.environ.get("STORAGEWEB_CONFIG")
    if env:
        return Path(env)
    if sys.platform != "win32":
        system = Path("/etc/storageweb/config.json")
        if system.exists():
            return system
    return Path.cwd() / "config" / "config.json"


def read_config_file(path: str | os.PathLike | None = None) -> tuple[dict, Path]:
    """``(contenido, ruta)`` de ``config.json``, tal cual está escrito. Si no existe, contenido vacío: se arranca con
    lo predeterminado. ``ConfigError`` si no es JSON o no es un objeto."""
    config_path = Path(path) if path else default_config_path()
    data: dict = {}
    if config_path.exists():
        try:
            with open(config_path, encoding="utf-8") as fh:
                data = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ConfigError(_("Invalid JSON in %(path)s: %(error)s", path=config_path, error=exc)) from exc
        if not isinstance(data, dict):
            raise ConfigError(_("%(path)s must contain a JSON object", path=config_path))
    return data, config_path


def load_config(path: str | os.PathLike | None = None, overrides: dict | None = None, environ=None) -> dict:
    """Configuración efectiva: config.json + variables de entorno (+ ajustes web si se pasan). Los secretos
    cifrados (``enc:v1:…``) se descifran con la clave de ``secretbox`` si la hay."""
    file_cfg, config_path, env_cfg, _key = decrypted_layers(path, environ)
    return normalize(file_cfg, config_path, overrides, env_cfg)


def decrypted_layers(path=None, environ=None, *, create_key: bool = False, always_key: bool = False):
    """config.json y el entorno con sus secretos cifrados (``enc:v1:…``) ya descifrados:
    ``(file_cfg, ruta, env_cfg, clave)``. La clave de ``secretbox`` se lee solo si hay algo cifrado, salvo con
    ``always_key`` (el servidor la necesita para lo que guarde); con ``create_key`` se crea si no existe."""
    from .. import secretbox  # noqa: PLC0415 (secretbox importa de aquí)
    file_cfg, config_path = read_config_file(path)
    env_cfg = env_config(environ)
    key = None
    if always_key or any(secretbox.is_encrypted(v) for v in _all_strings((file_cfg, env_cfg))):
        data_dir = normalize(file_cfg, config_path, None, env_cfg)["data_dir"]
        key = secretbox.load_key(data_dir, environ, create=create_key)
        file_cfg = secretbox.decrypt_layer(key, file_cfg, "config.json")
        env_cfg = secretbox.decrypt_layer(key, env_cfg, "STORAGEWEB_*")
    return file_cfg, config_path, env_cfg, key
