"""Montar la demo de las capturas (tools/screenshots/demo): la configuración, los ajustes, las cuentas, los archivos
y el historial en la base de datos (build y los _demo_*), y las respuestas inventadas de Microsoft, del proveedor
OpenID Connect y de las fuentes de vulnerabilidades (_fake_*)."""
from __future__ import annotations

from datetime import timedelta, timezone
import json
from pathlib import Path

from .data import (ADFS_UID, AUDIT, CLIENT, DEMO_NEWER, DIRECTORY, ENTRAID_SAML_UID, ENTRAID_UID, FABRIKAM_UID,
    CRED_S3_UID, CRED_UID, FAKE_ADVISORY, FAKE_LIBRARY, GOOGLE_UID, GROUPS, HOME_ANA, KB, KEYCLOAK_UID, LDAP_UID, NAS_UID,
    NAS_SPACE, NOW, OIDC_ISSUER, SIEM_PORT,
    PASSWORD, SAML_EMAIL, SAML_GROUPS, SAML_IDP, SAML_NAME, SAML_ROLE_BASE, SERVER_ROOT, SHARE_UIDS, SHARES, TENANT, TRASH,
    USERS,
    _ago, _file, _folder)


def build(base: Path, port: int) -> Path:
    """Crea la configuración, los ajustes, las cuentas, los archivos y el historial. Devuelve el config.json."""
    from storageweb import create_app
    from storageweb.core import groups as group_core
    from storageweb.core import blocking, tokens
    from storageweb.db.repositories import audit, sessions, users
    from storageweb.settings import store
    from storageweb.web.context import get_db
    from werkzeug.security import generate_password_hash

    data, homes, shares = base / "data", base / "homes", base / "shares"
    shown = SERVER_ROOT  # las rutas que se guardan y se ven; _fake_disk las lleva a la carpeta temporal
    config = base / "config.json"
    config.write_text(json.dumps({
        # Como detrás de un proxy HTTPS: capture.mjs manda X-Forwarded-Proto y la IP del cliente
        "server": {"host": "127.0.0.1", "port": port, "behind_proxy": True},
        "data_dir": str(data), "secret_key": "demo-" + "x" * 40,
        "session": {"idle_hours": 24, "cookie_secure": True},
    }), encoding="utf-8")

    trees = [(homes / "ana.garcia", HOME_ANA)] + [(shares / name, items) for name, items in SHARES.items()]
    for top, items in trees:
        for rel, size, days in items:
            if size is not None:
                _file(top / rel, size, days)
        # Las carpetas, al final y de dentro afuera: crear archivos dentro les cambiaría la fecha
        for rel, size, days in sorted(items, key=lambda i: -i[0].count("/")):
            if size is None:
                _folder(top / rel, days)
    for user in ("luis.martin", "elena.navarro", "carlos.diaz"):
        _file(homes / user / "Notas.txt", 3 * KB, 7)

    # Sin «users» una carpeta está abierta a todos (como en config.json): las de grupos llevan users=[]. Los grupos y
    # las personas se escriben aquí por su nombre y se cambian por su uid al crearlos
    share = lambda name, label, **kw: {"uid": SHARE_UIDS[name], "address": name, "label": label,  # noqa: E731
                                       "path": f"{shown}/shares/{name}", **kw}
    doc = {
        "app_name": "StorageWeb", "default_locale": "es",
        "network": {"public_url": "https://archivos.ejemplo.com"},
        "auth": {"pam": {"enabled": True, "allowed_groups": ["users"], "role_mappings": {"wheel": "admin", "developers": "user"}},
            # Los proveedores OAuth2 / OIDC: el Entra ID de la empresa (con sus App Roles de serie y el grupo de
            # Dirección como administradores), el Keycloak de la empresa (encendido, con su descubrimiento ya probado:
            # _fake_oidc), Google (recién añadido y apagado) y otro Entra ID, el de una empresa del grupo
            "oidc": {"providers": [
                {"uid": ENTRAID_UID, "label": "Entra ID", "preset": "entraid", "enabled": True, "tenant_id": TENANT,
                 "client_id": CLIENT, "client_secret": "demo-secreto",
                 "secret_expires_at": (NOW + timedelta(days=210)).isoformat(timespec="seconds"),
                 "role_mappings": {"StorageWeb.Admin": "admin", "StorageWeb.User": "user", "StorageWeb.None": "none",
                                   "9b4c2e7f-1d8a-4f3b-a6e5-0c7d9f2b1e83": "admin"}},
                {"uid": KEYCLOAK_UID, "label": "Keycloak", "preset": "keycloak", "enabled": True, "issuer": OIDC_ISSUER,
                 "client_id": "storageweb", "client_secret": "demo-secreto", "groups_claim": "groups",
                 "allowed_groups": ["/empleados"], "role_mappings": {"/empleados": "user", "/sistemas": "admin"}},
                {"uid": GOOGLE_UID, "label": "Google", "preset": "google", "issuer": "https://accounts.google.com",
                 "username_claim": "email", "groups_claim": "",
                 "client_id": "123456789012-demo.apps.googleusercontent.com"},
                {"uid": FABRIKAM_UID, "label": "Fabrikam", "preset": "entraid", "enabled": True,
                 "tenant_id": "4c2f8e1a-9b3d-4e7f-a1c5-6d8b2e0f9a37", "client_id": "8e1b5d2c-3f4a-4b6e-9c7d-1a2b3c4d5e6f",
                 "client_secret": "demo-secreto",
                 "secret_expires_at": (NOW + timedelta(days=400)).isoformat(timespec="seconds")}]},
            # Y por SAML 2.0, el AD FS de la fábrica (sus metadatos y certificados, hechos al montar la demo)
            # y un Entra ID por SAML recién dado de alta, sin su aplicación todavía (su asistente la registra)
            "saml": {"providers": [_demo_saml(), {
                "uid": ENTRAID_SAML_UID, "label": "Entra ID (SAML)", "preset": "entraid",
                "email_attribute": SAML_EMAIL, "groups_attribute": f"{SAML_ROLE_BASE}/groups",
                "name_attribute": "http://schemas.microsoft.com/identity/claims/displayname",
                "roles_attribute": f"{SAML_ROLE_BASE}/role"}]},
            # Y el Active Directory de la oficina, por LDAP (usuario y contraseña; abrir su pestaña no conecta)
            "ldap": {"providers": [{
                "uid": LDAP_UID, "label": "Active Directory de la oficina", "preset": "ad", "enabled": True,
                "server": "dc1.oficina.local dc2.oficina.local", "security": "tls", "base_dn": "DC=oficina,DC=local",
                "bind_dn": "CN=storageweb,OU=Servicios,DC=oficina,DC=local", "bind_password": "demo-secreto",
                "allowed_groups": ["storageweb"], "role_mappings": {"storageweb": "user", "domain admins": "admin"}}]}},
        "storage": {
            "home_template": f"{shown}/homes/{{username}}", "hidden_patterns": ["Thumbs.db", "*.tmp"],
            "shares": [
                share("proyectos", "Proyectos", users=["ana.garcia"], groups=["diseno", "comerciales"], quota_mb=20480),
                share("contabilidad", "Contabilidad", users=[], groups=["contabilidad", "direccion"],
                      read_only_groups=["direccion"]),
                share("plantillas", "Plantillas", users=["*"], read_only_users=["*"]),
                share("marketing", "Marketing", users=[], groups=["comerciales", "diseno"]),
            ],
            "locations": [
                {"uid": NAS_UID, "type": "smb", "label": "NAS de la oficina", "host": "nas.ejemplo.local",
                 "share": "datos", "credential": CRED_UID,
                 "search_mode": "off"},       # (no existe: el índice no intenta listarlo)
            ],
            "allowed_folders": [shown],
        },
        "quotas": {"home_quota_mb": 5120, "group_quotas": {"diseno": 10240}},
        # El índice de búsqueda (con sus huellas): Buscar → Duplicados y Sistema → Buscador con sus cifras
        "finder": {"engine": "index"},
        "security": {"password_reject_words": ["ejemplo"], "credentials": [
            {"uid": CRED_UID, "label": "Cuenta de servicio del dominio", "kind": "password",
             "description": "La cuenta con la que StorageWeb entra en el NAS. La gestiona Sistemas.",
             "username": "OFICINA\\storageweb", "password": "demo-secreto",
             "rotate_by": (NOW + timedelta(days=27)).date().isoformat(), "warn_days": 30,
             "changed_at": (NOW - timedelta(days=338)).isoformat(timespec="seconds"), "changed_by": "ana.garcia"},
            {"uid": CRED_S3_UID, "label": "Clave de S3 de copias", "kind": "access_key",
             "access_key": "AKIADEMO7QX2", "secret_key": "demo-secreto",
             "changed_at": (NOW - timedelta(days=720)).isoformat(timespec="seconds"), "changed_by": "ana.garcia"},
        ]},
        # Correo, Teams y Telegram encendidos (la demo no sale del equipo: lo enviado es un historial inventado)
        "notifications": {
            "email": {"enabled": True, "method": "graph", "graph_auth": "app", "graph_tenant_id": TENANT,
                      "graph_client_id": "5d1c7e2a-9b3f-4c8d-a6e1-2f4b8c0d9e17", "graph_client_secret": "demo-secreto",
                      "graph_secret_expires_at": (NOW + timedelta(days=540)).isoformat(timespec="seconds"),
                      "sender": "avisos@ejemplo.com", "to": ["sistemas@ejemplo.com"]},
            "teams": {"enabled": True, "url": "https://ejemplo.webhook.office.com/workflows/demo"},
            "telegram": {"enabled": True, "token": "7000000001:AAH-demo-token-inventado-0123456789", "chats": ["-1001234567890"]},
            "events": {"user_created": ["teams"], "admin_login": ["email"]},
        },
        # El SIEM: a un colector que no hay (en este equipo, nada escucha en ese puerto): Auditoría → SIEM enseña
        # cómo va el envío y por qué no llega, sin salir del equipo
        "audit": {"syslog": f"tls://127.0.0.1:{SIEM_PORT}", "syslog_format": "cef", "forward_min_level": "info",
                  # se guarda desde Información: Ajustes → Niveles enseña tachada la Depuración en lo que ve cada persona
                  "min_level": "info", "own_activity_level": "info"},
        "maintenance": {"audit_keep_days": 365, "backup_keep_count": 7,
                        # el tenant es inventado: no se revisan las cuentas; la copia, cada día a las 03:00
                        "schedule": {"directory_sync": 0, "backup": 1440}, "schedule_at": {"backup": "03:00"}},
    }

    app = create_app(str(config))
    with app.app_context():
        conn = get_db()
        # Carpetas, ubicaciones y cuotas van a sus tablas, al final (las cuotas de grupo necesitan los grupos)
        entities = {key: doc[section].pop(key) for section, key in (f.split(".") for f in store.ENTITY_PATHS)}
        store.put_doc(conn, "default", doc, "demo")
        # Los proveedores de la lista (Entra ID…) son métodos de inicio de sesión desde que se leen los ajustes: sus grupos, abajo,
        # necesitan que existan (la web lo hace antes de cada petición)
        from storageweb import providers
        from storageweb.web.context import invalidate_settings, settings
        invalidate_settings()
        providers.sync(settings())

        ids = {}
        for username, name, email, source, role, extra in USERS:
            extra = dict(extra)
            quota = extra.pop("home_quota_mb", None)
            pw = generate_password_hash(PASSWORD) if source == "local" else None
            uid = users.create(conn, username=username, source=source, role=role, password_hash=pw,
                               display_name=name, email=email, **extra)
            users.update(conn, uid, locale="es", theme="system", last_login_at=_ago(hours=len(ids) * 7 + 1),
                         **({"home_quota_mb": quota} if quota else {}))
            ids[username] = uid
        group_uids = {}  # los grupos se nombran por su uid (ADR 0023): las carpetas y las cuotas, abajo, lo usan
        for name, label, description, source, external, members in GROUPS:
            gid = group_core.create_group(conn, label=label, description=description, source=source,
                                          external_id=external)
            group = group_core.get_by_id(conn, gid)
            group_uids[name] = group["uid"]
            for member in members:
                if source == "local":
                    group_core.add_member(conn, group, users.get_by_id(conn, ids[member]))
                else:  # los de Entra ID llegan con el inicio de sesión, como en la realidad
                    group_core.sync_external(conn, ids[member], source, [external])
        user_uids = {name: users.get_by_id(conn, uid)["uid"] for name, uid in ids.items()}
        for item in entities["shares"]:
            for key in ("groups", "read_only_groups"):
                item[key] = [group_uids.get(g, g) for g in item.get(key, [])]
            for key in ("users", "read_only_users"):
                if key in item:
                    item[key] = [user_uids.get(u, u) for u in item[key]]
        entities["group_quotas"] = {group_uids[g]: mb for g, mb in entities["group_quotas"].items()}
        store.apply_entities(conn, "default", store.read_entities(conn, "default"), entities, "demo")

        mozilla = "Mozilla/5.0 (%s) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
        windows, iphone = "Windows NT 10.0; Win64; x64", "iPhone; CPU iPhone OS 26_1 like Mac OS X"
        for username, agent, ip, hours in (
                ("luis.martin", f"Mozilla/5.0 ({windows}; rv:146.0) Gecko/20100101 Firefox/146.0", "192.0.2.41", 1),
                ("marta.lopez@ejemplo.com", mozilla % windows + " Edg/143.0.0.0", "198.51.100.23", 0.02),
                ("marta.lopez@ejemplo.com", f"Mozilla/5.0 ({iphone}) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Mobile/15E148 Safari/604.1",
                 "203.0.113.18", 2),
                ("carlos.diaz", mozilla % "X11; Linux x86_64", "192.0.2.77", 0.2),
                ("javier.moreno@ejemplo.com",
                 "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Safari/605.1.15",
                 "198.51.100.40", 5)):
            sid = f"demo-{username}-{ip}"
            sessions.create(conn, sid, ids[username], ip, agent)
            conn.execute("UPDATE sessions SET created_at = ?, last_seen_at = ? WHERE id = ?",
                         (_ago(hours=hours + 2), _ago(hours=hours), sid))
        ana = users.get_by_id(conn, ids["ana.garcia"])
        # Aplicaciones y API: tokens con su último uso y el programa con que se usaron (api_tokens.last_user_agent)
        for who, name, scope, days, used, ip, agent in (
                ("ana.garcia", "Visual Studio Code (PORTATIL-ANA)", "write", 90, 0.1, "192.0.2.15", "StorageWeb-Sync/0.8.1 (Visual Studio Code 1.107.0; PORTATIL-ANA)"),
                ("ana.garcia", "Script de copias", "read", 90, 30, "192.0.2.15", "python-requests/2.32"),
                ("luis.martin", "Copias nocturnas", "write", 365, 3, "198.51.100.120", "rclone/v1.68.1"),
                ("elena.navarro", "Unidad de red casa", "read", 365, 2, "203.0.113.44",
                 "Microsoft-WebDAV-MiniRedir/10.0.22631"),
                ("javier.moreno@ejemplo.com", "Visual Studio Code (MAC-JAVIER)", "write", 90, 26, "198.51.100.40", "StorageWeb-Sync/0.8.0 (Cursor 2.2.0; MAC-JAVIER)"),
                ("carlos.diaz", "Script viejo", "read", 0, 24 * 140, None, "curl/8.4.0")):
            _plain, tid = tokens.create(conn, users.get_by_id(conn, ids[who]), label=name, scope=scope, days=days)
            conn.execute("UPDATE api_tokens SET last_used_at = ?, last_ip = ?, last_user_agent = ?, created_at = ? WHERE id = ?",
                         (_ago(hours=used), ip, agent, _ago(hours=used + 200), tid))
        # Una cuenta de servicio con su token, y uno de una persona por recoger
        from storageweb.core import accounts, token_offers
        service = users.get_by_id(conn, accounts.create_service_account(conn, label="Escáner de la oficina", role="user"))
        _plain, tid = tokens.create(conn, service, label="Escáner de recepción", scope="write", days=365)
        conn.execute("UPDATE api_tokens SET last_used_at = ?, last_ip = ?, last_user_agent = ?, created_at = ? WHERE id = ?",
                     (_ago(hours=1), "192.0.2.60", "curl/8.11.0", _ago(hours=24 * 12), tid))
        token_offers.offer(conn, users.get_by_id(conn, ids["elena.navarro"]), app.extensions["storageweb.runtime"].current(conn),
                           label="Informe mensual", scope="read", days=90, note="Para el script que baja las ventas el día 1.")
        # Y los que ya no valen (el histórico): dos revocados, uno con su motivo, y uno que caducó
        for who, name, reason, note, hours in (
                ("luis.martin", "Portátil antiguo", "admin", "Portátil perdido en el tren.\nAvisó el lunes; ya tiene uno nuevo.", 50),
                ("elena.navarro", "Copia de las fotos", "owner", None, 24 * 9),
                ("carlos.diaz", "Informe mensual", None, None, 24 * 20)):
            _plain, tid = tokens.create(conn, users.get_by_id(conn, ids[who]), label=name, scope="write", days=90)
            conn.execute("UPDATE api_tokens SET last_used_at = ?, last_ip = ?, last_user_agent = ?, created_at = ? WHERE id = ?",
                         (_ago(hours=hours + 5), "198.51.100.23", "rclone/v1.68.1", _ago(hours=hours + 24 * 90), tid))
            if reason:
                by = "ana.garcia" if reason == "admin" else who
                conn.execute("UPDATE api_tokens SET revoked_at = ?, revoked_by = ?, revoked_by_id = ?, revoke_reason = ?, revoke_note = ?"
                             " WHERE id = ?", (_ago(hours=hours), by, ids[by], reason, note, tid))
            else:
                conn.execute("UPDATE api_tokens SET expires_at = ?, expired_at = ? WHERE id = ?", (_ago(hours=hours), _ago(hours=hours), tid))
        conn.commit()

        # Verificación en dos pasos: Luis la tiene (pantalla del código al entrar) y Ana, un alta a medias (el QR)
        from storageweb.core import mfa
        from storageweb.core.mfa import totp
        key = app.extensions["storageweb.runtime"].encryption_key
        luis = users.get_by_id(conn, ids["luis.martin"])
        setup = mfa.enroll_begin(conn, key, luis, "StorageWeb")
        mfa.enroll_confirm(conn, key, luis, totp.code_at(setup["secret"], totp.current_step()))
        mfa.enroll_begin(conn, key, ana, "StorageWeb")

        from storageweb.db.repositories import favorites
        for root, rel, is_dir in (("home", "Documentos/Informes", True), (SHARE_UIDS["proyectos"], "Web corporativa", True),
                                  ("home", "Plan de proyecto.md", False)):
            favorites.add(conn, ana["id"], root, rel, is_dir)

        blocking.allow(conn, "192.0.2.0/24", by="ana.garcia", note="Oficina central")
        blocking.ban(conn, "203.0.113.0/24", by="ana.garcia", note="Intentos de acceso repetidos")

        for minutes, username, action, target, ip, detail in sorted(AUDIT, key=lambda a: -a[0]):  # en orden
            audit.log(conn, action, target, username=username, ip=ip, detail=detail)
            conn.execute("UPDATE audit_log SET at = ? WHERE id = (SELECT MAX(id) FROM audit_log)",
                         (_ago(minutes=minutes),))
        # Las sesiones abiertas de los que entraron en ese registro empezaron entonces: así su ficha dice con qué entraron
        # El prefijo de cada token sale al azar: lo que dice la auditoría de cada uno se escribe ahora, y así su ficha dice cuándo se creó
        for token in tokens.list_all(conn):
            until = (token["expires_at"] or "never")[:10]
            conn.execute("UPDATE audit_log SET detail = ? || ' ' || detail WHERE action = 'api_token_created' AND target = ? AND username = ?",
                         (tokens.audit_detail(token, until=until), token["label"], token["username"]))
        conn.execute("""UPDATE sessions SET created_at = a.at FROM audit_log a, users u WHERE u.id = sessions.user_id
                        AND a.action = 'login' AND a.username = u.username AND a.ip = sessions.ip""")
        _demo_saml_seen(conn)
        conn.commit()
        _demo_recent(conn)
        _demo_search_history(conn)

        runtime = app.extensions["storageweb.runtime"]
        _demo_backups(conn, runtime)
        _fake_advisories(conn)
        _demo_links(app, conn, runtime, ids)
        _demo_trash(conn, runtime, ids, homes, shares)
        _demo_roles(conn, ids)
        _demo_maintenance(conn, runtime)
        _demo_integrity(conn, runtime)
        # (el archivo del enlace de la demo, fuera de la cuarentena: si no, su página diría «no disponible»)
        conn.execute("UPDATE integrity_events SET state = 'closed', closed_reason = 'accepted', closed_at = ?, closed_by = 'ana.garcia' "
                     "WHERE rel = 'Web corporativa/Briefing web.pdf' AND state = 'open'", (_ago(minutes=1),))
        conn.commit()
        _demo_notifications(conn, ids)
    return config


