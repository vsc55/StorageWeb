"""Seguridad → Bloqueos: la página que junta las reglas de bloqueo y las IPs bloqueadas. La banda, las cuatro pestañas
(Ahora, Direcciones, Cuentas, Permitidas, Reglas), los datos de Ahora (``core/blocking/page.activity``: intentos por hora, direcciones con
más fallos y si están bloqueadas o permitidas), las cuentas que el limitador frena ahora (``LoginThrottle.throttled_accounts``) y
las acciones sin recargar."""
from __future__ import annotations

import re

import pytest

from storageweb.core import audit, blocking, state
from storageweb.settings import store
from storageweb.core.blocking import page as blocking_page
from storageweb.core.throttle import LoginThrottle
from storageweb.db.repositories import ip_rules
from storageweb.web.context import get_db, login_limiter, settings
from tests.helpers import U, add_user, api_token, get_csrf, last_audit, last_detail, login, update_settings, visible


def test_the_page(admin, app):
    client, _token = admin
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    page = visible(html)
    # Exportar, siempre en la línea del paginador; con las listas vacías (direcciones, cuentas, permitidas), desactivado
    assert html.count('disabled title="La lista está vacía: no hay nada que exportar"') == 3
    assert 'class="popover export-menu"' not in html
    for tab in ("Ahora", "Direcciones", "Cuentas", "Permitidas", "Reglas"):
        assert f"<legend>{tab}</legend>" in html
    assert 'class="status-bar is-ok" id="blk-band"' in html and "Bloqueo automático encendido" in page
    assert "data-ladder" in html and "Intentos fallidos por tipo" in page and "por revisar" not in html
    assert "El bloqueo automático de IPs está apagado" not in html
    # Con el bloqueo automático apagado: naranja, y el punto en Reglas
    update_settings(app, security={"ip_ban_enabled": False})
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert 'class="status-bar is-warn" id="blk-band"' in html
    assert 'data-tab-state="warn" data-tab-state-text="El bloqueo automático de IPs está apagado"' in html


def test_now_counts_the_failed_sign_ins(admin, app):
    """Los intentos fallidos del periodo, por columna y por tipo (la unidad de red aparte; una contraseña buena de una
    cuenta desactivada no cuenta), por dirección (bloqueada o permitida) y de dónde vienen, y con qué nombres (si la
    cuenta existe)."""
    client, _token = admin
    with app.app_context():
        conn = get_db()
        for _ in range(3):
            audit.log(conn, "login_failed", None, username="ana", ip="203.0.113.9")
        audit.log(conn, "login_failed", None, username="nadie", ip="203.0.113.9", detail="reason=bad_password via=webdav")
        audit.log(conn, "mfa_failed", None, username="ana", ip="198.51.100.4")
        audit.log(conn, "csrf_rejected", None, ip="10.0.0.5")
        audit.log(conn, "login_failed", None, username="ana", ip="198.51.100.4", detail="reason=account_disabled")  # no cuenta
        audit.log(conn, "login", None, username="ana", ip="198.51.100.4")                                     # no cuenta
        blocking.ban(conn, "203.0.113.9", by="admin", note="pruebas")
        blocking.allow(conn, "198.51.100.4", by="admin")
        got = blocking_page.activity(conn, settings())
        week = blocking_page.activity(conn, settings(), "7d")
    assert got["failed"] == got["failed_24h"] == 6 and got["address_count"] == 3 and len(got["columns"]) == 24
    assert got["kinds"] == {"password": 3, "webdav": 1, "code": 1, "link": 0, "csrf": 1}
    assert got["columns"][-1]["total"] == 6 and got["columns"][-1]["percent"] == 100
    assert len(week["columns"]) == 28 and week["failed"] == 6                       # 7 días, de 6 en 6 horas
    top = {r["ip"]: r for r in got["top"]}
    assert top["203.0.113.9"]["count"] == 4 and top["203.0.113.9"]["state"] == "blocked"
    assert top["198.51.100.4"]["state"] == "allowed"
    assert got["origins"] == {"internet": 4, "private": 1, "allowed": 1, "local": 0}
    accounts = {a["username"]: a for a in got["accounts"]}
    assert accounts["ana"]["count"] == 4 and accounts["ana"]["ips"] == 2 and accounts["nadie"]["exists"] is False
    page = visible(client.get("/admin/settings/blocking").get_data(as_text=True))
    assert "203.0.113.9" in page and "6 intentos fallidos en 24 h" in page and "WebDAV" in page
    assert "no existe" in page and "De dónde vienen" in page
    page = visible(client.get("/admin/settings/blocking?period=30d").get_data(as_text=True))
    assert "en 30 días" in page


def test_now_all_the_history(admin, app):
    """El periodo «Todos»: desde el primer intento fallido apuntado, por días (o por semanas si son más de tres meses);
    lo de hace 40 días cuenta en Todos y no en 30 días."""
    from datetime import timedelta

    from storageweb import clock
    client, _token = admin
    with app.app_context():
        conn = get_db()
        clock.set_offset(timedelta(days=-40))
        try:
            audit.log(conn, "login_failed", None, username="viejo", ip="203.0.113.70")
        finally:
            clock.set_offset(timedelta(0))
        audit.log(conn, "login_failed", None, username="ana", ip="203.0.113.9")
        month = blocking_page.activity(conn, settings(), "30d")
        every = blocking_page.activity(conn, settings(), "all")
    assert month["failed"] == 1 and every["failed"] == 2
    assert every["step"] == 24 and 41 <= len(every["columns"]) <= 42
    html = client.get("/admin/settings/blocking?period=all").get_data(as_text=True)
    assert 'aria-current="true">Todos</a>' in html


def test_the_add_box_warns(admin, app):
    """Lo que pasaría al bloquear o permitir lo que se escribe: tu dirección dentro (no se puede), una red enorme, ya
    bloqueada, que choca con las permitidas; al permitir, el bloqueo que deja sin efecto."""
    client, token = admin
    with app.app_context():
        conn = get_db()
        blocking.ban(conn, "203.0.113.0/24", by="admin")
        blocking.allow(conn, "198.51.100.0/24", by="admin")
    h = {"X-CSRF-Token": token}

    def lines(network, kind="ban"):
        got = client.post("/admin/settings/blocking/ip/check", data={"network": network, "kind": kind}, headers=h)
        return [(line["tone"], line["text"]) for line in got.get_json()["lines"]]

    assert lines("no-es-una-ip") == [("bad", "No es una dirección IP ni una red.")]
    assert ("bad", "Tu dirección (127.0.0.1) está dentro: no se puede bloquear.") in lines("127.0.0.0/8")
    assert ("ok", "Tu dirección (127.0.0.1) no está en ella.") in lines("192.0.2.7")
    assert any(tone == "warn" and "muy grande" in text for tone, text in lines("10.0.0.0/8"))
    assert any("Ya está bloqueada" in text for _tone, text in lines("203.0.113.0/24"))
    assert any("lista de permitidas (198.51.100.0/24)" in text for _tone, text in lines("198.51.100.7"))
    assert any("Deja sin efecto un bloqueo en vigor: 203.0.113.0/24" in text for _tone, text in lines("203.0.113.5", "allow"))
    assert client.post("/admin/settings/blocking/ip/check", data={"network": ""}, headers=h).get_json() == {"lines": []}


