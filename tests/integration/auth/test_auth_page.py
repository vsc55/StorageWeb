"""Seguridad → Inicio de sesión, rediseñada: la banda, Ahora (inicios de sesión por día y método, quién entra por cada
una, las últimas), Métodos de inicio de sesión (una tarjeta por método y la página de inicio de sesión), la verificación en dos pasos (la
política en botones, quién la debe, por persona) y las pestañas de usuarios locales y PAM, con «Probar una cuenta»."""
from __future__ import annotations


from storageweb.core import audit
from storageweb.core.accounts.page import two_step_of
from storageweb.web.context import get_db, settings
from tests.helpers import P, add_user, signed_in, update_settings, visible
from tests.other_engine import LAST_ENTRY
from tests.sso_helpers import ENTRAID_KEY, entraid_auth

URL = "/admin/settings/auth"
JSON = {"Accept": "application/json"}


def _log(app, action, username, detail=None):
    with app.app_context():
        audit.log(get_db(), action, None, username=username, detail=detail, ip="10.0.0.1")


def test_band_and_tabs(admin, app):
    client, _token = admin
    add_user(app, "luis")
    _log(app, "login", "luis", "method=local")
    _log(app, "login", "luis", "method=local mfa=passkey-only")
    _log(app, "login_failed", "nadie", "reason=bad_password")
    html = client.get(URL).get_data(as_text=True)
    text = visible(html)
    for tab in ("Ahora", "Métodos de inicio de sesión", "Verificación en dos pasos", "Local"):
        assert f"<legend>{tab}</legend>" in html
    band = visible(html[html.index('id="auth-band"'):])[:300]
    assert 'id="auth-band"' in html and "3 inicios de sesión en 24 h" in band and "1 intento fallido" in band    # (y la del admin)
    assert 'class="chart-seg is-series-' in html and 'class="chart-seg is-failed"' in html          # el gráfico, por forma
    assert "1 solo con passkey" in text or "1 (sin contraseña)" in text                                             # quién entra sin contraseña
    assert "Últimos inicios de sesión" in text and "10.0.0.1" in text
    # Métodos de inicio de sesión: una tarjeta por método, «Configurar» abre su pestaña; la página de inicio de sesión
    assert 'href="#p-local"' in html and "La página de inicio de sesión" in text
    # La verificación en dos pasos: la política en botones (los mismos valores), y quién la debe
    assert 'type="radio" name="security_mfa_required" value="admins"' in html
    # Con la política «todos», la deben quienes no la tienen (aquí se mira sin la página: el propio administrador de la
    # prueba también la debería, y la página le mandaría a ponerla)
    from storageweb.core.accounts import page as auth_page
    with app.app_context():
        cfg = {"security": {"mfa_required": "all"}}
        owed = auth_page.mfa_overview(get_db(), cfg)["owed"]
        assert {u["username"] for u in owed} >= {"luis"}


def test_period_of_the_chart(admin):
    """El periodo de Ahora (core/periods, como Bloqueos): 24 h por horas, 7 y 30 días por días, todo desde lo más
    antiguo; se recuerda."""
    client, _token = admin
    html = client.get(URL + "?period=30d").get_data(as_text=True)
    assert html.count('class="chart-col') == 30 and 'aria-current="true">30 días' in html
    assert client.get(URL).get_data(as_text=True).count('class="chart-col') == 30         # se recuerda
    assert client.get(URL + "?period=24h").get_data(as_text=True).count('class="chart-col') == 24
    assert client.get(URL + "?period=all").get_data(as_text=True).count('class="chart-col') >= 1


def _test(client, token, username, password, method=""):
    return client.post(URL + "/test", json={"method": method, "username": username, "password": password},
                       headers={**JSON, "X-CSRF-Token": token})


