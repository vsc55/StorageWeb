"""A quién se le pide el segundo paso: solo a los métodos con contraseña (``applies``), a quién se le exige según
``security.mfa_required`` y qué tiene cada cuenta (``status``).
"""
from __future__ import annotations

from ... import providers
from ...db.types import Connection
from ...db.repositories import mfa as repo


# Diez códigos: bastan para perder alguno y seguir teniendo cómo entrar, y son pocos para que la lista se guarde.
# La puerta a los factores guardados (db/repositories/mfa): nada fuera de core/mfa lo importa, salvo la capa de
# ajustes (settings/secretbox, que vuelve a cifrar las semillas y está por debajo de core)
enrolled_ids = repo.enrolled_ids          # quién tiene la app o alguna passkey (una consulta para una lista)


def applies(user) -> bool:
    """Si la cuenta puede usar la verificación en dos pasos: las que entran con contraseña (locales, PAM)."""
    method = providers.get(user["source"])
    return method is not None and method.password and not method.sso


def required(cfg: dict, user) -> bool:
    """Si la política (``security.mfa_required``) exige a esta cuenta tenerla."""
    policy = cfg["security"]["mfa_required"]
    return applies(user) and (policy == "all" or (policy == "admins" and user["role"] == "admin"))


def needed(conn: Connection, cfg: dict, user) -> str:
    """Qué le falta a un inicio de sesión con contraseña correcta: ``"verify"`` (tiene factor: el código o la
    passkey), ``"enroll"`` (la política se lo exige y no tiene: configurarlo ahora) o ``""`` (nada)."""
    if not applies(user):
        return ""
    if enrolled(conn, user):
        return "verify"
    return "enroll" if required(cfg, user) else ""


def has_totp(conn: Connection, user) -> bool:
    row = repo.factor(conn, user["id"])
    return bool(row and row["confirmed"])


def enrolled(conn: Connection, user) -> bool:
    """Si la cuenta tiene algún segundo factor activo: la app de códigos o una passkey."""
    return has_totp(conn, user) or repo.count_passkeys(conn, user["id"]) > 0


def status(conn: Connection, user) -> dict:
    """Lo que necesitan el perfil y la administración, y nada más: nunca la semilla, ni cifrada."""
    return status_of(conn, [user])[user["id"]]


def status_of(conn: Connection, users) -> dict[int, dict]:
    """Lo de :func:`status` para varias cuentas a la vez: ``{id: …}``, con tres consultas en total."""
    ids = [user["id"] for user in users]
    factors = {row["user_id"]: row for row in repo.factors_of(conn, ids)}
    left = repo.recovery_left_of(conn, ids)
    keys: dict[int, list[dict]] = {n: [] for n in ids}
    for k in repo.passkeys_of(conn, ids):
        keys[k["user_id"]].append({"id": k["id"], "label": k["label"], "created_at": k["created_at"],
                                   "last_used_at": k["last_used_at"]})
    out = {}
    for n in ids:
        row = factors.get(n)
        totp_on = bool(row and row["confirmed"])
        active = totp_on or bool(keys[n])
        out[n] = {"enrolled": active, "totp": totp_on, "pending": bool(row and not row["confirmed"]),
                  "totp_since": row["updated_at"] if totp_on else "", "passkeys": keys[n],
                  "recovery_left": left.get(n, 0) if active else 0}
    return out