def test_waiting_accounts(db_conn):
    """Las cuentas que ahora no pueden intentarlo: esperando tras sus fallos libres, o bloqueadas; de cualquier
    ``scope``; las IP no son cuentas."""
    t = LoginThrottle(db_conn, ip_max_failures=100, block_seconds=900, account_max_failures=5, account_free_failures=2, account_max_wait_seconds=60)
    for _ in range(2):
        t.record_failure("203.0.113.1", "Ana")
    assert t.throttled_accounts() == []                                    # las libres: no espera
    t.record_failure("203.0.113.1", "Ana")
    assert [(w["username"], w["blocked"]) for w in t.throttled_accounts()] == [("ana", False)]
    for _ in range(2):
        t.record_failure("203.0.113.2", "luis", scope="webdav")
    for _ in range(3):
        t.record_failure("203.0.113.2", "luis", scope="webdav")
    first = t.throttled_accounts()[0]
    assert first["username"] == "luis" and first["blocked"] and first["wait_seconds"] > 60
    t.record_success("203.0.113.1", "Ana")
    assert [w["username"] for w in t.throttled_accounts()] == ["luis"]


def test_throttled_addresses_and_remove(db_conn):
    """Las direcciones frenadas (las que llegaron a ``ip_max_failures`` fallos), con su entrada, sus fallos y lo que les
    falta; quitar el freno olvida sus fallos en todas las entradas (y el de una cuenta, el suyo)."""
    t = LoginThrottle(db_conn, ip_max_failures=3, block_seconds=900, account_max_failures=50)
    for _ in range(2):
        t.record_failure("203.0.113.9", "ana", scope="webdav")
    assert t.throttled_addresses() == []                           # aún no llega al límite
    t.record_failure("203.0.113.9", "luis", scope="webdav")               # con otra cuenta: cuenta igual para la dirección
    [throttled] = t.throttled_addresses()
    assert (throttled["ip"], throttled["scope"], throttled["failures"]) == ("203.0.113.9", "webdav", 3) and throttled["wait_seconds"] > 800
    assert t.is_blocked("203.0.113.9", "admin", scope="webdav")    # frena a cualquier cuenta desde ella
    assert t.remove(ip="203.0.113.9") == 1
    assert t.throttled_addresses() == [] and not t.is_blocked("203.0.113.9", "admin", scope="webdav")
    assert t.remove(ip="203.0.113.9") == 0                     # ya no estaba
    t.record_failure("203.0.113.1", "pepa")
    assert t.remove(username="PEPA") == 1                      # la cuenta (sin tocar la dirección)


def test_remove_the_throttle_of_an_address_from_the_page(admin, app):
    """Las direcciones frenadas salen en la tabla de *Direcciones* (con las bloqueadas, arriba) y «Quitar el freno» lo
    quita sin recargar, auditado."""
    client, token = admin
    with app.test_request_context():
        for _ in range(int(settings_of(app)["ip_max_failures"])):
            login_limiter().record_failure("198.51.100.77", "jpastor", scope="webdav")
    page = visible(client.get("/admin/settings/blocking").get_data(as_text=True))
    assert "198.51.100.77" in page and "solo en: WebDAV" in page and "frenada" in page    # en la tabla de Direcciones
    assert "1 dirección frenada ahora" in page
    got = client.post("/admin/settings/blocking/throttle/remove", data={"ip": "198.51.100.77"},
                      headers={"Accept": "application/json", "X-CSRF-Token": token}).get_json()
    assert got["ok"] and "198.51.100.77" in got["message"]
    with app.test_request_context():
        assert not login_limiter().is_blocked("198.51.100.77", "admin", scope="webdav")
    with app.app_context():
        row = audit.recent(get_db(), limit=5)[0]
    assert (row["action"], row["target"], row["detail"]) == ("login_throttle_removed", "198.51.100.77", "kind=ip")
    page = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert "<code>198.51.100.77</code>" not in page                          # la dirección ya no está frenada
    assert "quitó el freno de 198.51.100.77" in page                         # y sale en Ahora → Últimos bloqueos


def settings_of(app):
    with app.app_context():
        return settings()["security"]


def test_actions_answer_in_place(admin):
    """Bloquear, permitir y quitar contestan JSON al JavaScript (la página renueva sus partes sin recargar); sin él,
    vuelta a la pestaña de su lista."""
    client, token = admin
    h = {"Accept": "application/json", "X-CSRF-Token": token}
    got = client.post("/admin/settings/blocking/ip", headers=h,
                      data={"kind": "ban", "network": "203.0.113.77", "minutes": "60"}).get_json()
    assert got["ok"] and "203.0.113.77" in got["message"]
    got = client.post("/admin/settings/blocking/ip", headers=h, data={"kind": "ban", "network": "no-es-una-ip"}).get_json()
    assert got["ok"] is False
    response = client.post("/admin/settings/blocking/ip", data={"_csrf": token, "kind": "allow", "network": "10.0.0.0/8"})
    assert response.headers["Location"].endswith("/admin/settings/blocking#blk-ip-allow")
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert "203.0.113.77" in html and "10.0.0.0/8" in html
    assert "por revisar" not in html                            # uno puesto a mano no está por revisar


def test_automatic_blocks_to_review(admin, app):
    """El punto de Direcciones y la cifra de Ahora: solo los bloqueos automáticos sin ver. «Revisado» los quita de ahí y
    siguen bloqueados; si la misma red se bloquea otra vez, vuelve a estar por revisar."""
    client, token = admin
    cfg = {"security": {"ip_ban_enabled": True, "ip_ban_threshold": 2, "ip_ban_window_minutes": 10, "ip_ban_minutes": 0}}
    with app.app_context():
        conn = get_db()
        blocking.ban(conn, "198.51.100.0/24", by="admin", note="a mano")
        for _ in range(2):
            blocking.record_offense(conn, cfg, "203.0.113.200", "login_failed")
        rule = next(r for r in blocking.list_all(conn, "ban") if r["network"] == "203.0.113.200")
        assert blocking.pending_review(rule) and blocking_page.activity(conn, settings())["pending_count"] == 1
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert 'data-tab-state-text="1 bloqueo automático por revisar"' in html and "por revisar" in visible(html)
    h = {"Accept": "application/json", "X-CSRF-Token": token}
    got = client.post(f"/admin/settings/blocking/ip/{rule['id']}/review", headers=h).get_json()
    assert got["ok"] and "sigue bloqueada" in got["message"]
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert "por revisar" not in html and "Revisada por" in visible(html)
    with app.app_context():
        conn = get_db()
        assert blocking.banned(conn, "203.0.113.200") is not None                # sigue bloqueada
        assert blocking.review(conn, rule["id"], by="admin") is None             # ya estaba vista
        for _ in range(2):                                                    # otra vez: vuelve a estar por revisar
            blocking.record_offense(conn, cfg, "203.0.113.200", "login_failed")
        assert blocking_page.activity(conn, settings())["pending_count"] == 1
    from tests.helpers import last_audit
    assert last_audit(app, "ip_ban_reviewed")["target"] == "203.0.113.200"


