"""Cómo se escribe cada aviso: un :class:`Item` por fila de la cola y un :class:`Message` con uno o varios (los que
llegaron juntos al mismo destino), en el idioma del destinatario, y de él el correo (texto y HTML), la tarjeta de
Teams y el JSON del webhook. Todo lo que viene de fuera (nombres, rutas, detalles) se escapa en el HTML."""
from __future__ import annotations

import html
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from ... import i18n
from ...clock import now_iso, zone_of
from ...i18n import _, format_datetime, format_size, ngettext
from ..audit.details import number_of, split_target, value_of
from .events import ADMIN_TITLES, BY_KEY, PERSONAL_ADVICE, PERSONAL_TITLES

LinkFor = Callable[[str, str], "str | None"]
MAX_ITEMS = 25              # en un mensaje; el resto se cuenta al final («y 12 más»)
# Nivel de la auditoría o del aviso → el tono del mensaje
TONES = {"critical": "bad", "error": "bad", "warning": "warn"}     # el nivel de la auditoría → el tono
COLORS = {"bad": "#cf222e", "warn": "#9a6700", "info": "#0969da", "ok": "#1a7f37"}
TEAMS_STYLES = {"bad": "attention", "warn": "warning", "ok": "good", "info": "default"}
# Avisos personales cuya página no es la de su tipo
PERSONAL_PAGES = {"api_token_created": "profile:tokens", "api_token_offered": "profile:tokens"}


@dataclass
class Item:
    event: str
    title: str
    tone: str = "info"
    text: str = ""
    facts: list[tuple[str, str]] = field(default_factory=list)
    link: str | None = None
    at: str = ""
    data: dict = field(default_factory=dict)


