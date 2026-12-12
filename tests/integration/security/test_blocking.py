"""Seguridad → Bloqueos: la página que junta las reglas de bloqueo y las IPs bloqueadas. La banda, las cuatro pestañas
(Ahora, Bloqueadas, Permitidas, Reglas), los datos de Ahora (``core/ipban/page.activity``: intentos por hora, direcciones con
más fallos y si están bloqueadas o permitidas), las cuentas que el limitador frena ahora (``LoginThrottle.waiting``) y
las acciones sin recargar."""
from __future__ import annotations

import re

import pytest

from storageweb.core import audit, ipban
from storageweb.core.ipban import page as ipban_page
from storageweb.core.throttle import LoginThrottle
from storageweb.db.repositories import ip_rules
from storageweb.web.context import get_db, settings
from tests.helpers import add_user, get_csrf, update_settings, visible


def test_the_page(admin, app):
    client, _token = admin
    html = client.get("/admin/settings/security").get_data(as_text=True)
    page = visible(html)
    # Exportar, siempre en la línea del paginador; con las listas vacías, desactivado
    assert html.count('disabled title="La lista está vacía: no hay nada que exportar"') == 2
    assert 'class="popover export-menu"' not in html
    for tab in ("Ahora", "Bloqueadas", "Permitidas", "Reglas"):
        assert f"<legend>{tab}</legend>" in html
    assert 'class="status-bar is-ok" id="blk-band"' in html and "Bloqueo automático encendido" in page
    assert "data-ladder" in html and "Intentos fallidos por tipo" in page and "por revisar" not in html
    assert "El bloqueo automático de IPs está apagado" not in html
    # Con el bloqueo automático apagado: naranja, y el punto en Reglas
    update_settings(app, security={"ipban_enabled": False})
    html = client.get("/admin/settings/security").get_data(as_text=True)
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
        audit.log(conn, "login_failed", None, username="nadie", ip="203.0.113.9", detail="webdav:bad_password")
        audit.log(conn, "mfa_failed", None, username="ana", ip="198.51.100.4")
        audit.log(conn, "csrf_rejected", None, ip="10.0.0.5")
        audit.log(conn, "login_failed", None, username="ana", ip="198.51.100.4", detail="account_disabled")  # no cuenta
        audit.log(conn, "login", None, username="ana", ip="198.51.100.4")                                     # no cuenta
        ipban.ban(conn, "203.0.113.9", by="admin", reason="pruebas")
        ipban.allow(conn, "198.51.100.4", by="admin")
        got = ipban_page.activity(conn, settings())
        week = ipban_page.activity(conn, settings(), "7d")
    assert got["failed"] == got["failed_day"] == 6 and got["addresses"] == 3 and len(got["columns"]) == 24
    assert got["kinds"] == {"password": 3, "webdav": 1, "code": 1, "link": 0, "csrf": 1}
    assert got["columns"][-1]["total"] == 6 and got["columns"][-1]["h"] == 100
    assert len(week["columns"]) == 28 and week["failed"] == 6                       # 7 días, de 6 en 6 horas
    top = {r["ip"]: r for r in got["top"]}
    assert top["203.0.113.9"]["n"] == 4 and top["203.0.113.9"]["state"] == "blocked"
    assert top["198.51.100.4"]["state"] == "allowed"
    assert got["origins"] == {"internet": 4, "private": 1, "allowed": 1, "local": 0}
    accounts = {a["username"]: a for a in got["accounts"]}
    assert accounts["ana"]["n"] == 4 and accounts["ana"]["ips"] == 2 and accounts["nadie"]["exists"] is False
    page = visible(client.get("/admin/settings/security").get_data(as_text=True))
    assert "203.0.113.9" in page and "6 intentos fallidos en 24 h" in page and "Unidad de red" in page
    assert "no existe" in page and "De dónde vienen" in page
    page = visible(client.get("/admin/settings/security?period=30d").get_data(as_text=True))
    assert "en 30 días" in page