def test_stats_of_an_address_or_network(admin, app):
    """Las estadísticas de una dirección o red (el botón de las listas y de Ahora): fallos por día y tipo, entradas
    buenas, con qué nombres, sus direcciones (en una red), las reglas que la tocan y su historia."""
    client, _token = admin
    with app.app_context():
        conn = get_db()
        for ip in ("203.0.113.9", "203.0.113.9", "203.0.113.10"):
            audit.log(conn, "login_failed", None, username="ana", ip=ip)
        audit.log(conn, "login", None, username="ana", ip="203.0.113.10")
        audit.log(conn, "login_failed", None, username="otro", ip="198.51.100.1")        # de fuera de la red
        blocking.ban(conn, "203.0.113.9", by="admin")
        audit.log(conn, "ip_banned", "203.0.113.9", username="admin", ip="127.0.0.1", detail="trigger=manual")
        one = blocking_page.stats(conn, settings(), "203.0.113.9")
        net = blocking_page.stats(conn, settings(), "203.0.113.0/24")
    assert one["single"] and one["failed"] == 2 and one["logins"] == 0 and one["kinds"]["password"] == 2
    assert [r["kind"] for r in one["rules"]] == ["ban"] and one["history"][0]["action"] == "ip_banned"
    assert one["history"][0]["state"] == "now" and one["columns"][-1]["blocked"] == "now" and one["blocked_day_count"] == 1
    assert not net["single"] and net["seen"] == 2 and net["failed"] == 3 and net["logins"] == 1
    assert [(a["username"], a["failed"], a["logins"]) for a in net["accounts"]] == [("ana", 3, 1)]
    assert len(net["accounts"][0]["cols"]) == 30 and sum(net["accounts"][0]["cols"]) == 3     # para resaltarla
    assert dict(net["addresses"]) == {"203.0.113.9": 2, "203.0.113.10": 1} and len(net["columns"]) == 30
    html = client.get("/admin/settings/blocking/ip/stats?network=203.0.113.0/24").get_data(as_text=True)
    assert "Inicios de sesión correctos" in visible(html) and "alguien entró desde aquí" in visible(html)
    assert client.get("/admin/settings/blocking/ip/stats?network=nada").status_code == 400
    page = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert 'data-ip-stats="/admin/settings/blocking/ip/stats?network=203.0.113.9"' in page


def test_many_different_accounts(admin, app):
    """2 000 intentos, cada uno con una cuenta distinta (alguien probando nombres): las listas enseñan los primeros y
    dicen cuántos nombres hubo en total; las consultas siguen siendo rápidas."""
    import time
    client, _token = admin
    with app.app_context():
        conn = get_db()
        for n in range(2000):
            audit.log(conn, "login_failed", None, username=f"nombre{n:04d}", ip="203.0.113.44")
        start = time.monotonic()
        now = blocking_page.activity(conn, settings())
        one = blocking_page.stats(conn, settings(), "203.0.113.44")
        took = time.monotonic() - start
    assert now["name_count"] == 2000 and len(now["accounts"]) == 8 and now["failed"] == 2000
    assert one["name_count"] == 2000 and len(one["accounts"]) == 10 and one["failed"] == 2000
    assert took < 3, took
    page = visible(client.get("/admin/settings/blocking").get_data(as_text=True))
    assert "2000 nombres probados" in page.replace(".", "") and "y 1992 nombres más" in page.replace(".", "")
    html = visible(client.get("/admin/settings/blocking/ip/stats?network=203.0.113.44").get_data(as_text=True))
    assert "y 1990 nombres más" in html.replace(".", "")


def test_stats_history_tells_each_block(admin, app):
    """El historial de una dirección: un bloqueo automático que alguien quitó (cuánto duró y quién; sus días, en la
    franja como pasados) y el de ahora (sigue; sus días, como de ahora)."""
    from datetime import timedelta
    from storageweb.clock import utcnow
    client, _token = admin
    with app.app_context():
        conn = get_db()

        def at(days_ago, action, **kw):
            audit.log(conn, action, "203.0.113.70", ip="203.0.113.70" if action == "ip_banned" else "127.0.0.1", **kw)
            ts = (utcnow() - timedelta(days=days_ago)).isoformat(timespec="seconds")
            conn.execute("UPDATE audit_log SET at = ? WHERE id = (SELECT MAX(id) FROM audit_log)", (ts,))

        at(10, "ip_banned", detail="trigger=auto reason=login_failed count=20")
        at(8, "ip_unbanned", username="admin")
        at(1, "ip_banned", detail="trigger=auto reason=csrf count=20")
        conn.commit()
        blocking.ban(conn, "203.0.113.70", by="admin")
        got = blocking_page.stats(conn, settings(), "203.0.113.70")
    now, unban, old = got["history"]
    assert now["state"] == "now" and now["auto"] and now["offense"] == "csrf"
    assert unban["action"] == "ip_unbanned"
    assert old["state"] == "ended" and old["count"] == 20 and old["ended_by"] == "admin" and "2 días" in old["duration_text"]
    states = [c["blocked"] for c in got["columns"]]
    assert states.count("past") == 3 and states.count("now") == 2
    assert next(c for c in got["columns"] if c["blocked"] == "past")["run"] == 3
    html = visible(client.get("/admin/settings/blocking/ip/stats?network=203.0.113.70").get_data(as_text=True))
    assert "Se bloqueó sola" in html and "estuvo bloqueada 2 días" in html and "sigue bloqueada" in html


def test_stats_periods(admin, app):
    """El periodo de la ventana: 30 días por días, 6 meses y 1 año por semanas (la última columna acaba hoy) y todo,
    desde la primera vez (por meses si es más de un año): 2 años de datos no hacen un gráfico de 730 columnas."""
    from datetime import timedelta
    from storageweb.clock import utcnow
    client, _token = admin
    with app.app_context():
        conn = get_db()
        for days_ago in (700, 400, 100, 3):                 # un nombre que no es trampa: no la bloquea al momento
            audit.log(conn, "login_failed", None, username="pepe", ip="203.0.113.80")
            ts = (utcnow() - timedelta(days=days_ago)).isoformat(timespec="seconds")
            conn.execute("UPDATE audit_log SET at = ? WHERE id = (SELECT MAX(id) FROM audit_log)", (ts,))
        conn.commit()
        month, half, year, every = (blocking_page.stats(conn, settings(), "203.0.113.80", p) for p in ("30d", "6m", "1y", "all"))
    assert (month["step"], len(month["columns"]), month["failed"]) == (1, 30, 1)
    assert (half["step"], len(half["columns"]), half["failed"]) == (7, 26, 2)
    assert (year["step"], len(year["columns"]), year["failed"]) == (7, 53, 2)                 # el de hace 400 días, fuera
    assert every["step"] == 30 and every["failed"] == 4 and len(every["columns"]) <= 25 and every["days"] >= 700
    assert every["columns"][-1]["end"] == month["columns"][-1]["date"]                    # la última acaba hoy
    # La primera y la última vez son de siempre, no del periodo: con 30 días, la de hace 700
    assert month["first_at"] == every["first_at"] and month["last_at"] == every["last_at"]
    assert month["first_at"][:4] < month["last_at"][:4]
    html = visible(client.get("/admin/settings/blocking/ip/stats?network=203.0.113.80&period=all").get_data(as_text=True))
    assert "Intentos fallidos por mes" in html and "Todo" in html