def _demo_notifications(conn, ids) -> None:
    """El historial de *Sistema → Notificaciones*: unos envíos ya hechos (la demo no puede enviar nada)."""
    from storageweb.core.notifications.delivery import HEALTH_KEY
    from storageweb.core import maintenance
    from storageweb.core import notifications
    from storageweb.db.repositories import notifications as repo
    from storageweb.db.repositories import users

    # Ana tiene su Telegram vinculado y elige por dónde le llega cada aviso (Mi perfil → Notificaciones)
    users.update(conn, ids["ana.garcia"], telegram_chat_id="5550001")
    notifications.save_choices(conn, users.get_by_id(conn, ids["ana.garcia"]),
                        {"link_uploaded": ["email", "telegram"], "link_downloaded": ["telegram"], "link_expiring": ["email"],
                         "new_login": ["email", "telegram"], "account_security": ["email", "telegram"],
                         "quota_near": ["email"]}, ["email", "telegram"])

    def audit_event(minutes, action, target, username=None, ip=None, detail=None, level="info"):
        return {"kind": "audit", "audit_row": {"at": _ago(minutes=minutes), "level": level, "username": username,
                                           "action": action, "target": target, "ip": ip, "detail": detail}}
    rows = [
        (2900, "user_created", "teams", "admin", None, audit_event(2900, "user_created", "carlos.diaz",
                                                                   "ana.garcia", "192.0.2.15", "source=local role=user"),
         "sent", "Teams", None),
        (1500, "alert", "email", "admin", None, {"kind": "alert", "state": "new", "key": "backup_stale",
                                                 "title": "Las copias automáticas no se están haciendo",
                                                 "tone": "warn", "page": "backups"},
         "sent", "sistemas@ejemplo.com, ana.garcia@ejemplo.com", None),
        (1500, "alert", "teams", "admin", None, {"kind": "alert", "state": "new", "key": "backup_stale",
                                                 "title": "Las copias automáticas no se están haciendo",
                                                 "tone": "warn", "page": "backups"}, "sent", "Teams", None),
        (300, "link_uploaded", "email", "user", ids["luis.martin"],
         audit_event(300, "link_uploaded", "home:/Recibido/Factura 2026-118.pdf", None, "198.51.100.77",
                     "link=4f2a91c0 owner=luis.martin size=482133"), "sent", "luis.martin@ejemplo.com", None),
        (95, "ip_banned", "email", "admin", None,
         audit_event(95, "ip_banned", "203.0.113.58", None, "203.0.113.58", "trigger=auto reason=login_failed count=20", "critical"),
         "sent", "sistemas@ejemplo.com, ana.garcia@ejemplo.com", None),
        (95, "ip_banned", "teams", "admin", None,
         audit_event(95, "ip_banned", "203.0.113.58", None, "203.0.113.58", "trigger=auto reason=login_failed count=20", "critical"),
         "sent", "Teams", None),
        # Seguridad → Bloqueos → Avisos: un nombre trampa y una entrada bloqueada (Teams no llegó una vez)
        (620, "login_blocked", "email", "admin", None,
         audit_event(620, "login_blocked", None, "pedro.sanz", "198.51.100.44", None, "critical"),
         "sent", "sistemas@ejemplo.com, ana.garcia@ejemplo.com", None),
        (620, "login_blocked", "teams", "admin", None,
         audit_event(620, "login_blocked", None, "pedro.sanz", "198.51.100.44", None, "critical"),
         "failed", "Teams", "HTTP 502"),
        (25, "ip_banned", "email", "admin", None,
         audit_event(25, "ip_banned", "198.51.100.23", None, "198.51.100.23", 'trigger=auto reason=trap name="admin"', "critical"),
         "sent", "sistemas@ejemplo.com, ana.garcia@ejemplo.com", None),
        (25, "ip_banned", "teams", "admin", None,
         audit_event(25, "ip_banned", "198.51.100.23", None, "198.51.100.23", 'trigger=auto reason=trap name="admin"', "critical"),
         "sent", "Teams", None),
        (40, "new_login", "email", "user", ids["elena.navarro"],
         audit_event(40, "login", None, "elena.navarro", "198.51.100.31", "method=local"), "skipped", None,
         "not wanted"),
    ]
    for minutes, event, channel, audience, user_id, payload, state, recipient, error in sorted(rows, key=lambda r: -r[0]):   # en orden
        rid = repo.add(conn, event, channel, audience, payload, user_id=user_id)
        conn.execute("""UPDATE notifications SET created_at = ?, state = ?, recipient = ?, error = ?, tries = ?,
                        sent_at = ? WHERE id = ?""",
                     (_ago(minutes=minutes), state, recipient, error, 1 if state == "sent" else 0,
                      _ago(minutes=minutes - 0.5) if state == "sent" else None, rid))
    conn.commit()
    maintenance.put_state(conn, HEALTH_KEY, {"email": {"ok": True, "error": None, "at": _ago(minutes=95)},
                                             "teams": {"ok": True, "error": None, "at": _ago(minutes=95)}})