def test_the_add_box_warns(admin, app):
    """Lo que pasaría al bloquear o permitir lo que se escribe: tu dirección dentro (no se puede), una red enorme, ya
    bloqueada, que choca con las permitidas; al permitir, el bloqueo que deja sin efecto."""
    client, token = admin
    with app.app_context():
        conn = get_db()
        ipban.ban(conn, "203.0.113.0/24", by="admin")
        ipban.allow(conn, "198.51.100.0/24", by="admin")
    h = {"X-CSRF-Token": token}

    def lines(network, kind="ban"):
        got = client.post("/admin/settings/security/ip/check", data={"network": network, "kind": kind}, headers=h)
        return [(line["level"], line["text"]) for line in got.get_json()["lines"]]

    assert lines("no-es-una-ip") == [("bad", "No es una dirección IP ni una red.")]
    assert ("bad", "Tu dirección (127.0.0.1) está dentro: no se puede bloquear.") in lines("127.0.0.0/8")
    assert ("ok", "Tu dirección (127.0.0.1) no está en ella.") in lines("192.0.2.7")
    assert any(level == "warn" and "muy grande" in text for level, text in lines("10.0.0.0/8"))
    assert any("Ya está bloqueada" in text for _level, text in lines("203.0.113.0/24"))
    assert any("lista de permitidas (198.51.100.0/24)" in text for _level, text in lines("198.51.100.7"))
    assert any("Deja sin efecto un bloqueo en vigor: 203.0.113.0/24" in text for _level, text in lines("203.0.113.5", "allow"))
    assert client.post("/admin/settings/security/ip/check", data={"network": ""}, headers=h).get_json() == {"lines": []}


def test_waiting_accounts():
    """Las cuentas que ahora no pueden intentarlo: esperando tras sus fallos libres, o bloqueadas; de cualquier
    ``scope``; las IP no son cuentas."""
    t = LoginThrottle(max_failures=100, lockout_seconds=900, account_failures=5, account_free=2, max_delay=60)
    for _ in range(2):
        t.failure("203.0.113.1", "Ana")
    assert t.waiting() == []                                    # las libres: no espera
    t.failure("203.0.113.1", "Ana")
    assert [(w["username"], w["blocked"]) for w in t.waiting()] == [("ana", False)]
    for _ in range(2):
        t.failure("203.0.113.2", "luis", scope="dav")
    for _ in range(3):
        t.failure("203.0.113.2", "luis", scope="dav")
    first = t.waiting()[0]
    assert first["username"] == "luis" and first["blocked"] and first["seconds"] > 60
    t.success("203.0.113.1", "Ana")
    assert [w["username"] for w in t.waiting()] == ["luis"]


def test_actions_answer_in_place(admin):
    """Bloquear, permitir y quitar contestan JSON al JavaScript (la página renueva sus partes sin recargar); sin él,
    vuelta a la pestaña de su lista."""
    client, token = admin
    h = {"Accept": "application/json", "X-CSRF-Token": token}
    got = client.post("/admin/settings/security/ip", headers=h,
                      data={"kind": "ban", "network": "203.0.113.77", "minutes": "60"}).get_json()
    assert got["ok"] and "203.0.113.77" in got["message"]
    got = client.post("/admin/settings/security/ip", headers=h, data={"kind": "ban", "network": "no-es-una-ip"}).get_json()
    assert got["ok"] is False
    response = client.post("/admin/settings/security/ip", data={"_csrf": token, "kind": "allow", "network": "10.0.0.0/8"})
    assert response.headers["Location"].endswith("/admin/settings/security#ip-allow")
    html = client.get("/admin/settings/security").get_data(as_text=True)
    assert "203.0.113.77" in html and "10.0.0.0/8" in html
    assert "por revisar" not in html                            # uno puesto a mano no está por revisar