def test_unblock_reason_goes_to_the_audit_and_the_history(admin, app):
    """El motivo de desbloquear (lo pide la página) queda en la auditoría y en el historial de la dirección."""
    from tests.helpers import last_audit
    client, token = admin
    with app.app_context():
        blocking.ban(get_db(), "198.51.100.200", by="admin")
        rule = blocking.list_all(get_db(), "ban")[0]
    got = client.post(f"/admin/settings/blocking/ip/{rule['id']}/delete", data={"note": "Era el portátil de Ana"},
                      headers={"Accept": "application/json", "X-CSRF-Token": token}).get_json()
    assert got["ok"] and "puede volver a intentar entrar" in got["message"]
    assert last_audit(app, "ip_unbanned")["detail"] == 'note="Era el portátil de Ana"'
    html = visible(client.get("/admin/settings/blocking/ip/stats?network=198.51.100.200").get_data(as_text=True))
    assert "Era el portátil de Ana" in html


def test_unblock_and_allow(admin, app):
    """Desbloquear con «añadirla también a las permitidas»: deja de estar bloqueada y ya no se bloqueará."""
    from tests.helpers import last_audit
    client, token = admin
    with app.app_context():
        blocking.ban(get_db(), "198.51.100.201", by="admin")
        rule = blocking.list_all(get_db(), "ban")[0]
    got = client.post(f"/admin/settings/blocking/ip/{rule['id']}/delete",
                      data={"note": "Es de confianza", "allow": "1", "allow_note": "Portátil de Ana"},
                      headers={"Accept": "application/json", "X-CSRF-Token": token}).get_json()
    assert got["ok"] and "añadida a las permitidas" in got["message"]
    with app.app_context():
        assert blocking.banned(get_db(), "198.51.100.201") is None and blocking.is_allowed(get_db(), "198.51.100.201")
    assert last_audit(app, "ip_allowed")["detail"] == 'note="Portátil de Ana"'                  # su nota (si no, el motivo)
    assert last_audit(app, "ip_unbanned")["detail"] == 'note="Es de confianza"'


def test_bans_over_an_allowed_address(admin, app):
    """Lo que la ventana de quitar de las permitidas avisa: el bloqueo en vigor que se aplicaría al quitarla."""
    client, _token = admin
    with app.app_context():
        conn = get_db()
        blocking.ban(conn, "192.168.0.0/24", by="admin")
        blocking.allow(conn, "192.168.0.1", by="admin")
        assert blocking_page.bans_over(conn, "192.168.0.1") == ["192.168.0.0/24"] and blocking_page.bans_over(conn, "10.0.0.1") == []
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert "192.168.0.0/24" in html and 'id="unallow-template"' in html and "data-confirm-remove" in html


def test_account_stats(admin, app):
    """Las estadísticas de una cuenta: fallos por tipo y desde qué direcciones, entradas buenas, los días que quedó
    bloqueada (los intentos seguidos mientras lo estaba, juntos en el historial) y lo que afecta a su seguridad; un
    nombre que no existe también (alguien probando nombres)."""
    from tests.helpers import add_user
    client, _token = admin
    add_user(app, "ana")
    with app.app_context():
        conn = get_db()
        for ip in ("203.0.113.9", "203.0.113.9", "198.51.100.4"):
            audit.log(conn, "login_failed", None, username="ana", ip=ip)
        audit.log(conn, "login", None, username="ana", ip="198.51.100.4")
        for _ in range(3):
            audit.log(conn, "login_blocked", None, username="ana", ip="203.0.113.9", detail="wait=900")
        audit.log(conn, "password_changed", "ana", username="ana", ip="198.51.100.4")
        audit.log(conn, "user_disabled", "ana", username="admin", ip="127.0.0.1")
        audit.log(conn, "login_failed", None, username="nadie", ip="203.0.113.9")
        blocking.ban(conn, "203.0.113.9", by="admin")
        got = blocking_page.account_stats(conn, settings(), "ana", throttled={"username": "ana", "wait_seconds": 600, "blocked": True})
        nobody = blocking_page.account_stats(conn, settings(), "nadie")
    assert got["exists"] and got["failed"] == 3 and got["logins"] == 1 and got["kinds"]["password"] == 3
    assert [(a["ip"], a["failed"], a["logins"], a["state"]) for a in got["addresses"]] == [
        ("203.0.113.9", 2, 0, "blocked"), ("198.51.100.4", 1, 1, "")]
    assert got["columns"][-1]["blocked"] == "now" and got["blocked_day_count"] == 1
    actions = [(h["action"], h["count"]) for h in got["history"]]
    assert actions == [("user_disabled", 1), ("password_changed", 1), ("login_blocked", 3)]
    assert not nobody["exists"] and nobody["failed"] == 1
    html = visible(client.get("/admin/settings/blocking/account/stats?username=ana").get_data(as_text=True))
    assert "Se desactivó la cuenta" in html and "3 intentos mientras estaba bloqueada" in html
    assert "Desde qué direcciones" in html
    html = visible(client.get("/admin/settings/blocking/account/stats?username=nadie&period=all").get_data(as_text=True))
    assert "no existe" in html
    assert client.get("/admin/settings/blocking/account/stats?username=").status_code == 400
    page = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert 'data-ip-stats="/admin/settings/blocking/account/stats?username=ana"' in page


def _failed(conn, name, ip):
    audit.log(conn, "login_failed", None, username=name, ip=ip)


def test_trap_names_and_many_names(app):
    """C · un nombre trampa que no existe bloquea al momento; B · tantos nombres que no existen desde una dirección,
    también. Los nombres que existen nunca cuentan, y una dirección compartida (desde la que entraron bien varias
    personas: una oficina) nunca se bloquea así."""
    from tests.helpers import add_user
    add_user(app, "root")                                     # existe: deja de ser trampa
    update_settings(app, security={"ip_ban_names_threshold": 3, "ip_ban_names_window_minutes": 60})
    with app.app_context():
        conn = get_db()
        blocking.configure(settings())
        _failed(conn, "admin", "198.51.100.50")                     # trampa y no existe: bloqueada
        assert "admin" in blocking.banned(conn, "198.51.100.50")["note"]
        _failed(conn, "root", "198.51.100.51")                      # trampa, pero existe: nada
        assert blocking.banned(conn, "198.51.100.51") is None
        for name in ("uno", "dos"):
            _failed(conn, name, "198.51.100.52")
        assert blocking.banned(conn, "198.51.100.52") is None          # dos nombres: aún no
        _failed(conn, "tres", "198.51.100.52")
        assert "3" in blocking.banned(conn, "198.51.100.52")["note"]
        # Una oficina: entraron bien tres personas desde ella; ni la trampa ni los nombres la bloquean
        for person in ("ana", "luis", "eva"):
            audit.log(conn, "login", None, username=person, ip="198.51.100.60")
        for name in ("admin", "uno", "dos", "tres"):
            _failed(conn, name, "198.51.100.60")
        assert blocking.is_shared(conn, settings(), "198.51.100.60") and blocking.banned(conn, "198.51.100.60") is None
        blocking.configure(None)


