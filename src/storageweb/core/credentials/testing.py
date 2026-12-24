"""Probar una credencial en todos los sitios que la usan: con la guardada (*Probar en todas*, que se apunta como la
última prueba de cada uno) o con valores escritos sin guardar (*Cambiar*: antes de guardarlos, se ve en qué sitios
entraría la nueva y en cuáles no).

Cada clase de sitio se prueba a su manera: una ubicación, conectando (``core.locations.test``, su última prueba es la
de siempre); un directorio LDAP, enlazando con la cuenta de servicio; el correo SMTP, entrando sin enviar nada. La
última prueba de los dos últimos se apunta en ``maintenance_state[credential_tests]`` por su ``key``."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from ...clock import now_iso
from ...settings import credentials as kinds
from .. import backends
from .uses import find, places

WORKERS = 4                     # sitios a la vez (cada uno espera, como mucho, su tiempo de red)
TESTS_KEY = "credential_tests"  # en maintenance_state: la última prueba de cada directorio LDAP y del correo SMTP


def last_tests(maint_state: dict) -> dict[str, dict]:
    return maint_state.get(TESTS_KEY) or {}


def _timed(fn) -> dict:
    start = time.monotonic()
    try:
        fn()
        error = None
    except Exception as exc:  # noqa: BLE001 (red, credenciales, certificados…: se enseña tal cual)
        error = backends.error_text(exc)
    return {"ok": error is None, "error": error, "ms": int((time.monotonic() - start) * 1000), "at": now_iso()}


def _check_ldap(cfg: dict, uid: str, values: dict | None) -> dict:
    from ...providers.ldap import client as ldap_client, method as ldap_method  # noqa: PLC0415

    def run():
        problem = ldap_client.unavailable()
        if problem is not None:
            raise RuntimeError(problem)
        item = next(i for i in ((cfg.get("auth") or {}).get("ldap") or {}).get("providers") or [] if i["uid"] == uid)
        ready = ldap_method.with_credential(cfg, item)
        if values is not None:
            ready = {**ready, "bind_password": values.get("password", ""),
                     "bind_dn": item.get("bind_dn") or values.get("username", "")}
        ldap_client.close(ldap_client.service(ready))
    return _timed(run)


def _check_smtp(cfg: dict, values: dict | None) -> dict:
    from ...providers import smtp  # noqa: PLC0415
    mail = cfg["notifications"]["email"]
    server = kinds.with_login(cfg, mail, "credential", "username", "password")
    if values is not None:
        server = {**server, "username": values.get("username", ""), "password": values.get("password", "")}
    return _timed(lambda: smtp.check_login(server))


def _check_app(section: dict) -> dict:
    """Un secreto de aplicación de Microsoft: pedir un token de aplicación (``client_credentials``) a su tenant."""
    from ...providers.entraid import common as entraid_common  # noqa: PLC0415

    def run():
        answer = entraid_common.app_token_request(section, float(section.get("timeout_seconds") or 10))
        if not (answer or {}).get("access_token"):
            raise RuntimeError(str((answer or {}).get("error_description") or (answer or {}).get("error")
                                   or "no token")[:300])
    return _timed(run)


def _check_oidc(cfg: dict, uid: str, values: dict | None) -> dict:
    item = next(i for i in ((cfg.get("auth") or {}).get("oidc") or {}).get("providers") or [] if i["uid"] == uid)
    if item.get("preset") != "entraid":
        # Un OIDC cualquiera no tiene una forma común de probar el secreto sin que alguien entre
        return {"ok": None, "error": None, "ms": 0, "at": now_iso()}
    ready = kinds.with_secret(cfg, item, "client_credential", "client_secret")
    if values is not None:
        ready = {**ready, "client_secret": values.get("client_secret", "")}
    return _check_app(ready)


def _check_m365(cfg: dict, values: dict | None) -> dict:
    from ..notifications import m365  # noqa: PLC0415
    mail = kinds.with_secret(cfg, cfg["notifications"]["email"], "graph_credential", "graph_client_secret")
    section = m365.app_cfg(mail)
    if values is not None:
        section = {**section, "client_secret": values.get("client_secret", "")}
    return _check_app(section)


def _check(cfg: dict, place: dict, values: dict | None) -> dict:
    """La prueba de un sitio, con la credencial guardada o con ``values`` (una credencial con lo escrito encima)."""
    from .. import locations  # noqa: PLC0415 (locations importa backends, no este paquete)
    if place["kind"] == "location":
        loc = place["values"]
        if values is None:
            return locations.test(cfg, loc)
        return locations.test(cfg, backends.connectable(cfg, loc, values), draft=True)
    if place["kind"] == "ldap":
        return _check_ldap(cfg, place["uid"], values)
    if place["kind"] == "oidc":
        return _check_oidc(cfg, place["uid"], values)
    if place["kind"] == "m365":
        return _check_m365(cfg, values)
    return _check_smtp(cfg, values)


def _using(cfg: dict, uid: str) -> list[dict]:
    return [p for p in places(cfg) if p["credential"] == uid]


def note(conn, found: dict[str, dict]) -> None:
    """Apunta la última prueba de cada directorio LDAP y del correo SMTP (``{key: prueba}``)."""
    from .. import maintenance  # noqa: PLC0415
    if not found:
        return
    current = last_tests(maintenance.state(conn))
    current.update(found)
    maintenance.put_state(conn, TESTS_KEY, current)


def test_uses(conn, cfg: dict, uid: str) -> dict[str, dict]:
    """*Probar en todas*: prueba cada sitio que la usa con la guardada (las ubicaciones, con su espacio si conectan) y
    lo apunta como su última prueba. Devuelve ``{key: {ok, error, ms, at}}``."""
    from .. import locations  # noqa: PLC0415
    using = _using(cfg, uid)
    locs = [p["values"] for p in using if p["kind"] == "location"]
    out: dict[str, dict] = {}
    if locs:
        found = locations.test_many(cfg, locs)
        locations.note_probes(conn, cfg, found)
        out.update({f"location:{name}": test for name, (test, _space) in found.items()})
    others = {p["key"]: {**_check(cfg, p, None), "test_origin": "web"} for p in using if p["kind"] != "location"}
    note(conn, others)
    out.update(others)
    return out


def merged(cfg: dict, uid: str, form: dict) -> dict | None:
    """La credencial ``uid`` con lo escrito en ``form`` encima (un secreto vacío = el guardado)."""
    current = find(cfg, uid)
    if current is None:
        return None
    spec = kinds.kind(current["kind"])
    out = dict(current)
    for field in spec.fields:
        if field.name not in form:
            continue
        value = str(form.get(field.name) or "")
        value = value if field.multiline else value.strip()
        if value or not field.secret:
            out[field.name] = value
    return out


def test_draft(cfg: dict, uid: str, form: dict) -> list[dict]:
    """Prueba lo escrito (sin guardar) y lo guardado en cada sitio que la usa: ``[{key, label, type, stored, new}]``,
    cada prueba ``{ok, error, ms, at}``. Con clientes propios para lo escrito (no se quedan en ninguna caché)."""
    values = merged(cfg, uid, form)
    using = _using(cfg, uid)
    if values is None or not using:
        return []

    def one(place: dict) -> dict:
        return {"key": place["key"], "label": place["label"], "type": place["type"],
                "stored": _check(cfg, place, None), "new": _check(cfg, place, values)}

    with ThreadPoolExecutor(max_workers=min(WORKERS, len(using)), thread_name_prefix="storageweb-credential") as pool:
        return list(pool.map(one, using))