def _demo_backups(conn, runtime) -> None:
    """Unas copias de días distintos, como las deja la tarea y la web (Sistema → Copias de seguridad): el fichero con
    su fecha en el nombre y en el disco, y su ``backup_created`` en la auditoría; una descargada."""
    import os
    from storageweb import clock
    from storageweb.core import audit, backups, maintenance
    from storageweb.core.backups import archive
    cfg = runtime.current(conn)
    # Las automáticas, a las 03:00 (su hora en la programación de la demo); la hecha a mano, la tarde de anteayer
    local = NOW.astimezone(clock.zone_of(cfg))
    last = local.replace(hour=3, minute=0, second=4)
    last = last if last <= local else last - timedelta(days=1)
    for back, user, trigger in ((timedelta(days=3), "system", "auto"), (timedelta(days=2), "system", "auto"),
                                (timedelta(hours=34), "ana.garcia", "web"), (timedelta(days=1), "system", "auto"),
                                (timedelta(0), "system", "auto")):
        when = (last - back).astimezone(timezone.utc)
        made = backups.create_backup(cfg, by_hand=trigger == "web")
        label = f"{archive.MANUAL_LABEL}-" if trigger == "web" else ""
        path = made.with_name(f"{archive.PREFIX}{label}{when.strftime('%Y%m%d-%H%M%S')}{archive.SUFFIX}")
        known = archive.saved_info(made)                 # lo que se guarda al lado va con ella, con su fecha
        archive.info_path(made).unlink()
        os.replace(made, path)
        os.utime(path, (when.timestamp(), when.timestamp()))
        archive.write_info(path, {**known["manifest"], "created_at": clock.iso(when)}, known["sizes"])
        audit.log(conn, "backup_created", path.name, username=user, ip="192.0.2.15" if trigger == "web" else None,
                  detail=f"trigger={trigger}")
        conn.execute("UPDATE audit_log SET at = ? WHERE id = (SELECT MAX(id) FROM audit_log)", (clock.iso(when),))
        if trigger == "web":
            audit.log(conn, "backup_downloaded", path.name, username=user, ip="192.0.2.15")
            conn.execute("UPDATE audit_log SET at = ? WHERE id = (SELECT MAX(id) FROM audit_log)",
                         (clock.iso(when + timedelta(minutes=3)),))
    maintenance.put_state(conn, "backup", clock.iso(last.astimezone(timezone.utc)))      # la última vez de la tarea
    conn.commit()


