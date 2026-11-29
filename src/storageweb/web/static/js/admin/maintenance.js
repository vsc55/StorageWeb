// Sistema → Mantenimiento (admin/settings/maintenance.html): elegir varias tareas para «Ejecutar las elegidas» (la
// casilla de la cabecera elige todas las que no están en marcha) y cuántas en el botón, que sin ninguna no se puede
// pulsar; y el historial de cada tarea en una ventana. Lo de ejecutarlas es jobs.js (el formulario lleva data-job y data-job-list). Se puede ejecutar otra vez (la
// navegación sin recargar): todo cuelga de los elementos de la página, y las filas que jobs.js cambia al acabar una
// tarea avisan con «sw:jobs-refreshed».
(function () {
  "use strict";

  var SW = window.SW;
  var all = document.getElementById("maintenance-all");
  var run = document.getElementById("maintenance-run-selected");
  if (!SW || !all || !run) return;
  var label = run.querySelector("span");
  var base = label.textContent;

  function boxes() {
    return Array.prototype.slice.call(document.querySelectorAll("input.maintenance-check:not(:disabled)"));
  }

  function count() {
    var list = boxes();
    var chosen = list.filter(function (b) { return b.checked; }).length;
    run.disabled = !chosen;
    label.textContent = chosen ? base + " (" + chosen + ")" : base;
    all.checked = !!list.length && chosen === list.length;
    all.indeterminate = chosen > 0 && chosen < list.length;
  }

  all.addEventListener("change", function () {
    boxes().forEach(function (b) { b.checked = all.checked; });
    count();
  });
  var view = document.querySelector(".maintenance-tasks-view");
  view.addEventListener("change", function (e) {
    if (e.target.classList && e.target.classList.contains("maintenance-check")) count();
  });
  SW.pageOn(document, "sw:jobs-refreshed", count);
  count();

  // Cambiar de vista (la barra de encima) o de tarea en «Paneles»: solo la lista, traída de la página, sin cambiar la
  // página entera (las pestañas se volverían a montar y parpadearía). La dirección queda en el historial; Atrás lo
  // hace softnav.js con la página entera.
  var views = document.querySelector(".maintenance-views");

  function swapView(url) {
    view.classList.add("is-loading");
    SW.page(url).then(function (r) { return r.ok ? r.text() : null; }).then(function (html) {
      var doc = html && new DOMParser().parseFromString(html, "text/html");
      var fresh = doc && doc.querySelector(".maintenance-tasks-view");
      if (!fresh) { window.location.href = url; return; }
      view.setAttribute("data-view", fresh.getAttribute("data-view") || "");
      view.replaceChildren.apply(view, Array.prototype.slice.call(fresh.childNodes));
      var freshViews = doc.querySelector(".maintenance-views");
      if (views && freshViews) views.replaceChildren.apply(views, Array.prototype.slice.call(freshViews.childNodes));
      history.pushState({ soft: true }, "", url);
      if (SW.wire) SW.wire(view);
      count();
    }).catch(function () { window.location.href = url; })
      .then(function () { view.classList.remove("is-loading"); });
  }

  // «Cambiar» (Paneles): al desplegable de esa tarea en la pestaña Programación (admin/forms.js abre la pestaña con el
  // #f-…), también si ya era la dirección, y con el foco en él
  function toSchedule() {
    if (location.hash.indexOf("#f-schedule-") !== 0) return;
    var select = document.querySelector(location.hash + " select");
    if (select) window.setTimeout(function () { select.focus({ preventScroll: true }); }, 50);
  }
  SW.pageOn(window, "hashchange", toSchedule);

  SW.pageOn(document, "click", function (e) {
    var change = e.target.closest && e.target.closest('a[href^="#f-schedule-"]');
    if (change && change.getAttribute("href") === location.hash) {
      e.preventDefault();
      window.dispatchEvent(new HashChangeEvent("hashchange"));
      return;
    }
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var link = e.target.closest && e.target.closest(".maintenance-views a.segment, .mv-plist a");
    if (!link) return;
    e.preventDefault();
    if (link.classList.contains("active") || (link.closest(".mv-pitem") && link.closest(".mv-pitem").classList.contains("is-on"))) return;
    swapView(link.href);
  });

  // ------------------------------------------------------------------ el historial de una tarea, en una ventana
  // (GET /admin/settings/maintenance/history/<tarea> en JSON; sin JavaScript, el enlace lleva a la página con él)

  function historyTable(runs) {
    if (!runs.length) return SW.el("p", "muted", SW.t("It has not run yet."));
    var table = SW.el("table", "files small");
    table.setAttribute("data-plain", "");
    var head = SW.el("tr");
    ["When", "Who", "Took", "Result"].forEach(function (h) { head.appendChild(SW.el("th", "", SW.t(h))); });
    var thead = SW.el("thead");
    thead.appendChild(head);
    table.appendChild(thead);
    var body = SW.el("tbody");
    runs.forEach(function (run) {
      var tr = SW.el("tr");
      tr.appendChild(SW.el("td", "col-date nowrap", run.when));
      tr.appendChild(SW.el("td", "", run.who));
      tr.appendChild(SW.el("td", "nowrap", run.took));
      var cell = SW.el("td", "history-result");
      cell.appendChild(SW.el("strong", "is-" + run.result.tone, run.result.headline));
      var rest = run.result.figures.filter(function (f) { return f.value; })
        .map(function (f) { return f.label + ": " + f.text; }).concat(run.result.notes || []);
      if (rest.length) cell.appendChild(document.createTextNode(" · " + rest.join(" · ")));
      tr.appendChild(cell);
      body.appendChild(tr);
    });
    table.appendChild(body);
    var scroll = SW.el("div", "table-scroll");
    scroll.appendChild(table);
    return scroll;
  }

  function showHistory(data) {
    var el = SW.el("dialog", "sw-modal job-modal history-modal");
    el.setAttribute("aria-labelledby", "history-modal-title");
    var top = SW.el("div", "jm-top");
    var title = SW.el("h2", "jm-title", SW.t("History of «%(name)s»", { name: data.label }));
    title.id = "history-modal-title";
    top.appendChild(title);
    top.appendChild(historyTable(data.runs || []));
    var foot = SW.el("div", "jm-foot");
    var actions = SW.el("div", "jm-actions");
    var close = SW.el("button", "btn btn-primary", SW.t("Close"));
    close.type = "button";
    actions.appendChild(close);
    foot.appendChild(actions);
    el.appendChild(top);
    el.appendChild(foot);
    document.body.appendChild(el);
    function done() { if (el.open) el.close(); if (el.parentNode) el.parentNode.removeChild(el); }
    close.addEventListener("click", done);
    el.addEventListener("cancel", function (e) { e.preventDefault(); done(); });
    SW.onLeave(done);
    el.showModal();
  }

  view.addEventListener("click", function (e) {
    var link = e.target.closest && e.target.closest("a.task-history");
    if (link) {
      e.preventDefault();
      SW.getJSON(link.href).then(showHistory, function () { SW.error(SW.t("Network error.")); });
      return;
    }
    // Vista compacta: la flecha despliega las cifras de la tarea
    var toggle = e.target.closest && e.target.closest(".mv-toggle");
    if (toggle) {
      var detail = document.getElementById(toggle.getAttribute("aria-controls"));
      var open = toggle.getAttribute("aria-expanded") !== "true";
      toggle.setAttribute("aria-expanded", String(open));
      if (detail) detail.hidden = !open;
    }
  });

  // ------------------------------------------------------------------ Programación (los diseños de prueba)

  function wireSchedule(root) {
    // Paneles: cada marca de la línea en su hora (la CSP no deja style= en el HTML)
    root.querySelectorAll(".sched-tl [data-left]").forEach(function (el) {
      el.style.left = el.getAttribute("data-left") + "%";
    });
  }
  wireSchedule(document);

  // Cambiar de diseño (o de tarea en «Paneles»): solo la tarjeta de la pestaña, traída de la página; recargarla entera
  // vuelve a montar las pestañas y parpadea. Con cambios sin guardar, la navegación normal (pregunta antes de irse).
  var schedule = document.getElementById("f-maintenance-schedule");

  function swapSchedule(url) {
    var form = schedule.closest("form");
    if (form && form.querySelector(".is-dirty")) { window.location.href = url; return; }
    schedule.classList.add("is-loading");
    SW.page(url).then(function (r) { return r.ok ? r.text() : null; }).then(function (html) {
      var doc = html && new DOMParser().parseFromString(html, "text/html");
      var fresh = doc && doc.getElementById("f-maintenance-schedule");
      if (!fresh) { window.location.href = url; return; }
      schedule.replaceChildren.apply(schedule, Array.prototype.slice.call(fresh.childNodes));
      // Sin el #f-maintenance-schedule del enlace (sin JavaScript abre la pestaña): en la dirección, F5 volvería a
      // ella aunque luego se elija otra
      history.pushState({ soft: true }, "", url.split("#")[0]);
      wireSchedule(schedule);
      if (SW.wire) SW.wire(schedule);
      schedule.dispatchEvent(new CustomEvent("sw:content", { bubbles: true, detail: schedule }));
      if (form) form.dispatchEvent(new Event("sw:rebase"));
    }).catch(function () { window.location.href = url; })
      .then(function () { schedule.classList.remove("is-loading"); });
  }

  if (schedule) {
    schedule.addEventListener("click", function (e) {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      var link = e.target.closest && e.target.closest(".sched-views a.segment, .sched-plist a.sched-pitem");
      if (!link) return;
      e.preventDefault();
      if (link.classList.contains("active") || link.classList.contains("is-on")) return;
      swapSchedule(link.href);
    });
  }

  // «Restablecer» de una tarea: a la de serie, en el control que tenga ese diseño (desplegable, o botones: el suyo o,
  // si la de serie no tiene botón, «Otra…» con número y unidad); avisa al formulario para que lo cuente como cambio
  var UNITS = [["days", 1440], ["hours", 60], ["minutes", 1]];
  SW.pageOn(document, "click", function (e) {
    var btn = e.target.closest && e.target.closest("[data-reset-field]");
    if (!btn) return;
    var form = btn.closest("form");
    var name = btn.getAttribute("data-reset-field");
    var value = btn.getAttribute("data-reset-value");
    if (!form) return;
    var fields = form.querySelectorAll('[name="' + name + '"]');
    var radio = form.querySelector('input[type=radio][name="' + name + '"][value="' + value + '"]');
    var select = form.querySelector('select[name="' + name + '"]');
    if (radio) radio.checked = true;
    else if (select) select.value = value;
    else if (fields.length) {                       // «Otra…»: número y unidad
      var minutes = parseInt(value, 10) || 0;
      var other = form.querySelector('input[type=radio][name="' + name + '"][value="custom"]');
      if (other) other.checked = true;
      var unit = UNITS.filter(function (u) { return minutes && minutes % u[1] === 0; })[0] || ["hours", 60];
      var n = form.querySelector('[name="' + name + '_n"]');
      var u = form.querySelector('[name="' + name + '_unit"]');
      if (n && minutes) n.value = String(minutes / unit[1]);
      if (u && minutes) u.value = unit[0];
    }
    form.dispatchEvent(new Event("change", { bubbles: true }));
  });

})();