def test_test_an_account(admin, app, pam_simulated):
    """Probar una cuenta: como en la página de inicio de sesión (el método de la cuenta o, si no existe, los que crean cuentas
    al entrar) o con un método concreto; dice si entraría y cómo (por dónde, si se crearía, el rol y de dónde sale, la
    verificación en dos pasos) o por qué no, sin entrar ni crear nada; queda en la auditoría sin la contraseña."""
    from storageweb.core import people
    client, token = admin
    update_settings(app, auth={"pam": {"enabled": True, "allowed_groups": ["users", "developers"],
                                       "role_mappings": {"developers": "admin"}}})
    add_user(app, "ana", password="Clave-de-ana-1")
    add_user(app, "marta", password=None, source=ENTRAID_KEY)
    # Una cuenta del sistema que aún no existe: entraría por PAM, se crearía, administradora por su grupo (la
    # verificación en dos pasos, sin política: no se la pediría)
    got = _test(client, token, "juan", "demo").get_json()
    text = visible(got["html"])
    assert got["ok"] and "juan entraría" in text and "Sistema (PAM)" in text and "Aún no existe: se crearía" in text
    assert "Administrador" in text and "· por developers" in text and "No se la pediría" in text
    assert "Local" in text and "no crea cuentas al entrar" in text                     # cómo lo decidió
    # Fuera de los grupos permitidos; contraseña mala; una cuenta local; una de Entra ID
    got = _test(client, token, "invitado", "demo").get_json()
    assert not got["ok"] and "ninguno de los grupos permitidos" in visible(got["html"]) and "guests" in got["html"]
    assert "no es correcta" in visible(_test(client, token, "ana", "mala").get_json()["html"])
    got = _test(client, token, "ana", "Clave-de-ana-1").get_json()
    assert got["ok"] and "Existe" in visible(got["html"]) and "el de la cuenta" in visible(got["html"])
    got = _test(client, token, "marta", "x").get_json()
    assert not got["ok"] and "solo entra con su botón" in visible(got["html"])
    # Con un método concreto, apagado: vale, pero hoy no entraría por ahí
    update_settings(app, auth={"pam": {"enabled": False}})
    got = _test(client, token, "juan", "demo", method="pam").get_json()
    assert got["ok"] and "está desactivado" in visible(got["html"])
    assert _test(client, token, "juan", "demo", method=ENTRAID_KEY).get_json()["ok"] is False      # no se publica
    assert _test(client, token, "", "").get_json()["ok"] is False
    with app.app_context():
        assert people.get_by_username(get_db(), "juan") is None                         # no crea la cuenta
        details = [r["detail"] for r in audit.recent(get_db(), action="login_tested")]
    assert {"result=ok", "result=failed reason=not_allowed", "result=failed reason=bad_password"} <= set(details)
    assert {"method=pam result=ok", f"method={ENTRAID_KEY} result=failed reason=not_testable", "result=failed reason=sso_only"} <= set(details)
    assert not any("demo" in d or "Clave" in d for d in details)
    # Con la política «administradores» se la haría poner (aquí sin la página: el administrador de la prueba también la
    # debería y la página le cerraría la sesión)
    from storageweb.core import accounts
    from storageweb.web.context import settings
    with app.test_request_context():
        cfg = settings()
        cfg = {**cfg, "auth": {**cfg["auth"], "pam": {**cfg["auth"]["pam"], "enabled": True,
                                                      "role_mappings": {"developers": "admin"}}},
               "security": {**cfg["security"], "mfa_required": "admins"}}
        found = accounts.test_password(get_db(), cfg, "juan", "demo")
        assert found["role"] == "admin" and found["mfa"] == "enroll"