def test_automatic_blocks_to_review(admin, app):
    """El punto de Bloqueadas y la cifra de Ahora: solo los bloqueos automáticos sin ver. «Revisado» los quita de ahí y
    siguen bloqueados; si la misma red se bloquea otra vez, vuelve a estar por revisar."""
    client, token = admin
    cfg = {"security": {"ipban_enabled": True, "ipban_threshold": 2, "ipban_window_minutes": 10, "ipban_minutes": 0}}
    with app.app_context():
        conn = get_db()
        ipban.ban(conn, "198.51.100.0/24", by="admin", reason="a mano")
        for _ in range(2):
            ipban.offense(conn, cfg, "203.0.113.200", "login_failed")
        rule = next(r for r in ipban.list_rules(conn, "ban") if r["network"] == "203.0.113.200")
        assert ipban.pending_review(rule) and ipban_page.activity(conn, settings())["pending"] == 1
    html = client.get("/admin/settings/security").get_data(as_text=True)
    assert 'data-tab-state-text="1 bloqueo automático por revisar"' in html and "por revisar" in visible(html)
    h = {"Accept": "application/json", "X-CSRF-Token": token}
    got = client.post(f"/admin/settings/security/ip/{rule['id']}/review", headers=h).get_json()
    assert got["ok"] and "sigue bloqueada" in got["message"]
    html = client.get("/admin/settings/security").get_data(as_text=True)
    assert "por revisar" not in html and "Revisada por" in visible(html)
    with app.app_context():
        conn = get_db()
        assert ipban.banned(conn, "203.0.113.200") is not None                # sigue bloqueada
        assert ipban.review(conn, rule["id"], by="admin") is None             # ya estaba vista
        for _ in range(2):                                                    # otra vez: vuelve a estar por revisar
            ipban.offense(conn, cfg, "203.0.113.200", "login_failed")
        assert ipban_page.activity(conn, settings())["pending"] == 1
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
        ipban.ban(conn, "203.0.113.9", by="admin")
        audit.log(conn, "ip_banned", "203.0.113.9", username="admin", ip="127.0.0.1", detail="manual:")
        one = ipban_page.stats(conn, settings(), "203.0.113.9")
        net = ipban_page.stats(conn, settings(), "203.0.113.0/24")
    assert one["single"] and one["failed"] == 2 and one["logins"] == 0 and one["kinds"]["password"] == 2
    assert [r["kind"] for r in one["rules"]] == ["ban"] and one["history"][0]["action"] == "ip_banned"
    assert one["history"][0]["state"] == "now" and one["columns"][-1]["blocked"] == "now" and one["blocked_days"] == 1
    assert not net["single"] and net["seen"] == 2 and net["failed"] == 3 and net["logins"] == 1
    assert [(a["username"], a["failed"], a["logins"]) for a in net["accounts"]] == [("ana", 3, 1)]
    assert len(net["accounts"][0]["cols"]) == 30 and sum(net["accounts"][0]["cols"]) == 3     # para resaltarla
    assert dict(net["addresses"]) == {"203.0.113.9": 2, "203.0.113.10": 1} and len(net["columns"]) == 30
    html = client.get("/admin/settings/security/ip/stats?network=203.0.113.0/24").get_data(as_text=True)
    assert "Entradas buenas" in visible(html) and "alguien entró desde aquí" in visible(html)
    assert client.get("/admin/settings/security/ip/stats?network=nada").status_code == 400
    page = client.get("/admin/settings/security").get_data(as_text=True)
    assert 'data-ip-stats="/admin/settings/security/ip/stats?network=203.0.113.9"' in page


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
        now = ipban_page.activity(conn, settings())
        one = ipban_page.stats(conn, settings(), "203.0.113.44")
        took = time.monotonic() - start
    assert now["names"] == 2000 and len(now["accounts"]) == 8 and now["failed"] == 2000
    assert one["names"] == 2000 and len(one["accounts"]) == 10 and one["failed"] == 2000
    assert took < 3, took
    page = visible(client.get("/admin/settings/security").get_data(as_text=True))
    assert "2000 nombres probados" in page.replace(".", "") and "y 1992 nombres más" in page.replace(".", "")
    html = visible(client.get("/admin/settings/security/ip/stats?network=203.0.113.44").get_data(as_text=True))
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
            conn.execute("UPDATE audit_log SET ts = ? WHERE id = (SELECT MAX(id) FROM audit_log)", (ts,))

        at(10, "ip_banned", detail="auto:login_failed:20")
        at(8, "ip_unbanned", username="admin")
        at(1, "ip_banned", detail="auto:csrf:20")
        conn.commit()
        ipban.ban(conn, "203.0.113.70", by="admin")
        got = ipban_page.stats(conn, settings(), "203.0.113.70")
    now, unban, old = got["history"]
    assert now["state"] == "now" and now["auto"] and now["offense"] == "csrf"
    assert unban["action"] == "ip_unbanned"
    assert old["state"] == "ended" and old["count"] == 20 and old["by"] == "admin" and "2 días" in old["duration"]
    states = [c["blocked"] for c in got["columns"]]
    assert states.count("past") == 3 and states.count("now") == 2
    assert next(c for c in got["columns"] if c["blocked"] == "past")["run"] == 3
    html = visible(client.get("/admin/settings/security/ip/stats?network=203.0.113.70").get_data(as_text=True))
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
            conn.execute("UPDATE audit_log SET ts = ? WHERE id = (SELECT MAX(id) FROM audit_log)", (ts,))
        conn.commit()
        month, half, year, every = (ipban_page.stats(conn, settings(), "203.0.113.80", p) for p in ("30d", "6m", "1y", "all"))
    assert (month["step"], len(month["columns"]), month["failed"]) == (1, 30, 1)
    assert (half["step"], len(half["columns"]), half["failed"]) == (7, 26, 2)
    assert (year["step"], len(year["columns"]), year["failed"]) == (7, 53, 2)                 # el de hace 400 días, fuera
    assert every["step"] == 30 and every["failed"] == 4 and len(every["columns"]) <= 25 and every["days"] >= 700
    assert every["columns"][-1]["end"] == month["columns"][-1]["day"]                    # la última acaba hoy
    # La primera y la última vez son de siempre, no del periodo: con 30 días, la de hace 700
    assert month["first"] == every["first"] and month["first"][:4] < month["last"][:4] and month["last"] == every["last"]
    html = visible(client.get("/admin/settings/security/ip/stats?network=203.0.113.80&period=all").get_data(as_text=True))
    assert "Intentos fallidos por mes" in html and "Todo" in html


