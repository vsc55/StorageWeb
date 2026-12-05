// Auditoría: pulsar una fila (o Enter con el foco en ella) abre sus datos en un modal. Los datos van en JSON en
// data-entry de la fila y los rótulos, ya traducidos, en <template id="audit-detail"> (admin/audit.html).
(function () {
  "use strict";

  var tpl = document.getElementById("audit-detail");
  if (!tpl || !window.SW) return;
  var t = SW.t;
  // El nombre de las claves conocidas de un detalle y de algunos de sus valores (#audit-keys, traducidos por el
  // servidor: {keys: {clave: nombre}, values: {clave: {valor: nombre}}})
  var names = {};
  try { names = JSON.parse((document.getElementById("audit-keys") || {}).textContent || "{}"); } catch (e) { names = {}; }
  var keys = names.keys || {}, values = names.values || {};

  // «stage=passkey error=bad_code» → pares, solo si TODO el detalle tiene esa forma (si no, se ve tal cual). Un valor
  // puede llevar espacios: llega hasta la siguiente «clave=» («task=backup error=No space left on device»)
  function pairs(detail) {
    var parts = String(detail || "").trim().split(/\s+(?=[\w.-]+=)/);
    if (!detail || parts.length < 2) return null;
    var out = [];
    for (var i = 0; i < parts.length; i++) {
      var m = /^([\w.-]+)=(.*)$/.exec(parts[i]);
      if (!m) return null;
      out.push([m[1], m[2]]);
    }
    return out;
  }

  function copy(text, button) {
    window.SW.copy(text).then(function (ok) { if (ok) button.textContent = t("Copied"); });
  }

  function show(row) {
    var entry;
    try { entry = JSON.parse(row.dataset.entry); } catch (e) { return; }
    var box = tpl.content.firstElementChild.cloneNode(true);
    // data-if="campo": la fila solo si tiene valor (a quién le pasa); data-optional: sin «—» si está vacío
    box.querySelectorAll("[data-if]").forEach(function (el) { if (!entry[el.dataset.if]) el.remove(); });
    box.querySelectorAll("[data-f]").forEach(function (el) {
      var value = entry[el.dataset.f];
      var empty = value === "" || value === null || value === undefined;
      if (empty && el.hasAttribute("data-optional")) { el.remove(); return; }
      el.textContent = empty ? "—" : String(value);
    });
    box.querySelectorAll("[data-href]").forEach(function (a) {
      var url = entry[a.dataset.href];
      if (url) a.href = url; else a.remove();
    });
    var level = box.querySelector(".level");
    if (level) level.classList.add("level-" + entry.level);
    var found = pairs(entry.detail);
    if (found) {
      var dl = box.querySelector(".audit-pairs");
      found.forEach(function (p) {
        var dt = document.createElement("dt");
        dt.textContent = keys[p[0]] || p[0];
        if (keys[p[0]]) { dt.title = p[0]; dt.className = "is-named"; }
        var dd = document.createElement("dd");
        var named = values[p[0]] && values[p[0]][p[1]];
        dd.textContent = named || p[1].replace(/\s*->\s*/g, " → ");
        if (named) dd.title = p[1];
        if (/^[0-9a-f]{32,}$/i.test(p[1])) dd.className = "mono audit-hash";   // una huella: entera, partida donde quepa
        dl.appendChild(dt);
        dl.appendChild(dd);
      });
      dl.hidden = false;
      box.querySelector('[data-f="detail"]').hidden = true;   // en pares, ya no hace falta la línea de seguido
    }
    var button = box.querySelector(".audit-copy");
    // Lo guardado tal cual: el nombre de entonces y la cuenta (uid), de quien lo hizo y de a quién le pasa
    var plain = { id: entry.id, ts: entry.ts, level: entry.level, username: entry.username, user_uid: entry.user_uid,
                  action: entry.action, target: entry.target, target_uid: entry.target_uid, ip: entry.ip,
                  detail: entry.detail };
    button.addEventListener("click", function () { copy(JSON.stringify(plain, null, 2), button); });
    SW.show(entry.action + " · " + entry.when, box).then(function () { row.focus(); });
  }

  // La tabla es un componente (SW.component): sus escuchas van en ella, delegadas en sus filas, así que valen también
  // para las que llegan sin recargar la página (recargar, otra página de la tabla, ordenar)
  SW.component("table[data-table=audit]", function (table) {
    table.addEventListener("click", function (e) {
      var row = e.target.closest("tr.audit-row");
      if (!row || e.target.closest("a, button") || String(window.getSelection() || "")) return;   // seleccionar texto no abre
      show(row);
    });
    table.addEventListener("keydown", function (e) {
      var row = e.target.closest("tr.audit-row");
      if (row && e.target === row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); show(row); }
    });
  });
})();