def test_repeat_offenders_get_longer_blocks(app):
    """A · cada bloqueo automático de la misma dirección en 30 días dura más (la de serie, 1 día, 1 semana, siempre);
    a una compartida, siempre la de serie; apagado, también."""
    with app.app_context():
        conn = get_db()
        cfg = settings()
        assert blocking.ipban._duration(conn, cfg, "203.0.113.30") == (60, 0)
        for n, expected in ((1, 1440), (2, 10080), (3, 0)):
            audit.log(conn, "ip_banned", "203.0.113.30", ip="203.0.113.30", detail="trigger=auto reason=login_failed count=20")
            assert blocking.ipban._duration(conn, cfg, "203.0.113.30") == (expected, n)
        assert blocking.ipban._duration(conn, {"security": {**cfg["security"], "ip_ban_escalate": False}}, "203.0.113.30") == (60, 0)
        for person in ("ana", "luis", "eva"):
            audit.log(conn, "login", None, username=person, ip="203.0.113.30")
        assert blocking.ipban._duration(conn, cfg, "203.0.113.30") == (60, 0)             # compartida: la de serie


def test_several_at_once_and_the_csv(admin, app):
    """E · varias direcciones de una vez (comas, espacios o líneas), cada una con su auditoría; las que no valen se
    dicen. Las dos listas se descargan en CSV."""
    client, token = admin
    h = {"Accept": "application/json", "X-CSRF-Token": token}
    got = client.post("/admin/settings/blocking/ip", headers=h,
                      data={"kind": "ban", "network": "203.0.113.81, 203.0.113.82 no-vale", "note": "lote"}).get_json()
    assert got["ok"] is False and "2 direcciones bloqueadas." in got["message"] and "no-vale" in got["message"]
    got = client.post("/admin/settings/blocking/ip", headers=h,
                      data={"kind": "allow", "network": "10.1.0.0/16 10.2.0.0/16"}).get_json()
    assert got["ok"] and "2 direcciones añadidas a las permitidas." in got["message"]
    with app.app_context():
        conn = get_db()
        assert blocking.banned(conn, "203.0.113.81") and blocking.banned(conn, "203.0.113.82")
        assert len(audit.recent(conn, action="ip_banned")) == 2
    import re
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    for where, kind in (("bans", "ban"), ("allows", "allow")):        # el botón, en la línea del paginador
        pager = re.search(rf'<nav class="pager pager-{where}-top".*?</nav>', html, re.S).group(0)
        assert f"/admin/settings/blocking/ip/export?format=csv&amp;kind={kind}" in pager and "format=json" in pager
    csv = client.get("/admin/settings/blocking/ip/export?kind=ban&format=csv")
    assert csv.mimetype == "text/csv" and "203.0.113.81,lote" in csv.get_data(as_text=True)
    csv = client.get("/admin/settings/blocking/ip/export?kind=allow").get_data(as_text=True)
    assert "10.1.0.0/16" in csv and "203.0.113.81" not in csv
    got = client.get("/admin/settings/blocking/ip/export?kind=ban&format=json")
    assert got.mimetype == "application/json" and "ip-blocked.json" in got.headers["Content-Disposition"]
    assert {"network": "203.0.113.81", "note": "lote"}.items() <= next(r for r in got.get_json() if r["network"] == "203.0.113.81").items()
    assert client.get("/admin/settings/blocking/ip/export?format=xml").status_code == 404


def test_change_how_long_a_block_lasts(admin, app):
    """F · cambiar cuánto dura un bloqueo, desde ahora (0 = siempre), con su auditoría; sin recargar."""
    client, token = admin
    h = {"Accept": "application/json", "X-CSRF-Token": token}
    with app.app_context():
        conn = get_db()
        blocking.ban(conn, "203.0.113.90", by="admin", note="pruebas", minutes=60)
        rule = next(r for r in blocking.list_all(conn, "ban") if r["network"] == "203.0.113.90")
    page = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert f'/admin/settings/blocking/ip/{rule["id"]}/duration' in page and 'id="duration-template"' in page
    got = client.post(f"/admin/settings/blocking/ip/{rule['id']}/duration", headers=h, data={"minutes": "0"}).get_json()
    assert got["ok"] and "hasta que un administrador la desbloquee" in got["message"]
    got = client.post(f"/admin/settings/blocking/ip/{rule['id']}/duration", headers=h, data={"minutes": "1440"}).get_json()
    assert got["ok"] and "203.0.113.90" in got["message"]
    with app.app_context():
        conn = get_db()
        assert blocking.banned(conn, "203.0.113.90")["expires_at"]
        changed = audit.recent(conn, action="ip_ban_updated")
        assert [r["detail"] for r in changed][:2] == ["minutes=1440", "minutes=0"]


def test_add_my_address(admin, app):
    """D · si la dirección de quien administra no está en las permitidas, la pestaña lo dice y la añade de un clic
    (la de este equipo nunca se bloquea: ahí no se ofrece)."""
    client, token = admin
    remote = {"REMOTE_ADDR": "198.51.100.200"}
    page = visible(client.get("/admin/settings/blocking", environ_base=remote).get_data(as_text=True))
    assert "Tu dirección (198.51.100.200) no está en las permitidas" in page
    got = client.post("/admin/settings/blocking/ip", environ_base=remote,
                      headers={"Accept": "application/json", "X-CSRF-Token": token},
                      data={"kind": "allow", "network": "198.51.100.200", "note": "Mi dirección"}).get_json()
    assert got["ok"]
    page = visible(client.get("/admin/settings/blocking", environ_base=remote).get_data(as_text=True))
    assert "Tu dirección (198.51.100.200)" not in page
    assert "Tu dirección (127.0.0.1)" not in visible(client.get("/admin/settings/blocking").get_data(as_text=True))


def test_proxy_warning_shared_tag_and_warnings_card(admin, app):
    """1 · casi todos los fallos desde una dirección de la red local: parece un proxy del que no se fía; la banda lo
    avisa. La etiqueta «compartida» en las direcciones con más fallos. 2 · la tarjeta de avisos dice por dónde sale
    cada uno; 3 · y enlaza a lo relacionado."""
    client, _token = admin
    with app.app_context():
        conn = get_db()
        for i in range(25):
            _failed(conn, f"pepe{i % 3}", "10.0.0.2")
        for person in ("ana", "luis", "eva"):
            audit.log(conn, "login", None, username=person, ip="203.0.113.70")
        _failed(conn, "ana", "203.0.113.70")
        got = blocking_page.activity(conn, settings())
    assert got["suspect_proxy"] == "10.0.0.2"
    page = visible(client.get("/admin/settings/blocking").get_data(as_text=True))
    assert "Casi todo viene de 10.0.0.2" in page and "Revisar los proxies de confianza" in page
    assert "compartida · 3 personas" in page
    assert "cuánto se guarda la auditoría" in page and "los proxies de confianza" in page