def test_unblock_reason_goes_to_the_audit_and_the_history(admin, app):
    """El motivo de desbloquear (lo pide la página) queda en la auditoría y en el historial de la dirección."""
    from tests.helpers import last_audit
    client, token = admin
    with app.app_context():
        ipban.ban(get_db(), "198.51.100.200", by="admin")
        rule = ipban.list_rules(get_db(), "ban")[0]
    got = client.post(f"/admin/settings/security/ip/{rule['id']}/delete", data={"reason": "Era el portátil de Ana"},
                      headers={"Accept": "application/json", "X-CSRF-Token": token}).get_json()
    assert got["ok"] and "puede volver a intentar entrar" in got["message"]
    assert last_audit(app, "ip_unbanned")["detail"] == "Era el portátil de Ana"
    html = visible(client.get("/admin/settings/security/ip/stats?network=198.51.100.200").get_data(as_text=True))
    assert "Era el portátil de Ana" in html


def test_unblock_and_allow(admin, app):
    """Desbloquear con «añadirla también a las permitidas»: deja de estar bloqueada y ya no se bloqueará."""
    from tests.helpers import last_audit
    client, token = admin
    with app.app_context():
        ipban.ban(get_db(), "198.51.100.201", by="admin")
        rule = ipban.list_rules(get_db(), "ban")[0]
    got = client.post(f"/admin/settings/security/ip/{rule['id']}/delete",
                      data={"reason": "Es de confianza", "allow": "1", "allow_note": "Portátil de Ana"},
                      headers={"Accept": "application/json", "X-CSRF-Token": token}).get_json()
    assert got["ok"] and "añadida a las permitidas" in got["message"]
    with app.app_context():
        assert ipban.banned(get_db(), "198.51.100.201") is None and ipban.is_allowed(get_db(), "198.51.100.201")
    assert last_audit(app, "ip_allowed")["detail"] == "Portátil de Ana"                  # su nota (si no, el motivo)
    assert last_audit(app, "ip_unbanned")["detail"] == "Es de confianza"


