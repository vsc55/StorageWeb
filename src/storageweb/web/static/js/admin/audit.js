// Auditoría: pulsar una fila (o Enter con el foco en ella) abre sus datos en un modal. Los datos van en JSON en
// data-entry de la fila y los rótulos, ya traducidos, en <template id="audit-detail"> (admin/settings/audit/_log.html).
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
      // Filtrar desde el modal: cambia solo el registro (data-soft-parts) y el modal se cierra
      a.addEventListener("click", function () { var d = box.closest("dialog"); if (d && d.open) d.close(); });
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
    var plain = { id: entry.id, at: entry.at, level: entry.level, username: entry.username, user_uid: entry.user_uid,
                  action: entry.action, target: entry.target, target_uid: entry.target_uid, ip: entry.ip,
                  detail: entry.detail };
    button.addEventListener("click", function () { copy(JSON.stringify(plain, null, 2), button); });
    SW.show(entry.action + " · " + entry.at_text, box).then(function () { row.focus(); });
  }

  // La tabla es un componente (SW.component): sus escuchas van en ella, delegadas en sus filas, así que valen también
  // para las que llegan sin recargar la página (recargar, otra página de la tabla, ordenar)
  SW.component("table[data-table=audit]", function (table, scope) {
    // El detalle, en una línea: ⌄ solo donde no cabe (.has-more), mirado de nuevo cuando cambia el ancho (ventana,
    // columnas, otra pestaña) o llegan filas nuevas; despliega ese detalle con formato (otra vez, lo pliega)
    function measure() {
      table.querySelectorAll(".audit-detail-line").forEach(function (line) {
        var text = line.firstElementChild;
        line.classList.toggle("has-more", Boolean(text) && text.scrollWidth > text.clientWidth + 1);
      });
    }
    var watch = window.ResizeObserver ? new ResizeObserver(measure) : null;
    if (watch) watch.observe(table);
    scope.on(document, "sw:content", function (e) { if (e.detail && table.contains(e.detail)) measure(); });
    measure();
    table.addEventListener("click", function (e) {
      var more = e.target.closest("[data-audit-more]");
      if (!more) return;
      var cell = more.closest(".audit-cell");
      var open = !cell.classList.contains("is-open");
      cell.classList.toggle("is-open", open);
      more.setAttribute("aria-expanded", open ? "true" : "false");
      more.title = open ? more.dataset.less : more.dataset.more;
      more.setAttribute("aria-label", more.title);
    });
    table.addEventListener("click", function (e) {
      var row = e.target.closest("tr.audit-row");
      if (!row || e.target.closest("a, button") || String(window.getSelection() || "")) return;   // seleccionar texto no abre
      show(row);
    });
    table.addEventListener("keydown", function (e) {
      var row = e.target.closest("tr.audit-row");
      if (row && e.target === row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); show(row); }
    });
    return function () { if (watch) watch.disconnect(); };
  });
  // Los filtros del registro (cabecera B, admin/settings/audit/_log.html): sin botón «Filtrar», todo se aplica solo.
  // - Buscar en todo y la IP: al dejar de escribir (o con Intro); al volver la página, el foco sigue en ese campo.
  // - «Qué»: se marcan las casillas y se aplica al cerrar el desplegable (si cambió algo); con muchos temas, un buscador.
  // - «Quién»: un buscador de personas (SW.combo, admin.audit_people); elegir una aplica el filtro; Intro sin elegir,
  //   el nombre escrito tal cual.
  var FOCUS_KEY = "sw-audit-focus";
  SW.component("form[data-audit-filters]", function (form, scope) {
    function apply(input) {
      if (input) {
        try { sessionStorage.setItem(FOCUS_KEY, JSON.stringify({ name: input.name, at: input.selectionStart })); } catch (e) { /* sin almacenamiento */ }
      }
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    }
    // Volver al campo en el que se escribía (la página es otra: la ha traído softnav)
    try {
      var back = JSON.parse(sessionStorage.getItem(FOCUS_KEY) || "null");
      sessionStorage.removeItem(FOCUS_KEY);
      var again = back && form.elements[back.name];
      if (again && again.focus) {
        again.focus({ preventScroll: true });
        var at = Math.min(back.at == null ? again.value.length : back.at, again.value.length);
        if (again.setSelectionRange) again.setSelectionRange(at, at);
      }
    } catch (e) { /* nada que recuperar */ }

    var timer = null;
    scope.on(form, "input", function (e) {
      var input = e.target;
      if (input.name === "username") form.elements.user_uid.value = "";          // escribir otro nombre deja la cuenta elegida
      if (!input.hasAttribute("data-audit-autosubmit")) return;
      clearTimeout(timer);
      timer = setTimeout(function () { if (input.value !== input.defaultValue) apply(input); }, 700);
    });
    scope.later(function () { clearTimeout(timer); });

    // «Qué»: al cerrar, si cambió algo
    var topics = form.querySelector("[data-audit-topics]");
    if (topics) {
      var before = "";
      var state = function () {
        return Array.prototype.map.call(topics.querySelectorAll("input[name=topic]:checked"), function (i) { return i.value; }).join(",");
      };
      scope.on(topics, "toggle", function () {
        if (topics.open) { before = state(); return; }
        if (state() !== before) apply(null);
      });
      var find = topics.querySelector("[data-topic-find]");
      if (find) {
        scope.on(find, "input", function () {
          var q = SW.fold ? SW.fold(find.value) : find.value.toLowerCase();
          topics.querySelectorAll(".audit-topic").forEach(function (row) {
            var text = SW.fold ? SW.fold(row.textContent) : row.textContent.toLowerCase();
            row.hidden = Boolean(q) && text.indexOf(q) < 0;
          });
        });
      }
    }

    // «Quién»
    var who = form.querySelector("[data-audit-who]");
    if (who && SW.combo) {
      var found = {};
      SW.combo(who.parentNode, who, {
        searches: function () { return true; },
        search: function (q) {
          return SW.fetch(who.dataset.auditWho, {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ q: q }),
          }).then(function (r) { return r.json(); });
        },
        render: function (query, result, ui) {
          var q = query.trim();
          if (!result) { ui.note(t("Searching…")); return; }
          if (!result.options.length) { ui.note(t("Nobody matches «%(text)s».", { text: q })); return; }
          // Por grupos, con su título si hay más de uno: las cuentas, lo del sistema, lo que solo está en la auditoría
          var several = result.options.some(function (o) { return o.group !== result.options[0].group; });
          var last = null;
          result.options.forEach(function (o) {
            if (several && o.group !== last) { ui.section((result.groups || {})[o.group] || o.group); last = o.group; }
            found[o.value] = o;
            ui.option(o.value, o.label, o.detail, null, q, { avatar: { text: o.initials, off: o.enabled === false } });
          });
          if (result.more_count) ui.note(t("And %(num)s more: write more of the name.", { num: result.more_count }));
        },
        choose: function (value) {
          var account = value.indexOf("u:") === 0;
          form.elements.user_uid.value = account ? value.slice(2) : "";
          who.value = account ? "" : value.slice(2);
          apply(null);
        },
      });
    }
  });
})();