def test_warnings_tab(admin, app):
    """La pestaña Notificaciones (solo se ve: se eligen en Notificaciones): por dónde llega cada aviso de la página, el punto
    naranja si no le llegan a nadie, tres cifras y lo que salió, un suceso por línea con cómo salió por cada canal
    (solo los avisos de esta página)."""
    from storageweb.core import notifications
    from storageweb.db.repositories import notifications as notify_repo
    client, _token = admin
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    page = visible(html)
    assert "<legend>Notificaciones</legend>" in html and "Por dónde llegan" in page and "Solo lectura" in page
    assert 'data-tab-state-text="Las notificaciones de los bloqueos no le llegan a nadie"' in html          # ningún canal encendido
    assert "Aún no se ha enviado ninguna notificación de esta página" in page and "aún no se ha enviado nada" in page
    # Cada aviso lleva a su fila en Notificaciones → Qué se avisa, y «Cambiar en Notificaciones» a esa tarjeta
    assert '/admin/settings/notifications#notify-event-ip_banned' in html and '/admin/settings/notifications#notify-events' in html
    sent = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert 'id="notify-event-ip_banned"' in sent and 'id="notify-event-login_blocked"' in sent
    update_settings(app, notifications={"webhook": {"enabled": True, "url": "https://hooks.example.com/x"}})
    event = {"kind": "audit", "audit_row": {"action": "ip_banned", "target": "203.0.113.5",
                                            "detail": "trigger=auto reason=login_failed count=20 repeat_count=1",
                                        "at": "2026-12-06T10:00:00+00:00"}}
    with app.app_context():
        conn = get_db()
        sent = notify_repo.add(conn, "ip_banned", "email", "admin", event)          # el mismo suceso por dos canales
        failed = notify_repo.add(conn, "ip_banned", "telegram", "admin", event)
        notify_repo.mark(conn, [sent], "sent")
        notify_repo.mark(conn, [failed], "failed", error="HTTP 400")
        notify_repo.add(conn, "login_blocked", "email", "admin",
                        {"kind": "audit", "audit_row": {"action": "login_blocked", "username": "ana", "ip": "198.51.100.7"}})
        notify_repo.add(conn, "share_created", "webhook", "admin", {"title": "otra cosa"})
        items = notifications.sent_of(conn, ("ip_banned", "login_blocked"))
        figures = notifications.figures_of(conn, ("ip_banned", "login_blocked"))
    assert [i["event"] for i in items] == ["login_blocked", "ip_banned"]
    assert [r["channel"] for r in items[1]["channels"]] == ["email", "telegram"]                  # una línea, dos canales
    assert (figures["sent_count"], figures["event_count"], figures["failed_count"]) == (1, 2, 1)
    assert figures["last_failed"]["channel"] == "telegram" and figures["last"]["event"] == "ip_banned"
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    page = visible(html)
    assert 'data-tab-state-text="Las notificaciones de los bloqueos no le llegan a nadie"' not in html
    assert "203.0.113.5 bloqueada" in page and "20 infracciones" in page and "reincidente" in page
    assert "Correo: enviado" in page and "Telegram: falló" in page
    assert "Inicio de sesión bloqueado: ana" in page and "desde 198.51.100.7" in page and "otra cosa" not in page
    assert "de 2 sucesos" in page
    # Notificaciones sigue enseñando su historial completo
    assert "otra cosa" in client.get("/admin/settings/notifications").get_data(as_text=True)


def test_the_page_updates_itself(admin, app):
    """Bloqueos se pone al día sola (live.js) con cada intento fallido o cambio en las reglas; no con cualquier cosa."""
    from storageweb import changes
    client, _token = admin
    assert 'id="live-config"' in client.get("/admin/settings/blocking").get_data(as_text=True)
    ids = [changes.watch_id(changes.BLOCKING)]
    with app.app_context():
        conn = get_db()
        before = changes.version(ids)
        audit.log(conn, "download", "home:/a.txt", username="ana")
        assert changes.version(ids) == before
        _failed(conn, "ana", "198.51.100.9")
        middle = changes.version(ids)
        assert middle != before
        blocking.ban(conn, "198.51.100.10", by="admin", note="x")
        audit.log(conn, "ip_banned", "198.51.100.10", username="admin", detail='trigger=manual note="x"')
        assert changes.version(ids) != middle


# --------------------------------------------------------------------------- bloquear y desbloquear

OTHER_IP = {"REMOTE_ADDR": "203.0.113.50"}


pytestmark = pytest.mark.usefixtures("fresh_ipban")


