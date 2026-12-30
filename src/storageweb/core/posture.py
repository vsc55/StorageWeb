"""*Seguridad → Estado de la seguridad*: lo que StorageWeb ya sabe de sí mismo, repasado como una lista de
comprobación. Sin Flask y sin red: lee los ajustes efectivos, la base de datos, el estado del mantenimiento (las
copias, la última comprobación de vulnerabilidades de ``core.advisories``) y el diagnóstico de red de la petición.

Cada comprobación dice ``state`` (``ok``, ``warn``, ``bad`` o ``info``: un dato, no un juicio), una frase con el
porqué y la página donde se cambia (``page``, una clave de ``web/nav.py``). Nada aquí opina más allá de lo que se
puede sostener: lo que depende de la organización (si hace falta un SIEM, si la unidad de red se usa) es ``info``.

Las comprobaciones se registran con :func:`check` (como los avisos del Resumen): una nueva es una función más.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta

from ..db.types import Connection
from .. import changes, providers
from . import audit, mfa
from . import tokens
from . import people
from ..i18n import _, _l, format_number, ngettext
from . import advisories, maintenance
from .permissions import ADMIN, default_role
from ..clock import iso_ago, utcnow

STATES = ("bad", "warn", "ok", "info")      # también el orden en la página: lo grave, arriba


@dataclass(frozen=True)
class Context:
    """``cfg`` los ajustes efectivos, ``boot`` los de arranque, ``maint_state`` el de mantenimiento, ``network`` el
    diagnóstico de red de la petición (``core.network.diagnose``) y ``encryption_key`` si hay clave de cifrado."""
    conn: Connection
    cfg: dict
    boot: dict
    maint_state: dict
    network: dict
    encryption_key: bool
    _memo: dict = field(default_factory=dict, compare=False, repr=False)

    def _once(self, key: str, read):
        if key not in self._memo:
            self._memo[key] = read()
        return self._memo[key]

    # Lo que leen varias comprobaciones y el tablero de la página, una sola vez por petición
    def accounts(self) -> list:
        """:func:`password_accounts`."""
        return self._once("accounts", lambda: password_accounts(self.conn))

    def enrolled(self) -> set[int]:
        """:func:`enrolled_ids`."""
        return self._once("enrolled", lambda: mfa.enrolled_ids(self.conn))

    def integrity_counts(self) -> dict:
        """Lo abierto en Integridad, por tipo (``core.integrity.counts_by_kind``)."""
        from . import integrity  # noqa: PLC0415
        return self._once("integrity", lambda: integrity.counts_by_kind(self.conn))


_CHECKS: list[tuple[int, Callable[[Context], dict | None]]] = []


def check(order: int):
    def decorate(fn):
        _CHECKS.append((order, fn))
        _CHECKS.sort(key=lambda item: item[0])
        return fn
    return decorate


def result(key: str, state: str, title: str, detail: str, page: str, anchor: str = "") -> dict:
    if state not in STATES:
        raise ValueError(state)
    return {"key": key, "state": state, "title": title, "detail": detail, "page": page, "anchor": anchor}


def collect(ctx: Context) -> list[dict]:
    """Todas las comprobaciones, de la más grave a la menos (una que falle no se lleva las demás)."""
    out = []
    for _order, fn in _CHECKS:
        try:
            got = fn(ctx)
        except Exception:  # noqa: BLE001 (la página de estado no puede romperse por una comprobación)
            continue
        if got:
            out.append(got)
    return sorted(out, key=lambda r: STATES.index(r["state"]))


def summary(rows: list[dict]) -> dict:
    """Cuántas de cada estado (para la cabecera de la página)."""
    return {state: sum(1 for r in rows if r["state"] == state) for state in STATES}


# --------------------------------------------------------------------------- las comprobaciones

@check(10)
def _https(ctx: Context) -> dict:
    public = str(ctx.cfg["network"].get("public_url") or "")
    problems = [text for tone, text in ctx.network.get("notices", []) if tone in ("warn", "bad")]
    if problems:
        return result("https", "bad" if any(tone == "bad" for tone, _t in ctx.network.get("notices", []))
                      else "warn", _("HTTPS and the public address"), problems[0], "network")
    if not public.startswith("https://"):
        return result("https", "warn", _("HTTPS and the public address"),
                      _("There is no public HTTPS address: passwords and sessions may travel in clear, and passkeys "
                        "are not available."), "network")
    if not ctx.boot["session"].get("cookie_secure"):
        return result("https", "warn", _("HTTPS and the public address"),
                      _("The session cookie is not marked Secure (session.cookie_secure in config.json)."), "network")
    return result("https", "ok", _("HTTPS and the public address"),
                  _("Served at %(url)s with a Secure session cookie.", url=public), "network")


def enrolled_ids(conn: Connection) -> set[int]:
    """Las cuentas con la verificación en dos pasos activa (app o passkey)."""
    return mfa.enrolled_ids(conn)


def password_accounts(conn: Connection) -> list:
    """Las cuentas activas que entran con contraseña (las que pueden tener la verificación en dos pasos)."""
    out = []
    for user in people.list_all(conn):
        method = providers.get(user["source"])
        if user["enabled"] and method is not None and method.password and not method.sso:
            out.append(user)
    return out


@check(15)
def _default_role(ctx: Context) -> dict | None:
    """Solo si las cuentas nuevas son administradoras (Acceso → Roles, la estrella): cualquier otro rol es normal."""
    if default_role(ctx.cfg) != ADMIN:
        return None
    return result("default_role", "bad", _("Role of new accounts"),
                  _("New accounts are administrators: anyone who gets an account, also on their first sign-in with "
                    "an identity provider, can change everything. Choose another role with the star in Roles."),
                  "roles")


@check(20)
def _admins_mfa(ctx: Context) -> dict | None:
    """La verificación en dos pasos de quienes administran con contraseña. ``None`` si todos entran por un proveedor:
    la suya la lleva él."""
    accounts = ctx.accounts()
    admins = [u for u in accounts if u["role"] == "admin"]
    if not admins:
        return None             # todos los administradores entran con Entra ID: su MFA es el de Microsoft
    enrolled = ctx.enrolled()
    missing = [u["username"] for u in admins if u["id"] not in enrolled]
    if not missing:
        return result("admins_mfa", "ok", _("Two-step verification of the administrators"),
                      ngettext("The %(num)s administrator with a password has it.",
                               "All %(num)s administrators with a password have it.", len(admins)), "auth")
    forced = ctx.cfg["security"]["mfa_required"] in ("admins", "all")
    detail = ngettext("%(num)s administrator without it: %(names)s.", "%(num)s administrators without it: %(names)s.",
                      len(missing), names=", ".join(missing[:5]) + ("…" if len(missing) > 5 else ""))
    if forced:
        detail += " " + _("The policy will ask them to set it up on their next sign-in.")
    else:
        detail += " " + _("Require it for administrators in Sign-in.")
    return result("admins_mfa", "warn" if forced else "bad", _("Two-step verification of the administrators"),
                  detail, "auth")


@check(25)
def _users_mfa(ctx: Context) -> dict | None:
    accounts = ctx.accounts()
    if not accounts:
        return None
    enrolled = ctx.enrolled()
    have = sum(1 for u in accounts if u["id"] in enrolled)
    policy = ctx.cfg["security"]["mfa_required"]
    detail = ngettext("%(have)s of %(num)s account with a password has it.",
                      "%(have)s of %(num)s accounts with a password have it.", len(accounts), have=have)
    state = "ok" if policy == "all" or have == len(accounts) else "info"
    if policy != "all":
        detail += " " + _("It is optional for users (policy: %(policy)s).", policy=policy)
    return result("users_mfa", state, _("Two-step verification of the users"), detail, "auth")


@check(30)
def _passwords(ctx: Context) -> dict:
    sec = ctx.cfg["security"]
    if not sec.get("password_reject_common", True):
        return result("passwords", "warn", _("Password rules"),
                      _("Common passwords are accepted. Turn on «Reject common passwords»."), "passwords")
    extra = [_("forbidden words")] if sec.get("password_reject_words") else []
    if sec.get("password_reject_breached"):
        extra.append(_("known data breaches"))
    detail = _("At least %(num)s characters; common ones are rejected.", num=sec.get("password_min_length", 10))
    if extra:
        detail += " " + _("Also: %(checks)s.", checks=", ".join(extra))
    if not sec.get("password_reject_breached"):
        # Apagadas de serie a propósito (van a internet): para saber, no a revisar (como la verificación en dos pasos
        # opcional o la auditoría sin enviar fuera). La banda de Contraseñas dice lo mismo
        detail += " " + _("Passwords leaked on other websites are not looked up: it needs internet access.")
        return result("passwords", "info", _("Password rules"), detail, "passwords")
    return result("passwords", "ok", _("Password rules"), detail, "passwords")


@check(40)
def _guessing(ctx: Context) -> dict:
    sec = ctx.cfg["security"]
    if not sec.get("ip_ban_enabled"):
        return result("guessing", "warn", _("Protection against password guessing"),
                      _("Automatic IP blocking is off: only the per-account block slows down an attack."),
                      "blocking")
    return result("guessing", "ok", _("Protection against password guessing"),
                  _("An address is blocked after %(fails)s failures and an account after %(account)s (waiting "
                    "longer after each one), for %(minutes)s minutes; an address with %(offenses)s offenses is "
                    "blocked.",
                    fails=sec["ip_max_failures"], account=sec["account_max_failures"],
                    minutes=sec["block_minutes"], offenses=sec["ip_ban_threshold"]), "blocking")


@check(50)
def _tokens(ctx: Context) -> dict | None:
    sec = ctx.cfg["security"]
    if not sec.get("api_tokens_enabled"):
        return result("tokens", "ok", _("API tokens"), _("Turned off."), "apps")
    days = int(sec.get("api_token_unused_days") or 0)
    unused = tokens.unused_for(ctx.conn, days) if days else 0
    if unused:
        return result("tokens", "warn", _("API tokens"),
                      ngettext("%(num)s valid token unused for more than %(days)s days: better revoke it.",
                               "%(num)s valid tokens unused for more than %(days)s days: better revoke them.",
                               unused, days=days), "sessions")
    if not sec.get("api_token_max_days"):
        return result("tokens", "info", _("API tokens"),
                      _("They can be created without expiry. A longest lifetime limits what a leaked one is worth."),
                      "apps")
    return result("tokens", "ok", _("API tokens"),
                  _("They last %(num)s days at most.", num=sec["api_token_max_days"]), "apps")


@check(55)
def _webdav(ctx: Context) -> dict | None:
    sec = ctx.cfg["security"]
    if not sec.get("webdav_enabled"):
        return None
    if sec.get("webdav_passwords_enabled"):
        return result("webdav", "warn", _("WebDAV"),
                      _("It accepts the account password (saved by Windows, macOS or rclone, and without two-step "
                        "verification). Better API tokens only."), "apps")
    return result("webdav", "ok", _("WebDAV"), _("Only with API tokens."), "apps")


@check(60)
def _backups(ctx: Context) -> dict:
    """Las copias de seguridad: mal si falló el último envío fuera; aviso si no hay automáticas o la última es más
    vieja de lo que toca (el doble de su intervalo)."""
    maint = ctx.cfg["maintenance"]
    hours = maintenance.scheduled_hours(ctx.cfg, "backup")
    if not hours:
        return result("backups", "warn", _("Backups"),
                      _("There are no automatic backups: a broken disk or a mistake has no way back."),
                      "backups")
    last = str(ctx.maint_state.get("backup") or "")
    offsite = (ctx.maint_state.get("backup_offsite") or {}) if maint.get("offsite_location") else None
    if offsite is not None and offsite and not offsite.get("ok"):
        return result("backups", "bad", _("Backups"),
                      _("The last copy outside the server failed: %(error)s", error=offsite.get("error") or "?"),
                      "backups")
    if last and last < iso_ago(hours=hours * 2):
        return result("backups", "warn", _("Backups"),
                      _("The last automatic backup is older than expected (%(date)s).", date=last[:16].replace("T", " ")),
                      "backups")
    if offsite is None:
        return result("backups", "info", _("Backups"),
                      _("Every %(num)s hours, only on this server: a copy outside it survives losing the server.",
                        num=_hours_text(hours)), "backups")
    return result("backups", "ok", _("Backups"), _("Every %(num)s hours, also outside the server.",
                                                    num=_hours_text(hours)), "backups")


def _hours_text(hours: float) -> str:
    """«24», «1,5», «0,2»: las horas de la programación (en minutos), sin decimales de sobra."""
    return format_number(int(hours) if hours == int(hours) else round(hours, 1))


@check(70)
def _audit(ctx: Context) -> dict:
    audit_cfg = ctx.cfg["audit"]
    forwarded = bool(audit_cfg.get("syslog") or audit_cfg.get("file"))
    if forwarded:
        return result("audit", "ok", _("Audit log"),
                      _("It is also sent outside the server (SIEM or file): nobody can erase it from here."),
                      "audit")
    return result("audit", "info", _("Audit log"),
                  _("It is only in this server's database. Sending it to a SIEM keeps it out of reach of whoever "
                    "gets into the server."), "audit")


@check(80)
def _secrets(ctx: Context) -> dict:
    if ctx.encryption_key:
        return result("secrets", "ok", _("Secrets in the settings"),
                      _("Encrypted with the encryption key (AES-256-GCM)."), "about")
    return result("secrets", "bad", _("Secrets in the settings"),
                  _("There is no encryption key: the secrets saved from the web cannot be encrypted."), "about")


@check(90)
def _libraries(ctx: Context) -> dict:
    """Las vulnerabilidades conocidas de las bibliotecas, con la última comprobación. Si esa no pudo preguntar,
    cuentan las que ya se sabían, con su fecha."""
    last = ctx.maint_state.get(advisories.RESULT_KEY) or {}
    task = maintenance.find_task("vulnerability_check")
    minutes = task.interval(ctx.cfg) if task is not None and task.hours(ctx.cfg) else 0
    if not minutes:
        auto = _("Not checked automatically.")
    elif minutes % 60:
        auto = _("Checked automatically every %(num)s minutes.", num=minutes)
    else:
        auto = _("Checked automatically every %(num)s hours.", num=minutes // 60)
    if not last:
        return result("libraries", "warn", _("Vulnerabilities in the libraries"),
                      _("Never checked.") + " " + auto, "vulnerabilities", "advisories")
    when = advisories.asked_at(last)[:10]
    if not last.get("vulns_ok"):                # las que se conocían siguen contando, con su fecha
        auto = _("The last check (%(date)s) could not ask the vulnerability database.",
                 date=str(last.get("at") or "")[:10]) + " " + auto
    total = int(last.get("vuln_total") or 0)
    if total:
        return result("libraries", "bad" if last.get("worst") in ("high", "critical") else "warn",
                      _("Vulnerabilities in the libraries"),
                      ngettext("%(num)s known vulnerability on %(date)s. Update those libraries.",
                               "%(num)s known vulnerabilities on %(date)s. Update those libraries.", total,
                               date=when) + " " + auto, "vulnerabilities", "advisories")
    if not last.get("vulns_ok"):
        return result("libraries", "warn", _("Vulnerabilities in the libraries"), auto, "vulnerabilities", "advisories")
    stale = when < (utcnow() - timedelta(days=30)).date().isoformat()
    return result("libraries", "warn" if stale and not minutes else "ok", _("Vulnerabilities in the libraries"),
                  _("None known on %(date)s.", date=when) + " " + auto, "vulnerabilities", "advisories")


@check(95)
def _share_links(ctx: Context) -> dict:
    opts = ctx.cfg.get("links") or {}
    if not opts.get("enabled"):
        return result("share_links", "ok", _("Share links"), _("Turned off: nothing can be shared with people outside."),
                      "links")
    if not int(opts.get("max_days") or 0):
        return result("share_links", "warn", _("Share links"),
                      _("They can be created without an expiry: a forgotten link stays open forever. Set a maximum."),
                      "links")
    return result("share_links", "ok", _("Share links"),
                  ngettext("They expire in %(num)s day at most.", "They expire in %(num)s days at most.",
                           int(opts["max_days"]))
                  + (" " + _("A password is required.") if opts.get("require_password") else ""), "links")


@check(92)
def _integrity(ctx: Context) -> dict:
    """Seguridad → Integridad: si vigila (necesita el índice), lo que hay por revisar (un cambio masivo o lo que no
    coincide con su huella, lo primero) y cuánto lleva comprobado de la vuelta."""
    from . import integrity  # noqa: PLC0415
    title = _("Integrity of the files")
    if not integrity.active(ctx.cfg):
        return result("integrity", "warn", title,
                      _("Off: it needs the search index (System → Finder, engine «With an index»). Without it nothing "
                        "notices what changes outside StorageWeb."), "integrity")
    found = ctx.integrity_counts()
    if found.get("mass"):
        return result("integrity", "bad", title,
                      _("Possible ransomware: a mass change of files outside StorageWeb is to review."), "integrity")
    if found.get("mismatch"):
        return result("integrity", "bad", title,
                      ngettext("%(num)s file no longer matches its fingerprint (a fault of the disk or a manipulation).",
                               "%(num)s files no longer match their fingerprint (a fault of the disk or a manipulation).",
                               found["mismatch"]), "integrity")
    pending = sum(found.values())
    if pending:
        return result("integrity", "warn", title,
                      ngettext("%(num)s change outside StorageWeb to review (in quarantine meanwhile).",
                               "%(num)s changes outside StorageWeb to review (in quarantine meanwhile).", pending),
                      "integrity")
    st = integrity.settings_of(ctx.cfg)
    off = [str(label) for key, label in (("watch_outside_enabled", _("watching what changes outside")),
                                          ("verify_enabled", _("verifying the fingerprints"))) if not st.get(key, True)]
    if off:
        return result("integrity", "warn", title, _("Turned off: %(what)s.", what=", ".join(off)), "integrity")
    return result("integrity", "ok", title,
                  _("Nothing to review. A full round of checks every %(num)s days.", num=st.get("cycle_days") or 30)
                  + ("" if st.get("block_enabled", True) else " " + _("What changes outside is not put in quarantine.")),
                  "integrity")


# --------------------------------------------------------------------------- la página, al día sola

# Lo que cambia *Estado de la seguridad* sin ser de aviso o más: los ajustes (la lista de comprobación), los tokens y la
# verificación en dos pasos (sus cifras). Lo de bloqueos y vulnerabilidades lo avisan sus propias claves
LIVE_ACTIONS = frozenset({"settings_updated", "settings_reset", "settings_field_reset", "api_token_created",
                          "api_token_revoked", "api_token_expired", "api_token_rotated", "api_token_expiry_changed",
                          "api_token_disabled", "api_token_enabled",
                          "mfa_enrolled", "mfa_disabled", "mfa_reset_by_admin",
                          "passkey_added", "passkey_removed"})


@audit.listen
def _live(conn: Connection, event: dict) -> None:
    """La página, abierta, se pone al día sola (static/js/live.js): con un suceso de nivel aviso o más (sus «Últimos
    sucesos») y :data:`LIVE_ACTIONS`."""
    if event.get("level") in ("warning", "error", "critical") or event["action"] in LIVE_ACTIONS:
        changes.bump(changes.SECURITY)


# El nombre de cada estado de una comprobación, para la página (``state_names``)
STATE_LABELS = {"bad": _l("To fix"), "warn": _l("To review"), "ok": _l("Right"), "info": _l("For your information")}
