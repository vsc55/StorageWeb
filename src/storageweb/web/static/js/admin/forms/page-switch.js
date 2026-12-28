// El interruptor de la cabecera de una página de ajustes (input[data-page-switch]: _macros.html, page_switch), que apaga
// toda su función: apagado, los demás ajustes de su formulario se atenúan y no se pueden cambiar.
(function () {
  "use strict";

  // Dónde está cada ajuste: su etiqueta o su bloque; uno sin ninguno de los dos (una lista de etiquetas con el título
  // aparte), su tarjeta
  function rowOf(control) { return control.closest("label, .field") || control.closest(".card") || control.parentElement; }

  // Lo que se bloquea va con «inert»: ni ratón ni teclado, pero se envía al guardar (un campo «disabled» no, y se
  // perdería). Los ⓘ siguen: explican el ajuste. También lo que lleve data-needs-switch (los botones que cambian un
  // ajuste desde fuera de su etiqueta). Lo de un [data-works-off] vale con la función apagada: no se toca
  var LOCKED = "input, select, textarea, .tags, button:not([data-field-info])";

  window.SW.component("input[data-page-switch]", function (box, scope) {
    var form = box.form, page = box.closest(".settings-main");
    if (!form || !page) return;
    function update() {
      var off = !box.checked;
      page.classList.toggle("is-page-off", off);
      var rows = new Set();
      Array.prototype.forEach.call(form.elements, function (el) {
        if (el !== box && el.hasAttribute("data-field") && !el.closest("[data-works-off]")) rows.add(rowOf(el));
      });
      var parts = Array.prototype.slice.call(page.querySelectorAll("[data-needs-switch]"));
      rows.forEach(function (row) {
        row.classList.toggle("is-switch-off", off);
        parts = parts.concat(Array.prototype.slice.call(row.querySelectorAll(LOCKED)));
      });
      parts.forEach(function (el) {
        el.inert = off;
        if (el.hasAttribute("data-needs-switch")) el.classList.toggle("is-switch-off", off);
      });
    }
    // Pulsar el texto de una etiqueta cambiaría su casilla aunque no se pueda tocar
    scope.on(page, "click", function (e) {
      if (e.target.closest(".is-switch-off") && !e.target.closest("a, [data-field-info]")) e.preventDefault();
    }, true);
    scope.on(box, "change", update);
    scope.on(form, "change", update);                                   // ↺ avisa desde el formulario
    scope.on(form, "reset", function () { setTimeout(update, 0); });    // Descartar
    update();
  });
})();