def test_bans_over_an_allowed_address(admin, app):
    """Lo que la ventana de quitar de las permitidas avisa: el bloqueo en vigor que se aplicaría al quitarla."""
    client, _token = admin
    with app.app_context():
        conn = get_db()
        ipban.ban(conn, "192.168.0.0/24", by="admin")
        ipban.allow(conn, "192.168.0.1", by="admin")
        assert ipban_page.bans_over(conn, "192.168.0.1") == ["192.168.0.0/24"] and ipban_page.bans_over(conn, "10.0.0.1") == []
    html = client.get("/admin/settings/security").get_data(as_text=True)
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
        ipban.ban(conn, "203.0.113.9", by="admin")
        got = ipban_page.account_stats(conn, settings(), "ana", waiting={"username": "ana", "seconds": 600, "blocked": True})
        nobody = ipban_page.account_stats(conn, settings(), "nadie")
    assert got["exists"] and got["failed"] == 3 and got["logins"] == 1 and got["kinds"]["password"] == 3
    assert [(a["ip"], a["failed"], a["logins"], a["state"]) for a in got["addresses"]] == [
        ("203.0.113.9", 2, 0, "blocked"), ("198.51.100.4", 1, 1, "")]
    assert got["columns"][-1]["blocked"] == "now" and got["blocked_days"] == 1
    actions = [(h["action"], h["count"]) for h in got["history"]]
    assert actions == [("user_disabled", 1), ("password_changed", 1), ("login_blocked", 3)]
    assert not nobody["exists"] and nobody["failed"] == 1
    html = visible(client.get("/admin/settings/security/account/stats?username=ana").get_data(as_text=True))
    assert "Se desactivó la cuenta" in html and "3 intentos mientras estaba bloqueada" in html
    assert "Desde qué direcciones" in html
    html = visible(client.get("/admin/settings/security/account/stats?username=nadie&period=all").get_data(as_text=True))
    assert "no existe" in html
    assert client.get("/admin/settings/security/account/stats?username=").status_code == 400
    page = client.get("/admin/settings/security").get_data(as_text=True)
    assert 'data-ip-stats="/admin/settings/security/account/stats?username=ana"' in page


def _failed(conn, name, ip):
    audit.log(conn, "login_failed", None, username=name, ip=ip)


def test_trap_names_and_many_names(app):
    """C · un nombre trampa que no existe bloquea al momento; B · tantos nombres que no existen desde una dirección,
    también. Los nombres que existen nunca cuentan, y una dirección compartida (desde la que entraron bien varias
    personas: una oficina) nunca se bloquea así."""
    from tests.helpers import add_user
    add_user(app, "root")                                     # existe: deja de ser trampa
    update_settings(app, security={"ipban_names_threshold": 3, "ipban_names_window_minutes": 60})
    with app.app_context():
        conn = get_db()
        ipban.configure(settings())
        _failed(conn, "admin", "198.51.100.50")                     # trampa y no existe: bloqueada
        assert "admin" in ipban.banned(conn, "198.51.100.50")["reason"]
        _failed(conn, "root", "198.51.100.51")                      # trampa, pero existe: nada
        assert ipban.banned(conn, "198.51.100.51") is None
        for name in ("uno", "dos"):
            _failed(conn, name, "198.51.100.52")
        assert ipban.banned(conn, "198.51.100.52") is None          # dos nombres: aún no
        _failed(conn, "tres", "198.51.100.52")
        assert "3" in ipban.banned(conn, "198.51.100.52")["reason"]
        # Una oficina: entraron bien tres personas desde ella; ni la trampa ni los nombres la bloquean
        for person in ("ana", "luis", "eva"):
            audit.log(conn, "login", None, username=person, ip="198.51.100.60")
        for name in ("admin", "uno", "dos", "tres"):
            _failed(conn, name, "198.51.100.60")
        assert ipban.is_shared(conn, settings(), "198.51.100.60") and ipban.banned(conn, "198.51.100.60") is None
        ipban.configure(None)


def test_repeat_offenders_get_longer_blocks(app):
    """A · cada bloqueo automático de la misma dirección en 30 días dura más (la de serie, 1 día, 1 semana, siempre);
    a una compartida, siempre la de serie; apagado, también."""
    with app.app_context():
        conn = get_db()
        cfg = settings()
        assert ipban._duration(conn, cfg, "203.0.113.30") == (60, 0)
        for n, expected in ((1, 1440), (2, 10080), (3, 0)):
            audit.log(conn, "ip_banned", "203.0.113.30", ip="203.0.113.30", detail="auto:login_failed:20")
            assert ipban._duration(conn, cfg, "203.0.113.30") == (expected, n)
        assert ipban._duration(conn, {"security": {**cfg["security"], "ipban_escalate": False}}, "203.0.113.30") == (60, 0)
        for person in ("ana", "luis", "eva"):
            audit.log(conn, "login", None, username=person, ip="203.0.113.30")
        assert ipban._duration(conn, cfg, "203.0.113.30") == (60, 0)             # compartida: la de serie