def _demo_maintenance(conn, runtime) -> None:
    """Las tareas de mantenimiento, ya hechas: la última vez, lo que encontraron y un historial de unas cuantas
    vueltas. Así el programador (que la demo sí arranca) no tiene ninguna pendiente mientras se hacen las capturas."""
    from storageweb.clock import now_iso
    from storageweb.core import maintenance
    cfg = runtime.current(conn)
    for round_ in range(3):
        for task in maintenance.tasks():
            # (las vulnerabilidades ya están, inventadas; la copia, hecha arriba). El espacio del almacenamiento
            # guarda un dato por día y deja un apunte en la auditoría cada vez: una sola (si no, la actividad del
            # Resumen sería tres veces lo mismo)
            if round_ and task.name == "storage_usage":
                continue
            if task.hours(cfg) and task.name not in ("vulnerability_check", "backup"):
                maintenance.run_task(conn, cfg, task)
    maintenance.put_state(conn, "vulnerability_check", now_iso())          # (saldría a internet: la demo no puede)
    # Almacenamiento externo: el NAS de la demo (desde aquí no se llega) con su última prueba y su espacio
    from storageweb.core import locations as location_core, people
    # (un mes de pruebas, con una noche que no contestó)
    for day in range(29, 0, -1):
        failed = day == 9
        for hours in ((1, 0) if failed else (0,)):
            location_core.note_tests(conn, {NAS_UID: {
                "ok": not hours, "error": "Connection timed out" if hours else None, "ms": None,
                "at": _ago(days=day, hours=2 + hours), "test_origin": "task"}})
    location_core.note_tests(conn, {NAS_UID: {"ok": True, "error": None, "ms": 38, "at": _ago(hours=2), "test_origin": "web"}})
    # (8 días de historia: unos 4 GB más al día, para el ritmo y «se llenaría en»)
    space = maintenance.state(conn).get("storage_space") or {}
    total, free = NAS_SPACE["total"], NAS_SPACE["free"]
    history = [{"date": (NOW - timedelta(days=d)).date().isoformat(), "used": total - free - d * 4 * 1024 ** 3}
               for d in range(7, -1, -1)]
    # y dos meses de lo usado en el servidor (Resumen → Espacio, «Cómo crece»): sube, con una limpieza por el medio
    space["history"] = [{"date": (NOW - timedelta(days=d)).date().isoformat(),
                         "used": int((799 - d * 9 + (60 if d > 24 else 0) - d * 7 % 5) * 1024 ** 3)} for d in range(60, -1, -1)]
    space.setdefault("locations", {})[NAS_UID] = {"ok": True, "total": total, "free": free,
                                                        "at": _ago(hours=2), "history": history}
    # y lo que ocupa cada cosa en el disco del servidor (*Qué lo ocupa*): lo que midió la tarea aquí son unos KB
    gb = 1024 ** 3
    server = space.get("server") or {}
    server.update(parts={"shares": 408 * gb, "homes": 126 * gb, "backups": 10 * gb, "data": 9 * gb},
                  shares=[{"uid": uid, "used": size * gb, "size_complete": True}
                          for uid, size in zip(SHARE_UIDS.values(), (214, 96, 58, 40), strict=False)],
                  homes=[{"uid": u["uid"], "used": size * gb, "size_complete": True}
                         for u, size in zip(people.list_all(conn, enabled=True), (48, 31, 22, 14, 11), strict=False)],
                  duplicates={"count": 812, "size": 24 * gb})
    maintenance.put_state(conn, "storage_space", {**space, "server": server})
    # Base de datos: dos semanas de tamaño (la tarea anota uno al día) y una comprobación de integridad
    from storageweb.core import database
    from storageweb.db.connection import page_stats
    pages = page_stats(conn)
    size = pages["pages"] * pages["page_size"]                        # el archivo (sin el WAL de este momento)
    maintenance.put_state(conn, database.SIZE_KEY, [
        {"date": (NOW - timedelta(days=d)).date().isoformat(), "size": int(size * (1 - d * 0.03))} for d in range(13, -1, -1)])
    database.check_integrity(conn, "ana.garcia")
    _demo_maintenance_week(conn, cfg)
    _demo_maintenance_runs(conn)