def test_pam_role_from_its_groups(app, pam_simulated):
    """PAM da el rol como Entra ID: por sus grupos (role_mappings, cualquier rol), el de quien no está en ninguno
    (default_role) y, sin «volver a mirar el rol en cada entrada», se respeta el puesto a mano."""
    from storageweb.core import people
    from tests.helpers import login
    update_settings(app, auth={"pam": {"enabled": True, "role_mappings": {"developers": "admin"},
                                       "default_role": "none", "sync_role_on_login": True}})
    client = app.test_client()
    assert login(client, "juan", "demo").status_code == 302
    login(app.test_client(), "invitado", "demo")
    with app.app_context():
        assert people.get_by_username(get_db(), "juan")["role"] == "admin"            # por su grupo developers
        assert people.get_by_username(get_db(), "invitado")["role"] == "none"         # en ningún grupo con rol
        people.update(get_db(), people.get_by_username(get_db(), "juan")["id"], role="user")
        get_db().commit()
    # Volviendo a mirar el rol: vuelve a ser administrador (y queda en la auditoría)
    login(app.test_client(), "juan", "demo")
    with app.app_context():
        assert people.get_by_username(get_db(), "juan")["role"] == "admin"
        assert any('to="admin" method=pam' in (r["detail"] or "") for r in audit.recent(get_db(), action="role_changed"))
        people.update(get_db(), people.get_by_username(get_db(), "juan")["id"], role="user")
        get_db().commit()
    # Sin volver a mirarlo: se respeta el puesto a mano
    update_settings(app, auth={"pam": {"enabled": True, "role_mappings": {"developers": "admin"},
                                       "sync_role_on_login": False}})
    login(app.test_client(), "juan", "demo")
    with app.app_context():
        assert people.get_by_username(get_db(), "juan")["role"] == "user"