def test_several_at_once_and_the_csv(admin, app):
    """E · varias direcciones de una vez (comas, espacios o líneas), cada una con su auditoría; las que no valen se
    dicen. Las dos listas se descargan en CSV."""
    client, token = admin
    h = {"Accept": "application/json", "X-CSRF-Token": token}
    got = client.post("/admin/settings/security/ip", headers=h,
                      data={"kind": "ban", "network": "203.0.113.81, 203.0.113.82 no-vale", "reason": "lote"}).get_json()
    assert got["ok"] is False and "2 direcciones bloqueadas." in got["message"] and "no-vale" in got["message"]
    got = client.post("/admin/settings/security/ip", headers=h,
                      data={"kind": "allow", "network": "10.1.0.0/16 10.2.0.0/16"}).get_json()
    assert got["ok"] and "2 direcciones añadidas a las permitidas." in got["message"]
    with app.app_context():
        conn = get_db()
        assert ipban.banned(conn, "203.0.113.81") and ipban.banned(conn, "203.0.113.82")
        assert len(audit.recent(conn, action="ip_banned")) == 2
    import re
    html = client.get("/admin/settings/security").get_data(as_text=True)
    for where, kind in (("bans", "ban"), ("allows", "allow")):        # el botón, en la línea del paginador
        pager = re.search(rf'<nav class="pager pager-{where}-top".*?</nav>', html, re.S).group(0)
        assert f"/admin/settings/security/ip/export?format=csv&amp;kind={kind}" in pager and "format=json" in pager
    csv = client.get("/admin/settings/security/ip/export?kind=ban&format=csv")
    assert csv.mimetype == "text/csv" and "203.0.113.81,lote" in csv.get_data(as_text=True)
    csv = client.get("/admin/settings/security/ip/export?kind=allow").get_data(as_text=True)
    assert "10.1.0.0/16" in csv and "203.0.113.81" not in csv
    got = client.get("/admin/settings/security/ip/export?kind=ban&format=json")
    assert got.mimetype == "application/json" and "ip-blocked.json" in got.headers["Content-Disposition"]
    assert {"network": "203.0.113.81", "reason": "lote"}.items() <= next(r for r in got.get_json() if r["network"] == "203.0.113.81").items()
    assert client.get("/admin/settings/security/ip/export?format=xml").status_code == 404


def test_change_how_long_a_block_lasts(admin, app):
    """F · cambiar cuánto dura un bloqueo, desde ahora (0 = siempre), con su auditoría; sin recargar."""
    client, token = admin
    h = {"Accept": "application/json", "X-CSRF-Token": token}
    with app.app_context():
        conn = get_db()
        ipban.ban(conn, "203.0.113.90", by="admin", reason="pruebas", minutes=60)
        rule = next(r for r in ipban.list_rules(conn, "ban") if r["network"] == "203.0.113.90")
    page = client.get("/admin/settings/security").get_data(as_text=True)
    assert f'/admin/settings/security/ip/{rule["id"]}/duration' in page and 'id="duration-template"' in page
    got = client.post(f"/admin/settings/security/ip/{rule['id']}/duration", headers=h, data={"minutes": "0"}).get_json()
    assert got["ok"] and "hasta que una persona administradora la desbloquee" in got["message"]
    got = client.post(f"/admin/settings/security/ip/{rule['id']}/duration", headers=h, data={"minutes": "1440"}).get_json()
    assert got["ok"] and "203.0.113.90" in got["message"]
    with app.app_context():
        conn = get_db()
        assert ipban.banned(conn, "203.0.113.90")["expires_at"]
        changed = audit.recent(conn, action="ip_ban_changed")
        assert [r["detail"] for r in changed][:2] == ["minutes=1440", "minutes=0"]