@dataclass
class Message:
    """Lo que recibe un destino, con uno o varios avisos juntos. De aquí salen todos los formatos: el correo
    (:meth:`text` y :meth:`html`), Teams (:meth:`card`), Telegram y el webhook (:meth:`payload`)."""

    app: str
    items: list[Item]
    footer: str
    more_count: int = 0                   # los que no caben (MAX_ITEMS)
    home: str | None = None         # la dirección de StorageWeb

    @property
    def subject(self) -> str:
        if len(self.items) == 1 and not self.more_count:
            return f"[{self.app}] {self.items[0].title}"
        num = len(self.items) + self.more_count
        return f"[{self.app}] " + ngettext("%(num)s notification", "%(num)s notifications", num)

    def text(self) -> str:
        parts = []
        for item in self.items:
            lines = [item.title, "=" * min(len(item.title), 72)]
            if item.text:
                lines += ["", item.text]
            if item.facts:
                lines += [""] + [f"{name}: {value}" for name, value in item.facts]
            if item.link:
                lines += ["", f"{_('Open in %(app)s', app=self.app)}: {item.link}"]
            parts.append("\n".join(lines))
        if self.more_count:
            parts.append(ngettext("…and %(num)s more.", "…and %(num)s more.", self.more_count))
        return "\n\n\n".join(parts) + "\n\n-- \n" + self.footer + "\n"

    def html(self, color: str = "") -> str:
        """El correo en HTML, con los estilos en cada etiqueta: muchos programas de correo quitan los demás.
        ``color``: el del botón. Todo el texto va escapado, porque trae nombres de archivos y de personas."""
        esc = html.escape
        button = color or "#2563eb"
        rows = []
        for item in self.items:
            facts = "".join(
                f'<tr><td style="padding:2px 12px 2px 0;color:#57606a;white-space:nowrap;vertical-align:top">{esc(n)}'
                f'</td><td style="padding:2px 0;word-break:break-word">{esc(v)}</td></tr>' for n, v in item.facts)
            rows.append(
                f'<tr><td style="padding:20px 24px;border-left:4px solid {COLORS[item.tone]}">'
                f'<div style="font-size:16px;font-weight:600;margin:0 0 6px">{esc(item.title)}</div>'
                + (f'<p style="margin:0 0 10px;line-height:1.45">{esc(item.text)}</p>' if item.text else "")
                + (f'<table role="presentation" style="font-size:13px;border-collapse:collapse;margin:0 0 12px">'
                   f'{facts}</table>' if facts else "")
                + (f'<a href="{esc(item.link)}" style="display:inline-block;padding:8px 14px;border-radius:6px;'
                   f'background:{esc(button)};color:#ffffff;text-decoration:none;font-size:13px;font-weight:600">'
                   f'{esc(_("Open in %(app)s", app=self.app))}</a>' if item.link else "")
                + '</td></tr><tr><td style="border-top:1px solid #e1e4e8;font-size:0;line-height:0">&nbsp;</td></tr>')
        if self.more_count:
            rows.append(f'<tr><td style="padding:12px 24px;color:#57606a">'
                        f'{esc(ngettext("…and %(num)s more.", "…and %(num)s more.", self.more_count))}</td></tr>')
        head = esc(self.app)
        if self.home:
            head = f'<a href="{esc(self.home)}" style="color:inherit;text-decoration:none">{head}</a>'
        return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" '
                'content="width=device-width"></head>'
                '<body style="margin:0;padding:24px 12px;background:#f4f5f7;color:#1f2328;'
                'font-family:Segoe UI,Helvetica,Arial,sans-serif;font-size:14px">'
                '<table role="presentation" width="100%" style="max-width:640px;margin:0 auto;background:#ffffff;'
                'border:1px solid #e1e4e8;border-radius:8px;border-collapse:separate">'
                f'<tr><td style="padding:14px 24px;border-bottom:1px solid #e1e4e8;font-weight:600">{head}</td></tr>'
                + "".join(rows)
                + f'<tr><td style="padding:14px 24px;color:#57606a;font-size:12px;line-height:1.4">'
                  f'{esc(self.footer)}</td></tr></table></body></html>')

    def card(self) -> dict:
        """La tarjeta adaptativa (1.4) de Teams."""
        body: list[dict] = [{"type": "TextBlock", "text": self.app, "size": "Small", "isSubtle": True,
                             "weight": "Bolder"}]
        for item in self.items:
            inner: list[dict] = [{"type": "TextBlock", "text": item.title, "weight": "Bolder", "size": "Medium",
                                  "wrap": True}]
            if item.text:
                inner.append({"type": "TextBlock", "text": item.text, "wrap": True})
            if item.facts:
                inner.append({"type": "FactSet", "facts": [{"title": n, "value": v} for n, v in item.facts]})
            if item.link:
                inner.append({"type": "ActionSet", "actions": [
                    {"type": "Action.OpenUrl", "title": _("Open in %(app)s", app=self.app), "url": item.link}]})
            body.append({"type": "Container", "style": TEAMS_STYLES[item.tone], "bleed": False, "spacing": "Medium",
                         "separator": True, "items": inner})
        if self.more_count:
            body.append({"type": "TextBlock", "isSubtle": True, "wrap": True,
                         "text": ngettext("…and %(num)s more.", "…and %(num)s more.", self.more_count)})
        return {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
                "version": "1.4", "msteams": {"width": "Full"}, "body": body}

    def telegram(self, limit: int = 4096) -> list[str]:
        """Los mensajes de Telegram (su HTML: solo b, i, a y code), tantos como hagan falta para no pasar de
        ``limit`` caracteres; los avisos no se parten."""
        esc = html.escape
        icons = {"bad": "🔴", "warn": "🟠", "ok": "🟢", "info": "🔵"}
        blocks = []
        for item in self.items:
            lines = [f"{icons[item.tone]} <b>{esc(item.title)}</b>"]
            if item.text:
                lines.append(esc(item.text))
            lines += [f"<i>{esc(n)}:</i> {esc(v)}" for n, v in item.facts]
            if item.link:
                lines.append(f'<a href="{esc(item.link)}">{esc(_("Open in %(app)s", app=self.app))}</a>')
            blocks.append("\n".join(lines)[: limit - 200])
        if self.more_count:
            blocks.append(esc(ngettext("…and %(num)s more.", "…and %(num)s more.", self.more_count)))
        head = f"<b>{esc(self.app)}</b>"
        out, current = [], head
        for block in blocks:
            if len(current) + len(block) + 2 > limit:
                out.append(current)
                current = head
            current += "\n\n" + block
        out.append(current)
        return out

    def payload(self, kind: str = "notification") -> dict:
        """El JSON del webhook: un objeto por aviso, con sus datos crudos en ``data``."""
        return {"kind": kind, "app": self.app, "url": self.home, "sent_at": now_iso(), "more_count": self.more_count,
                "items": [{"event": i.event, "tone": i.tone, "title": i.title, "text": i.text, "at": i.at,
                           "link": i.link, "facts": [{"name": n, "value": v} for n, v in i.facts], "data": i.data}
                          for i in self.items]}