def _demo_maintenance_week(conn, cfg) -> None:
    """Mantenimiento → Ahora: una semana de ejecuciones (el resumen por tarea y hora), como si el programador llevara
    días en marcha: las de cada pocos minutos, cada hora; las diarias, a las 03:00. El índice pone al día archivos de
    vez en cuando, la revisión de las cuentas cambia algún grupo, las vulnerabilidades avisan cada día y la
    integridad, dos días."""
    from storageweb.db.repositories import maintenance_hours as hours_repo
    from storageweb.core import maintenance
    every = {t.name: t.interval(cfg) for t in maintenance.tasks() if t.interval(cfg)}
    for day in range(6, 0, -1):
        for hour in range(24):
            when = (NOW - timedelta(days=day)).replace(hour=hour, minute=0, second=0, microsecond=0)
            stamp = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:00:00+00:00")
            for name, minutes in every.items():
                if minutes > 60 and hour != 3:
                    continue
                outcome, figures, seconds = "ok", {}, 0.4
                if name == "finder_index" and hour % 5 == 0:
                    outcome, figures, seconds = "fixed", {"fixed:changed": 12 + hour}, 6.0
                elif name == "directory_sync" and hour == 9 and day % 2:
                    outcome, figures = "fixed", {"fixed:updated": 2}
                elif name == "vulnerability_check":
                    outcome, figures, seconds = "warn", {"warn:behind": 7}, 4.0
                elif name == "integrity_check" and day in (2, 5):
                    outcome, figures, seconds = "warn", {"warn:outside": 3}, 12.0
                elif name == "backup":
                    seconds = 3.0
                hours_repo.add(conn, name, stamp, outcome, False, seconds, figures)


def _demo_maintenance_runs(conn) -> None:
    """El historial de cada tarea (Mantenimiento → Tareas programadas → Historial): las ejecuciones que encontraron algo se
    guardan enteras; aquí, una docena más de cada una que tenga la suya, a su ritmo y en orden."""
    from storageweb.core import maintenance
    from storageweb.db.repositories import maintenance_runs as runs_repo
    from storageweb.clock import iso, parse_iso
    tasks = {t.name: t for t in maintenance.tasks()}
    kept = {name: runs_repo.recent_of(conn, name, 1) for name in tasks}
    conn.execute("DELETE FROM maintenance_runs")
    past = []
    for name, rows in kept.items():
        for row in rows:
            minutes = max(60, int(tasks[name].minutes or 1440))
            first = parse_iso(row["started_at"])
            past += [(first - timedelta(minutes=minutes * n), name, row) for n in range(12, -1, -1)]
    for started, name, row in sorted(past, key=lambda item: item[0]):
        seconds = row["duration_seconds"]
        runs_repo.add(conn, name, iso(started), iso(started + timedelta(seconds=seconds)), seconds, "system", False, row["result"])