def test_add_my_address(admin, app):
    """D · si la dirección de quien administra no está en las permitidas, la pestaña lo dice y la añade de un clic
    (la de este equipo nunca se bloquea: ahí no se ofrece)."""
    client, token = admin
    remote = {"REMOTE_ADDR": "198.51.100.200"}
    page = visible(client.get("/admin/settings/security", environ_base=remote).get_data(as_text=True))
    assert "Tu dirección (198.51.100.200) no está en las permitidas" in page
    got = client.post("/admin/settings/security/ip", environ_base=remote,
                      headers={"Accept": "application/json", "X-CSRF-Token": token},
                      data={"kind": "allow", "network": "198.51.100.200", "reason": "Mi dirección"}).get_json()
    assert got["ok"]
    page = visible(client.get("/admin/settings/security", environ_base=remote).get_data(as_text=True))
    assert "Tu dirección (198.51.100.200)" not in page
    assert "Tu dirección (127.0.0.1)" not in visible(client.get("/admin/settings/security").get_data(as_text=True))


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
        got = ipban_page.activity(conn, settings())
    assert got["suspect_proxy"] == "10.0.0.2"
    page = visible(client.get("/admin/settings/security").get_data(as_text=True))
    assert "Casi todo viene de 10.0.0.2" in page and "Revisar los proxies de confianza" in page
    assert "compartida · 3 personas" in page
    assert "cuánto se guarda la auditoría" in page and "los proxies de confianza" in page


def test_warnings_tab(admin, app):
    """La pestaña Avisos (solo se ve: se eligen en Notificaciones): por dónde llega cada aviso de la página, el punto
    naranja si no le llegan a nadie, tres cifras y lo que salió, un suceso por línea con cómo salió por cada canal
    (solo los avisos de esta página)."""
    from storageweb.core import notify
    from storageweb.db.repositories import notifications as notify_repo
    client, _token = admin
    html = client.get("/admin/settings/security").get_data(as_text=True)
    page = visible(html)
    assert "<legend>Avisos</legend>" in html and "Por dónde llegan" in page and "Solo lectura" in page
    assert 'data-tab-state-text="Los avisos de bloqueos no le llegan a nadie"' in html          # ningún canal encendido
    assert "Aún no se ha enviado ningún aviso de esta página" in page and "aún no se ha enviado nada" in page
    # Cada aviso lleva a su fila en Notificaciones → Qué se avisa, y «Cambiar en Notificaciones» a esa tarjeta
    assert '/admin/settings/notifications#nev-ip_banned' in html and '/admin/settings/notifications#notify-events' in html
    notifications = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert 'id="nev-ip_banned"' in notifications and 'id="nev-account_locked"' in notifications
    update_settings(app, notifications={"webhook": {"enabled": True, "url": "https://hooks.example.com/x"}})
    event = {"kind": "audit", "event": {"action": "ip_banned", "target": "203.0.113.5", "detail": "auto:login_failed:20:repeat1",
                                        "ts": "2026-12-06T10:00:00+00:00"}}
    with app.app_context():
        conn = get_db()
        sent = notify_repo.add(conn, "ip_banned", "email", "admin", event)          # el mismo suceso por dos canales
        failed = notify_repo.add(conn, "ip_banned", "telegram", "admin", event)
        notify_repo.mark(conn, [sent], "sent")
        notify_repo.mark(conn, [failed], "failed", error="HTTP 400")
        notify_repo.add(conn, "account_locked", "email", "admin",
                        {"kind": "audit", "event": {"action": "login_blocked", "user": "ana", "ip": "198.51.100.7"}})
        notify_repo.add(conn, "share_created", "webhook", "admin", {"title": "otra cosa"})
        items = notify.sent_of(conn, ("ip_banned", "account_locked"))
        figures = notify.figures_of(conn, ("ip_banned", "account_locked"))
    assert [i["event"] for i in items] == ["account_locked", "ip_banned"]
    assert [r["channel"] for r in items[1]["channels"]] == ["email", "telegram"]                  # una línea, dos canales
    assert (figures["sent"], figures["events"], figures["failed"]) == (1, 2, 1)
    assert figures["last_failed"]["channel"] == "telegram" and figures["last"]["event"] == "ip_banned"
    html = client.get("/admin/settings/security").get_data(as_text=True)
    page = visible(html)
    assert 'data-tab-state-text="Los avisos de bloqueos no le llegan a nadie"' not in html
    assert "203.0.113.5 bloqueada" in page and "20 faltas" in page and "reincidente" in page
    assert "Correo: enviado" in page and "Telegram: falló" in page
    assert "Entrada bloqueada: ana" in page and "desde 198.51.100.7" in page and "otra cosa" not in page
    assert "de 2 sucesos" in page
    # Notificaciones sigue enseñando su historial completo
    assert "otra cosa" in client.get("/admin/settings/notifications").get_data(as_text=True)


