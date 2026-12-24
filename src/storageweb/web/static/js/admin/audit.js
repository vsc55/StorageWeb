// Seguridad → Auditoría, pestañas Ajustes y SIEM (admin/settings/audit/_settings.html, _siem.html). Componentes:
// - input[data-would-delete]: los días que se guardan; al escribir (o con los atajos [data-audit-days]) pregunta al
//   servidor cuántas entradas borraría ese valor y lo dice en [data-would-text], antes de guardar.
// - #audit-levels: Niveles (se guarda / lo ve cada persona) y el «Desde» del SIEM: tachado lo que no se guarda y la
//   barra de cada fila con lo que abarca.
// - [data-siem-format]: los botones del formato; se ve el ejemplo de un suceso en el elegido (pre[data-siem-sample]).
(function () {
  "use strict";
  if (!window.SW) return;

  function fill(template, values) {
    return String(template || "").replace(/%\((\w+)\)s/g, function (_m, key) { return values[key] != null ? values[key] : ""; });
  }

  window.SW.component("input[data-would-delete]", function (input, scope) {
    var box = input.closest("section") || document;
    var text = box.querySelector("[data-would-text]");
    var timer = null;
    function ask() {
      var days = parseInt(input.value, 10);
      if (!text) return;
      if (!days || days < 0) { text.textContent = text.dataset.textForever; return; }
      window.SW.fetch(input.dataset.wouldDelete + "?days=" + days).then(function (r) { return r.json(); }).then(function (got) {
        if (!input.isConnected) return;
        text.textContent = got.count
          ? fill(text.dataset.some, { num: Number(got.count).toLocaleString(), days: got.days })
          : text.dataset.none;
      }).catch(function () { /* sin respuesta: se queda lo de antes */ });
    }
    // El atajo que coincide con lo escrito, marcado (0 = «Siempre»)
    function mark() {
      var value = String(parseInt(input.value, 10) || 0);
      box.querySelectorAll("[data-audit-days]").forEach(function (b) {
        var on = b.dataset.auditDays === value;
        b.classList.toggle("is-active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
    }
    scope.on(input, "input", function () { mark(); clearTimeout(timer); timer = setTimeout(ask, 300); });
    mark();
    // Los atajos (30, 90, 365, siempre): ponen el valor como si se hubiera escrito (la barra de guardar lo ve)
    box.querySelectorAll("[data-audit-days]").forEach(function (button) {
      scope.on(button, "click", function () {
        if (input.disabled) return;
        input.value = button.dataset.auditDays;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      });
    });
    return function () { clearTimeout(timer); };
  });

  // Niveles (Ajustes) y «Desde» del SIEM: lo de debajo de lo que se guarda (audit_min_level), tachado y con su título; la
  // barra de cada fila, desde lo elegido o, si es más bajo, desde lo que se guarda. Al cambiar cualquiera de los tres
  // y al descartar (el reset no avisa con «change»: en el siguiente cuadro)
  var LEVELS = ["debug", "info", "warning", "error", "critical"];
  window.SW.component("#audit-levels", function (card, scope) {
    function chosen(name) {
      var input = document.querySelector('input[name="' + name + '"]:checked');
      return input ? Math.max(0, LEVELS.indexOf(input.value)) : 0;
    }
    function paint() {
      var stored = chosen("audit_min_level");
      document.querySelectorAll("[data-level-group]").forEach(function (group) {
        if (group.dataset.levelGroup === "audit_min_level") return;
        group.querySelectorAll(".segment").forEach(function (seg) {
          var input = seg.querySelector("input");
          var off = input && LEVELS.indexOf(input.value) < stored;
          seg.classList.toggle("is-unstored", Boolean(off));
          if (off) seg.title = seg.dataset.unstoredTitle || "";
          else seg.removeAttribute("title");
        });
      });
      document.querySelectorAll("[data-level-bar]").forEach(function (bar) {
        var from = Math.max(chosen(bar.dataset.levelBar), stored);
        Array.prototype.forEach.call(bar.children, function (cell, i) { cell.classList.toggle("is-active", i >= from); });
      });
    }
    scope.on(document, "change", function (e) {
      if (e.target && /^audit_(min_level|own_activity_level|forward_min_level)$/.test(e.target.name || "")) paint();
    });
    var form = document.getElementById("audit-form");
    if (form) scope.on(form, "reset", function () { requestAnimationFrame(paint); });
    paint();
  });

  window.SW.component("[data-siem-format]", function (group, scope) {
    var box = group.closest("section") || document;
    // El ejemplo de cada formato ya viene pintado (pre[data-siem-sample=formato]): se enseña el elegido. También al
    // descartar los cambios (el reset del formulario no avisa con «change»: se mira en el siguiente cuadro)
    function show() {
      var chosen = group.querySelector("input:checked");
      if (!chosen) return;
      box.querySelectorAll("[data-siem-sample]").forEach(function (pre) {
        pre.hidden = pre.dataset.siemSample !== chosen.value;
      });
    }
    scope.on(group, "change", show);
    var form = document.getElementById("audit-form");
    if (form) scope.on(form, "reset", function () { requestAnimationFrame(show); });
  });
})();