def _demo_integrity(conn, runtime) -> None:
    """Seguridad → Integridad con algo que enseñar: dos archivos cambiados fuera de StorageWeb, uno que ya no coincide
    con su huella, un cambio masivo de hace un rato (extensiones .locked) y 30 días de evolución. Con las funciones de
    verdad (core/integrity): solo las fechas y los archivos son inventados."""
    import random
    from storageweb.core import integrity
    from storageweb.core.finder import index
    cfg = runtime.current(conn)
    roots = index.index_roots(conn, cfg)
    files = conn.finder().execute("SELECT place, rel, size, mtime, hash, verified_at FROM finder_files "
                                  "WHERE gone_at IS NULL AND hash != '' ORDER BY size DESC").fetchall()
    shared = [f for f in files if roots.get(f["place"], {}).get("address") == "proyectos"]
    if len(shared) < 3:
        return
    rng = random.Random(7)
    for f, grown in ((shared[0], 3_481_600), (shared[1], -1_258_291)):
        root = roots[f["place"]]
        integrity.record_outside(conn, cfg, f["place"], root, f["rel"], "modified",
                                 {"size": f["size"], "mtime": f["mtime"], "hash": f["hash"], "verified_at": _ago(days=3)},
                                 {"size": f["size"] + grown, "mtime": f["mtime"] + 3600, "hash": ""},
                                 (NOW - timedelta(hours=5 + grown % 7)).timestamp())
    f = shared[2]
    integrity.record_mismatch(conn, cfg, f["place"], roots[f["place"]], f["rel"],
                              {"size": f["size"], "mtime": f["mtime"], "hash": f["hash"], "verified_at": _ago(days=29)},
                              {"size": f["size"], "mtime": f["mtime"], "hash": "9f" * 32})
    place = shared[0]["place"]
    for day in range(1, 30):                                     # la evolución: lo normal de cada día
        when = (NOW - timedelta(days=day, hours=rng.randint(0, 8))).timestamp()
        for what, top in (("modified", 6), ("created", 4), ("removed", 2)):
            if rng.random() < 0.6:
                integrity.add_activity(conn, place, what, when, rng.randint(1, top))
        integrity.add_activity(conn, place, "verified", when, rng.randint(150, 400))
    integrity.add_activity(conn, place, "mismatch", (NOW - timedelta(days=1)).timestamp())
    names = ["Presupuesto", "Contrato", "Informe", "Factura", "Acta", "Plano"]
    changed = [{"kind": "created", "rel": f"Web corporativa/{names[i % 6]} {i + 1}.pdf.locked", "ext": "locked"}
               for i in range(312)]
    integrity.add_activity(conn, place, "created", (NOW - timedelta(minutes=48)).timestamp(), 312)
    integrity.check_mass(conn, cfg, roots, {place: changed})
    conn.commit()


def _demo_trash(conn, runtime, ids, homes, shares) -> None:
    """Lo que Ana borró estos días (la papelera, en sus dos vistas): primero se crea y luego se borra de verdad
    (core/trash.discard), como desde la web; después, la fecha de cada borrado."""
    from storageweb.core import storage, trash
    from storageweb.db.repositories import users
    tops = {"home": homes / "ana.garcia", "proyectos": shares / "proyectos"}
    for root, rel, size, days in TRASH:
        if size is not None:
            _file(tops[root] / rel, size, days + 20)
    cfg = runtime.current(conn)
    ana = users.get_by_id(conn, ids["ana.garcia"])
    for root, rel, size, days in TRASH:
        if root == "home" and "/" in rel:
            continue                                       # va con su carpeta
        trash.discard(conn, cfg, storage.root_at(ana, cfg, root), rel, ana)
        conn.execute("UPDATE trash_items SET deleted_at = ? WHERE id = (SELECT MAX(id) FROM trash_items)",
                     (_ago(days=days, hours=3),))
    conn.commit()


def _demo_roles(conn, ids) -> None:
    """Un rol propio (Acceso → Roles), que tiene Carlos."""
    from storageweb.core import roles
    from storageweb.db.repositories import users
    key = roles.create(conn, "Revisores", "Descargan, comparten y recuperan lo borrado; no suben ni cambian nada",
                       permissions=("download", "share_links", "view_trash"), username="ana.garcia")
    users.update(conn, ids["carlos.diaz"], role=key)
    conn.commit()


def _demo_recent(conn) -> None:
    """«Recientes» de cada persona, de lo abierto, descargado, subido o editado en el historial inventado (lo que
    haría StorageWeb al usarlo: core/recent.note)."""
    from storageweb.core import recent
    from storageweb.db.repositories import users
    rows = conn.execute("""SELECT username, target, action, MAX(at) AS at FROM audit_log
                           WHERE action IN ('download', 'upload', 'edit') AND target LIKE '%:/%'
                           GROUP BY username, target ORDER BY MAX(at)""").fetchall()
    for row in rows:
        user = users.get_by_username(conn, row["username"])
        root, _sep, rel = row["target"].partition(":/")
        root = SHARE_UIDS.get(root, root)                   # guarda la clave de la carpeta: el uid de una compartida
        if user is not None and rel:
            recent.note(conn, user, root, rel, row["action"])
            conn.execute("UPDATE recent_items SET last_used_at = ? WHERE user_id = ? AND root_key = ? AND rel = ?",
                         (row["at"], user["id"], root, rel))
    conn.commit()


def _demo_search_history(conn) -> None:
    """El historial de búsquedas de Ana (Buscar → Historial): unas fijadas y unas cuantas de los últimos días, con lo
    que encontraron (lo que apuntaría core/finder/history al buscar)."""
    from storageweb.core import people
    from storageweb.core.finder import history
    user = people.get_by_username(conn, "ana.garcia")
    items = [  # q, match, inside, hace (horas), veces, encontrados, fijada
        ("presupuesto", "all", False, 2, 7, 6, True),
        ("informe ext:pdf", "all", False, 30, 4, 5, True),
        ('contenido:"orden de compra"', "all", False, 1, 1, 2, False),
        ("acta reunión", "any", False, 3, 2, 3, False),
        ("tamaño:>10MB", "all", False, 26, 1, 4, False),
        ("plan -borrador", "all", True, 27, 3, 2, False),
        ("maquetas tipo:imagen", "all", False, 29, 1, 8, False),
        ("factura modificado:<30d", "all", False, 74, 1, 0, False),
        ('logo en:"Web corporativa"', "all", False, 76, 2, 3, False),
    ]
    entries = [{"q": q, "match": m, "search_content": inside, "at": _ago(hours=h), "count": n, "found": found, "has_more": False,
                "pinned": pinned} for q, m, inside, h, n, found, pinned in sorted(items, key=lambda i: i[3])]
    people.set_ui_pref(conn, user, history.SEARCHES_KEY, entries)
    conn.commit()


DEMO_LINK = {}   # el token de un enlace de la demo, para capturar su página pública


def _demo_links(app, conn, runtime, ids) -> None:
    """Unos enlaces para compartir: los de Ana (Mi perfil → Enlaces) y uno de Luis (Acceso → Enlaces)."""
    from storageweb.core import links, storage
    from storageweb.db.repositories import users
    cfg = runtime.current(conn)
    key = runtime.encryption_key
    ana = users.get_by_id(conn, ids["ana.garcia"])
    home = storage.root_at(ana, cfg, "home")
    proyectos = storage.root_at(ana, cfg, "proyectos")
    _row, token = links.create(conn, cfg, key, ana, proyectos, "Web corporativa", days=30,
                               note="Las maquetas y el briefing de la web nueva. Cualquier duda, me escribes.")
    DEMO_LINK["token"] = token
    # Uno a un archivo, con límite de descargas y mensaje (la página de un archivo: tiempo, descargas y huella)
    brief, token = links.create(conn, cfg, key, ana, proyectos, "Web corporativa/Briefing web.pdf", days=7, max_downloads=10,
                                note="Te paso el briefing revisado: mira el apartado de plazos.")
    DEMO_LINK["file"] = token
    conn.execute("UPDATE share_links SET downloads = 3 WHERE rel = 'Web corporativa/Briefing web.pdf'")
    _link_story(conn, links, brief)
    links.create(conn, cfg, key, ana, home, "Informe trimestral T3.pdf", days=7, password="cliente-norte-2026",
                 max_downloads=5)
    links.create(conn, cfg, key, ana, home, "Documentos/Contratos", mode="upload", days=30,
                 note="Sube aquí el contrato firmado.")
    conn.execute("UPDATE share_links SET downloads = 3 WHERE max_downloads = 5")
    conn.commit()