def test_blocked_ip_gets_403(app, admin):
    client, token = admin
    resp = client.post("/admin/settings/blocking/ip", data={"_csrf": token, "kind": "ban", "network": "203.0.113.0/24",
                                                            "minutes": "0", "note": "pruebas"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/admin/settings/blocking#blk-ip-rules")
    blocked = app.test_client()
    resp = blocked.get("/login", environ_base=OTHER_IP)
    assert resp.status_code == 403 and "bloqueada" in resp.get_data(as_text=True)
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert "203.0.113.0/24" in html and "pruebas" in html
    with app.app_context():
        rule = ip_rules.list_all(get_db(), "ban")[0]
    client.post(f"/admin/settings/blocking/ip/{rule['id']}/delete", data={"_csrf": token})
    assert blocked.get("/login", environ_base=OTHER_IP).status_code == 200


def test_cannot_block_own_address(app, admin):
    client, token = admin
    html = client.post("/admin/settings/blocking/ip", data={"_csrf": token, "kind": "ban", "network": "127.0.0.1"},
                       follow_redirects=True).get_data(as_text=True)
    assert "No puedes bloquear la dirección que estás usando" in html


def test_block_only_in_some_services(app, admin):
    """Una dirección bloqueada solo en la unidad de red y la API: ahí 403 (``ip_banned``), en la web y en los enlaces
    entra. La tuya puedes bloquearla así (no te deja sin la web); sin ningún servicio marcado, nada."""
    client, token = admin
    form = {"_csrf": token, "kind": "ban", "network": "203.0.113.50", "minutes": "0", "note": "solo dav",
            "has_services": "1"}
    resp = client.post("/admin/settings/blocking/ip", data={**form, "services": ["webdav", "api"]})
    assert resp.status_code == 302
    other = app.test_client()
    dav = other.open("/dav/", method="PROPFIND", environ_base=OTHER_IP)
    assert dav.status_code == 403 and dav.headers["X-StorageWeb-Reason"] == "ip_banned"
    assert other.get("/api/v1/roots", environ_base=OTHER_IP).status_code == 403
    assert other.get("/login", environ_base=OTHER_IP).status_code == 200
    assert other.get("/s/no-existe", environ_base=OTHER_IP).status_code == 404
    with app.app_context():
        rule = ip_rules.list_all(get_db(), "ban")[0]
        assert blocking.services_of(rule) == ("webdav", "api") and blocking.services_text(rule) == "WebDAV, API"
        assert not blocking.banned_everywhere(get_db(), "203.0.113.50")
    assert last_detail(app, "ip_banned") == 'trigger=manual services=webdav,api note="solo dav"'
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert "solo en: WebDAV, API" in html
    # La tuya, en la unidad de red sí; en la web no
    assert client.post("/admin/settings/blocking/ip",
                       data={**form, "network": "127.0.0.1", "services": ["webdav"]}).status_code == 302
    with app.app_context():
        assert blocking.banned(get_db(), "127.0.0.1", "webdav") and not blocking.banned(get_db(), "127.0.0.1", "web")
    html = client.post("/admin/settings/blocking/ip", data={**form, "network": "127.0.0.1", "services": ["web"]},
                       follow_redirects=True).get_data(as_text=True)
    assert "No puedes bloquear la dirección que estás usando" in html
    html = client.post("/admin/settings/blocking/ip", data={**form, "network": "203.0.113.8"},
                       follow_redirects=True).get_data(as_text=True)
    assert "Elige al menos un servicio" in html
    # Todos marcados = en todos (la regla no guarda servicios)
    client.post("/admin/settings/blocking/ip", data={**form, "network": "203.0.113.9", "services": list(blocking.SERVICES)})
    with app.app_context():
        assert blocking.banned_everywhere(get_db(), "203.0.113.9")


def test_automatic_block_widens_a_partial_one(app):
    """El bloqueo automático de una dirección bloqueada solo en unos servicios la bloquea en todos."""
    update_settings(app, security={"ip_ban_names_threshold": 0})
    with app.app_context():
        conn = get_db()
        blocking.ban(conn, "198.51.100.70", by="root", services=["webdav"])
        blocking.configure(settings())
        _failed(conn, "admin", "198.51.100.70")                     # nombre trampa
        assert blocking.banned_everywhere(conn, "198.51.100.70")
        blocking.configure(None)


def test_close_a_service_for_everyone(app, admin):
    """Cerrar la unidad de red: 503 ``service_closed`` con su motivo a todos (también desde aquí), la web y la API de
    administración siguen; la banda y el Resumen lo dicen; abrirla la deja como estaba. La web no se cierra."""
    client, token = admin
    resp = client.post("/admin/settings/maintenance/services/close",
                       data={"_csrf": token, "service": "webdav", "minutes": "0", "note": "Cambio de discos"},
                       headers={"Accept": "application/json"})
    assert resp.status_code == 200 and resp.get_json()["ok"]
    dav = app.test_client().open("/dav/", method="PROPFIND")
    assert dav.status_code == 503 and dav.headers["X-StorageWeb-Reason"] == "service_closed"
    assert "Cambio de discos" in dav.get_data(as_text=True)
    assert client.get("/home").status_code == 200
    listed = client.get("/api/v1/admin/services").get_json()["services"]
    assert [s["service"] for s in listed if s["closed"]] == ["webdav"] and listed[0]["note"] == "Cambio de discos"
    html = client.get("/admin/settings/blocking").get_data(as_text=True)
    assert "servicio cerrado: WebDAV" in html                                     # la banda de Bloqueos lo dice
    assert "cuando lo abras" in client.get("/admin/settings/maintenance?tab=services").get_data(as_text=True)   # se cierra allí
    with app.test_request_context():
        from storageweb.web.context import admin_alerts
        shown = {a["key"]: a["title"] for a in admin_alerts()}
        assert shown["service_closed:webdav"] == "Servicio cerrado: WebDAV"
    assert last_detail(app, "service_closed") == 'note="Cambio de discos"'
    client.post("/admin/settings/maintenance/services/open", data={"_csrf": token, "service": "webdav"})
    assert app.test_client().open("/dav/", method="PROPFIND").status_code != 503
    assert last_detail(app, "service_opened") is None and last_audit(app, "service_opened")["target"] == "webdav"
    html = client.post("/admin/settings/maintenance/services/close", data={"_csrf": token, "service": "web"},
                       follow_redirects=True).get_data(as_text=True)
    assert "Ese servicio no se puede cerrar" in html


def test_closed_api_links_and_the_time_back(app, admin):
    """La API cerrada corta /api/v1 (no la de administración); los enlaces, /s/…; con su hora de vuelta pasada, abiertos."""
    client, token = admin
    csrf = {"X-CSRF-Token": token}
    assert client.put("/api/v1/admin/services/api/closed", json={"minutes": 5, "note": "ataque"}, headers=csrf).status_code == 200
    assert client.put("/api/v1/admin/services/web/closed", json={}, headers=csrf).status_code == 404
    other = app.test_client()
    api = other.get("/api/v1/roots", headers={"Authorization": "Bearer sw_nada"})
    assert api.status_code == 503 and api.headers["X-StorageWeb-Reason"] == "service_closed"
    assert client.get("/api/v1/admin/services").status_code == 200
    client.put("/api/v1/admin/services/links/closed", json={}, headers=csrf)
    assert other.get("/s/no-existe").status_code == 503
    with app.app_context():
        conn = get_db()
        saved = store.read_service_closures(conn)
        saved["api"]["until"] = "2000-01-01T00:00:00+00:00"              # ya pasó: abierta otra vez sola
        store.put_service_closures(conn, saved)
        assert set(blocking.stored(conn)) == {"links"} and set(blocking.closures(settings())) == {"links"}
    assert other.get("/api/v1/roots", headers={"Authorization": "Bearer sw_nada"}).status_code == 401
    assert client.delete("/api/v1/admin/services/links/closed", headers=csrf).status_code == 204
    assert other.get("/s/no-existe").status_code == 404


def test_block_an_account_for_a_while(app, admin):
    """Bloquear una cuenta: no entra (se le dice hasta cuándo y por qué), sus sesiones se cierran y sus tokens no valen;
    la lista y la banda lo dicen; «Desbloquear» la deja entrar. No la propia."""
    from storageweb.core import people
    client, token = admin
    add_user(app, "ana")
    ana = app.test_client()
    login(ana, "ana")
    plain = api_token(app, "ana")
    got = client.post("/admin/settings/blocking/account/block",
                      data={"_csrf": token, "username": "ana", "minutes": "60", "note": "Contraseña filtrada"},
                      headers={"Accept": "application/json"}).get_json()
    assert got["ok"] and "ana" in got["message"]
    with app.app_context():
        row = people.get_by_username(get_db(), "ana")
        assert not row["enabled"] and row["disabled_reason"] == "blocked" and row["blocked_until"]
    assert last_detail(app, "account_blocked") == 'minutes=60 note="Contraseña filtrada"'
    assert last_audit(app, "account_blocked")["target_uid"] == U(row)
    assert ana.get("/home").status_code == 302                                     # su sesión, cerrada
    other = app.test_client()
    login(other, "ana")
    page = other.get("/login?show_page=1").get_data(as_text=True)                    # el aviso, tras la vuelta
    assert "Tu cuenta está bloqueada hasta el" in page and "Contraseña filtrada" in page
    dav = app.test_client().open("/dav/", method="PROPFIND", headers={"Authorization": f"Bearer {plain}"})
    assert dav.status_code == 401 and dav.headers["X-StorageWeb-Reason"] == "account_disabled"
    html = visible(client.get("/admin/settings/blocking").get_data(as_text=True))
    assert "1 cuenta bloqueada" in html and "Contraseña filtrada" in html
    assert client.get("/api/v1/admin/users/" + U(row)).get_json()["blocked_note"] == "Contraseña filtrada"
    got = client.get("/admin/settings/blocking/account/export?format=json").get_json()          # Exportar
    assert [(r["username"], r["state"], r["note"], r["blocked_by"]) for r in got] == [("ana", "blocked", "Contraseña filtrada", "root")]
    assert last_detail(app, "accounts_exported") == "format=json count=1"
    client.post(f"/admin/settings/blocking/account/{U(row)}/unblock", data={"_csrf": token})
    assert login(app.test_client(), "ana").status_code == 302
    assert last_audit(app, "account_unblocked")["target"] == "ana"
    html = client.post("/admin/settings/blocking/account/block", data={"_csrf": token, "username": "root"},
                       follow_redirects=True).get_data(as_text=True)
    assert "No puedes bloquear tu propia cuenta" in html
    html = client.post("/admin/settings/blocking/account/block", data={"_csrf": token, "username": "nadie"},
                       follow_redirects=True).get_data(as_text=True)
    assert "No hay ninguna cuenta que se llame nadie" in html


def test_a_block_ends_by_itself(app, admin):
    """Pasada su hora, la cuenta vuelve sola: la tarea ``account_unblock`` o, si intenta entrar antes, en el momento.
    Una desactivada a mano no la toca; activarla a mano borra el bloqueo. Y por la API."""
    from storageweb.core import maintenance, people
    from storageweb.core.accounts import blocks
    client, token = admin
    csrf = {"X-CSRF-Token": token}
    for name in ("ana", "luis", "eva"):
        add_user(app, name)
    with app.app_context():
        conn = get_db()
        for name in ("ana", "luis"):
            blocks.block(conn, people.get_by_username(conn, name), None, minutes=5)
            people.update(conn, people.get_by_username(conn, name)["id"], blocked_until="2000-01-01T00:00:00+00:00")
        people.update(conn, people.get_by_username(conn, "eva")["id"], enabled=False)
        maintenance.run_task(conn, settings(), maintenance.find_task("account_unblock"))
        assert people.get_by_username(conn, "ana")["enabled"] and people.get_by_username(conn, "luis")["enabled"]
        assert not people.get_by_username(conn, "eva")["enabled"]
        assert not blocks.unblock(conn, people.get_by_username(conn, "eva"))       # no estaba bloqueada
        blocks.block(conn, people.get_by_username(conn, "ana"), None, minutes=5)
        people.update(conn, people.get_by_username(conn, "ana")["id"], blocked_until="2000-01-01T00:00:00+00:00")
    assert login(app.test_client(), "ana").status_code == 302                    # entra: ya pasó su hora
    assert last_detail(app, "account_unblocked") == "reason=expired"
    with app.app_context():
        assert people.get_by_username(get_db(), "ana")["blocked_until"] is None
    uid = client.get("/api/v1/admin/users?q=luis").get_json()["users"][0]["uid"]
    answer = client.put(f"/api/v1/admin/users/{uid}/blocked", json={"note": "revisión"}, headers=csrf)
    blocked = answer.get_json()
    assert answer.status_code == 200, blocked
    assert blocked["disabled_reason"] == "blocked" and blocked["blocked_until"] is None
    assert client.put(f"/api/v1/admin/users/{uid}/blocked", json={"minutes": -1}, headers=csrf).status_code == 400
    assert client.delete(f"/api/v1/admin/users/{uid}/blocked", headers=csrf).status_code == 204
    assert client.get(f"/api/v1/admin/users/{uid}").get_json()["enabled"] is True


def test_automatic_ban_from_failed_logins(make_app):
    app = make_app({"security": {"ip_ban_threshold": 3, "ip_max_failures": 50}})
    add_user(app, "ana")
    client = app.test_client()
    for _ in range(3):
        token = get_csrf(client, "/login") if False else None
        page = client.get("/login", environ_base=OTHER_IP).get_data(as_text=True)
        import re
        csrf = re.search(r'name="_csrf" value="([^"]+)"', page).group(1)
        client.post("/login", data={"_csrf": csrf, "username": "ana", "password": "mala"}, environ_base=OTHER_IP)
    assert client.get("/login", environ_base=OTHER_IP).status_code == 403
    assert app.test_client().get("/login").status_code == 200          # 127.0.0.1 nunca se bloquea
    assert token is None


def test_cli_ip_unban(app, make_app):
    from storageweb import cli

    with app.app_context():
        blocking.ban(get_db(), "198.51.100.7", by="root")
    config_path = app.config["SW"]["_config_path"]
    assert cli.main(["--config", config_path, "ip-unban", "--all"]) == 0
    with app.app_context():
        assert ip_rules.list_all(get_db(), "ban") == []
    assert cli.main(["--config", config_path, "ip-allow", "10.0.0.0/8"]) == 0
    assert cli.main(["--config", config_path, "ip-list"]) == 0


def test_cli_throttle_release(app):
    """El rescate sin entrar: los fallos están en la base de datos (reiniciar no los olvida), la CLI los quita."""
    from storageweb import cli

    with app.test_request_context():
        for _ in range(int(settings_of(app)["ip_max_failures"])):
            login_limiter().record_failure("198.51.100.8", "ana")
    config_path = app.config["SW"]["_config_path"]
    assert cli.main(["--config", config_path, "throttle-remove", "198.51.100.8"]) == 0
    with app.test_request_context():
        assert not login_limiter().is_blocked("198.51.100.8", None)
        assert [w["username"] for w in login_limiter().throttled_accounts()] == ["ana"]
    assert last_detail(app, "login_throttle_removed") == "kind=ip"
    assert cli.main(["--config", config_path, "throttle-remove", "--all"]) == 0
    with app.test_request_context():
        assert login_limiter().throttled_accounts() == []


def test_an_ipv4_seen_as_ipv6_is_the_same_address(make_app):
    """Con un servidor que escucha en «::» con doble pila, una IPv4 llega como «::ffff:a.b.c.d»: es la misma dirección
    para los bloqueos, las listas de permitidas y el contador de intentos fallidos (y así se apunta en la auditoría)."""
    app = make_app({"security": {"ip_ban_threshold": 2, "ip_max_failures": 50}})
    add_user(app, "ana")
    mapped = {"REMOTE_ADDR": "::ffff:203.0.113.60"}
    plain = {"REMOTE_ADDR": "203.0.113.60"}
    client = app.test_client()
    for env in (plain, mapped):                       # un fallo con cada forma: dos de la misma IP
        token = get_csrf(client)
        client.post("/login", data={"username": "ana", "password": "mala", "_csrf": token}, environ_base=env)
    assert client.get("/login", environ_base=mapped).status_code == 403
    assert client.get("/login", environ_base=plain).status_code == 403
    with app.app_context():
        assert {r["ip"] for r in get_db().execute("SELECT ip FROM audit_log WHERE action = 'login_failed'")} == \
            {"203.0.113.60"}
    with app.app_context():
        blocking.ban(get_db(), "198.51.100.8", by="root")
    blocking.invalidate()
    assert app.test_client().get("/login", environ_base={"REMOTE_ADDR": "::ffff:198.51.100.8"}).status_code == 403
    assert blocking.canonical_ip("::ffff:10.0.0.1") == "10.0.0.1" and blocking.canonical_ip("2001:db8:0::1") == "2001:db8::1"
    assert blocking.canonical_ip("no-es-una-ip") == "no-es-una-ip"