def test_the_page_updates_itself(admin, app):
    """Bloqueos se pone al día sola (live.js) con cada intento fallido o cambio en las reglas; no con cualquier cosa."""
    from storageweb import changes
    client, _token = admin
    assert 'id="live-config"' in client.get("/admin/settings/security").get_data(as_text=True)
    ids = [changes.watch_id(changes.BLOCKING)]
    with app.app_context():
        conn = get_db()
        before = changes.version(ids)
        audit.log(conn, "download", "home:/a.txt", username="ana")
        assert changes.version(ids) == before
        _failed(conn, "ana", "198.51.100.9")
        middle = changes.version(ids)
        assert middle != before
        ipban.ban(conn, "198.51.100.10", by="admin", reason="x")
        audit.log(conn, "ip_banned", "198.51.100.10", username="admin", detail="manual:x")
        assert changes.version(ids) != middle


# --------------------------------------------------------------------------- bloquear y desbloquear

OTHER_IP = {"REMOTE_ADDR": "203.0.113.50"}


pytestmark = pytest.mark.usefixtures("fresh_ipban")


def test_blocked_ip_gets_403(app, admin):
    client, token = admin
    resp = client.post("/admin/settings/security/ip", data={"_csrf": token, "kind": "ban", "network": "203.0.113.0/24",
                                                            "minutes": "0", "reason": "pruebas"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/admin/settings/security#ip-rules")
    blocked = app.test_client()
    resp = blocked.get("/login", environ_base=OTHER_IP)
    assert resp.status_code == 403 and "bloqueada" in resp.get_data(as_text=True)
    html = client.get("/admin/settings/security").get_data(as_text=True)
    assert "203.0.113.0/24" in html and "pruebas" in html
    with app.app_context():
        rule = ip_rules.list_rules(get_db(), "ban")[0]
    client.post(f"/admin/settings/security/ip/{rule['id']}/delete", data={"_csrf": token})
    assert blocked.get("/login", environ_base=OTHER_IP).status_code == 200


def test_cannot_block_own_address(app, admin):
    client, token = admin
    html = client.post("/admin/settings/security/ip", data={"_csrf": token, "kind": "ban", "network": "127.0.0.1"},
                       follow_redirects=True).get_data(as_text=True)
    assert "No puedes bloquear la dirección que estás usando" in html


def test_automatic_ban_from_failed_logins(make_app):
    app = make_app({"security": {"ipban_threshold": 3, "max_login_failures": 50}})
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
        ipban.ban(get_db(), "198.51.100.7", by="root")
    cfg_path = app.config["SW"]["_config_path"]
    assert cli.main(["--config", cfg_path, "ip-unban", "--all"]) == 0
    with app.app_context():
        assert ip_rules.list_rules(get_db(), "ban") == []
    assert cli.main(["--config", cfg_path, "ip-allow", "10.0.0.0/8"]) == 0
    assert cli.main(["--config", cfg_path, "ip-list"]) == 0


def test_an_ipv4_seen_as_ipv6_is_the_same_address(make_app):
    """Con un servidor que escucha en «::» con doble pila, una IPv4 llega como «::ffff:a.b.c.d»: es la misma dirección
    para los bloqueos, las listas blancas y el contador de intentos fallidos (y así se apunta en la auditoría)."""
    app = make_app({"security": {"ipban_threshold": 2, "max_login_failures": 50}})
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
        ipban.ban(get_db(), "198.51.100.8", by="root")
    ipban.invalidate()
    assert app.test_client().get("/login", environ_base={"REMOTE_ADDR": "::ffff:198.51.100.8"}).status_code == 403
    assert ipban.canonical_ip("::ffff:10.0.0.1") == "10.0.0.1" and ipban.canonical_ip("2001:db8:0::1") == "2001:db8::1"
    assert ipban.canonical_ip("no-es-una-ip") == "no-es-una-ip"