@contextmanager
def speaking(lang: str | None, cfg: dict) -> Iterator[None]:
    """Lo que se escriba dentro, en ``lang`` (o el idioma del servidor) y con las fechas en la zona de StorageWeb."""
    locale_token = i18n.set_locale(lang or cfg.get("default_locale"))
    zone_token = i18n.set_timezone(zone_of(cfg))
    try:
        yield
    finally:
        i18n.reset_timezone(zone_token)
        i18n.reset_locale(locale_token)


def item_of(row: dict, link_for: LinkFor) -> Item:
    """El aviso de una fila de la cola (``event``, ``audience``, ``payload``), en el idioma activo."""
    payload = row["payload"]
    kind = payload.get("kind")
    event = BY_KEY.get(row["event"])
    page = event.page if event else ""
    if kind == "audit":
        return _audit_item(row["event"], payload["audit_row"], row["audience"] == "user", page, link_for)
    if kind == "alert":
        return _alert_item(row["event"], payload, link_for)
    if kind == "link_expiring":
        return Item(row["event"], _("Your link to «%(name)s» expires soon", name=payload.get("name", "")), "warn",
                    _("It stops working on %(date)s. Make a new one if it is still needed.",
                      date=format_datetime(payload.get("expires_at"))),
                    [(_("Link"), payload.get("name", "")), (_("Expires"), format_datetime(payload.get("expires_at")))],
                    link_for(page, ""), payload.get("at", ""), {"link_uid": payload.get("link_uid")})
    if kind == "quota_near":
        return Item(row["event"], _("Your personal folder is %(percent)s%% full", percent=payload.get("percent")),
                    "warn", _("Delete what you no longer need, or ask the administrator for more space."),
                    [(_("Used"), format_size(payload.get("used") or 0)),
                     (_("Quota"), format_size(payload.get("limit") or 0))],
                    link_for(page, ""), payload.get("at", ""), {"percent": payload.get("percent")})
    if kind == "test":
        mine = row.get("audience") == "user"           # la de Mi perfil → Notificaciones
        text = (_("If you can read this, your notifications from %(app)s arrive here.", app=payload.get("app", "StorageWeb"))
                if mine else _("If you can read this, %(app)s can send notifications through this channel.",
                                app=payload.get("app", "StorageWeb")))
        facts = [(_("When"), format_datetime(payload.get("at")))]
        if not mine:
            facts.insert(0, (_("Sent by"), payload.get("sent_by") or "—"))
        return Item(row["event"], _("Test notification"), "ok", text, facts,
                    link_for("profile:notifications" if mine else "notifications", ""), payload.get("at", ""), {})
    return Item(row["event"], row["event"])


def _params(audit: dict) -> dict:
    return {"target": audit.get("target") or "—", "user": audit.get("shown_name") or audit.get("username") or "—",
            "ip": audit.get("ip") or "—"}


