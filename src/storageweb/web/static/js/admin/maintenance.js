// Sistema → Mantenimiento (admin/settings/maintenance.html): elegir varias tareas para «Ejecutar las elegidas» (la
// casilla de la cabecera elige todas las que no están en marcha) y cuántas en el botón, que sin ninguna no se puede
// pulsar; y el historial de cada tarea en una ventana. Lo de ejecutarlas es jobs.js (el formulario lleva data-job y data-job-list). Se puede ejecutar otra vez (la
// navegación sin recargar): todo cuelga de los elementos de la página, y las filas que jobs.js cambia al acabar una
// tarea avisan con «sw:jobs-refreshed». Lo que se engancha son componentes (SW.component): la casilla de elegir todas,
// la lista de tareas (sus escuchas, delegadas en ella), la tarjeta de Programación y las marcas de su línea.
(function () {
  "use strict";

  var SW = window.SW;
  if (!SW || !SW.component) return;
  var base = null;            // el texto del botón sin el número

  function boxes() {
    return Array.prototype.slice.call(document.querySelectorAll("input.maintenance-check:not(:disabled)"));
  }

  function count() {
    var run = document.getElementById("maintenance-run-selected");
    var all = document.getElementById("maintenance-all");
    if (!run) return;
    var label = run.querySelector("span");
    if (base === null) base = label.textContent;
    var list = boxes();
    var chosen = list.filter(function (b) { return b.checked; }).length;
    run.disabled = !chosen;
    label.textContent = chosen ? base + " (" + chosen + ")" : base;
    if (all) {
      all.checked = !!list.length && chosen === list.length;
      all.indeterminate = chosen > 0 && chosen < list.length;
    }
  }

  SW.component("#maintenance-all", function (all, scope) {
    scope.on(all, "change", function () {
      boxes().forEach(function (b) { b.checked = all.checked; });
      count();
    });
    count();
  });
  SW.pageOn(document, "sw:jobs-refreshed", count);

  // Cambiar de vista (la barra de encima) o de tarea en «Paneles»: solo la lista, traída de la página, sin cambiar la
  // página entera (las pestañas se volverían a montar y parpadearía). La dirección queda en el historial; Atrás lo
  // hace softnav.js con la página entera.
  function swapView(url) {
    var view = document.querySelector(".maintenance-tasks-view");
    var views = document.querySelector(".maintenance-views");
    if (!view) { window.location.href = url; return; }
    view.classList.add("is-loading");
    SW.page(url).then(function (r) { return r.ok ? r.text() : null; }).then(function (html) {
      var doc = html && new DOMParser().parseFromString(html, "text/html");
      var fresh = doc && doc.querySelector(".maintenance-tasks-view");
      if (!fresh) { window.location.href = url; return; }
      view.setAttribute("data-view", fresh.getAttribute("data-view") || "");
      SW.fill(view, fresh);
      var freshViews = doc.querySelector(".maintenance-views");
      if (views && freshViews) views.replaceChildren.apply(views, Array.prototype.slice.call(freshViews.childNodes));
      history.pushState({ soft: true }, "", url);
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
  // (la pestaña Programación se trae al abrirla: cuando llega, el foco va al de la dirección)
  SW.pageOn(document, "sw:content", function (e) { if (e.detail && e.detail.id === "mt-schedule") toSchedule(); });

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
      tr.appendChild(SW.el("td", "col-date nowrap", run.at_text));
      tr.appendChild(SW.el("td", "", run.created_by_name));
      tr.appendChild(SW.el("td", "nowrap", run.duration_text));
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
    var box = document.createDocumentFragment();
    var top = SW.el("div", "jm-top");
    var title = SW.el("h2", "jm-title", SW.t("History of «%(name)s»", { name: data.label }));
    title.id = "history-modal-title";
    top.appendChild(title);
    top.appendChild(historyTable(data.runs || []));
    var foot = SW.el("div", "jm-foot");
    var actions = SW.el("div", "jm-actions");
    var close = SW.el("button", "btn btn-primary", SW.t("Close"));
    close.type = "button";
    close.setAttribute("data-close", "");          // SW.dialog la cierra (también con Esc y al irse)
    actions.appendChild(close);
    foot.appendChild(actions);
    box.appendChild(top);
    box.appendChild(foot);
    SW.dialog({ cls: "job-modal history-modal", label: "history-modal-title", content: box });
  }

  // La lista de tareas: elegir (el número del botón), el historial de una tarea y desplegar sus cifras
  SW.component(".maintenance-tasks-view", function (view, scope) {
  scope.on(view, "change", function (e) {
    if (e.target.classList && e.target.classList.contains("maintenance-check")) count();
  });
  scope.on(view, "click", function (e) {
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
  count();
  });

  // ------------------------------------------------------------------ Programación (los diseños de prueba)

  // Paneles: cada marca de la línea en su hora (la CSP no deja style= en el HTML)
  SW.component(".sched-tl [data-left]", function (el) {
    el.style.left = el.getAttribute("data-left") + "%";
  });

  // Cambiar de diseño (o de tarea en «Paneles»): solo la tarjeta de la pestaña, traída de la página; recargarla entera
  // vuelve a montar las pestañas y parpadea. Con cambios sin guardar, la navegación normal (pregunta antes de irse).
  function swapSchedule(url) {
    var schedule = document.getElementById("schedule-card");
    if (!schedule) { window.location.href = url; return; }
    var form = schedule.closest("form");
    if (form && form.querySelector(".is-dirty")) { window.location.href = url; return; }
    schedule.classList.add("is-loading");
    SW.page(url).then(function (r) { return r.ok ? r.text() : null; }).then(function (html) {
      var doc = html && new DOMParser().parseFromString(html, "text/html");
      var fresh = doc && doc.getElementById("schedule-card");
      if (!fresh) { window.location.href = url; return; }
      SW.fill(schedule, fresh);
      // Sin el #f-maintenance-schedule del enlace (sin JavaScript abre la pestaña): en la dirección, F5 volvería a
      // ella aunque luego se elija otra
      history.pushState({ soft: true }, "", url.split("#")[0]);
      if (form) form.dispatchEvent(new Event("sw:rebase"));
    }).catch(function () { window.location.href = url; })
      .then(function () { schedule.classList.remove("is-loading"); });
  }

  SW.component("#schedule-card", function (schedule, scope) {
    scope.on(schedule, "click", function (e) {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      var link = e.target.closest && e.target.closest(".sched-views a.segment, .sched-plist a.sched-pitem");
      if (!link) return;
      e.preventDefault();
      if (link.classList.contains("active") || link.classList.contains("is-on")) return;
      swapSchedule(link.href);
    });
  });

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

  // Servicios: apagar el interruptor de un servicio pregunta cuánto tiempo y el motivo en una ventana (sin JavaScript,
  // el formulario se despliega debajo, <details>). La ventana lleva una copia del formulario (data-quiet: al ir bien
  // se renuevan la tabla y la banda, y «sw:quiet-done» la cierra)
  SW.component("[data-svc-close]", function (details, scope) {
    var summary = details.querySelector("summary");
    scope.on(summary, "click", function (e) {
      e.preventDefault();
      var form = details.querySelector("form").cloneNode(true);
      var title = SW.el("h2", "svc-close-title");
      title.id = "svc-close-title";
      title.textContent = details.getAttribute("data-svc-close");
      var box = SW.el("div", "svc-close-box");
      box.appendChild(title);
      box.appendChild(form);
      form.querySelectorAll("[data-close][hidden]").forEach(function (b) { b.hidden = false; });
      var modal = SW.dialog({ content: box, label: "svc-close-title", focus: summary });
      form.addEventListener("sw:quiet-done", function () { modal.close(); });
      var reason = form.querySelector("input[name=reason]");
      if (reason) reason.focus();
    });
  });

  // Ahora → Cuadrícula: un clic en una casilla abre el historial de su tarea (la misma ventana que en la lista)
  SW.component("#maint-now", function (now, scope) {
    scope.on(now, "click", function (e) {
      var link = e.target.closest && e.target.closest("a.task-history");
      if (!link) return;
      e.preventDefault();
      SW.getJSON(link.href).then(showHistory, function () { SW.error(SW.t("Network error.")); });
    });
  });

  // Base de datos → Cómo ha crecido: la altura de cada día (la CSP no deja style= en la página)
  SW.component(".db-growth", function (chart) {
    chart.querySelectorAll("[data-height]").forEach(function (bar) {
      bar.style.height = Math.max(2, Math.min(100, Number(bar.getAttribute("data-height")) || 0)) + "%";
    });
  });

  // Cuánto se guarda: los atajos de un campo de días (30 · 90 · 365 · Siempre) ponen su número como si se hubiera
  // escrito (la barra de guardar lo ve) y se marca el que coincide
  function setValue(input, value) {
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }
  SW.component(".keep-field", function (field, scope) {
    var input = field.querySelector("input[type=number]");
    if (!input) return;
    function mark() {
      var value = String(parseInt(input.value, 10) || 0);
      field.querySelectorAll("[data-keep-days]").forEach(function (b) {
        var on = b.getAttribute("data-keep-days") === value;
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
    }
    scope.on(input, "input", mark);
    scope.on(field, "click", function (e) {
      var button = e.target.closest && e.target.closest("[data-keep-days]");
      if (!button || input.disabled) return;
      e.preventDefault();
      setValue(input, button.getAttribute("data-keep-days"));
    });
    mark();
  });

  // Cuánto se guarda, vista Lista y ficha: elegir un tema enseña su ficha (sin JavaScript, todas una debajo de otra)
  // y pide sus gráficas
  SW.component("[data-keep-panels]", function (panels, scope) {
    function show(key) {
      panels.querySelectorAll("[data-keep-topic]").forEach(function (b) {
        var on = b.getAttribute("data-keep-topic") === key;
        b.classList.toggle("active", on);
        if (on) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
      });
      panels.querySelectorAll("[data-keep-detail]").forEach(function (d) {
        d.hidden = d.getAttribute("data-keep-detail") !== key;
        if (!d.hidden) d.querySelectorAll("[data-keep-growth]").forEach(load);
      });
    }
    // «Cómo ha ido creciendo» de cada límite: se pide al enseñar su ficha, una vez (agrupa toda la tabla por meses)
    function load(box) {
      var url = box.getAttribute("data-keep-growth");
      if (!url) return;
      box.removeAttribute("data-keep-growth");
      SW.fetch(url).then(SW.text).then(function (html) {
        if (box.isConnected) SW.fill(box, html);
      }).catch(function () { if (box.isConnected) box.textContent = ""; });
    }
    scope.on(panels, "click", function (e) {
      var topic = e.target.closest && e.target.closest("[data-keep-topic]");
      if (!topic) return;
      e.preventDefault();
      show(topic.getAttribute("data-keep-topic"));
    });
    // Llegar por un enlace a un campo (#f-…): su tema; si no, el primero
    var target = location.hash && location.hash.indexOf("#f-") === 0 ? document.getElementById(location.hash.slice(1)) : null;
    var detail = target && target.closest("[data-keep-detail]");
    var first = panels.querySelector("[data-keep-topic]");
    show(detail ? detail.getAttribute("data-keep-detail") : (first ? first.getAttribute("data-keep-topic") : ""));
  });

})();
