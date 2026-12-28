"""La clave que firma las sesiones (``secret_key``: su forma, crearla si falta) y tapar los secretos de unos ajustes para
enseñarlos (``mask_secrets``).
"""
from __future__ import annotations

from pathlib import Path
import secrets

from ...fsutil import write_private
from ...i18n import _
from ..errors import ConfigError


def is_encrypted(value: str) -> bool:
    """Un secreto aún cifrado (``enc:v1:…``): no se valida su forma."""
    return value.startswith("enc:v1:")


def _all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _all_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _all_strings(item)


MIN_SECRET_KEY_CHARS = 32   # caracteres: con una clave corta se podrían adivinar y falsificar las cookies de sesión


def _check_secret_key(key, where: str) -> None:
    """:class:`ConfigError` si ``key`` (no vacía) es demasiado corta para firmar las cookies de sesión."""
    if key and len(str(key)) < MIN_SECRET_KEY_CHARS:
        raise ConfigError(_("%(where)s: the secret key must have at least %(num)s characters (leave it empty and "
                            "one is generated).", where=where, num=MIN_SECRET_KEY_CHARS), "secret_key")


def ensure_secret_key(cfg: dict) -> str:
    """La clave con la que se firman las sesiones: la de la configuración, la de ``<data_dir>/secret_key`` o una
    nueva, que se guarda ahí con permisos solo para el servicio. ``ConfigError`` si la guardada no vale."""
    if cfg.get("secret_key"):
        return cfg["secret_key"]
    data_dir = Path(cfg["data_dir"])
    data_dir.mkdir(parents=True, exist_ok=True)
    key_file = data_dir / "secret_key"
    if key_file.exists():
        key = key_file.read_text(encoding="utf-8").strip()
        _check_secret_key(key, str(key_file))
        return key
    key = secrets.token_hex(32)
    write_private(key_file, key)
    return key


def mask_secrets(cfg: dict, mask: str = "********") -> dict:
    """Copia de ``cfg`` con los secretos (campos y opciones de ubicaciones) tapados con ``mask``: para enseñarla o
    exportarla. Los vacíos se quedan vacíos (así se sigue viendo si hay uno guardado)."""
    from ..secretbox import _map  # noqa: PLC0415 (secretbox importa de aquí)
    return _map(cfg, lambda _value: mask)