def test_pam_groups_and_roles_form(admin, app, pam_simulated):
    """La tabla de grupos y roles de PAM: sus filas se guardan como role_mappings (solo roles que existen), y los
    grupos del sistema se buscan por nombre, con cuántas cuentas tienen."""
    from storageweb.web.context import settings
    from tests.helpers import settings_form
    client, token = admin
    update_settings(app, auth={"pam": {"enabled": True}})
    html = client.get(URL).get_data(as_text=True)
    assert 'data-group-roles="pam-groups-config"' in html and 'id="pam-groups-config"' in html
    data = settings_form(client, "auth")
    data.update({"pam_mapping_group": ["Developers", "wheel"], "pam_mapping_role": ["user", "admin"],
                 "pam_allowed_groups": "developers, wheel", "pam_default_role": "none"})
    assert client.post(URL, data=data).status_code == 302
    with app.test_request_context():
        pam_cfg = settings()["auth"]["pam"]
    assert pam_cfg["role_mappings"] == {"developers": "user", "wheel": "admin"}
    assert pam_cfg["allowed_groups"] == ["developers", "wheel"] and pam_cfg["default_role"] == "none"
    data = settings_form(client, "auth")
    data.update({"pam_mapping_group": ["wheel"], "pam_mapping_role": ["no-existe"]})
    assert client.post(URL, data=data).status_code == 400
    found = client.post("/admin/groups/directory/pam/search", json={"q": "dev"},
                        headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert found["readable"] and found["groups"][0] == {"external_id": "developers", "label": "developers", "kind": "group",
                                                        "count": 1}


def test_test_an_account_page(admin, app, pam_simulated):
    """La pestaña: «Con» ofrece los métodos que lo publican (no Entra ID) y la cabecera de cada uno la abre con él."""
    client, _token = admin
    update_settings(app, auth=entraid_auth(enabled=True, tenant_id="contoso.onmicrosoft.com", client_id="app-1",
                                         client_secret="s"))         # dado de alta: aun así, no se ofrece
    html = client.get(URL).get_data(as_text=True)
    assert f'data-key="{ENTRAID_KEY}"' in html
    box = html[html.index("data-account-test="):]
    box = box[:box.index("</select>")]
    assert 'value="local"' in box and 'value="pam"' in box and f'value="{ENTRAID_KEY}"' not in box
    assert 'data-test-method="pam"' in html and 'data-test-method="local"' in html and f'data-test-method="{ENTRAID_KEY}"' not in html


def test_test_an_account_only_for_admins(app):
    client, csrf = signed_in(app, "ana")
    assert _test(client, csrf, "a", "b").status_code == 403


def test_ways_to_sign_in_as_a_list(admin, app):
    """Métodos de inicio de sesión: una fila por método con las mismas columnas, agrupadas (con un proveedor, con usuario y
    contraseña) en el orden de la página de inicio de sesión; el interruptor de cada fila es el de su pestaña (sin nombre
    propio); Entra ID dice su secreto a punto de caducar; debajo de cada grupo, dar de alta otro («Añadir SSO», «LDAP /
    AD»), también en las pestañas (agrupadas bajo «Métodos de inicio de sesión»). Nada «Próximamente»: LDAP ya está."""
    from datetime import datetime, timedelta, timezone

    client, _token = admin
    soon = (datetime.now(timezone.utc) + timedelta(days=10, hours=1)).isoformat(timespec="seconds")
    update_settings(app, auth=entraid_auth(enabled=True, tenant_id="contoso.onmicrosoft.com", client_id="app-1",
                                         client_secret="s", secret_expires_at=soon))
    _log(app, "login", "ana", f"method={ENTRAID_KEY} mfa=yes")
    html = client.get(URL).get_data(as_text=True)
    assert two_step_of(f"method={ENTRAID_KEY}") == "sso"             # la hace el proveedor y no dijo nada
    start = html.index('class="auth-methods')
    table = html[start:html.index("</table>", start)]
    text = visible(table)
    assert text.index("Con un proveedor (SSO)") < text.index("Entra ID") < text.index("Con usuario y contraseña")         < text.index("Local")
    assert f'data-mirror="{ENTRAID_KEY}_enabled"' in table and 'data-mirror="local_enabled"' in table
    assert 'name="local_enabled"' not in table                       # el de la fila no se envía: se guarda el de su pestaña
    assert "secreto: 10 días" in text and "En orden" in text
    # Dar de alta otro: «Añadir SSO» (OIDC y SAML) y «LDAP / AD»; nada próximamente
    assert "LDAP / AD" in text and "Próximamente" not in text and "Añadir SSO" in text
    assert f'href="#p-{ENTRAID_KEY}"' in table and 'href="#p-local"' in table
    # Las pestañas de cada método, en su grupo; la de todos, «Todos»
    assert html.count('data-tab-group="Métodos de inicio de sesión"') >= 5 and 'data-tab-label="Todos"' in html
    assert 'data-tab-soon=' not in html


def test_order_of_the_ways(admin, app):
    """El orden de los métodos de inicio de sesión (security.login_order): ordena las filas de cada grupo y se guarda con el
    formulario (el campo oculto que escribe el arrastre); vacío = el de serie; una clave que no lo parece, rechazada."""
    from storageweb.web.context import settings
    from tests.helpers import settings_form

    client, _token = admin
    # Un Entra ID dado de alta (un proveedor de la lista OAuth2 / OIDC): su fila, en el grupo de los proveedores
    # … y un proveedor SAML (apagado, sin metadatos todavía): los dos en el grupo de los proveedores
    update_settings(app, auth={**entraid_auth(enabled=True, tenant_id="contoso.onmicrosoft.com", client_id="app-1",
                                            client_secret="s"),
                               "saml": {"providers": [{"uid": P("adfs"), "label": "AD FS", "preset": "adfs"}]}})
    adfs = f"saml-{P('adfs')}"

    def order():
        html = client.get(URL).get_data(as_text=True)
        start = html.index('class="auth-methods')
        table = html[start:html.index("</table>", start)]
        return [k for k in (ENTRAID_KEY, adfs, "local", "pam") if f'data-key="{k}"' in table], table

    # De serie: cada grupo en el suyo (Entra ID antes que SAML; local, PAM), con su asa
    keys, table = order()
    by_place = sorted(keys, key=lambda k: table.index(f'data-key="{k}"'))
    assert by_place == [ENTRAID_KEY, adfs, "local", "pam"] and "data-grip" in table
    assert f'data-default-order="{ENTRAID_KEY},{adfs},local,pam"' in table
    # Guardado desde el formulario: PAM antes que local (en su grupo); SAML antes que Entra ID
    data = settings_form(client, "auth")
    data["security_login_order"] = [f"{adfs},pam"]
    assert client.post(URL, data=data).status_code == 302
    with app.test_request_context():
        assert settings()["security"]["login_order"] == [adfs, "pam"]
    keys, table = order()
    assert sorted(keys, key=lambda k: table.index(f'data-key="{k}"')) == [adfs, ENTRAID_KEY, "pam", "local"]
    # Una clave que no es de método
    data = settings_form(client, "auth")
    data["security_login_order"] = [f"{ENTRAID_KEY},no vale!"]
    assert client.post(URL, data=data).status_code == 400


def test_in_order():
    """Los elegidos primero, en ese orden; los demás detrás, en el suyo de serie."""
    from types import SimpleNamespace as M

    from storageweb import providers

    methods = [M(key="local", order=10), M(key="pam", order=20), M(key="entraid", order=30), M(key="saml", order=40)]
    assert [m.key for m in providers.in_order(methods, [])] == ["local", "pam", "entraid", "saml"]
    assert [m.key for m in providers.in_order(methods, ["saml", "otro", "pam"])] == ["saml", "pam", "local", "entraid"]


def test_upcoming_only_until_it_exists():
    """«Próximamente» hasta que haya un método con su clave o una familia: ninguno ahora (LDAP ya está, una familia)."""
    from storageweb import providers

    assert providers.upcoming() == []
    assert "ldap" in [f.config.key for f in providers.families()]


def test_entraid_tab(admin, app):
    """Un Entra ID (un proveedor de la lista OAuth2 / OIDC con la plantilla de Microsoft), una pestaña con su nombre:
    la cabecera con el interruptor y pestañas de dentro (Estado, Usuarios y roles, VS Code, Avanzado) con todos sus
    campos (``<clave>_<campo>``), una vez cada uno, la tabla de grupos y roles y los botones, con la clave en sus id (puede
    haber varios); y la de dar de alta un directorio, «LDAP / AD». La lista es un solo ajuste: sin marcas por campo."""
    import re
    client, _token = admin
    update_settings(app, auth=entraid_auth(enabled=True, tenant_id="contoso.onmicrosoft.com", client_id="app-1",
                                         client_secret="s"))
    html = client.get(URL).get_data(as_text=True)
    k = ENTRAID_KEY
    assert "<legend>Entra ID</legend>" in html and "Entra ID old" not in html
    for inner in ("Estado", "Usuarios y roles", "VS Code", "Avanzado"):
        assert f"<legend>{inner}</legend>" in html
    tab = html[html.index(f'id="p-{k}"'):html.index(f'id="entraid-check-dialog-{k}"')]
    names = re.findall(rf'name="{k}_([a-z_]+)"', tab)
    # (las filas del mapeo, además en su plantilla; y «con qué entra», dos botones de un mismo nombre: no es un ajuste)
    fields = [n for n in names if not n.startswith("mapping_") and n != "client_mode"]
    assert len(fields) == len(set(fields)), fields                    # cada ajuste, una vez
    assert {"enabled", "label", "tenant_id", "client_id", "client_secret", "secret_warn_days", "secret_months",
            "auto_provision", "allowed_groups", "default_role", "sync_role_on_login", "desktop_login", "sso_library",
            "button_label", "auto_login", "single_logout", "timeout_seconds", "strip_domain"} <= set(fields)
    assert not {"username_claim", "scopes"} & set(fields)             # los de serie de Entra ID: fuera de la web
    assert f'name="{k}_mapping_group"' in tab and f'name="{k}_mapping_role"' in tab
    assert f'data-group-roles="group-picker-config-{k}"' in tab and f'id="mapping-table-{k}"' in tab
    assert "data-mirror" not in tab and "data-field=" not in tab and "js-reset-field" not in tab   # sin marcas por campo
    assert "data-switch" in tab                                       # sus sí/no, como interruptores
    for form in ("entraid-test-form", "entraid-repair-form", "entraid-rotate-form"):
        assert f'form="{form}-{k}"' in tab, form
        assert f'id="{form}-{k}"' in html, form
    assert f'id="entraid-state-{k}"' in tab
    assert f'data-quiet-swap="#entraid-state-{k}, #entraid-check-dialog-{k}"' in html
    # Las anclas del aviso del secreto y de «Cambiar en Usuarios y roles»
    assert f'id="f-{k}-secret_expires_at"' in tab and f'id="f-{k}-allowed_groups"' in tab
    assert "f-auth-entraid-" not in html
    assert "<legend>LDAP / AD</legend>" in html and "<legend>SAML</legend>" not in html
    assert "Próximamente" not in visible(html)


def test_latest_sign_ins_as_a_timeline(app):
    """Últimos inicios de sesión, por día y lo seguido junto: los fallos seguidos de la misma cuenta y dirección son una línea
    con cuántos, y cómo acabó (la dirección bloqueada, o entró después); otra dirección, otra línea."""
    from datetime import datetime, timedelta, timezone

    from storageweb.core.accounts import page as auth_page
    now = datetime.now(timezone.utc)

    def at(minutes):
        return (now - timedelta(minutes=minutes)).isoformat(timespec="seconds")

    with app.app_context():
        conn = get_db()
        rows = [("login_failed", "root", "203.0.113.9", at(40)), ("login_failed", "root", "203.0.113.9", at(35)),
                ("login_failed", "root", "203.0.113.9", at(30)), ("login_failed", "carlos", "192.0.2.7", at(20)),
                ("login", "carlos", "192.0.2.7", at(18)), ("login_failed", "root", "198.51.100.1", at(5))]
        for action, user, ip, ts in rows:
            audit.log(conn, action, None, username=user, ip=ip, detail="method=local" if action == "login" else "")
            # (la fila de esa acción y esa persona: el bloqueo automático puede añadir la suya detrás)
            conn.execute("UPDATE audit_log SET at = ? WHERE id = (SELECT id FROM (SELECT MAX(id) AS id "
                         "FROM audit_log WHERE action = ? AND username = ?) newest)", (ts, action, user))
        conn.execute("DELETE FROM audit_log WHERE action = 'ip_banned'")      # solo el de la prueba, a su hora
        audit.log(conn, "ip_banned", "203.0.113.9", username="system", detail="trigger=auto reason=login_failed count=3")
        conn.execute(f"UPDATE audit_log SET at = ? WHERE id = {LAST_ENTRY}", (at(29),))
        conn.commit()
        items = [i for d in auth_page.overview(conn, {"timezone": "UTC"})["timeline"] for i in d["items"]]
    runs = [(i["kind"], i["username"], i["ip"], i["count"]) for i in items]
    assert runs[:4] == [("failed", "root", "198.51.100.1", 1), ("ok", "carlos", "192.0.2.7", 1),
                        ("failed", "carlos", "192.0.2.7", 1), ("failed", "root", "203.0.113.9", 3)]
    assert items[2]["then_in"] and not items[0]["then_in"]
    assert items[3]["banned_at"] and not items[2]["banned_at"]
    # Con o sin la verificación en dos pasos: solo en los métodos de contraseña (Entra ID la hace en Microsoft)
    assert items[1]["mfa"] == "no" and items[0]["mfa"] is None
    assert auth_page.two_step_of("method=local mfa=totp") == "yes"
    assert auth_page.two_step_of("method=pam") == "no"
    assert auth_page.two_step_of(f"method={ENTRAID_KEY} mfa=yes") == "yes"
    assert auth_page.two_step_of(f"method={ENTRAID_KEY} mfa=no") == "no"


def test_the_only_administrator_keeps_the_role_with_a_password_too(app, pam_simulated):
    """PAM y LDAP: al único administrador no se le quita el rol al entrar, y *Probar una cuenta* lo dice antes."""
    from storageweb.core import accounts, people
    from tests.helpers import login
    update_settings(app, auth={"pam": {"enabled": True, "role_mappings": {"developers": "admin"}}})
    login(app.test_client(), "juan", "demo")
    update_settings(app, auth={"pam": {"enabled": True, "role_mappings": {"otro-grupo": "admin"}}})
    with app.app_context():
        found = accounts.test_password(get_db(), settings(), "juan", "demo")
        assert (found["role"], found["role_from"]) == ("admin", "last_admin")
    login(app.test_client(), "juan", "demo")
    with app.app_context():
        assert people.get_by_username(get_db(), "juan")["role"] == "admin"
        assert audit.recent(get_db(), action="role_kept")
    # Con otro administrador, como siempre; y la página de la prueba lo cuenta
    client, token = signed_in(app, "root", role="admin", csrf_url=None)
    login(app.test_client(), "juan", "demo")
    with app.app_context():
        assert people.get_by_username(get_db(), "juan")["role"] != "admin"
