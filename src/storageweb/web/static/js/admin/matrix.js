// Acceso → Carpetas compartidas, vista Matriz (admin/groups/matrix.html): grupos × carpetas.
//   · Cada celda es un <select> de verdad (lo que se envía y lo que ven los borradores y Descartar de forms.js); aquí
//     se tapa con un botón que pasa por — → Lectura → Escritura (salta las opciones deshabilitadas: Escritura en una
//     carpeta de solo lectura) y lleva el color del nivel; lo cambiado se marca hasta guardar.
//   · [data-matrix-filter]: deja los grupos cuyo nombre lo contiene o, si ninguno, las carpetas (columnas).
//   · [data-matrix-only]: solo los grupos con algún acceso (alguna celda que no sea —).
(function () {
  "use strict";
  var t = window.SW.t;
  var LABELS = { none: "—", read: t("Read"), write: t("Write") };

  window.SW.component("#access-matrix", function (matrix, scope) {
    var page = matrix.closest(".page") || document;
    var filter = page.querySelector("[data-matrix-filter]");
    var only = page.querySelector("[data-matrix-only]");

    function paint(sel) {
      sel.classList.remove("access-none", "access-read", "access-write");
      sel.classList.add("access-" + sel.value);
      var changed = sel.value !== sel.dataset.initial;
      sel.classList.toggle("changed", changed);
      var btn = sel.swButton;
      if (btn) {
        btn.className = "matrix-btn access-" + sel.value + (changed ? " changed" : "");
        btn.textContent = LABELS[sel.value] || sel.value;
        btn.setAttribute("aria-label", sel.getAttribute("aria-label") + ": " + (LABELS[sel.value] || sel.value));
      }
    }
    function paintAll() { matrix.querySelectorAll("select.access").forEach(paint); }

    // El siguiente nivel que se puede elegir en esa celda
    function next(sel) {
      var options = Array.prototype.filter.call(sel.options, function (o) { return !o.disabled; });
      var at = options.findIndex(function (o) { return o.value === sel.value; });
      return options[(at + 1) % options.length].value;
    }

    matrix.querySelectorAll("select.access").forEach(function (sel) {
      if (sel.disabled) return;                       // fijada en config.json: se ve el desplegable apagado
      var btn = window.SW.el("button", "matrix-btn");
      btn.type = "button";
      sel.swButton = btn;
      sel.hidden = true;
      sel.after(btn);
    });

    scope.on(matrix, "click", function (e) {
      var btn = e.target.closest(".matrix-btn");
      if (!btn) return;
      var sel = btn.previousElementSibling;
      sel.value = next(sel);
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    });
    scope.on(matrix, "change", function (e) { if (e.target.classList.contains("access")) paint(e.target); });
    scope.on(matrix, "sw:restore", function (e) { if (e.target.classList.contains("access")) paint(e.target); });
    scope.on(matrix, "reset", function () { setTimeout(paintAll, 0); });
    paintAll();

    // Filtrar y «Solo grupos con algún acceso»
    function apply() {
      var q = window.SW.fold((filter && filter.value) || "").trim();
      var rows = Array.prototype.slice.call(matrix.querySelectorAll("tbody tr[data-fold]"));
      var cols = Array.prototype.slice.call(matrix.querySelectorAll("thead th[data-col-index]"));
      var rowHit = rows.filter(function (r) { return !q || window.SW.fold(r.dataset.fold).indexOf(q) >= 0; });
      var colHit = cols.filter(function (c) { return !q || window.SW.fold(c.dataset.fold).indexOf(q) >= 0; });
      var byRows = !q || rowHit.length > 0;
      var shownCols = {};
      cols.forEach(function (c) {
        var show = byRows || colHit.indexOf(c) >= 0;
        shownCols[c.dataset.colIndex] = show;
        c.hidden = !show;
      });
      rows.forEach(function (r) {
        var cells = r.querySelectorAll("select.access");
        var some = Array.prototype.some.call(cells, function (s) { return s.value !== "none"; });
        var show = (byRows ? rowHit.indexOf(r) >= 0 : true) && (!(only && only.checked) || some);
        r.hidden = !show;
        r.querySelectorAll("td[data-col-index]").forEach(function (td) { td.hidden = !shownCols[td.dataset.colIndex]; });
      });
    }
    if (filter) scope.on(filter, "input", apply);
    if (only) scope.on(only, "change", apply);
    scope.on(matrix, "change", apply);
  });
})();