def _path_of(target: str | None) -> str:
    """``home:/a/b.txt`` → ``a/b.txt`` (la ruta, como la ve su dueño)."""
    return split_target(target)[1] or (target or "")


def _audit_item(key: str, audit: dict, personal: bool, page: str, link_for: LinkFor) -> Item:
    """El aviso que sale de una fila de la auditoría. ``personal``: escrito para el afectado, con lo que puede hacer;
    si no, para la administración, con quién lo hizo y el detalle. ``page``: adónde lleva si la acción no tiene otra."""
    action = audit["action"]
    params = _params(audit)
    when = (_("When"), format_datetime(audit.get("at")))
    data = {k: audit.get(k) for k in ("at", "level", "username", "user_uid", "action", "target", "target_uid", "ip",
                                      "detail")}
    if personal:
        title = _(PERSONAL_TITLES.get(action, action), **params)
        advice = PERSONAL_ADVICE.get(action)
        facts = [when]
        if action in ("link_uploaded", "link_downloaded"):
            facts.append((_("File"), _path_of(audit.get("target"))))
            if action == "link_uploaded" and value_of(audit.get("detail"), "size"):
                facts.append((_("Size"), format_size(number_of(audit["detail"], "size"))))
        elif action == "api_token_created":
            facts.append((_("Token"), audit.get("target") or "—"))
        elif action == "api_token_offered":
            facts.append((_("Token"), value_of(audit.get("detail"), "label") or "—"))
            if value_of(audit.get("detail"), "note"):
                facts.append((_("Note"), value_of(audit["detail"], "note")))
        if audit.get("ip"):
            facts.append((_("IP address"), audit["ip"]))
        return Item(key, title, TONES.get(audit.get("level") or "", "info"), _(advice) if advice else "", facts,
                    link_for(PERSONAL_PAGES.get(action, page), ""), audit.get("at") or "", data)
    title = _(ADMIN_TITLES.get(action, action), **params)
    facts = [when, (_("By"), audit.get("shown_name") or audit.get("username") or _("the system"))]
    if audit.get("target") and "%(target)s" not in ADMIN_TITLES.get(action, ""):
        facts.append((_("Item"), audit["target"]))
    if audit.get("ip"):
        facts.append((_("IP address"), audit["ip"]))
    if audit.get("detail"):
        facts.append((_("Details"), audit["detail"]))
    return Item(key, title, TONES.get(audit.get("level") or "", "info"), "", facts, link_for(page, ""),
                audit.get("at") or "", data)


def _alert_item(key: str, payload: dict, link_for: LinkFor) -> Item:
    """Los avisos del Resumen llegan ya escritos (en el idioma de las notificaciones, al recogerlos)."""
    state, title = payload.get("state"), payload.get("title") or ""
    tone = payload.get("tone") or "info"
    if state == "resolved":
        title, tone = _("Resolved: %(title)s", title=title), "ok"
    elif state == "reminder":
        title = _("Still pending: %(title)s", title=title)
    elif state == "worse":
        title = _("Now urgent: %(title)s", title=title)
    facts = [(_("Since"), format_datetime(payload.get("alert_since")))] if payload.get("alert_since") else []
    link = None if state == "resolved" else link_for(payload.get("page") or "overview", payload.get("anchor") or "")
    return Item(key, title, tone, payload.get("detail") or "", facts, link, payload.get("at", ""),
                {"key": payload.get("key"), "state": state, "tone": payload.get("tone")})


def message(rows: list[dict], app_name: str, footer: str, link_for: LinkFor, home: str | None = None) -> Message:
    """El mensaje de las filas que van juntas (las primeras :data:`MAX_ITEMS`; el resto, contadas)."""
    items = [item_of(row, link_for) for row in rows[:MAX_ITEMS]]
    return Message(app_name, items, footer, max(len(rows) - MAX_ITEMS, 0), home)