def _link_story(conn, links, link) -> None:
    """Lo que ha pasado con el enlace del briefing (la página de su actividad): visitas en tramos desde dos sitios a lo
    largo de unos días, sus tres descargas, un tramo largo que parece un programa y un intento ya caducado de otro."""
    firefox = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0"
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
    story = []                       # (hace cuántos minutos, suceso, ip, navegador, detalle)
    for minute in range(4):
        story.append((5 * 1440 + 30 - minute, "opened", "203.0.113.24", firefox, None))
    story.append((5 * 1440 + 25, "download", "203.0.113.24", firefox, "size=1843200"))
    story += [(4 * 1440 + 600 - s // 20, "opened", "198.51.100.40", iphone, None) for s in range(0, 2 * 60 * 20, 60)][:2]
    story.append((3 * 1440 + 200, "password_failed", "192.0.2.77", firefox, None))
    story += [(2 * 1440 + 300 - s / 6, "opened", "192.0.2.77", firefox, None) for s in range(36)]        # un programa
    story.append((1440 + 90, "opened", "203.0.113.24", firefox, None))
    story.append((1440 + 88, "download", "203.0.113.24", firefox, "size=1843200"))
    story.append((95, "opened", "198.51.100.40", iphone, None))
    story.append((93, "download", "198.51.100.40", iphone, "size=1843200"))
    for minutes, event, ip, agent, detail in sorted(story, key=lambda item: -item[0]):
        links.record(conn, link, event, ip=ip, user_agent=agent, detail=detail)
        when = (NOW - timedelta(minutes=minutes)).isoformat(timespec="seconds")
        conn.execute("UPDATE share_link_events SET at = ? WHERE id = (SELECT MAX(id) FROM share_link_events)", (when,))


def _demo_history(conn, result: dict) -> None:
    """El historial de la pestaña Ahora de Vulnerabilidades: unas semanas de comprobaciones inventadas a partir de la de
    hoy (las versiones nuevas aún no salidas entonces, una vulnerabilidad que se arregló, dos bibliotecas que se
    actualizaron y la del ejemplo, vulnerable desde hace 12 días)."""
    from datetime import timedelta

    from storageweb import clock, versions
    from storageweb.core.advisories import history as advisory_history

    now = clock.utcnow()
    for days in (56, 49, 45, 42, 35, 28, 21, 18, 14, 12, 10, 7, 4, 2):
        when = now - timedelta(days=days)
        rows = []
        for row in result["rows"]:
            row = dict(row)
            name = versions.canonical(row["name"])
            published = versions.days_since(row.get("latest_at") or "", now)
            if row.get("state") == "behind" and published is not None and published < days:   # aún no había salido
                mature = versions.days_since(row.get("mature_at") or "", now)
                if row.get("mature") and mature is not None and mature >= days:
                    row.update(latest=row["mature"], latest_at=row["mature_at"], mature="")
                else:
                    row.update(state="current", latest=row["installed"])
            if row["name"] == FAKE_LIBRARY["name"] and days > 12:
                row["vulns"] = []
            if name in ("cryptography", "requests") and days > (20 if name == "requests" else 9):
                row.update(installed=_bump(row["installed"], -1), state="behind", latest=row["installed"],
                           latest_at=clock.iso_ago(days=(32 if name == "requests" else 22)))
            if name == "pyspnego" and days in (49, 45):
                row["vulns"] = [{"id": "GHSA-demo-0002", "severity": "moderate"}]
            rows.append(row)
        advisory_history.record(conn, {"at": when.isoformat(), "min_days": 7, "vulns_ok": True, "rows": rows}, 365,
                                now=when)
    advisory_history.record(conn, result, 365, now=now)


def _bump(version: str, step: int) -> str:
    """``version`` con su última parte numérica ``step`` más arriba: 3.1.6 → 3.1.7."""
    parts = version.split(".")
    for i in range(len(parts) - 1, -1, -1):
        if parts[i].isdigit():
            parts[i] = str(int(parts[i]) + step)
            return ".".join(parts[:i + 1])
    return version + f".{step}"


def _fake_advisories(conn) -> None:
    """La comprobación de vulnerabilidades, hecha de verdad (core/advisories.check) pero contra respuestas
    inventadas: la demo no sale del equipo."""
    import urllib.parse

    from storageweb import clock, httpclient, versions
    from storageweb.core import advisories, maintenance
    from storageweb.providers import osv

    # También para la comprobación automática del servidor (vulnerability_check), que la repite al arrancar
    real_rows = advisories.default_rows
    advisories.default_rows = lambda *args, **kwargs: real_rows(*args, **kwargs) + [FAKE_LIBRARY]
    rows = advisories.default_rows()
    installed = {versions.canonical(r["name"]): r["installed"] for r in rows}

    # Lo que contestarían OSV.dev, PyPI y npm, en el único punto por el que salen los proveedores
    # (storageweb.httpclient.transport); lo demás, al transporte de verdad (que no sale del equipo: _block_outbound)
    real = httpclient.transport
    sources = ("api.osv.dev", "pypi.org", "registry.npmjs.org")

    def answer(method, url, headers, data, timeout, verify, max_bytes):
        if urllib.parse.urlsplit(url).hostname not in sources:
            return real(method, url, headers, data, timeout, verify, max_bytes)
        if url == osv.BATCH_URL:
            queries = json.loads(data)["queries"]
            payload = {"results": [
                {"vulns": [{"id": FAKE_ADVISORY["id"]}]} if q["package"]["name"] == FAKE_LIBRARY["name"] else {}
                for q in queries]}
        elif url.startswith(osv.VULN_API.split("{")[0]):
            payload = FAKE_ADVISORY
        elif url.startswith("https://pypi.org/"):                       # …/<nombre>/json
            name = urllib.parse.unquote(url.rstrip("/").split("/")[-2])
            if name == FAKE_LIBRARY["name"]:
                # La última salió hace 2 días (reciente) y la 2.5.3 hace un mes: se recomienda esa
                payload = {"info": {"version": "2.6.0"}, "releases": {
                    v: [{"upload_time_iso_8601": clock.iso_ago(days=d)}]
                    for v, d in (("2.4.1", 200), ("2.5.3", 31), ("2.6.0", 2))}}
            elif versions.canonical(name) in DEMO_NEWER and installed.get(versions.canonical(name)):
                # Unas pocas con versión nueva, para que se vean los dos grupos: lista, esperando y lista con la
                # intermedia (la última aún espera)
                base = installed[versions.canonical(name)]
                ages = DEMO_NEWER[versions.canonical(name)]
                releases = {base: [{"upload_time_iso_8601": clock.iso_ago(days=400)}]}
                for step, days in enumerate(ages, 1):
                    releases[_bump(base, step)] = [{"upload_time_iso_8601": clock.iso_ago(days=days)}]
                payload = {"info": {"version": _bump(base, len(ages))}, "releases": releases}
            else:
                payload = {"info": {"version": installed.get(versions.canonical(name), "")}}
        else:                                                            # registry.npmjs.org/<nombre>
            name = urllib.parse.unquote(url.rstrip("/").split("/", 3)[-1])
            version = installed.get(versions.canonical(name), "")
            payload = {"dist-tags": {"latest": version}, "versions": {version: {}},
                       "time": {version: clock.iso_ago(days=90)}}
        return httpclient.Response(200, json.dumps(payload).encode("utf-8"))

    httpclient.transport = answer
    result = advisories.check(rows, min_days=7)
    maintenance.put_state(conn, advisories.RESULT_KEY, result)
    _demo_history(conn, result)
    conn.commit()


def _fake_services() -> None:
    """Lo que contestarían los servicios a los que la demo envía o pregunta (Microsoft Entra ID y Graph, el flujo de Teams y
    Telegram): que sí. En el mismo punto que :func:`_fake_advisories`; lo que no está aquí, al transporte de verdad."""
    import urllib.parse

    from storageweb import httpclient
    real = httpclient.transport
    names = {external: label for _key, label, _description, _source, external, _members in GROUPS if external}
    bot = {"id": 7000000001, "is_bot": True, "first_name": "Avisos de StorageWeb", "username": "storageweb_ejemplo_bot"}
    telegram = {"getMe": bot, "getChat": {"id": -1001234567890, "title": "Sistemas", "type": "supergroup"},
                "getChatMember": {"status": "member", "user": bot}, "sendMessage": {"message_id": 1}}

    def answer(method, url, headers, data, timeout, verify, max_bytes):
        where = urllib.parse.urlsplit(url)
        last = where.path.rsplit("/", 1)[-1]
        status, payload = 200, None
        if where.hostname == "login.microsoftonline.com" and last == "token":
            payload = {"token_type": "Bearer", "expires_in": 3599, "access_token": "demo"}
        elif where.hostname == "graph.microsoft.com" and last == "sendMail":
            status, payload = 202, {}
        elif where.hostname == "graph.microsoft.com" and last == "getByIds":
            payload = {"value": [{"id": uid, "displayName": names[uid], "securityEnabled": True}
                                 for uid in json.loads(data)["ids"] if uid in names]}
        elif where.hostname == "ejemplo.webhook.office.com":
            status, payload = 202, {}
        elif where.hostname == "api.telegram.org" and last in telegram:
            payload = {"ok": True, "result": telegram[last]}
        if payload is None:
            return real(method, url, headers, data, timeout, verify, max_bytes)
        return httpclient.Response(status, json.dumps(payload).encode("utf-8"))

    httpclient.transport = answer


def _demo_saml() -> dict:
    """El AD FS de la demo: sus metadatos (con un certificado de firma hecho ahora, que vence en diez años) y la
    clave y el certificado de StorageWeb para él, como al darlo de alta."""
    from storageweb.providers.saml import metadata, protocol
    _key, idp_cert = protocol.new_sp_keypair("adfs.fabrica.ejemplo.com")
    sp_key, sp_cert = protocol.new_sp_keypair("adfs")
    der = "".join(line for line in idp_cert.splitlines() if "CERTIFICATE" not in line)
    sso = "https://adfs.fabrica.ejemplo.com/adfs/ls/"
    xml = (f'<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" entityID="{SAML_IDP}">'
           '<md:IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">'
           '<md:KeyDescriptor use="signing"><ds:KeyInfo xmlns:ds="http://www.w3.org/2000/09/xmldsig#"><ds:X509Data>'
           f'<ds:X509Certificate>{der}</ds:X509Certificate></ds:X509Data></ds:KeyInfo></md:KeyDescriptor>'
           f'<md:SingleLogoutService Binding="{metadata.REDIRECT}" Location="{sso}"/>'
           f'<md:SingleSignOnService Binding="{metadata.REDIRECT}" Location="{sso}"/>'
           f'<md:SingleSignOnService Binding="{metadata.POST}" Location="{sso}"/>'
           "</md:IDPSSODescriptor></md:EntityDescriptor>")
    return {"uid": ADFS_UID, "label": "AD FS de la fábrica", "preset": "adfs", "enabled": True,
            "metadata_url": "https://adfs.fabrica.ejemplo.com/FederationMetadata/2007-06/FederationMetadata.xml",
            "metadata_xml": xml, "metadata_at": (NOW - timedelta(days=12)).isoformat(timespec="seconds"),
            "email_attribute": SAML_EMAIL, "name_attribute": SAML_NAME, "groups_attribute": SAML_GROUPS,
            "strip_domain": True, "allowed_groups": ["Fabrica-Oficina"], "diagnostics": True,
            "role_mappings": {"Fabrica-Oficina": "user", "Fabrica-Sistemas": "admin"},
            "sp_key": sp_key, "sp_cert": sp_cert}


def _demo_saml_seen(conn) -> None:
    """Lo que mandó el AD FS en el último inicio de sesión (Usuarios y roles: «Lo que manda el proveedor»)."""
    from storageweb.core import state
    state.put(conn, f"state:login_attributes:saml-{ADFS_UID}", {
        "at": _ago(minutes=95), "username": "irene.vidal",
        "values": {"NameID (urn:oasis:names:tc:SAML:1.1:nameid-format:WindowsDomainQualifiedName)":
                   [r"FABRICA\irene.vidal"], SAML_EMAIL: ["irene.vidal@ejemplo.com"],
                   SAML_NAME: ["Irene Vidal"], SAML_GROUPS: ["Fabrica-Oficina", "Fabrica-Calidad"]}})


def _fake_oidc() -> None:
    """Lo que dijo el descubrimiento del Keycloak de la demo (como si se hubiera probado la conexión): la página nunca
    conecta al abrirse, enseña lo último que se supo."""
    from storageweb.providers.oidc import client
    base = f"{OIDC_ISSUER}/protocol/openid-connect"
    client._note(OIDC_ISSUER, ok=True, document=client.summary({
        "issuer": OIDC_ISSUER, "authorization_endpoint": f"{base}/auth", "token_endpoint": f"{base}/token",
        "userinfo_endpoint": f"{base}/userinfo", "end_session_endpoint": f"{base}/logout",
        "jwks_uri": f"{base}/certs", "id_token_signing_alg_values_supported": ["RS256", "ES256"],
        "claims_supported": ["sub", "preferred_username", "email", "name", "groups"],
        "scopes_supported": ["openid", "profile", "email"]}))


def _fake_directory() -> None:
    """El directorio de Entra ID, inventado: la búsqueda y la lista de Personas → Importar, y quién tiene la
    aplicación asignada (Manuel no: sale el aviso)."""
    from storageweb.providers.entraid import directory

    people = {p["id"]: p for p in DIRECTORY}
    # Marta ya existe en la demo con su propio identificador: el del directorio es el suyo
    people["a41f7c02-9d3e-4b8a-8c51-2e6f0b9d7a14"] = {**DIRECTORY[0], "id": "a41f7c02-9d3e-4b8a-8c51-2e6f0b9d7a14"}
    del people[DIRECTORY[0]["id"]]
    ordered = sorted(people.values(), key=lambda p: p["displayName"])
    directory.search_users = lambda ecfg, text, limit=25: [
        p for p in ordered if p["displayName"].lower().startswith(text.lower())][:limit]
    directory.list_users = lambda ecfg, skiptoken="", page_size=50: (ordered, "")
    directory.get_user = lambda ecfg, oid: people.get(oid)
    directory.member_groups = lambda ecfg, oid: []
    directory.assignment = lambda ecfg: {"required": True,
                                         "users": {p["id"] for p in ordered if p["displayName"] != "Manuel Torres"}}
